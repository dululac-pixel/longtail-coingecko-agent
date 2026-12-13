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
        self.assertIsNone(x["onchain"]); self.assertIn("no Solana mint",x["memo"])
    def test_id_sanitized(self):
        with patch.object(app,"cg",side_effect=[COIN,[]]) as cg, patch.object(app,"solana_onchain",return_value=ONCHAIN):
            app.analyze("../../etc")
        self.assertNotIn("..",cg.call_args_list[0].args[0])

class CacheRetry(unittest.TestCase):
    def setUp(self):
        app._CACHE.clear(); app._last_cg_call[0]=0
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
        import urllib.error
        err=urllib.error.HTTPError("u",429,"rate",{},None)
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

if __name__=="__main__": unittest.main()
