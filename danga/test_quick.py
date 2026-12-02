import os, tempfile, shutil
os.environ["DANGA_DATA"] = tempfile.mkdtemp()   # 테스트는 임시 폴더 사용
shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "margin_rules.template.json"),
                os.path.join(os.environ["DANGA_DATA"], "margin_rules.json"))
import core, quick, unittest

R = core.load_rules()
SAMPLE = """N66 70D/2 汗布 单价 23.5元/kg
T/R 2/48 ¥31
棉氨纶 40S
价格: 18
POLY 150D $3.2 FCL
국내원단 12,500원
"""


class T(unittest.TestCase):
    def test_parse(self):
        it = quick.parse(SAMPLE, "RMB")
        self.assertEqual([(x["price"], x["cur"]) for x in it],
                         [(23.5, "RMB"), (31, "RMB"), (18, "RMB"), (3.2, "USD"), (12500, "KRW")])
        self.assertEqual(it[0]["name"], "N66 70D/2 汗布")
        self.assertEqual(it[0]["unit"], "KG")
        self.assertEqual(it[1]["name"], "T/R 2/48")
        self.assertEqual(it[2]["name"], "棉氨纶 40S")      # 금액 없는 줄 = 다음 줄 품명
        self.assertFalse(it[2]["cur_auto"])                # 표시 없음 -> 기본 통화
        self.assertEqual((it[3]["mode"], it[3]["name"]), ("FCL", "POLY 150D"))
        self.assertEqual(quick.parse("ABC 40S 25", "USD")[0]["cur"], "USD")

    def test_calc_matches_core(self):
        o = dict(customer="아무업체", cny_fx=200, usd_fx=1400)
        r = quick.calc_item({"price": 100, "cur": "RMB"}, o, R)
        c = core.calculate(dict(route="RMB", customer="아무업체", cost_krw=20000, old_fx=200, new_fx=200), R)
        self.assertEqual((r["price_ex"], r["price_inc"]), (c["price_ex"], c["price_inc"]))
        r = quick.calc_item({"price": 3, "cur": "USD", "mode": "LCL"}, o, R)
        c = core.calculate(dict(route="USD_LCL", customer="아무업체", usd=3, new_fx=1400), R)
        self.assertEqual(r["price_ex"], c["price_ex"])

    def test_krw_no_freight(self):
        r = quick.calc_item({"price": 10000, "cur": "KRW"}, {"customer": ""}, R)
        self.assertEqual((r["freight"], r["price_ex"], r["price_inc"]), (0, 11000, 12100))

    def test_sell_usd_and_text(self):
        o = dict(text="ABC 10000원", sell_cur="USD", usd_fx=1375, vat_mode="ex", unit="YD")
        out = quick.run(o, R)
        self.assertEqual(out["rows"][0]["usd_ex"], 8.0)            # 11000 / 1375
        self.assertEqual(out["text"], "ABC : YD/ $8.00 (부가세 별도)\n감사합니다.")

    def test_override_and_missing_fx(self):
        out = quick.run(dict(text="ABC 10", overrides={"0": "KRW"}), R)
        self.assertEqual(out["rows"][0]["cur"], "KRW")
        out = quick.run(dict(text="ABC 10元"), R)
        self.assertIn("위안 환율", out["rows"][0]["error"])


if __name__ == "__main__":
    unittest.main()
