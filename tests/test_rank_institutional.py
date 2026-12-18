import unittest
import tempfile
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError
from pathlib import Path
from datetime import date
from scripts.rank_institutional import flows, prices, rank, fubon_trust, sent_on, get


class RankTest(unittest.TestCase):
    def test_only_nonzero_top_50_and_etfs(self):
        rows = [(f"{i:04}", str(i), i * 1000, -i * 1000) for i in range(70)]
        rows += [("00751B", "債券 ETF", -60000, 90000), ("0000", "無交易", 0, 0)]
        buy, sell = rank(rows, 0, "tpex")
        self.assertEqual((len(buy), sell[0][0]), (50, "00751B"))
        self.assertEqual(len(sell), 1)
        self.assertEqual(rank(rows, 1, "tpex")[0][0][0], "00751B")

    def test_reject_stale(self):
        self.assertEqual(flows({"stat": "OK", "date": "20261216"}, "twse", date(2026, 12, 17)), [])
        self.assertEqual(prices({"stat": "ok", "date": "20261216"}, "tpex", date(2026, 12, 17)), {})

    def test_twse_negative_change_markup(self):
        d = {"stat":"OK", "date":"20261217", "tables":[{"fields":["證券代號","收盤價","漲跌(+/-)","漲跌價差"], "data":[["1234","72.4","<p style= color:green>-</p>","2.10"]]}]}
        self.assertEqual(prices(d,"twse",date(2026,12,17))["1234"], ("72.4", "-2.10"))

    def test_fubon_fallback_checks_date_and_close(self):
        html = """上市投信買賣超一日排行 日期：12/17
<tr><td>1</td><td><a href="javascript:Link2Stk('2344')">2344華邦電</a></td><td>25,091</td><td>112.5</td><td>10</td>
<td>1</td><td><a href="javascript:Link2Stk('2891')">2891中信金</a></td><td>-54,066</td><td>54.6</td><td>0</td></tr>"""
        q = {"2344":("112.50","+10"),"2891":("54.60","0")}
        d = date(2026,12,17)
        self.assertEqual(fubon_trust(html,d,q),[("2344","華邦電",0,25091000),("2891","中信金",0,-54066000)])
        self.assertEqual(fubon_trust(html,date(2026,12,18),q),[])
        with self.assertRaises(ValueError):
            fubon_trust(html,d,{"2344":("100","0"),"2891":("54.60","0")})

    def test_legacy_sent_marker_and_separate_tracking(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "sent_twse_trust.txt").write_text("2026-12-17\n")
            self.assertTrue(sent_on(folder,"twse","trust",date(2026,12,17)))
            self.assertFalse(sent_on(folder,"twse","foreign",date(2026,12,17)))
            (folder / "sent_twse.txt").write_text("2026-12-17\n")
            self.assertTrue(sent_on(folder,"twse","foreign",date(2026,12,17)))

    def test_temporary_525_recovers(self):
        url = "https://example.test/quotes"
        error = HTTPError(url, 525, "SSL handshake failed", {}, None)
        with patch("scripts.rank_institutional.urlopen", side_effect=[error, BytesIO(b'{"stat":"ok"}')]) as fetch, patch("scripts.rank_institutional.sleep") as pause:
            self.assertEqual(get(url), {"stat":"ok"})
            self.assertEqual(fetch.call_count, 2)
            pause.assert_called_once_with(2)

    def test_permanent_404_does_not_retry(self):
        url = "https://example.test/quotes"
        with patch("scripts.rank_institutional.urlopen", side_effect=HTTPError(url, 404, "not found", {}, None)) as fetch:
            with self.assertRaises(HTTPError):
                get(url)
            fetch.assert_called_once()


if __name__ == "__main__":
    unittest.main()

