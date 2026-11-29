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
        q = core.make_quote(db, "경우상사", "A", 40000, "자재관리")
        self.assertEqual((q["price"], q["changed"]), (43600, False))
        q = core.make_quote(db, "경우상사", "A", 40000, "자재관리", rate_override=7)
        self.assertTrue(q["changed"])
        self.assertEqual(db.execute("select count(*) from quote_history where margin_changed=1").fetchone()[0], 1)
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
