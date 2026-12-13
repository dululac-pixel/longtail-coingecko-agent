import unittest
from unittest.mock import patch
import app

COIN = {"id":"bonk","name":"Bonk","symbol":"bonk","categories":["Meme"],
 "image":{"large":""},"platforms":{"solana":"DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"},
 "market_data":{"current_price":{"usd":0.00001},"market_cap":{"usd":800_000_000},
 "fully_diluted_valuation":{"usd":900_000_000},"total_volume":{"usd":40_000_000},
 "price_change_percentage_24h":2.5,"price_change_percentage_7d":-4.0,
 "ath":{"usd":0.00006},"circulating_supply":1,"total_supply":1,
 "sparkline_7d":{"price":[1,2,3]}}}
LIQ = {"total_reserve_usd":20_000_000,"dex_volume_24h_usd":1_000_000,
 "top_pools":[{"name":"Bonk / SOL","dex":"orca","reserve_usd":5_000_000,
 "volume_24h_usd":100_000,"url":"https://www.geckoterminal.com/solana/pools/x"}],
 "pools_seen":3,"url":"https://www.geckoterminal.com/solana/tokens/x","source":"gt"}
_real_dex_liquidity = app.dex_liquidity
app.dex_liquidity = lambda mint, network='solana': LIQ  # hermetic: no network in unit tests
_real_mcp_depth = app.mcp_depth
MCP = {"gt_score":59.3,"gt_verified":True,"is_honeypot":None,
 "developer_holding_pct":0.0,"holders_count":1015298,
 "holders_distribution_pct":{"top_10":40.36},"top_holders":[],
 "top10_share_pct":40.36,"holders_chart_points":28,
 "holders_trend_30d_pct":-1.15,"source":"mcp","server":"https://mcp.api.coingecko.com/mcp"}
app.mcp_depth = lambda mint, network='solana': MCP  # hermetic: no MCP network in unit tests
_real_external_security = app.external_security
EXT = {"provider":"GoPlus","network":"solana","is_honeypot":None,
 "mintable":False,"freezable":False,"non_transferable":False,
 "balance_mutable":False,"source":"goplus"}
app.external_security = lambda contract, network='solana': EXT  # hermetic
ONCHAIN = {"mint":"DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263","decimals":5,
 "mint_authority":None,"freeze_authority":None,"supply_ui":1000,"top_holders":[],
 "top5_share_pct":30.0,"source":"rpc","explorer":"https://solscan.io/token/x"}

class T(unittest.TestCase):
    def test_analyze_grounded(self):
        with patch.object(app,"cg",side_effect=[COIN,[]]), patch.object(app,"solana_onchain",return_value=ONCHAIN):
            x=app.analyze("bonk")
        self.assertEqual(x["verdict"],"CLEAN CHECKS")
        self.assertIn("CoinGecko",x["memo"]); self.assertIn("revoked",x["memo"])
    def test_fmt_price_no_scientific(self):
        self.assertEqual(app.fmt_price(1.88e-06),"0.00000188")
        self.assertNotIn("e-",app.fmt_price(1.88e-06))
        self.assertEqual(app.fmt_price(1234.5),"1,234.50")
    def test_live_mint_authority_is_risk(self):
        bad=dict(ONCHAIN,mint_authority="SomeKey")
        with patch.object(app,"cg",side_effect=[COIN,[]]), patch.object(app,"solana_onchain",return_value=bad):
            x=app.analyze("bonk")
        self.assertEqual(x["verdict"],"CAUTION")
    def test_no_mint_honest(self):
        coin=dict(COIN,platforms={})
        with patch.object(app,"cg",side_effect=[coin,[]]):
            x=app.analyze("bonk")
        self.assertIsNone(x["onchain"]); self.assertIn("no mappable contract",x["memo"])
    def test_id_sanitized(self):
        with patch.object(app,"cg",side_effect=[COIN,[]]) as cg, patch.object(app,"solana_onchain",return_value=ONCHAIN):
            app.analyze("../../etc")
        self.assertNotIn("..",cg.call_args_list[0].args[0])

class CacheRetry(unittest.TestCase):
    def setUp(self):
        app._CACHE.clear(); app._last_cg_call[0]=0; app._cg_cooldown_until[0]=0
        app._cg_bucket_reset(); app._cg_set_background(False)
    def _resp(self, data):
        import io, json as j
        class R(io.BytesIO):
            def __enter__(s): return s
            def __exit__(s,*a): s.close()
        return R(j.dumps(data).encode())
    def test_cache_hit_no_second_call(self):
        with patch.object(app,"_open",return_value=self._resp({"a":1})) as o:
            self.assertEqual(app.cg("/x"),{"a":1}); self.assertEqual(app.cg("/x"),{"a":1})
        self.assertEqual(o.call_count,1)
    def test_429_retried_then_ok(self):
        # Background legs retry once; foreground fails fast instead
        # of sleeping through the rate-limit window (cold-load fix).
        import urllib.error
        err=urllib.error.HTTPError("u",429,"rate",{},None)
        app._cg_set_background(True)
        with patch.object(app,"_open",side_effect=[err,self._resp({"b":2})]), patch.object(app.time,"sleep",lambda s:None):
            self.assertEqual(app.cg("/y"),{"b":2})
    def test_429_stale_served(self):
        import urllib.error, time
        app._CACHE["/z"]=(time.time()-99999,{"old":True})
        err=urllib.error.HTTPError("u",429,"rate",{},None)
        with patch.object(app,"_open",side_effect=err), patch.object(app.time,"sleep",lambda s:None):
            self.assertEqual(app.cg("/z"),{"old":True})
    def test_429_no_cache_friendly(self):
        import urllib.error
        err=urllib.error.HTTPError("u",429,"rate",{},None)
        with patch.object(app,"_open",side_effect=err), patch.object(app.time,"sleep",lambda s:None):
            with self.assertRaisesRegex(RuntimeError,"rate-limiting"):
                app.cg("/w")

    def test_pacing_matches_plan_limit(self):
        # Keyless is IP-shared ~5/min: 2s pacing (30/min) burst through
        # it and put JUP in ERROR. Demo key is 100/min.
        self.assertGreaterEqual(app.cg_min_interval(key="", plan="demo"), 12)
        self.assertEqual(app.cg_min_interval(key="k", plan="demo"), 2.0)
        self.assertEqual(app.cg_min_interval(key="k", plan="analyst"), 0.5)
    def test_429_cooldown_fails_fast_without_calling(self):
        import urllib.error, time
        app._cg_cooldown_until[0] = time.time() + 60
        with patch.object(app, "_open") as o:
            with self.assertRaisesRegex(RuntimeError, "cooldown"):
                app.cg("/never-called")
        o.assert_not_called()  # breaker: no upstream call at all
    def test_429_cooldown_serves_stale_without_calling(self):
        import time
        app._CACHE["/stale"] = (time.time() - 99999, {"old": True})
        app._cg_cooldown_until[0] = time.time() + 60
        with patch.object(app, "_open") as o:
            self.assertEqual(app.cg("/stale"), {"old": True})
        o.assert_not_called()
    def test_second_429_opens_cooldown(self):
        import urllib.error
        err = urllib.error.HTTPError("u", 429, "rate", {}, None)
        app._cg_set_background(True)
        with patch.object(app, "_open", side_effect=err) as o, \
             patch.object(app.time, "sleep", lambda s: None):
            with self.assertRaisesRegex(RuntimeError, "rate-limiting"):
                app.cg("/twice")
        self.assertEqual(o.call_count, 2)  # one retry max, 429s count
        self.assertGreater(app.cg_cooldown_remaining(), 30)
    def test_stale_while_revalidate_serves_instantly(self):
        # Recently-expired entry: served at once, refreshed behind
        # the scenes — a chip click must not re-pay 13s pacing.
        import time
        app._CACHE["/swr"] = (time.time() - 700, {"old": True})  # ttl 600
        with patch.object(app, "_cg_swr_refresh") as refresh, \
             patch.object(app, "_open") as o:
            self.assertEqual(app.cg("/swr"), {"old": True})
        refresh.assert_called_once()
        o.assert_not_called()  # no synchronous upstream wait
    def test_bucket_burst_then_paces(self):
        # Cold analysis legs burst together; sustained rate stays at
        # the plan limit (bucket empties, next token waits refill).
        import time
        for _ in range(6):
            app._cg_acquire(False)
        self.assertLess(app._cg_tokens[0], 1)  # burst capacity spent
        capacity, refill = app._cg_bucket()
        self.assertEqual(capacity, 6.0)
        self.assertGreaterEqual(refill, 12)  # keyless sustained pace
    def test_ticker_aliases_skip_search(self):
        # RENDER != render-token id: alias avoids 404+search+detail
        # (3 rate-limited calls) on cold load.
        self.assertEqual(app.ALIASES["render"], "render-token")
        self.assertEqual(app.ALIASES["btc"], "bitcoin")
    def test_background_reserves_foreground_tokens(self):
        import threading
        app._cg_tokens[0] = 2.0; app._cg_refill_at[0] = app.time.time()
        done = []
        t = threading.Thread(target=lambda: (app._cg_acquire(True), done.append(1)), daemon=True)
        t.start(); t.join(timeout=0.5)
        self.assertEqual(done, [])  # bg waits, reserve kept for visitor
    def test_prewarm_covers_ui_chips(self):
        for chip in ("BONK", "JUP", "PYTH", "WIF", "SOL", "PEPE", "LINK"):
            self.assertIn(chip, app.PREWARM)


class ResolveAndPeers(unittest.TestCase):
    def _cg(self, calls):
        def fake(path, ttl=None, **kw):
            calls.append(path)
            if path.startswith("/coins/categories/list"):
                return [{"category_id":"solana-meme-coins","name":"Solana Meme"},
                        {"category_id":"meme-token","name":"Meme"},
                        {"category_id":"solana-ecosystem","name":"Solana Ecosystem"}]
            if "category=solana-meme-coins" in path:
                return [{"id":"dogwifcoin","symbol":"wif","current_price":1.0,
                         "market_cap":10,"price_change_percentage_24h":1.0},
                        {"id":"bonk","symbol":"bonk","current_price":1.0,
                         "market_cap":9,"price_change_percentage_24h":1.0}]
            if path.startswith("/search"):
                return {"coins":[{"id":"jupiter-exchange-solana","symbol":"JUP","market_cap_rank":80},
                                  {"id":"jup","symbol":"JUPX","market_cap_rank":1}]}
            return dict(COIN, categories=["Solana Ecosystem","Meme","Solana Meme"])
        return fake
    def test_ticker_alias_jup(self):
        calls=[]
        with patch.object(app,"cg",side_effect=self._cg(calls)), patch.object(app,"solana_onchain",return_value=ONCHAIN):
            app.analyze("JUP")
        self.assertTrue(calls[0].startswith("/coins/jupiter-exchange-solana"))
    def test_mint_address_contract_endpoint(self):
        calls=[]
        with patch.object(app,"cg",side_effect=self._cg(calls)), patch.object(app,"solana_onchain",return_value=ONCHAIN):
            app.analyze("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263")
        self.assertTrue(calls[0].startswith("/coins/solana/contract/DezXAZ"))
    def test_unknown_ticker_search_exact_symbol(self):
        import urllib.error
        calls=[]; base=self._cg(calls)
        def fake(path):
            if path.startswith("/coins/zzz"): raise urllib.error.HTTPError("u",404,"nf",{},None)
            return base(path)
        with patch.object(app,"cg",side_effect=fake), patch.object(app,"solana_onchain",return_value=ONCHAIN):
            app.analyze("ZZZ")
        self.assertTrue(any(c.startswith("/search?query=ZZZ") for c in calls))
    def test_comparables_real_category_id(self):
        calls=[]
        with patch.object(app,"cg",side_effect=self._cg(calls)), patch.object(app,"solana_onchain",return_value=ONCHAIN):
            x=app.analyze("bonk")
        self.assertEqual(x["comparables_category"],"Solana Meme")
        self.assertEqual([c["id"] for c in x["comparables"]],["dogwifcoin"])
    def test_holder_pool_fallback_and_cache(self):
        app._HOLDER_CACHE.clear()
        seen=[]
        def fake_rpc(method,params,urls=None,**kw):
            seen.append(urls)
            return {"value":[{"address":"A"*44,"uiAmount":5.0}]}
        with patch.object(app,"rpc",side_effect=fake_rpc):
            out=app._largest_accounts("MintX"); out2=app._largest_accounts("MintX")
        self.assertEqual(len(out["value"]),1)
        self.assertIn(["https://rpc.magicblock.app/mainnet"], seen)
        n=len(seen); app._largest_accounts("MintX")
        self.assertEqual(len(seen),n)  # second call served from cache


class LiquidityAttributionHeader(unittest.TestCase):
    def test_paid_plan_header_and_host(self):
        self.assertEqual(app.cg_auth("analyst"),
            ("https://pro-api.coingecko.com/api/v3","x-cg-pro-api-key"))
        self.assertEqual(app.cg_auth("pro")[1],"x-cg-pro-api-key")
        self.assertEqual(app.cg_auth("demo"),
            ("https://api.coingecko.com/api/v3","x-cg-demo-api-key"))
    def test_dex_liquidity_parse_and_sort(self):
        def fake_gt(path):
            if path.endswith("/pools?page=1"):
                return {"data":[
                  {"attributes":{"name":"Bonk / USDC","address":"p1","reserve_in_usd":"10","volume_usd":{"h24":"1"}},
                   "relationships":{"dex":{"data":{"id":"meteora"}}}},
                  {"attributes":{"name":"Bonk / SOL","address":"p2","reserve_in_usd":"99","volume_usd":{"h24":"2"}},
                   "relationships":{"dex":{"data":{"id":"orca"}}}}]}
            return {"data":{"attributes":{"total_reserve_in_usd":"1234.5","volume_usd":{"h24":"56"}}}}
        with patch.object(app,"gt",side_effect=fake_gt):
            x=_real_dex_liquidity("MintX")
        self.assertEqual(x["total_reserve_usd"],1234.5)
        self.assertEqual(x["top_pools"][0]["dex"],"orca")
        self.assertEqual(x["top_pools"][0]["reserve_usd"],99.0)
    def test_memo_html_figure_links_and_attribution(self):
        with patch.object(app,"cg",side_effect=[COIN,[]]), patch.object(app,"solana_onchain",return_value=ONCHAIN):
            x=app.analyze("bonk")
        self.assertIn('href="https://www.coingecko.com/en/coins/bonk"',x["memo_html"])
        self.assertIn("solscan.io",x["memo_html"])
        self.assertIn("geckoterminal.com",x["memo_html"])
        self.assertEqual(x["attribution"],"Data powered by CoinGecko")
        self.assertIn("DEX liquidity",x["memo"])
    def test_page_attribution_logo(self):
        self.assertIn("Data powered by",app.PAGE)
        self.assertIn("CoinGecko logo",app.PAGE)
        self.assertIn("On-chain data powered by",app.PAGE)
        self.assertIn("GeckoTerminal logo",app.PAGE)
    def test_thin_liquidity_flag(self):
        flags=app.risk_flags({"market_cap":800_000_000,"volume_24h":40_000_000,
            "fully_diluted_valuation":900_000_000,"change_24h":1.0},ONCHAIN,
            dict(LIQ,total_reserve_usd=1_000_000))
        self.assertTrue(any("Thin DEX liquidity" in f["text"] for f in flags))


class AutonomousAgent(unittest.TestCase):
    def _result(self, verdict):
        return {"coin":{"id":"bonk","symbol":"bonk"},
                "market":{"price_usd":1.0,"change_24h":2.0},
                "verdict":verdict,"flags":[{"level":"ok","text":"f"}],
                "memo":"m"}
    def setUp(self):
        with app._AGENT_LOCK:
            app._AGENT.update({"latest":[],"alerts":[],"scans":0,
                               "last_scan_at":None,"next_scan_at":None})
    def test_decide_action_grounded(self):
        self.assertEqual(app.decide_action(self._result("CAUTION"))["action"],"ESCALATE")
        self.assertEqual(app.decide_action(self._result("WATCH"))["action"],"WATCH_ONLY")
        self.assertEqual(app.decide_action(self._result("CLEAN CHECKS"))["action"],"NO_RED_FLAG")
    def test_agent_scan_records_and_alerts_on_change(self):
        app.agent_scan(["BONK"], analyze_fn=lambda q: self._result("CLEAN CHECKS"))
        snap=app.agent_scan(["BONK"], analyze_fn=lambda q: self._result("CAUTION"))
        self.assertEqual(snap["scans"],2)
        self.assertEqual(snap["latest"][0]["action"],"ESCALATE")
        self.assertEqual(snap["alerts"][0]["from"],"CLEAN CHECKS")
        self.assertEqual(snap["alerts"][0]["to"],"CAUTION")
    def test_agent_scan_error_is_honest_entry(self):
        def boom(q): raise RuntimeError("rate-limiting")
        snap=app.agent_scan(["ZZZ"], analyze_fn=boom)
        self.assertEqual(snap["latest"][0]["verdict"],"ERROR")
        self.assertEqual(snap["latest"][0]["action"],"RETRY_NEXT_SCAN")
        self.assertIn("rate-limiting",snap["latest"][0]["error"])

    def test_agent_deferred_retry_recovers_429_token(self):
        calls = {"n": 0}
        def flaky(q):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("CoinGecko is rate-limiting right now")
            return self._result("WATCH")
        snap = app.agent_scan(["JUP"], analyze_fn=flaky)
        self.assertEqual(calls["n"], 2)  # one deferred retry in-pass
        self.assertEqual(snap["latest"][0]["verdict"], "WATCH")
        self.assertIsNone(snap["latest"][0]["error"])
    def test_agent_failed_rescan_keeps_last_good_row(self):
        app.agent_scan(["BONK"], analyze_fn=lambda q: self._result("WATCH"))
        def boom(q): raise RuntimeError("rate-limiting")
        snap = app.agent_scan(["BONK"], analyze_fn=boom)
        row = snap["latest"][0]
        self.assertEqual(row["verdict"], "WATCH")  # not blanked to ERROR
        self.assertTrue(row["stale"])
        self.assertIn("rate-limiting", row["error"])
        self.assertIn("last good scan", row["reason"])
    def test_agent_status_and_page_panel(self):
        st=app.agent_status()
        self.assertIn("BONK",st["watchlist"])
        self.assertIn("Never trades",st["policy"])
        self.assertIn("Autonomous watch agent",app.PAGE)
        self.assertIn("/api/agent",app.PAGE)


class CoinGeckoDepth(unittest.TestCase):
    def _fake_cg(self, path, ttl=None, **kw):
        if "market_chart" in path:
            return {"prices": [[i, 100.0 * (1.01 ** i)] for i in range(61)]}
        if "/tickers" in path:
            return {"tickers": [
                {"market": {"name": "Binance"}, "base": "BONK", "target": "USDT",
                 "converted_volume": {"usd": 900.0}, "trust_score": "green",
                 "bid_ask_spread_percentage": 0.1, "trade_url": "https://example.com"},
                {"market": {"name": "Orca"}, "base": "BONK", "target": "SOL",
                 "converted_volume": {"usd": 100.0}, "trust_score": "yellow",
                 "bid_ask_spread_percentage": 0.5, "is_stale": True}]}
        return {}
    def test_chart_depth_math(self):
        with patch.object(app, "cg", side_effect=self._fake_cg):
            x = app._chart_depth("bonk")
        self.assertGreater(x["return_30d_pct"], 0)
        self.assertEqual(x["drawdown_from_30d_high_pct"], 0.0)
        self.assertIsNotNone(x["daily_volatility_pct"])
    def test_ticker_depth_concentration_and_spread(self):
        with patch.object(app, "cg", side_effect=self._fake_cg):
            x = app._ticker_depth("bonk")
        self.assertEqual(x["markets_seen"], 2)
        self.assertEqual(x["top_market_share_pct"], 90.0)
        self.assertEqual(x["green_trust_markets"], 1)
        self.assertEqual(x["stale_or_anomaly_markets"], 1)
        self.assertEqual(x["top_markets"][0]["market"], "Binance")
    def test_depth_leg_failure_is_honest_not_fatal(self):
        def boom(path, ttl=None, **kw): raise RuntimeError("rate-limiting")
        with patch.object(app, "cg", side_effect=boom):
            x = app.market_depth("bonk")
        self.assertIsNone(x["chart_30d"]); self.assertIsNone(x["tickers"])
        self.assertIn("rate-limiting", x["errors"]["chart_30d"])
    def test_depth_flags_and_page_card(self):
        depth = {"chart_30d": {"daily_volatility_pct": 12.0,
                               "drawdown_from_30d_high_pct": -80.0},
                 "tickers": {"top_market_share_pct": 90.0, "median_spread_pct": 3.0}}
        flags = app.risk_flags({"market_cap": 800_000_000, "volume_24h": 40_000_000,
            "fully_diluted_valuation": 900_000_000, "change_24h": 1.0}, ONCHAIN, LIQ, depth)
        texts = " ".join(f["text"] for f in flags)
        self.assertIn("volatility", texts); self.assertIn("concentrated", texts)
        self.assertIn("CoinGecko market depth", app.PAGE)
        self.assertIn("market_chart", app.PAGE)
    def test_dex_txns_extracted(self):
        def fake_gt(path):
            if path.endswith("/pools?page=1"):
                return {"data": [{"attributes": {"name": "Bonk / SOL", "address": "p1",
                    "reserve_in_usd": "9", "volume_usd": {"h24": "1"},
                    "transactions": {"h24": {"buys": 7, "sells": 3, "buyers": 6, "sellers": 2}}},
                    "relationships": {"dex": {"data": {"id": "orca"}}}}]}
            return {"data": {"attributes": {"total_reserve_in_usd": "10",
                "volume_usd": {"h24": "1"}}}}
        with patch.object(app, "gt", side_effect=fake_gt):
            x = _real_dex_liquidity("MintX")
        self.assertEqual(x["dex_txns_24h"]["buys"], 7)
        self.assertEqual(x["dex_txns_24h"]["sells"], 3)


class CoinGeckoMCPDepth(unittest.TestCase):
    def test_mcp_parse_sse_and_json(self):
        self.assertEqual(app._mcp_parse('event: message\ndata: {"result":{"ok":1}}'), {"ok":1})
        self.assertEqual(app._mcp_parse('{"result":{"ok":2}}'), {"ok":2})
        with self.assertRaisesRegex(RuntimeError, "MCP error"):
            app._mcp_parse('data: {"error":{"code":-1}}')
    def test_mcp_depth_normalizes_and_caches(self):
        app._MCP_CACHE.clear()
        raw = {"gt_score": 59.32, "gt_verified": True, "is_honeypot": "unknown",
               "developer_holding_percentage": "0.0",
               "holders": {"count": 1015298,
                           "distribution_percentage": {"top_10": "40.3601", "rest": "38.2004"},
                           "last_updated": "2026-12-13T15:22:36Z"},
               "top_holders": [{"rank": 1, "address": "A"*44, "label": None,
                                "percentage": "10.6207", "value": "17689913.96"},
                               {"rank": 2, "address": "B"*44, "label": "Wallet 3",
                                "percentage": "9.4858", "value": "15799611.18"}],
               "holders_chart": [["2026-11-14", 1027130], ["2026-12-13", 1015311]]}
        mint = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
        with patch.object(app, "_mcp_execute", return_value=raw) as ex:
            x = _real_mcp_depth(mint); y = _real_mcp_depth(mint)
        self.assertEqual(ex.call_count, 1)  # second call from 30-min cache
        self.assertIn("topHolders.get", ex.call_args.args[0])
        self.assertEqual(x["holders_count"], 1015298)
        self.assertAlmostEqual(x["top10_share_pct"], 20.11, places=2)
        self.assertLess(x["holders_trend_30d_pct"], 0)
        self.assertIsNone(x["is_honeypot"])  # unknown stays honest
        self.assertIs(x, y)
    def test_mcp_rejects_bad_mint_before_network(self):
        with patch.object(app, "_mcp_execute") as ex:
            with self.assertRaisesRegex(RuntimeError, "valid contract address"):
                _real_mcp_depth("'; evil() //")
        ex.assert_not_called()
    def test_mcp_flags_and_memo_and_page(self):
        bad = dict(MCP, gt_score=20.0, is_honeypot=True, top10_share_pct=85.0,
                   developer_holding_pct=25.0, holders_trend_30d_pct=-30.0)
        flags = app.risk_flags({"market_cap": 800_000_000, "volume_24h": 40_000_000,
            "fully_diluted_valuation": 900_000_000, "change_24h": 1.0},
            ONCHAIN, LIQ, None, bad)
        texts = " ".join(f["text"] for f in flags)
        for needle in ("honeypot", "GT Score", "Top 10 holders", "Developer wallet", "Holder count fell"):
            self.assertIn(needle, texts)
        with patch.object(app, "cg", side_effect=[COIN, []]), patch.object(app, "solana_onchain", return_value=ONCHAIN):
            x = app.analyze("bonk")
        self.assertIn("CoinGecko MCP onchain depth", x["memo"])
        self.assertIn("1,015,298 holders", x["memo"])
        self.assertTrue(any("CoinGecko MCP" in src for src in x["sources"]))
        self.assertIn("CoinGecko MCP onchain depth", app.PAGE)
    def test_mcp_failure_is_honest_not_fatal(self):
        def boom(mint, network="solana"): raise RuntimeError("mcp down")
        with patch.object(app, "cg", side_effect=[COIN, []]), patch.object(app, "solana_onchain", return_value=ONCHAIN), patch.object(app, "mcp_depth", side_effect=boom):
            x = app.analyze("bonk")
        self.assertIsNone(x["mcp"]); self.assertIn("mcp down", x["mcp_error"])
        self.assertIn("MCP depth was not returned", x["memo"])


class CoinGeckoWebSocket(unittest.TestCase):
    def test_demo_plan_never_connects(self):
        self.assertFalse(app.ws_eligible("demo", "somekey"))
        self.assertFalse(app.ws_eligible("analyst", ""))
        self.assertTrue(app.ws_eligible("basic", "somekey"))
        self.assertTrue(app.ws_eligible("analyst", "somekey"))
        st = app.ws_status()
        self.assertIn("paid plan", st["requirement"])
        self.assertFalse(st["connected"])
    def test_subscribe_identifier_is_json_string(self):
        import json as j
        mint = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
        msgs = app.ws_subscribe_messages(["bonk"], [mint, "bad mint!"])
        self.assertEqual(len(msgs), 4)
        for m in msgs:
            self.assertIsInstance(m["identifier"], str)  # object silently fails upstream
        self.assertEqual(j.loads(msgs[0]["identifier"]), {"channel": "CGSimplePrice"})
        data = j.loads(msgs[1]["data"])
        self.assertEqual(data["action"], "set_tokens"); self.assertEqual(data["coin_id"], ["bonk"])
        data = j.loads(msgs[3]["data"])
        self.assertEqual(data["network_id:token_addresses"], [f"solana:{mint}"])
    def test_parse_c1_and_g1_and_ignore_ping(self):
        c1 = app.ws_parse_update({"c": "C1", "i": "bonk", "p": 0.0000019, "pp": 0.35, "m": 1, "v": 2, "t": 3})
        self.assertEqual(c1["channel"], "CGSimplePrice"); self.assertEqual(c1["coin_id"], "bonk")
        g1 = app.ws_parse_update({"c": "G1", "n": "solana", "ta": "MintX", "p": 1.5, "pp": -2,
                                  "r": 10, "tr": 20, "pa": "pool1", "t": 4})
        self.assertEqual(g1["total_reserve_usd"], 20.0); self.assertEqual(g1["top_pool"], "pool1")
        self.assertIsNone(app.ws_parse_update({"type": "ping"}))
        self.assertIsNone(app.ws_parse_update({"type": "welcome"}))
    def test_client_frame_masked_roundtrip(self):
        import io
        frame = app._ws_frame('{"command":"subscribe"}')
        self.assertTrue(frame[1] & 0x80)  # client frames MUST be masked
        class Sock:
            def __init__(s, data): s.buf = io.BytesIO(data)
            def recv(s, n): return s.buf.read(n)
        fin, opcode, data = app._ws_read_frame(Sock(frame))
        self.assertTrue(fin); self.assertEqual(opcode, 1)
        self.assertEqual(data, b'{"command":"subscribe"}')
        # server ping frame (unmasked) decodes for pong handling
        fin, opcode, data = app._ws_read_frame(Sock(bytes([0x89, 0x02]) + b"hi"))
        self.assertEqual(opcode, 9); self.assertEqual(data, b"hi")
    def test_stream_in_analyze_agent_and_page(self):
        with patch.object(app, "cg", side_effect=[COIN, []]), patch.object(app, "solana_onchain", return_value=ONCHAIN):
            x = app.analyze("bonk")
        self.assertIn("stream", x); self.assertFalse(x["stream"]["status"]["connected"])
        self.assertTrue(any("WebSocket" in src for src in x["sources"]))
        self.assertIn("stream", app.agent_status())
        self.assertIn("CoinGecko WebSocket stream", app.PAGE)
        self.assertIn("/api/stream", app.PAGE)


class ScanPersistProgressive(unittest.TestCase):
    def _result(self, verdict="WATCH"):
        return {"coin": {"id": "bonk", "symbol": "bonk"},
                "market": {"price_usd": 1.0, "change_24h": 2.0},
                "verdict": verdict, "flags": [{"level": "watch", "text": "f"}],
                "memo": "m"}
    def setUp(self):
        import tempfile, os
        self.tmp = tempfile.mkdtemp()
        self.old = app.AGENT_STATE_FILE
        app.AGENT_STATE_FILE = os.path.join(self.tmp, "state.json")
        with app._AGENT_LOCK:
            app._AGENT.update({"latest": [], "alerts": [], "scans": 0,
                               "last_scan_at": None, "next_scan_at": None,
                               "scan_in_progress": False, "current_query": None,
                               "restored_from_state": False})
    def tearDown(self):
        app.AGENT_STATE_FILE = self.old
    def test_scan_persists_and_restores(self):
        app.agent_scan(["BONK"], analyze_fn=lambda q: self._result())
        import os
        self.assertTrue(os.path.exists(app.AGENT_STATE_FILE))
        with app._AGENT_LOCK:  # simulate restart: memory wiped
            app._AGENT.update({"latest": [], "alerts": [], "scans": 0})
        self.assertTrue(app.agent_restore())
        st = app.agent_status()
        self.assertEqual(st["scans_completed"], 1)
        self.assertEqual(st["latest"][0]["query"], "BONK")
        self.assertTrue(st["restored_from_state"])
    def test_restore_missing_or_corrupt_is_clean_start(self):
        self.assertFalse(app.agent_restore("/nonexistent/state.json"))
        import os
        bad = os.path.join(self.tmp, "bad.json")
        open(bad, "w").write("{not json")
        self.assertFalse(app.agent_restore(bad))
    def test_progressive_publish_mid_scan(self):
        seen = {}
        def fn(q):
            if q == "JUP":  # BONK row must already be visible
                seen["latest"] = [e["query"] for e in app.agent_status()["latest"]]
                seen["scanning"] = app.agent_status()["scan_in_progress"]
                seen["current"] = app.agent_status()["current_query"]
            return self._result()
        app.agent_scan(["BONK", "JUP"], analyze_fn=fn)
        self.assertEqual(seen["latest"], ["BONK"])
        self.assertTrue(seen["scanning"]); self.assertEqual(seen["current"], "JUP")
        st = app.agent_status()
        self.assertFalse(st["scan_in_progress"]); self.assertIsNone(st["current_query"])
        self.assertEqual([e["query"] for e in st["latest"]], ["BONK", "JUP"])


class MegafilterDiscovery(unittest.TestCase):
    def test_analyst_tier_gate(self):
        self.assertFalse(app.megafilter_eligible("demo", "k"))
        self.assertFalse(app.megafilter_eligible("basic", "k"))  # Basic not enough
        self.assertFalse(app.megafilter_eligible("analyst", ""))
        self.assertTrue(app.megafilter_eligible("analyst", "k"))
        self.assertTrue(app.megafilter_eligible("pro", "k"))
        st = app.megafilter_status()
        self.assertIn("Analyst", st["requirement"])
    def test_demo_screen_never_calls_api(self):
        with patch.object(app, "cg", side_effect=AssertionError("must not call")):
            out = app.megafilter_screen("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263")
        self.assertEqual(out["pools"], []); self.assertIsNone(out["match"])
        self.assertFalse(out["status"]["eligible"])
    def test_screen_parses_and_matches_mint(self):
        mint = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
        payload = {"data": [
            {"id": "solana_p1", "type": "pool", "attributes": {
                "name": "BONK / SOL", "address": "p1",
                "reserve_in_usd": "182114.5",
                "volume_usd": {"h24": "50000"}, "fdv_usd": "160000000"},
             "relationships": {
                "base_token": {"data": {"id": "solana_" + mint, "type": "token"}},
                "dex": {"data": {"id": "orca", "type": "dex"}}}}],
            "included": [
                {"id": "solana_" + mint, "type": "token",
                 "attributes": {"address": mint, "symbol": "BONK"}},
                {"id": "orca", "type": "dex", "attributes": {"name": "Orca"}}]}
        seen = {}
        def fake_cg(path, ttl=None):
            seen["path"] = path; return payload
        with patch.object(app, "megafilter_eligible", return_value=True), \
             patch.object(app, "cg", side_effect=fake_cg):
            out = app.megafilter_screen(mint)
        self.assertIn("/onchain/pools/megafilter?page=1&networks=solana", seen["path"])
        self.assertIn("reserve_in_usd_min=10000", seen["path"])
        self.assertIn("sort=reserve_in_usd_desc", seen["path"])
        self.assertEqual(out["match"]["rank_in_screen"], 1)
        self.assertEqual(out["pools"][0]["reserve_usd"], 182114.5)
        self.assertEqual(out["pools"][0]["dex"], "Orca")
    def test_discovery_trending_fallback(self):
        payload = {"data": [{"id": "solana_p9", "type": "pool", "attributes": {
            "name": "X / SOL", "address": "p9", "reserve_in_usd": "12345",
            "volume_usd": {"h24": "999"}}, "relationships": {}}],
            "included": []}
        with patch.object(app, "gt", return_value=payload):
            out = app.discovery()
        self.assertEqual(out["trending"][0]["name"], "X / SOL")
        self.assertEqual(out["new"][0]["reserve_usd"], 12345.0)
        self.assertIn("GeckoTerminal", out["source"])
        self.assertIn("/api/discovery", app.PAGE)
        self.assertIn("Solana pool discovery", app.PAGE)
    def test_megafilter_in_analyze_and_page(self):
        with patch.object(app, "cg", side_effect=[COIN, []]), \
             patch.object(app, "solana_onchain", return_value=ONCHAIN):
            x = app.analyze("bonk")
        self.assertIn("megafilter", x)
        self.assertFalse(x["megafilter"]["status"]["eligible"])
        self.assertTrue(any("Megafilter" in s for s in x["sources"]))
        self.assertIn("CoinGecko Megafilter pool screen", app.PAGE)


class BrandLogoAssets(unittest.TestCase):
    def test_whitelist_only(self):
        self.assertIsNone(app.logo_asset("../../etc/passwd"))
        self.assertIsNone(app.logo_asset("coingecko-logo.gif"))
        self.assertEqual(app.logo_asset("coingecko-logo.svg")[1],"image/svg+xml")  # Brand Kit SVG installed
    def test_dockerfile_copies_assets(self):
        # Whitelisted SVG logos live in assets/; the image must COPY
        # them or the deployed whitelist serves only the ico fallback.
        import os
        here = os.path.dirname(os.path.abspath(__file__))
        dockerfile = open(os.path.join(here, "Dockerfile")).read()
        self.assertIn("COPY assets ./assets", dockerfile)
    def test_brand_kit_file_served_when_present(self):
        import tempfile, os
        tmp = tempfile.mkdtemp()
        open(os.path.join(tmp, "coingecko-logo.svg"), "w").write("<svg/>")
        with patch.object(app, "_ASSET_DIR", tmp):
            data, ctype = app.logo_asset("coingecko-logo.svg")
            self.assertEqual(data, b"<svg/>"); self.assertEqual(ctype, "image/svg+xml")
            self.assertEqual(app.logo_src("coingecko"), "/assets/coingecko-logo.svg")
    def test_attribution_markup_per_guide(self):
        self.assertIn("Data powered by", app.PAGE)
        self.assertIn("On-chain data powered by", app.PAGE)
        self.assertIn('data-brand="coingecko"', app.PAGE)
        self.assertIn('data-brand="geckoterminal"', app.PAGE)
        # Logo src is resolved server-side (no client HEAD probes:
        # they cost 4 requests on every page load for nothing).
        self.assertIn("__CG_LOGO__", app.PAGE)
        self.assertIn("__GT_LOGO__", app.PAGE)
        self.assertNotIn("method:'HEAD'", app.PAGE)
        self.assertIn("utm_source=longtail&utm_medium=referral", app.PAGE)

class ConvictionScore(unittest.TestCase):
    def test_score_components_grounded(self):
        m={"market_cap":100_000_000,"volume_24h":5_000_000}
        sc=app.conviction_score(m, ONCHAIN, LIQ, {"chart_30d":{"drawdown_from_30d_high_pct":-20}}, MCP)
        self.assertEqual(sum(c["max"] for c in sc["components"]),100)
        self.assertTrue(0<=sc["score"]<=100)
        self.assertIn("Not a buy signal", sc["note"])
    def test_score_missing_legs_zero_honest(self):
        sc=app.conviction_score({"market_cap":0,"volume_24h":0}, None, None, None, None)
        self.assertEqual(sc["score"],0)
        self.assertTrue(any("no onchain" in c["why"] for c in sc["components"]))
    def test_analyze_has_score_and_platforms(self):
        with patch.object(app,"cg",side_effect=[COIN,[]]), patch.object(app,"solana_onchain",return_value=ONCHAIN):
            x=app.analyze("bonk")
        self.assertIn("score",x); self.assertIn("Conviction score",x["memo"])
        self.assertEqual(x["platforms"].get("solana"),COIN["platforms"]["solana"])
    def test_render_page_resolves_logo_server_side(self):
        html=app.render_page()
        self.assertNotIn("__CG_LOGO__",html); self.assertNotIn("__GT_LOGO__",html)
        self.assertIn("/assets/coingecko-logo.svg",html)  # Brand Kit SVG
        import tempfile,os
        tmp=tempfile.mkdtemp(); open(os.path.join(tmp,"coingecko-logo.svg"),"w").write("<svg/>")
        open(os.path.join(tmp,"geckoterminal-logo.svg"),"w").write("<svg/>")
        with patch.object(app,"_ASSET_DIR",tmp):
            html=app.render_page()
        self.assertIn("/assets/coingecko-logo.svg",html)
        self.assertIn("/assets/geckoterminal-logo.svg",html)

class UsefulnessBestEffort(unittest.TestCase):
    def test_pick_chain_solana_first_then_evm(self):
        self.assertEqual(app.pick_chain({"ethereum":"0x"+"1"*40,
            "solana":"DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"})[1],"solana")
        plat,net,addr=app.pick_chain({"ethereum":"0x"+"1"*40})
        self.assertEqual((plat,net),("ethereum","eth"))
        self.assertEqual(app.pick_chain({}),(None,None,""))
    def test_evm_coin_analyze_multichain(self):
        coin=dict(COIN,id="pepe",name="Pepe",symbol="pepe",
                  platforms={"ethereum":"0x6982508145454Ce325dDbE47a25d4ec3d2311933"})
        with patch.object(app,"cg",side_effect=[coin,[]]):
            x=app.analyze("pepe")
        self.assertEqual(x["chain"]["network"],"eth")
        self.assertEqual(x["solana_mint"],"")
        self.assertIn("ethereum (eth)",x["memo"])
        self.assertIn("completeness",x)
        self.assertIsNone(x["completeness"]["legs"]["onchain_rpc"])
    def test_holder_fallback_from_mcp_when_rpc_missing(self):
        oc=dict(ONCHAIN,top5_share_pct=None)
        mcp=dict(MCP,top_holders=[{"share_pct":10.0},{"share_pct":5.0}])
        with patch.object(app,"mcp_depth",lambda mint,network="solana":mcp),\
             patch.object(app,"cg",side_effect=[COIN,[]]),\
             patch.object(app,"solana_onchain",return_value=oc):
            x=app.analyze("bonk")
        self.assertEqual(x["onchain"]["top5_share_pct"],15.0)
        self.assertIn("MCP",x["onchain"]["top5_source"])
    def test_score_evm_security_from_mcp(self):
        sc=app.conviction_score({"market_cap":100_000_000,"volume_24h":5_000_000},
            None,LIQ,{"chart_30d":{"drawdown_from_30d_high_pct":-20}},
            dict(MCP,is_honeypot=False,
                 top_holders=[{"share_pct":20.0}]))
        comp={c["component"]:c for c in sc["components"]}
        self.assertEqual(comp["authority/security"]["points"],20)
        self.assertGreater(comp["holder concentration"]["points"],0)
    def test_gt_stale_served_on_failure(self):
        import time as _t
        app._LIQ_CACHE["/x"]=(_t.time()-9999,{"old":1})
        with patch.object(app,"_open",side_effect=RuntimeError("down")):
            self.assertEqual(app.gt("/x"),{"old":1})
        app._LIQ_CACHE.pop("/x",None)
    def test_dex_liquidity_one_leg_down(self):
        def fake_gt(path):
            if path.endswith("/pools?page=1"):
                return {"data":[{"attributes":{"name":"A / B","address":"p1",
                    "reserve_in_usd":"12345","volume_usd":{"h24":"100"},
                    "transactions":{"h24":{"buys":3,"sells":2}}},
                    "relationships":{"dex":{"data":{"id":"uniswap"}}}}]}
            raise RuntimeError("token leg down")
        with patch.object(app,"gt",side_effect=fake_gt):
            out=_real_dex_liquidity("0x"+"1"*40,"eth")
        self.assertEqual(out["total_reserve_usd"],12345.0)
        self.assertEqual(out["network"],"eth")
    def test_logo_ico_same_origin_whitelisted(self):
        with patch.object(app,"favicon_asset",return_value=b"ICO"):
            data,ctype=app.logo_asset("coingecko-logo.ico")
        self.assertEqual((data,ctype),(b"ICO","image/x-icon"))
        self.assertEqual(app.logo_src("geckoterminal"),"/assets/geckoterminal-logo.svg")
    def test_completeness_names_missing_legs(self):
        with patch.object(app,"cg",side_effect=[COIN,[]]),\
             patch.object(app,"solana_onchain",return_value=ONCHAIN):
            x=app.analyze("bonk")
        c=x["completeness"]
        self.assertEqual(c["returned"]+len(c["missing"]),c["applicable"])
        self.assertIn("Data completeness",x["memo"])

    def test_safety_unknown_honeypot_crosschecked(self):
        liq=dict(LIQ,dex_txns_24h={"buys":100,"sells":80})
        out=app.safety_crosschecks({},ONCHAIN,liq,
            {"tickers":{"median_spread_pct":0.5}},dict(MCP,is_honeypot=None))
        self.assertIn("honeypot flag (CoinGecko MCP)",out["unknown"])
        self.assertGreaterEqual(out["passed"],3)
        self.assertEqual(out["failed"],[])
    def test_safety_zero_sells_fails(self):
        liq=dict(LIQ,dex_txns_24h={"buys":100,"sells":0})
        out=app.safety_crosschecks({},ONCHAIN,liq,{},dict(MCP,is_honeypot=None))
        self.assertTrue(out["failed"])

class FiveFixes(unittest.TestCase):
    def test_goplus_evm_honeypot_resolved(self):
        import io, json as j
        payload={"code":1,"result":{"0x"+"1"*40:{
            "is_honeypot":"0","buy_tax":"0","sell_tax":"0",
            "is_open_source":"1","is_mintable":"0","hidden_owner":"0"}}}
        class R(io.BytesIO):
            def __enter__(s): return s
            def __exit__(s,*a): s.close()
        app._EXT_CACHE.clear()
        with patch.object(app,"_open",return_value=R(j.dumps(payload).encode())):
            out=_real_external_security("0x"+"1"*40,"eth")
        self.assertIs(out["is_honeypot"],False)
        safety=app.safety_crosschecks({},None,LIQ,{},dict(MCP,is_honeypot=None),out)
        self.assertEqual(safety["honeypot_resolved"],"not_honeypot")
    def test_goplus_solana_flags(self):
        import io, json as j
        mint="DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
        payload={"code":1,"result":{mint:{
            "mintable":{"status":"0"},"freezable":{"status":"0"},
            "non_transferable":"0","balance_mutable_authority":{"status":"0"}}}}
        class R(io.BytesIO):
            def __enter__(s): return s
            def __exit__(s,*a): s.close()
        app._EXT_CACHE.clear()
        with patch.object(app,"_open",return_value=R(j.dumps(payload).encode())):
            out=_real_external_security(mint,"solana")
        self.assertIs(out["mintable"],False)
        safety=app.safety_crosschecks({},ONCHAIN,LIQ,{},dict(MCP,is_honeypot=None),out)
        self.assertEqual(safety["honeypot_resolved"],"cross_checked")
    def test_llm_not_configured_honest(self):
        import os
        with patch.dict(os.environ,{},clear=True):
            out,err=app.llm_reasoning({"verdict":"WATCH"})
            self.assertIsNone(out); self.assertIsNone(err)
            self.assertFalse(app.llm_status()["configured"])
    def test_llm_reasoning_grounded_parse(self):
        import io, json as j, os
        reply={"choices":[{"message":{"content":j.dumps({
            "summary":"WATCH because score 61.","bull_case":["reserve $1.2M"],
            "bear_case":["thin liquidity"],"what_would_change":["reserve up"]})}}]}
        class R(io.BytesIO):
            def __enter__(s): return s
            def __exit__(s,*a): s.close()
        app._LLM_CACHE.clear()
        with patch.dict(os.environ,{"GROQ_API_KEY":"test-key"}),\
             patch.object(app,"_open",return_value=R(j.dumps(reply).encode())):
            out,err=app.llm_reasoning({"verdict":"WATCH","score":61})
        self.assertIsNone(err); self.assertIn("61",out["summary"])
        self.assertTrue(out["grounded"])
    def test_disk_cache_persist_roundtrip(self):
        import os, tempfile, time
        with tempfile.TemporaryDirectory() as td:
            path=os.path.join(td,"cache.json")
            with patch.object(app,"CACHE_STATE_FILE",path):
                app._CACHE["/persist-test"]=(time.time(),{"a":1})
                self.assertTrue(app._disk_cache_save(force=True))
                app._CACHE.pop("/persist-test")
                self.assertTrue(app._disk_cache_load())
                self.assertEqual(app._CACHE["/persist-test"][1],{"a":1})
                app._CACHE.pop("/persist-test",None)
    def test_state_dir_volume_env(self):
        import os
        with patch.dict(os.environ,{"RAILWAY_VOLUME_MOUNT_PATH":"/data"}):
            self.assertEqual(app._state_dir(),"/data")
    def test_unlisted_token_analyze(self):
        mint="DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
        def fake_gt(path):
            if path.endswith("/info"):
                return {"data":{"attributes":{"name":"NewCoin","symbol":"NEW"}}}
            return {"data":{"attributes":{"name":"NewCoin","symbol":"NEW",
                "price_usd":"0.01","fdv_usd":"1000000",
                "volume_usd":{"h24":"50000"}}}}
        with patch.object(app,"cg",side_effect=RuntimeError("not listed")),\
             patch.object(app,"gt",side_effect=fake_gt),\
             patch.object(app,"solana_onchain",return_value=ONCHAIN):
            x=app.analyze(mint)
        self.assertFalse(x["listed_on_coingecko"])
        self.assertIn("not listed on CoinGecko",x["memo"])
        self.assertNotIn("chart_30d",x["completeness"]["missing"])
    def test_popcat_cold_429_foreground_fallback_honest(self):
        # Cold POPCAT foreground hit CoinGecko 429: must not error and
        # must not falsely claim "not listed" — GeckoTerminal run now,
        # rate limit labelled, real CoinGecko id kept, cache warmed.
        unlisted={"id":"unlisted-solana-abc","name":"Popcat","symbol":"POPCAT",
         "categories":[],"image":{"large":""},"platforms":{"solana":"DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"},
         "market_cap_rank":None,"_unlisted":True,
         "market_data":{"current_price":{"usd":0.5},"market_cap":{"usd":500_000_000},
          "fully_diluted_valuation":{"usd":500_000_000},"total_volume":{"usd":10_000_000},
          "price_change_percentage_24h":None,"price_change_percentage_7d":None,
          "ath":{},"circulating_supply":None,"total_supply":None,
          "sparkline_7d":{"price":[]}}}
        with patch.object(app,"_resolve_coin",
                          side_effect=RuntimeError("CoinGecko is rate-limiting right now")),\
             patch.object(app,"_gt_search_unlisted",return_value=dict(unlisted)),\
             patch.object(app,"_cg_warm_background") as warm,\
             patch.object(app,"solana_onchain",return_value=ONCHAIN):
            x=app.analyze("POPCAT")
        self.assertTrue(x["listed_on_coingecko"])
        self.assertTrue(x["coingecko_rate_limited"])
        self.assertEqual(x["coin"]["id"],"popcat")
        self.assertIn("rate-limited",x["memo"])
        self.assertNotIn("not listed on CoinGecko",x["memo"])
        warm.assert_called_once()
    def test_gt_fallback_popcat_clone_reserve_never_wins(self):
        # Measured live: POPCAT clone pool reserve $212M (cg_id null)
        # beat the real pool $1.9M (cg_id "popcat") on reserve rank,
        # so the 429 fallback served the wrong token. The real
        # listed token must win regardless of clone reserve.
        def pool(pid, addr, reserve, cg_id):
            return ({"id": f"solana_{pid}",
                     "attributes": {"name": "POPCAT / SOL",
                                    "reserve_in_usd": str(reserve),
                                    "volume_usd": {"h24": "100"}},
                     "relationships": {
                         "base_token": {"data": {"type": "token",
                                                 "id": f"solana_{addr}"}},
                         "dex": {"data": {"type": "dex", "id": "raydium"}}}},
                    {"type": "token", "id": f"solana_{addr}",
                     "attributes": {"address": addr, "symbol": "POPCAT",
                                    "coingecko_coin_id": cg_id}})
        real, real_tok = pool("REALPOOL",
                              "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr",
                              1_942_022, "popcat")
        clone, clone_tok = pool("CLONEPOOL",
                                "6RLhPtPZGED9sdiwCKzhug6rej2tsL69rcPh4JHKK7cY",
                                212_797_973, None)
        data = {"data": [clone, real], "included": [clone_tok, real_tok]}
        with patch.object(app, "gt", return_value=data), \
             patch.object(app, "_unlisted_detail",
                          side_effect=lambda c, n, p: {"contract": c}) as det:
            d = app._gt_search_unlisted("POPCAT")
        self.assertEqual(d["contract"],
                         "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr")
        det.assert_called_once()
    def test_cold_429_gt_also_down_waits_and_retries_once(self):
        with patch.object(app,"_resolve_coin",
                          side_effect=[RuntimeError("CoinGecko is rate-limiting right now"),COIN]) as resolve,\
             patch.object(app,"_gt_search_unlisted",side_effect=RuntimeError("gt down")),\
             patch.object(app,"cg",return_value=[]),\
             patch.object(app,"solana_onchain",return_value=ONCHAIN),\
             patch.object(app.time,"sleep",lambda s:None):
            x=app.analyze("POPCAT")
        self.assertEqual(resolve.call_count,2)
        self.assertEqual(x["coin"]["id"],"bonk")
    def test_analyze_has_external_and_llm_fields(self):
        with patch.object(app,"cg",side_effect=[COIN,[]]),\
             patch.object(app,"solana_onchain",return_value=ONCHAIN):
            x=app.analyze("bonk")
        self.assertEqual(x["external_security"]["provider"],"GoPlus")
        self.assertIn("status",x["llm"])
        self.assertIn("GoPlus",x["memo"])

if __name__=="__main__": unittest.main()


class SmoothServing(unittest.TestCase):
    """Bos 14 Dec 01:21: slower than before + errors. Root causes:
    every click re-ran all legs; optional CoinGecko legs drained
    the keyless limit and poisoned the cooldown for the next
    token; scan/prewarm burst competed with visitors."""
    def setUp(self):
        app._RESULT_CACHE.clear()
        app._cg_bucket_reset(); app._cg_set_background(False)
        app._cg_cooldown_until[0] = 0.0
    def test_result_cache_repeat_click_instant(self):
        calls = []
        def fake_analyze(q):
            calls.append(q)
            return {"coin": {"id": "bonk"}, "memo": "x"}
        with patch.object(app, "analyze", side_effect=fake_analyze):
            a = app.analyze_cached("BONK")
            b = app.analyze_cached("bonk")
        self.assertEqual(len(calls), 1)  # second click: no re-run
        self.assertFalse(a["served_from_cache"])
        self.assertTrue(b["served_from_cache"])
    def test_result_cache_stale_serves_and_labels_age(self):
        import time
        app._RESULT_CACHE["bonk"] = (time.time() - 600,
                                     {"coin": {"id": "bonk"}})
        with patch.object(app, "_refresh_result") as refresh:
            x = app.analyze_cached("BONK")
        self.assertTrue(x["served_from_cache"])
        self.assertGreaterEqual(x["cache_age_seconds"], 600)
    def test_result_cache_error_falls_back_to_stale(self):
        import time
        app._RESULT_CACHE["bonk"] = (time.time() - 7200,
                                     {"coin": {"id": "bonk"}})
        with patch.object(app, "analyze",
                          side_effect=RuntimeError("rate-limiting")):
            x = app.analyze_cached("BONK")
        self.assertEqual(x["coin"]["id"], "bonk")  # stale, not error
    def test_optional_leg_defers_when_budget_low(self):
        app._cg_tokens[0] = 1.0; app._cg_refill_at[0] = app.time.time()
        with patch.object(app, "_cg_swr_refresh") as warm, \
             patch.object(app, "_open") as o:
            with self.assertRaises(app._CgDeferred):
                app.cg("/coins/bonk/market_chart?vs_currency=usd&days=30",
                       ttl=3600, optional=True)
        warm.assert_called_once()      # filled in background instead
        o.assert_not_called()          # no upstream burn, no 429 risk
    def test_optional_leg_runs_when_budget_plentiful(self):
        app._CACHE.pop("/opt-ok", None)
        app._cg_tokens[0] = 6.0; app._cg_refill_at[0] = app.time.time()
        import io, json as _json
        body = io.BytesIO(_json.dumps({"ok": True}).encode())
        body.__enter__ = lambda *a: body; body.__exit__ = lambda *a: False
        with patch.object(app, "_open", return_value=body):
            self.assertEqual(app.cg("/opt-ok", optional=True), {"ok": True})
    def test_background_reserve_leaves_visitor_budget(self):
        import threading
        app._cg_tokens[0] = 3.0; app._cg_refill_at[0] = app.time.time()
        done = []
        t = threading.Thread(
            target=lambda: (app._cg_acquire(True), done.append(1)),
            daemon=True)
        t.start(); t.join(timeout=0.5)
        self.assertEqual(done, [])  # bg waits; 3 tokens stay for visitor
    def test_frontend_no_blanking_race_or_logo_probes(self):
        self.assertIn("AbortController", app.PAGE)
        self.assertIn("pageCache", app.PAGE)
        self.assertIn("setTimeout(discovery,2500)", app.PAGE)
        self.assertNotIn("method:'HEAD'", app.PAGE)
