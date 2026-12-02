import os, tempfile
os.environ["DANGA_DATA"] = tempfile.mkdtemp()   # 테스트는 임시 폴더 사용
import shutil
shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "margin_rules.template.json"),
                os.path.join(os.environ["DANGA_DATA"], "margin_rules.json"))
import core, unittest

R = core.load_rules()

class T(unittest.TestCase):
    def test_fixed(self):
        for c in ("고정업체A",):
            self.assertEqual(core.margin_rate(c, 5000, R), 11)
        self.assertEqual(core.sell_price(10000, 11, rules=R), 11100)
    def test_default(self):
        self.assertEqual(core.margin_rate("아무업체", 99999, R), 10)
    def test_tiers(self):
        m = lambda x: core.margin_rate("구간업체B", x, R)
        self.assertEqual(m(5000), 10)      # 1만원 미만도 최저구간
        self.assertEqual(m(30000), 10)     # 3만원 = 이하 포함
        self.assertEqual(m(30001), 9)
        self.assertEqual(m(49999), 9)
        self.assertEqual(m(50000), 8)      # 5만원 = 이상 포함
        self.assertEqual(m(30000.4), 10)   # 근사치는 반올림 후 판정
        self.assertEqual(m(30000.5), 9)
        self.assertEqual(m(49999.5), 8)
    def test_vat(self):
        self.assertEqual(core.sell_price(10000, 10, vat_pct=10, rules=R), 12100)
    def test_fx_and_history(self):
        db = core.connect(":memory:")
        core.set_fx(db, "USD", 1400, "2026-11-01")
        core.set_fx(db, "USD", 1450, "2026-11-20")
        self.assertEqual(core.fx_on(db, "USD", "2026-11-10"), 1400)
        self.assertEqual(core.fx_on(db, "USD", "2026-11-29"), 1450)
        with self.assertRaises(LookupError): core.fx_on(db, "USD", "2026-10-01")
        p = dict(route="RMB", customer="구간업체B", cost_krw=40000, old_fx=200, new_fx=200)
        r = core.save_quote(db, p, {"product": "A", "cost_source": "자재관리"})
        self.assertEqual((r["margin_pct"], r["margin_changed"]), (9, False))
        r = core.save_quote(db, dict(p, margin_pct=7, vat_pct=10, new_fx=210), {"product": "A"})
        self.assertTrue(r["margin_changed"]); self.assertEqual(r["vat_pct"], 10)
        self.assertEqual(db.execute("select count(*) from quote_history where margin_changed=1").fetchone()[0], 1)
    def test_calculate_matches_excel(self):
        c = lambda **k: core.calculate(k)
        r = c(route="RMB", customer="고정업체A", cost_krw=17250, old_fx=200, new_fx=200)
        self.assertEqual((r["price_ex"], r["vat_pct"], r["price_inc"]), (23348, 10, 25682))   # 기본 부가세 10%
        r = c(route="RMB", customer="고정업체A", cost_krw=17250, old_fx=200, new_fx=200, vat_pct=18)
        self.assertEqual((r["price_ex"], r["price_inc"]), (23348, 27550))   # 엑셀 값(18%): 23347.5 -> 반올림
        r = c(route="USD_LCL", customer="아무업체", usd=11.5, new_fx=1350)
        self.assertEqual((r["price_ex"], r["price_inc"]), (22520, 24351))
        r = c(route="USD_FCL", customer="아무업체", usd=12.3, new_fx=1350)
        self.assertEqual((r["price_ex"], r["price_inc"]), (19594, 21553))
        r = c(route="RMB", customer="고정업체A", cost_krw=17250, old_fx=200, new_fx=200, vat_pct=10, margin_pct=8)
        self.assertEqual((r["price_ex"], r["price_inc"]), (round(17250*1.08+4200), round((17250*1.08+4200)*1.1)))
    def test_usd_tier_margin(self):  # 달러도 거래처별 마진 구간 적용
        c = lambda cust, usd: core.calculate(dict(route="USD_FCL", customer=cust, usd=usd, new_fx=1350))["margin_pct"]
        self.assertEqual(c("고정업체A", 5), 11)
        self.assertEqual(c("구간업체B", 1), 10)      # 1*1.18*1350=1593원 -> 최저구간
        self.assertEqual(c("구간업체B", 12.3), 10)   # 19,594원
        self.assertEqual(c("구간업체B", 25), 9)      # 39,825원
        self.assertEqual(c("구간업체B", 40), 8)      # 63,720원
        self.assertEqual(c("아무업체", 40), 10)
    def test_vat_settings_default(self):
        r = dict(core.load_rules(), vat_default={"RMB": 10, "PUND": 10, "USD_LCL": 18, "USD_FCL": 18})
        q = core.calculate(dict(route="USD_FCL", customer="아무업체", usd=12.3, new_fx=1350), r)
        self.assertEqual(q["vat_pct"], 18)
    def test_data_dir_rule(self):
        old = os.environ["DANGA_DATA"]
        try:
            os.environ["DANGA_DATA"] = r"\\서버\공유\폴더"        # 리눅스에서 UNC 경로: 로컬 폴더로 만들면 안 됨
            with self.assertRaises(RuntimeError): core.data_dir()
            self.assertFalse(os.path.exists(os.environ["DANGA_DATA"]))
            os.environ["DANGA_DATA"] = "/proc/없는/공유폴더"          # 연결 불가 -> 오류
            with self.assertRaises(RuntimeError): core.data_dir()
            os.environ["DANGA_DATA"] = tempfile.mkdtemp()           # 설정 파일 없으면 임의 기본값으로 계산하지 않고 오류
            with self.assertRaises(RuntimeError): core.load_rules()
        finally:
            os.environ["DANGA_DATA"] = old
    def test_manager(self):
        db = core.connect(":memory:")
        core.save_quote(db, dict(route="RMB", customer="A", cost_krw=1000, old_fx=200, new_fx=200),
                        {"product": "Zed", "manager": "DK"})
        self.assertEqual(core.manager_of(db, "zed"), "DK")   # 대소문자 무시, 기억됨
    def test_find_manager(self):
        db = core.connect(":memory:")
        core.set_manager(db, "N66 70D", "TE")
        core.set_manager(db, "N66 70D 汗布", "JM")
        self.assertEqual(core.find_manager(db, "n66-70d"), "TE")              # 띄어쓰기·기호 무시
        self.assertEqual(core.find_manager(db, "N66 70D 汗布 单价"), "JM")     # 글 속 품명, 가장 긴 것
        self.assertIsNone(core.find_manager(db, "POLY 150D"))
        self.assertIsNone(core.find_manager(db, ""))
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
        r = core.usd_route(11.5, 1350, 1.1, "LCL")
        self.assertAlmostEqual(r["ex_vat"], 22519.5); self.assertAlmostEqual(r["inc_vat"], 24351.45)
        r = core.usd_route(12.3, 1350, 1.1, "FCL")
        self.assertAlmostEqual(r["ex_vat"], 19593.9); self.assertAlmostEqual(r["inc_vat"], 21553.29)
        with self.assertRaises(ValueError): core.usd_route(1, 1, 1.1, "XX")

unittest.main()
