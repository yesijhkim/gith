import os, tempfile, shutil
os.environ["DANGA_DATA"] = tempfile.mkdtemp()   # 테스트는 임시 폴더 사용
shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "margin_rules.template.json"),
                os.path.join(os.environ["DANGA_DATA"], "margin_rules.json"))
import unittest, core, kakao

R = core.load_rules()


class T(unittest.TestCase):
    def test_prices(self):
        self.assertEqual(kakao._prices("KG/ 36,900원 부가세 별도 입니다."), {"ex": 36900})
        self.assertEqual(kakao._prices("KG/ 36,900원 부가세 별도\n40,590원 부가세 포함 입니다."), {"ex": 36900, "inc": 40590})
        self.assertEqual(kakao._prices("KG 30,000원에 안될까요"), {})        # 별도/포함 표시 없으면 단가로 보지 않음
    def test_back_cost_and_reprice(self):
        c, m, amb = kakao.back_cost("고정업체A", 36900, R)           # (36900-4200)/1.11
        self.assertAlmostEqual(c, 29459.46, 2); self.assertEqual((m, amb), (11, False))
        r = core.calculate(dict(route="RMB", customer="구간업체B", cost_krw=c, old_fx=1, new_fx=1))
        self.assertEqual((r["margin_pct"], r["price_ex"]), (10, 36605))   # 다른 거래처 마진으로 재계산
    def test_back_cost_tiered(self):
        for price, cost, m in ((47800, 40000, 9), (24660, 18600, 10), (4200 + 54000 * 1.08, 54000, 8)):
            c, mm, amb = kakao.back_cost("구간업체B", price, R)
            self.assertEqual((round(c), mm, amb), (cost, m, False))
    def test_format(self):
        t = kakao.format_quote("고객품명A", "OUR-001", "W/N(70/30) 1/15", "KG", 36900, 40590, "ex", "2026-11-29")
        self.assertEqual(t.split("\n")[3], "KG/ 36,900원 부가세 별도 입니다.")
        self.assertTrue(t.endswith("감사합니다."))
        self.assertEqual(kakao.format_quote("", "A", "", "KG", 36900, 40590, "both", "2026-11-29").split("\n")[1:3],
                         ["KG/ 36,900원 부가세 별도", "40,590원 부가세 포함 입니다."])

unittest.main()
