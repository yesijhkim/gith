import core, unittest

R = core.load_rules()

class T(unittest.TestCase):
    def test_fixed(self):
        for c in ("우정섬유", "민텍스", "대율섬유"):
            self.assertEqual(core.margin_rate(c, 5000, R), 11)
        self.assertEqual(core.sell_price(10000, 11, rules=R), 11100)
    def test_default(self):
        self.assertEqual(core.margin_rate("아무업체", 99999, R), 10)
    def test_tiers(self):
        m = lambda x: core.margin_rate("경우상사", x, R)
        self.assertEqual(m(5000), 10)      # 1만원 미만도 최저구간
        self.assertEqual(m(30000), 10)     # 3만원 = 이하 포함
        self.assertEqual(m(30001), 9)
        self.assertEqual(m(49999), 9)
        self.assertEqual(m(50000), 8)      # 5만원 = 이상 포함
        self.assertEqual(m(30000.4), 10)   # 근사치는 반올림 후 판정
        self.assertEqual(m(30000.5), 9)
        self.assertEqual(m(49999.5), 8)
    def test_vat(self):
        self.assertEqual(core.sell_price(10000, 10, vat=True, rules=R), 12100)
    def test_fx_and_history(self):
        db = core.connect(":memory:")
        core.set_fx(db, "USD", 1400, "2026-11-01")
        core.set_fx(db, "USD", 1450, "2026-11-20")
        self.assertEqual(core.fx_on(db, "USD", "2026-11-10"), 1400)
        self.assertEqual(core.fx_on(db, "USD", "2026-11-29"), 1450)
        with self.assertRaises(LookupError): core.fx_on(db, "USD", "2026-10-01")
        p = dict(route="RMB", customer="경우상사", cost_krw=40000, old_fx=200, new_fx=200)
        r = core.save_quote(db, p, {"product": "A", "cost_source": "자재관리"})
        self.assertEqual((r["margin_pct"], r["margin_changed"]), (9, False))
        r = core.save_quote(db, dict(p, margin_pct=7, vat_pct=10, new_fx=210), {"product": "A"})
        self.assertTrue(r["margin_changed"]); self.assertEqual(r["vat_pct"], 10)
        self.assertEqual(db.execute("select count(*) from quote_history where margin_changed=1").fetchone()[0], 1)
    def test_calculate_matches_excel(self):
        c = lambda **k: core.calculate(k)
        r = c(route="RMB", customer="우정섬유", cost_krw=17250, old_fx=200, new_fx=200)
        self.assertEqual((r["price_ex"], r["price_inc"]), (23348, 27550))   # 23347.5 -> 반올림
        r = c(route="USD_HY", customer="아무업체", usd=11.5, new_fx=1350)
        self.assertEqual((r["price_ex"], r["price_inc"]), (22520, 24351))
        r = c(route="USD_FCL", customer="아무업체", usd=12.3, new_fx=1350)
        self.assertEqual((r["price_ex"], r["price_inc"]), (19594, 21553))
        r = c(route="RMB", customer="우정섬유", cost_krw=17250, old_fx=200, new_fx=200, vat_pct=10, margin_pct=8)
        self.assertEqual((r["price_ex"], r["price_inc"]), (round(17250*1.08+4200), round((17250*1.08+4200)*1.1)))
    def test_excel_rmb(self):  # 엑셀 단가계산식 시트 값과 일치
        r = core.rmb_route(17250, 200, 200, 1.11)
        self.assertAlmostEqual(r["ex_vat"], 23347.5); self.assertAlmostEqual(r["inc_vat"], 27550.05)
        r = core.rmb_route(73000, 200, 200, 1.11)
        self.assertAlmostEqual(r["ex_vat"], 85230.0); self.assertAlmostEqual(r["inc_vat"], 100571.4)
        r = core.rmb_route(108302, 200, 200, 1.11, pound=True)
        self.assertAlmostEqual(r["ex_vat"], 58729.26608, 4)
        r = core.rmb_route(29350, 200, 200, 1.09)
        self.assertAlmostEqual(r["ex_vat"], 36191.5)
    def test_excel_usd(self):
        r = core.usd_route(11.5, 1350, 1.1, "HY")
        self.assertAlmostEqual(r["ex_vat"], 22519.5); self.assertAlmostEqual(r["inc_vat"], 24351.45)
        r = core.usd_route(12.3, 1350, 1.1, "FCL")
        self.assertAlmostEqual(r["ex_vat"], 19593.9); self.assertAlmostEqual(r["inc_vat"], 21553.29)
        with self.assertRaises(ValueError): core.usd_route(1, 1, 1.1, "XX")

unittest.main()
