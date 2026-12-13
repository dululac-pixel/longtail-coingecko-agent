# LongTail — token due-diligence agent (Solana + EVM)

Superteam Earn · Long Tail: AI Agents with CoinGecko Data.
Built during the hackathon window (from 1 Dec 2026).

Type a ticker (JUP, PEPE), a contract address (Solana mint or EVM
`0x…`), or a CoinGecko coin id. The agent pulls live CoinGecko market
data, resolves the contract from CoinGecko platforms (Solana first,
then Ethereum/BSC/Base/Polygon/Arbitrum and other mappable chains),
reads Solana mints directly from mainnet — supply, mint/freeze
authority, holder concentration — and checks every chain's DEX
liquidity (GeckoTerminal) and holder/GT depth (CoinGecko MCP). It
writes a short memo where every figure is traceable to its source,
with a data-completeness line naming any best-effort leg that did
not return (missing legs are named, never fabricated).
Every verdict carries a transparent 0–100 conviction score with named
grounded components (authority, holder concentration, DEX liquidity,
GT Score, turnover, 30d trend; missing legs score 0 and say so — not
a buy signal), and the autonomous agent alerts on verdict changes or
10+ point score moves. Risk flags cover thin turnover, FDV dilution overhang, sharp 24h moves,
live mint/freeze authority, top-holder concentration, and thin DEX
pool liquidity versus market cap.

![LongTail agent on desktop — CoinGecko-style live price, 7d sparkline, market depth, DEX liquidity, Solana onchain checks, autonomous watch agent and grounded memo](superteam-coingecko-desktop-latest.png)

<img src="superteam-coingecko-mobile-latest.png" width="390" alt="LongTail agent on mobile — CoinGecko-style live price, market depth, DEX liquidity, Solana onchain checks, autonomous watch agent and grounded memo">

Live demo: https://longtail-coingecko-agent-production.up.railway.app
Demo video: https://youtu.be/RYkBNy6-mo8

## Run it

No dependencies — Python 3.10+ standard library only.

```bash
cp .env.example .env   # optional; the app also runs keyless
python3 app.py         # http://localhost:8000
python3 -m unittest -v # 93 tests
```

Docker / hosted (Railway, Render, Fly — binds `0.0.0.0:$PORT`):

```bash
docker build -t longtail . && docker run -p 8000:8000 longtail
```

API: `GET /api/bonk`, `GET /api/jupiter-exchange-solana`, `GET /api/agent`
(autonomous watch agent status), `GET /api/stream` (CoinGecko WebSocket
status), `GET /api/discovery` (Solana pool discovery), `GET /healthz`.

## Autonomous watch agent

The agent does not only wait for a human query. In server mode it runs
an autonomous loop (`AGENT_WATCH=1`, default on): every
`AGENT_INTERVAL_SECONDS` (default 1800, minimum 300) it scans the
`AGENT_WATCHLIST` (default `BONK,JUP,PYTH,WIF`) end to end — CoinGecko
market data, GeckoTerminal pools, Solana RPC — decides an action per
token from the grounded flags (`ESCALATE` on a risk flag, `WATCH_ONLY`
on a watch flag, `NO_RED_FLAG` otherwise; never a buy signal), records
every scan, and raises an alert whenever a verdict changes. Scans are
sequential, gapped between tokens, and paced through the same
cache/cooldown path as the UI: CoinGecko calls go through a token
bucket matched to the plan (keyless access is IP-shared at roughly
5 calls/min, so keyless gets a burst of 6, then a slow refill; a
Demo key at 100 calls/min refills faster). The web layer serves a
whole-result cache (fresh 5 min, then stale-while-revalidate up to
1 h, labelled by age, persisted to disk), so repeat and chip
clicks are instant instead of re-running every upstream leg.
Best-effort CoinGecko legs (comparables / chart / tickers) on a
foreground click only spend rate-limit budget when it is plentiful
and otherwise warm in the background, so they cannot trigger the
429 cooldown that would error the next token; background scan and
prewarm must leave a visitor reserve in the bucket and prewarm is
delayed/staggered after startup instead of bursting. Analysis legs
run in parallel and the MCP session is reused across tokens. A
429 opens a cooldown circuit-breaker that serves stale cache or
fails fast instead of hammering (every request, including 429s,
counts toward the per-minute limit), and a token that still fails
gets one deferred retry at the end of the pass, after the cooldown
window. A failed rescan never blanks the panel: the last good row
stays, marked stale with the failure attached; a token with no good
scan yet is recorded honestly as an error entry, never fabricated.
`GET /api/agent` also reports the live cooldown/pacing state. Status, latest
decisions and alerts: `GET /api/agent` and the "Autonomous watch agent"
panel on the live page. Scan state persists to `AGENT_STATE_FILE`
(default `/tmp/longtail-agent-state.json`, atomic replace; point it at
a mounted volume for cross-deploy history) and is restored on startup,
and each token's result is published the moment it lands — so the
panel is never blank after a deploy or restart, it fills in token by
token and says a scan is in progress. Headless modes: `python3 app.py --agent-once`
(one pass, JSON to stdout) and `python3 app.py --agent-loop`. The
agent never trades and never moves funds.

## How CoinGecko API is used

CoinGecko data is the core of the product:

- `GET /coins/{id}` — live price, market cap, FDV, 24h volume, 24h/7d
  change, ATH, supplies, 7d sparkline, categories, and the Solana mint
  from `platforms.solana`.
- `GET /coins/markets?category=…` — same-category comparables shown
  next to the memo.
- `GET /coins/categories/list` — real `category_id` mapping for those
  comparables (display name "Meme" is `meme-token`, "Solana Meme" is
  `solana-meme-coins`; slugifying names returns nothing).
- `GET /search?query=…` — resolves an unknown ticker/name to a coin id,
  exact-symbol match preferred, then best market-cap rank.
- `GET /coins/solana/contract/{mint}` — resolves a pasted Solana mint
  address directly to its CoinGecko coin.
- `GET /coins/{id}/market_chart?vs_currency=usd&days=30` — 30d history
  depth: return, high/low, drawdown from the 30d high, and daily
  volatility (cached 60 min; high volatility and deep drawdown are
  risk flags).
- `GET /coins/{id}/tickers` — exchange depth across CEX and DEX:
  deepest markets by reported volume, trust score, bid-ask spread,
  and top-market volume concentration (cached 60 min; concentrated
  volume and wide spreads are risk flags).
- Coin detail depth at no extra call: 14d/30d change, ATH distance,
  24h range, sentiment votes, and watchlist count.
- **CoinGecko MCP server** (official, keyless remote
  `https://mcp.api.coingecko.com/mcp`, Streamable HTTP JSON-RPC —
  docs.coingecko.com/ai-integration/mcp-server): the agent is a real
  MCP client. Per mint it opens a session (`initialize` →
  `notifications/initialized` → `tools/call`) and calls the MCP
  `execute` tool once with three onchain methods in a single call —
  `onchain.networks.tokens.info.get` (GT Score + score details,
  verified flag, honeypot flag, developer holding %, holder count and
  distribution), `onchain.networks.tokens.topHolders.get` (top-10
  holders with labels, share and USD value), and
  `onchain.networks.tokens.holdersChart.get` (30d holder-count trend).
  Results are cached 30 min, single-flight, and best-effort: an MCP
  failure is stated in the memo and never kills the analysis. Low GT
  Score, a honeypot flag, top-10 concentration over 70%, developer
  holding over 10%, and a holder-count drop over 10% in 30d are risk
  flags. The keyed MCP server needs a browser OAuth flow, so this
  headless agent uses the keyless server (shared rate limits — hence
  the cache); `COINGECKO_MCP_URL` overrides the endpoint and
  `COINGECKO_MCP=0` disables the leg.
- **CoinGecko Agent Skill** (official `coingecko/skills` package,
  docs.coingecko.com/ai-integration/agent-skill): a knowledge package
  for coding agents, not a runtime dependency. It was applied during
  development — endpoint/parameter choices read from the live docs,
  plan-correct host + auth header, keyless onchain via GeckoTerminal,
  and no market figure ever stated from memory. To use it with a
  coding agent on this repo: `npx skills add coingecko/skills -g -y`.
  `.mcp.json` in this repo wires MCP-compatible coding agents to the
  CoinGecko MCP server and the CoinGecko Docs MCP.
- **CoinGecko WebSocket** (`wss://stream.coingecko.com/v1`,
  docs.coingecko.com/websocket): a stdlib-only RFC6455 client for the
  `CGSimplePrice` (C1, coin ids, ~10s) and `OnchainSimpleTokenPrice`
  (G1, `solana:{mint}`, ~1s, top-pool + total reserve) channels —
  official subscribe flow (`identifier` as a nested JSON string, then
  `set_tokens`), key in the `x-cg-pro-api-key` header (never the URL),
  server ping → pong, reconnect with capped exponential backoff, and
  live ticks surfaced in the memo, the stream panel and
  `GET /api/stream`. Per CoinGecko docs WebSocket is **paid-plan only
  (Basic & above, 0.1 credit/response, beta)**, so on the demo/keyless
  deployment the agent does not connect and states that plainly in
  `/api/stream` instead of claiming a stream; set
  `COINGECKO_PLAN=basic` (or analyst/lite/pro) with a matching paid
  `COINGECKO_API_KEY` and the same code streams the watchlist live.
  `COINGECKO_WS=0` disables it.
- **CoinGecko Pools Megafilter** (`GET /onchain/pools/megafilter`,
  coingecko.com/learn/megafilter-endpoint): screens Solana pools by
  reserve/volume quality floor (`networks=solana`,
  `reserve_in_usd_min`, `h24_volume_usd_min`,
  `sort=reserve_in_usd_desc`, cached 30 min) and reports where the
  analyzed token's pool ranks in that screen. Per CoinGecko docs the
  Megafilter is a premium endpoint, **Analyst tier or above** (Basic
  is not enough), so on the demo deployment the agent does not call
  it and states that plainly in the `megafilter` field instead of
  claiming a screen; set `COINGECKO_PLAN=analyst` (or lite/pro) with a
  matching paid key and the same code runs it live.
  `COINGECKO_MEGAFILTER=0` disables it. Pool discovery that runs on
  any plan lives at `GET /api/discovery` and the "Solana pool
  discovery" panel: GeckoTerminal trending + new Solana pools
  (`/networks/solana/trending_pools`, `/networks/solana/new_pools`),
  labelled as GeckoTerminal data, never as Megafilter.
- GeckoTerminal (CoinGecko's onchain DEX data):
  `GET /networks/solana/tokens/{mint}` for total pool reserve and
  `GET /networks/solana/tokens/{mint}/pools` for the deepest DEX pools
  (name, DEX, reserve, 24h volume) — real DEX liquidity, not a volume
  proxy, plus 24h DEX buys/sells from the same token response. Thin
  liquidity versus market cap is a risk flag.
- Optional `COINGECKO_API_KEY` via environment only — never committed.
  `COINGECKO_PLAN=demo` (default) uses `api.coingecko.com` with the
  `x-cg-demo-api-key` header; paid plans (`basic`, `analyst`, `lite`,
  `pro`, `pro+`, `enterprise`) use `pro-api.coingecko.com` with the
  `x-cg-pro-api-key` header, per CoinGecko docs. Keyless public API
  also works with lower limits.
- Attribution follows the CoinGecko Brand Attribution Guide
  (brand.coingecko.com/resources/attribution-guide): "Data powered
  by" next to the linked CoinGecko logo, and "On-chain data powered
  by" next to the linked GeckoTerminal logo, shown close to the data
  (directly under the header, Sources card and footer; logo resolved
server-side from `assets/` when the Brand Kit file is present), with
the guide's optional UTM. The actual SVG logos from the official
  CoinGecko Brand Kit (CG-GT Logos: CG-Lockup-2 + GT-Lockup, light
  background variants, unmodified) are installed as
  `assets/coingecko-logo.svg` and `assets/geckoterminal-logo.svg`
  and served automatically; the official site favicon brand
  symbol (unmodified) is fetched once server-side and served
  same-origin at `/assets/coingecko-logo.ico` /
  `/assets/geckoterminal-logo.ico`, linked the same way — hotlinking
  it left the logo blank in headless/screenshot renders.
- Every figure in the memo is a hyperlink to its source: price,
  market cap and volume to the CoinGecko coin page; supply and holder
  share to Solscan; DEX reserve to GeckoTerminal.

## How Solana is used

Meaningful onchain reads on Solana mainnet for the exact mint CoinGecko
lists:

- `getAccountInfo` (jsonParsed) — decimals, mint authority, freeze
  authority. A live mint authority means supply can be inflated; a live
  freeze authority means accounts can be frozen. Both are risk flags.
- `getTokenSupply` — real onchain supply, cross-checked in the memo.
- `getTokenLargestAccounts` — top-5 holder concentration (best effort:
  some public RPCs refuse this heavy call; the agent then says so
  honestly instead of inventing a number).
- Public RPCs rate-limit, so the agent tries each configured endpoint
  once and stops — it never hammers. `SOLANA_RPC_URL` overrides.
- Every result links the mint to Solscan for independent verification.

## Honest limits

- A "CLEAN CHECKS" verdict means no red flag from these checks. It is
  not a buy signal and not financial advice.
   - Holder concentration falls back to CoinGecko MCP top holders
  when the Solana RPC refuses `getTokenLargestAccounts` (labelled in
  the score); only if both miss is it stated missing.
- Best-effort legs degrade, not blank: GeckoTerminal and MCP serve
  stale cache on transient failure, DEX liquidity legs (token attrs /
  pools) fail independently, comparables fall back to market leaders
  when the category leg is empty, and every analysis reports
  `completeness` (legs returned / applicable, missing named).
- Market depth is best-effort per leg: if CoinGecko rate-limits
  `market_chart` or `tickers` for a token outside cache, that card
  says so honestly and the rest of the analysis still stands. A
  first-ever scan on a cold cache can still meet a 429 (keyless
  limits are shared per IP); pacing, cooldown, stale cache, and the
  deferred in-pass retry keep that to a marked-stale row instead of
  a blank panel, and a free Demo key raises the limit to 100/min.
- WebSocket streaming needs a paid CoinGecko plan (Basic & above)
  and the Pools Megafilter needs Analyst or above; the demo
  deployment shows both honest not-run statuses and runs on REST +
  MCP + GeckoTerminal discovery. Neither is claimed without a live
  paid-plan call.
- MCP depth uses the keyless MCP server with shared rate limits, so
  it can occasionally be unavailable; the card and memo say so.
  Honeypot status is often "unknown" from CoinGecko MCP upstream;
  an independent GoPlus Security read (EVM token_security is_honeypot
  + taxes; Solana token_security mint/freeze/transfer flags) now
  resolves it, plus the DEX-sells/spread/reserve cross-checks.
- LLM reasoning is optional and grounded: set `GROQ_API_KEY` (or
  `LLM_API_KEY` + `LLM_BASE_URL` + `LLM_MODEL`) and the model reasons
  only over the grounded evidence (summary, bull/bear case, what
  would change it); verdict/score stay rule-based. Without a key the
  status says so honestly and deterministic verdict_reasons show.
- Tokens not listed on CoinGecko still analyse: paste a contract
  address (or an unknown ticker found via GeckoTerminal pool search)
  and the run is built from GeckoTerminal + MCP + GoPlus + RPC,
  labelled unlisted; CoinGecko-only legs are not applicable.
- Scan state and best-effort caches persist to the state directory
  (Railway volume mount auto-detected via RAILWAY_VOLUME_MOUNT_PATH,
  else LONGTAIL_STATE_DIR, else /tmp) and restore on startup, so a
  deploy serves stale-but-labelled data instead of blank legs.
  - Non-Solana chains get GeckoTerminal liquidity + MCP holder/GT
  depth; the authority leg is Solana-only and is replaced by an
  MCP verified/honeypot security leg, labelled as such. Coins with
  no mappable contract get a market memo only, stated plainly.

## What was built from 1 Dec 2026

The whole project: CoinGecko integration, Solana RPC onchain checks,
risk-flag engine with independent safety cross-checks (unknown honeypot decided by DEX sells/spread/reserve/authorities, never assumed safe) + explicit verdict_reasons, grounded memo generation, CoinGecko-style web UI (live price, 7d sparkline, market stats), tests,
Dockerfile, screenshots, and demo video.
