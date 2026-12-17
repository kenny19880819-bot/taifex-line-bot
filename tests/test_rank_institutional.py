import unittest
from datetime import date
from scripts.rank_institutional import flows, prices, rank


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


if __name__ == "__main__":
    unittest.main()
