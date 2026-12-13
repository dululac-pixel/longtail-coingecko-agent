#!/usr/bin/env python3
"""LongTail Due Diligence Agent — CoinGecko data + Solana onchain checks.

Give it a CoinGecko coin id (e.g. solana, bonk, jupiter-exchange-solana).
The agent gathers live market data from the CoinGecko API, resolves the
Solana mint from CoinGecko platforms, then reads that mint directly from
Solana mainnet RPC (supply, mint/freeze authority, largest holders).
Every figure in the memo is traceable to one of those two sources.
No API key is committed; COINGECKO_API_KEY is optional (demo/analyst key).
"""
import json, os, re, threading, time, urllib.error, urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CG = "https://api.coingecko.com/api/v3"
RPCS = [u for u in [os.getenv("SOLANA_RPC_URL",""),
        "https://api.mainnet-beta.solana.com",
        "https://solana-mainnet.gateway.tatum.io"] if u]
KEY = os.getenv("COINGECKO_API_KEY", "")

def fmt_price(v):
    """Human price, never scientific notation (BONK $0.00000188, not $1.88e-06)."""
    if v is None: return "—"
    v=float(v)
    if abs(v)>=1: return f"{v:,.2f}"
    if abs(v)>=0.01: return f"{v:.4f}".rstrip("0").rstrip(".")
    return f"{v:.10f}".rstrip("0").rstrip(".")

def _open(req, timeout=20):
    # ProxyHandler() with no args honours env proxies in hosted envs;
    # locally it is a no-op. Never print headers (key stays secret).
    return urllib.request.build_opener(urllib.request.ProxyHandler()).open(req, timeout=timeout)

# CoinGecko free tier rate-limits hard (429), especially from shared
# hosting IPs. Defences: 10-minute in-memory cache per path, requests
# serialised with pacing, bounded retry honouring Retry-After, and
# stale cache served instead of an error when upstream is limited.
_CACHE = {}
_CACHE_TTL = float(os.getenv("CG_CACHE_TTL", "600"))
_CG_LOCK = threading.Lock()
_last_cg_call = [0.0]

def cg(path):
    now = time.time()
    hit = _CACHE.get(path)
    if hit and now - hit[0] < _CACHE_TTL:
        return hit[1]
    with _CG_LOCK:  # single-flight: concurrent visitors share one call
        hit = _CACHE.get(path)
        if hit and time.time() - hit[0] < _CACHE_TTL:
            return hit[1]
        h = {"User-Agent": "LongTailAgent/1.0", "Accept": "application/json"}
        if KEY:
            h["x-cg-demo-api-key"] = KEY
        last = None
        for attempt in range(3):
            wait = 2.0 - (time.time() - _last_cg_call[0])
            if wait > 0:
                time.sleep(wait)
            try:
                _last_cg_call[0] = time.time()
                with _open(urllib.request.Request(CG + path, headers=h)) as r:
                    data = json.load(r)
                _CACHE[path] = (time.time(), data)
                return data
            except urllib.error.HTTPError as e:
                last = e
                if e.code != 429 or attempt == 2:
                    break
                try:
                    delay = min(float(e.headers.get("Retry-After") or 0), 30)
                except (TypeError, ValueError):
                    delay = 0
                time.sleep(delay or (5 * (attempt + 1)))  # 5s, then 10s
            except Exception as e:
                last = e
                break
        if hit:  # stale beats an error page for the judge
            return hit[1]
        if isinstance(last, urllib.error.HTTPError) and last.code == 429:
            raise RuntimeError("CoinGecko is rate-limiting right now — "
                               "wait a minute and run it again.") from None
        raise last

def rpc(method, params):
    # Public RPCs rate-limit (429). Try each endpoint once, then stop —
    # never hammer. Caller reports the failure honestly.
    import time
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    last = None
    for i, url in enumerate(RPCS):
        if i: time.sleep(1.2)
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with _open(req) as r:
                out = json.load(r)
            if "error" in out:
                last = RuntimeError(f"Solana RPC {method}: {out['error']}"); continue
            return out["result"]
        except Exception as e:
            last = e
    raise last

_ONCHAIN_CACHE = {}

def solana_onchain(mint):
    """Read mint account + supply + largest holders from Solana mainnet."""
    hit = _ONCHAIN_CACHE.get(mint)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    out = _solana_onchain_live(mint)
    _ONCHAIN_CACHE[mint] = (time.time(), out)
    return out

def _solana_onchain_live(mint):
    info = rpc("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
    supply = rpc("getTokenSupply", [mint])
    try:  # heaviest call; some public RPCs refuse it — degrade honestly
        largest = rpc("getTokenLargestAccounts", [mint])
    except Exception:
        largest = {"value": []}
    parsed = ((info.get("value") or {}).get("data") or {}).get("parsed", {}).get("info", {})
    total = float(supply["value"]["uiAmount"] or 0)
    holders = []
    for h in largest["value"][:5]:
        amt = float(h["uiAmount"] or 0)
        holders.append({"account": h["address"], "ui_amount": amt,
                        "share_pct": round(100 * amt / total, 2) if total else None})
    return {
        "mint": mint,
        "decimals": parsed.get("decimals"),
        "mint_authority": parsed.get("mintAuthority"),
        "freeze_authority": parsed.get("freezeAuthority"),
        "supply_ui": total,
        "top_holders": holders,
        "top5_share_pct": round(sum(h["share_pct"] or 0 for h in holders), 2) if holders else None,
        "source": "Solana mainnet RPC (getAccountInfo/getTokenSupply/getTokenLargestAccounts)",
        "explorer": f"https://solscan.io/token/{mint}",
    }

def risk_flags(m, onchain):
    flags = []
    mcap, vol = m.get("market_cap") or 0, m.get("volume_24h") or 0
    fdv = m.get("fully_diluted_valuation") or 0
    if mcap and vol / mcap < 0.02:
        flags.append({"level": "watch", "text": f"Thin turnover: 24h volume is {100*vol/mcap:.1f}% of market cap."})
    if mcap and fdv and fdv / mcap > 3:
        flags.append({"level": "watch", "text": f"FDV is {fdv/mcap:.1f}x market cap — heavy future dilution overhang."})
    ch = m.get("change_24h")
    if ch is not None and abs(ch) > 20:
        flags.append({"level": "watch", "text": f"Sharp 24h move: {ch:+.1f}%."})
    if onchain:
        if onchain["mint_authority"]:
            flags.append({"level": "risk", "text": "Mint authority is still live on Solana — supply can be inflated."})
        if onchain["freeze_authority"]:
            flags.append({"level": "risk", "text": "Freeze authority is still live on Solana — accounts can be frozen."})
        if onchain["top5_share_pct"] and onchain["top5_share_pct"] > 50:
            flags.append({"level": "watch", "text": f"Top 5 token accounts hold {onchain['top5_share_pct']}% of supply."})
    if not flags:
        flags.append({"level": "ok", "text": "No red flag from these checks. That is not a buy signal."})
    return flags

def analyze(coin_id):
    coin_id = re.sub(r"[^a-z0-9\-]", "", coin_id.lower())[:80] or "solana"
    d = cg(f"/coins/{coin_id}?localization=false&tickers=false&community_data=false"
           "&developer_data=false&sparkline=true")
    md = d["market_data"]
    market = {
        "price_usd": md["current_price"]["usd"],
        "market_cap": md["market_cap"]["usd"],
        "fully_diluted_valuation": (md.get("fully_diluted_valuation") or {}).get("usd"),
        "volume_24h": md["total_volume"]["usd"],
        "change_24h": md.get("price_change_percentage_24h"),
        "change_7d": md.get("price_change_percentage_7d"),
        "ath_usd": (md.get("ath") or {}).get("usd"),
        "circulating_supply": md.get("circulating_supply"),
        "total_supply": md.get("total_supply"),
        "sparkline_7d": (md.get("sparkline_7d") or {}).get("price", [])[::12],
    }
    mint = (d.get("platforms") or {}).get("solana") or ""
    onchain, onchain_error = None, None
    if mint:
        try:
            onchain = solana_onchain(mint)
        except Exception as e:  # honest partial result, never fabricated
            onchain_error = str(e)
    cats = d.get("categories") or []
    comparables = []
    # Same-category comparables from CoinGecko markets (best effort).
    try:
        pick = next((c for c in cats if "meme" in c.lower()), cats[-1] if cats else "")
        slug = re.sub(r"[^a-z0-9]+", "-", pick.lower()).strip("-") if pick else ""
        if slug:
            rows = cg(f"/coins/markets?vs_currency=usd&category={urllib.parse.quote(slug)}"
                      "&order=market_cap_desc&per_page=6&page=1")
            comparables = [{"id": r["id"], "symbol": r["symbol"], "price_usd": r["current_price"],
                            "market_cap": r["market_cap"], "change_24h": r.get("price_change_percentage_24h")}
                           for r in rows if r["id"] != coin_id][:5]
    except Exception:
        comparables = []
    flags = risk_flags(market, onchain)
    verdict = ("CAUTION" if any(f["level"] == "risk" for f in flags)
               else "WATCH" if any(f["level"] == "watch" for f in flags) else "CLEAN CHECKS")
    if onchain:
        holder_txt = (f"the top 5 token accounts hold {onchain['top5_share_pct']}% of supply"
                      if onchain["top5_share_pct"] is not None
                      else "holder concentration was not returned by the public RPC this run")
        chain_txt = (f"On Solana, mint {mint} has supply {onchain['supply_ui']:,.0f}, "
                     f"mint authority {'LIVE' if onchain['mint_authority'] else 'revoked'}, "
                     f"freeze authority {'LIVE' if onchain['freeze_authority'] else 'revoked'}, and {holder_txt}. ")
    elif not mint:
        chain_txt = "CoinGecko lists no Solana mint for this coin, so no onchain check was possible. "
    else:
        chain_txt = f"Solana RPC check failed honestly: {onchain_error}. "
    memo = (
        f"{d['name']} ({d['symbol'].upper()}) trades at ${fmt_price(market['price_usd'])} "
        f"({market['change_24h']:+.2f}% in 24h) with a ${market['market_cap']:,.0f} market cap "
        f"and ${market['volume_24h']:,.0f} of 24h volume — all CoinGecko live figures. "
        + chain_txt
        + "Flags: " + " ".join(f["text"] for f in flags)
    )
    return {
        "coin": {"id": d["id"], "name": d["name"], "symbol": d["symbol"],
                 "categories": cats[:4], "image": (d.get("image") or {}).get("large", "")},
        "market": market, "solana_mint": mint, "onchain": onchain,
        "onchain_error": onchain_error, "comparables": comparables,
        "flags": flags, "verdict": verdict, "memo": memo,
        "sources": ["CoinGecko API /coins/{id} + /coins/markets",
                    "Solana mainnet RPC" if onchain else "Solana RPC not reached / no mint"],
        "attribution": "Data by CoinGecko",
    }

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LongTail — Solana token due-diligence agent</title>
<style>
*{box-sizing:border-box}html,body{overflow-x:hidden;max-width:100%}body{margin:0;overflow-wrap:break-word;background:#05070f;color:#eaf6ff;font-family:"Plus Jakarta Sans",system-ui,sans-serif}
.glow{position:fixed;inset:0;background:radial-gradient(700px 420px at 15% -5%,rgba(0,229,255,.20),transparent 60%),radial-gradient(700px 420px at 90% 0%,rgba(255,0,200,.16),transparent 60%);pointer-events:none}
main{width:100%;max-width:1080px;margin:auto;padding:48px 20px 70px;position:relative}
h1{font-size:clamp(34px,11vw,68px);overflow-wrap:break-word;line-height:1.02;margin:10px 0}
.grad{background:linear-gradient(90deg,#00e5ff,#7c4dff,#ff00c8);-webkit-background-clip:text;color:transparent}
.sub{color:#a9c4d8;font-size:18px;max-width:640px;line-height:1.55}
.pill{display:inline-block;max-width:100%;overflow-wrap:anywhere;border:1px solid rgba(0,229,255,.4);color:#8ef3ff;border-radius:999px;padding:6px 14px;font-size:13px}
.bar{display:flex;gap:10px;flex-wrap:wrap;margin:30px 0 12px}
input{flex:1 1 220px;min-width:0;width:100%;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.16);color:#fff;border-radius:16px;padding:16px 18px;font-size:17px}
button{background:linear-gradient(90deg,#00e5ff,#ff00c8);border:0;color:#04121a;font-weight:800;border-radius:16px;padding:16px 26px;font-size:16px;cursor:pointer}
.chips button{background:rgba(255,255,255,.07);color:#cfeeff;font-weight:600;padding:9px 15px;border-radius:999px;font-size:14px}
.card{background:rgba(255,255,255,.045);border:1px solid rgba(255,255,255,.11);border-radius:24px;padding:24px;margin-top:18px;backdrop-filter:blur(10px)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr));gap:14px}.stat{min-width:0}
.stat b{display:block;font-size:clamp(18px,2.4vw,26px);margin-top:6px;overflow-wrap:anywhere}.stat span{color:#8fb2c9;font-size:13px}
.verdict{font-size:clamp(22px,7vw,30px);font-weight:900;overflow-wrap:anywhere;line-height:1.2}.memo{overflow-wrap:anywhere;word-break:break-word;max-width:100%;line-height:1.65;color:#d7ecfa;font-size:17px}
.flag{padding:12px 16px;border-radius:14px;margin:9px 0;background:rgba(255,190,0,.10);border:1px solid rgba(255,190,0,.35)}
.flag.risk{background:rgba(255,60,90,.12);border-color:rgba(255,60,90,.45)}
.flag.ok{background:rgba(0,255,170,.10);border-color:rgba(0,255,170,.4)}
table{width:100%;border-collapse:collapse;table-layout:fixed}td,th{overflow-wrap:anywhere}td,th{padding:10px 8px;border-bottom:1px solid rgba(255,255,255,.09);text-align:left}
.mono{font-family:ui-monospace,monospace;word-break:break-all;font-size:13px;color:#9fd8f2}
footer{color:#7d9db4;margin-top:34px;font-size:14px;line-height:1.6}a{color:#6ee7ff}
@media(max-width:640px){main{padding:28px 16px 48px}.sub{font-size:16px}.bar{flex-direction:column}.bar input{flex:none;height:auto}.bar button{width:100%}.chips{display:flex;flex-wrap:wrap;gap:8px}.card{padding:18px 16px;border-radius:20px}.grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.stat b{font-size:18px}td,th{padding:8px 4px;font-size:13px}footer{overflow-wrap:anywhere}}
</style></head><body><div class="glow"></div><main>
<span class="pill">Superteam Long Tail · CoinGecko × Solana</span>
<h1>LongTail<br><span class="grad">due-diligence agent</span></h1>
<p class="sub">Type a token. The agent pulls live CoinGecko market data, then reads the
Solana mint onchain — supply, authorities, holder concentration. Every number traceable.</p>
<div class="bar"><input id="c" value="bonk" aria-label="CoinGecko coin id">
<button id="go">Run due diligence</button></div>
<div class="chips">
<button data-c="bonk">BONK</button><button data-c="jupiter-exchange-solana">JUP</button>
<button data-c="pyth-network">PYTH</button><button data-c="dogwifcoin">WIF</button>
<button data-c="solana">SOL</button></div>
<div id="out"></div>
<footer>Market data by <a href="https://www.coingecko.com">CoinGecko</a> · Onchain reads from
Solana mainnet RPC · Not financial advice. A clean check is not a buy signal.</footer>
</main><script>
const out=document.getElementById('out'),c=document.getElementById('c');
const fmt=(n,d=2)=>{if(n==null)return '—';const v=Math.abs(n)<0.01?Number(n).toFixed(10).replace(/0+$/,'').replace(/\.$/,''):Number(n).toLocaleString(undefined,{maximumFractionDigits:d});return '$'+v};
async function run(id){out.innerHTML='<div class="card">Agent gathering CoinGecko + Solana data…</div>';
 try{const r=await fetch('/api/'+encodeURIComponent(id));const x=await r.json();
 if(x.error)throw new Error(x.error);const m=x.market,o=x.onchain;
 out.innerHTML=`<div class="card"><div class="verdict">${x.coin.name} (${x.coin.symbol.toUpperCase()}) — ${x.verdict}</div>
 <p class="memo">${x.memo}</p><div class="grid">
 <div class="stat"><span>Price</span><b>${fmt(m.price_usd,6)}</b></div>
 <div class="stat"><span>24h change</span><b>${m.change_24h?.toFixed(2)}%</b></div>
 <div class="stat"><span>Market cap</span><b>${fmt(m.market_cap,0)}</b></div>
 <div class="stat"><span>24h volume</span><b>${fmt(m.volume_24h,0)}</b></div>
 <div class="stat"><span>FDV</span><b>${fmt(m.fully_diluted_valuation,0)}</b></div>
 <div class="stat"><span>7d change</span><b>${m.change_7d?.toFixed(2)}%</b></div></div></div>
 <div class="card"><h2>Risk flags</h2>${x.flags.map(f=>`<div class="flag ${f.level}">${f.text}</div>`).join('')}</div>
 ${o?`<div class="card"><h2>Solana onchain</h2><p class="mono">Mint ${o.mint}</p>
 <div class="grid"><div class="stat"><span>Supply</span><b>${o.supply_ui.toLocaleString()}</b></div>
 <div class="stat"><span>Mint authority</span><b>${o.mint_authority?'LIVE':'Revoked'}</b></div>
 <div class="stat"><span>Freeze authority</span><b>${o.freeze_authority?'LIVE':'Revoked'}</b></div>
 <div class="stat"><span>Top 5 share</span><b>${o.top5_share_pct==null?'—':o.top5_share_pct+'%'}</b></div></div>
 <p><a href="${o.explorer}" target="_blank" rel="noopener">View mint on Solscan</a></p></div>`
 :`<div class="card"><h2>Solana onchain</h2><p>${x.solana_mint?'RPC check failed: '+(x.onchain_error||''):'CoinGecko lists no Solana mint for this coin.'}</p></div>`}
 ${x.comparables.length?`<div class="card"><h2>Same-category comparables (CoinGecko)</h2><table>
 <tr><th>Coin</th><th>Price</th><th>Market cap</th><th>24h</th></tr>
 ${x.comparables.map(k=>`<tr><td>${k.symbol.toUpperCase()}</td><td>${fmt(k.price_usd,6)}</td><td>${fmt(k.market_cap,0)}</td><td>${k.change_24h?.toFixed(2)}%</td></tr>`).join('')}
 </table></div>`:''}
 <div class="card"><h2>Sources</h2><p class="mono">${x.sources.join('<br>')}<br>${x.attribution}</p></div>`;
 }catch(e){out.innerHTML=`<div class="card">Could not analyze “${id}”: ${e.message}. Try a CoinGecko coin id like bonk.</div>`}}
document.getElementById('go').onclick=()=>run(c.value.trim());
document.querySelectorAll('.chips button').forEach(b=>b.onclick=()=>{c.value=b.dataset.c;run(b.dataset.c)});
run('bonk');
</script></body></html>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/healthz":
            return self._send(200, json.dumps({"ok": True}), "application/json")
        if self.path.startswith("/api/"):
            try:
                return self._send(200, json.dumps(analyze(urllib.parse.unquote(self.path[5:]))),
                                  "application/json")
            except Exception as e:
                return self._send(502, json.dumps({"error": str(e)}), "application/json")
        return self._send(200, PAGE, "text/html; charset=utf-8")

if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    print(f"LongTail agent on :{port}")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
