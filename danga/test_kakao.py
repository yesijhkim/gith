import os, tempfile
os.environ["DANGA_DATA"] = tempfile.mkdtemp()   # 테스트는 임시 폴더 사용
import shutil
shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "margin_rules.template.json"),
                os.path.join(os.environ["DANGA_DATA"], "margin_rules.json"))
import unittest, core, kakao

R = core.load_rules()
PC = """고정업체A 님과 카카오톡 대화
저장한 날짜 : 2026-11-29 10:00:00

2026년 11월 20일 오후 3:21, 김대리 : 고객품명A
OUR-001
MODAL/N/W/SILK/CASH(55/30/5/5/5)2/48
KG/ 36,900원 부가세 별도 입니다.
2026-11-19
감사합니다.
2026년 11월 20일 오후 3:25, 거래처담당 : 네 확인했습니다
2026년 11월 21일 오전 9:05, 김대리 : OUR-001
KG/ 36,900원 부가세 별도
40,590원 부가세 포함 입니다.
감사합니다.
"""
MOB = """--------------- 2026년 11월 22일 일요일 ---------------
[김대리] [오후 1:10] 고객품명A
OUR-001
MODAL/N/W/SILK/CASH(55/30/5/5/5)2/48
KG/ 43,542원 부가세 포함 입니다.
감사합니다.
[고객] [오후 1:12] KG 30,000원에 안될까요
"""


class T(unittest.TestCase):
    def test_pc(self):
        q = kakao.extract_quotes(PC, "고정업체A")
        self.assertEqual(len(q), 2)
        a = q[0]
        self.assertEqual((a["cust_name"], a["our_name"]), ("고객품명A", "OUR-001"))
        self.assertEqual(a["mix"], "MODAL/N/W/SILK/CASH(55/30/5/5/5)2/48")
        self.assertEqual((a["price_ex"], a["price_inc"], a["vat_given"], a["unit"]), (36900, None, "ex", "KG"))
        self.assertEqual(a["quote_date"], "2026-11-19")            # 본문 날짜 우선
        b = q[1]
        self.assertEqual(b["quote_date"], "2026-11-21")            # 날짜 없으면 카톡 날짜
        self.assertEqual((b["cust_name"], b["our_name"]), ("", "OUR-001"))   # 옛 메시지: 거래처 품명 없음
        self.assertEqual((b["price_ex"], b["price_inc"], b["vat_given"]), (36900, 40590, "both"))
    def test_mobile_and_chatter(self):
        q = kakao.extract_quotes(MOB, "구간업체B")
        self.assertEqual(len(q), 1)                                 # 고객의 가격 문의는 제외
        self.assertEqual((q[0]["price_inc"], q[0]["vat_given"], q[0]["quote_date"]), (43542, "inc", "2026-11-22"))
    def test_back_cost_and_reprice(self):
        c, m, amb = kakao.back_cost("고정업체A", 36900, R)           # (36900-4200)/1.11
        self.assertAlmostEqual(c, 29459.46, 2); self.assertEqual((m, amb), (11, False))
        # 다른 거래처(구간업체B)로 재계산: 원가 29,459 -> 구간 10% -> *1.10+4200
        r = core.calculate(dict(route="RMB", customer="구간업체B", cost_krw=c, old_fx=1, new_fx=1))
        self.assertEqual(r["margin_pct"], 10); self.assertEqual(r["price_ex"], 36605)
    def test_back_cost_tiered(self):
        c, m, amb = kakao.back_cost("구간업체B", 47800, R)           # 40000*1.09+4200
        self.assertEqual((round(c), m, amb), (40000, 9, False))
        c, m, amb = kakao.back_cost("구간업체B", 24660, R)           # 18600*1.10+4200
        self.assertEqual((round(c), m, amb), (18600, 10, False))
        c, m, amb = kakao.back_cost("구간업체B", 4200 + 54000 * 1.08, R)
        self.assertEqual((round(c), m, amb), (54000, 8, False))
    def test_import_candidates_latest_first(self):
        db = core.connect(":memory:")
        db.row_factory = lambda cur, row: {d[0]: v for d, v in zip(cur.description, row)}
        kakao.import_chat(db, PC, "고정업체A")
        self.assertEqual(kakao.import_chat(db, PC, "고정업체A")["new"], 0)   # 중복 가져오기 방지
        kakao.import_chat(db, MOB, "구간업체B")
        c = kakao.candidates(db, "our001", R)                      # 띄어쓰기/대소문자 무시
        self.assertEqual([x["date"] for x in c], ["2026-11-22", "2026-11-21", "2026-11-19"])
        self.assertTrue(all(x["source"] == "카톡 매출" for x in c))
        self.assertEqual(c[0]["customer"], "구간업체B")
        self.assertEqual(len(kakao.candidates(db, "고객품명A", R)), 3)  # 거래처 품명으로도 같은 상품
        self.assertEqual(kakao.last_vat_pref(db, "구간업체B"), "inc")
    def test_format(self):
        t = kakao.format_quote("고객품명A", "OUR-001", "MODAL/N/W/SILK/CASH(55/30/5/5/5)2/48", "KG", 36900, 43542, "ex", "2026-11-29")
        self.assertEqual(t.split("\n")[3], "KG/ 36,900원 부가세 별도 입니다.")
        self.assertTrue(t.endswith("감사합니다."))
        self.assertEqual(kakao.format_quote("", "A", "", "KG", 36900, 40590, "both", "2026-11-29").split("\n")[1:3],
                         ["KG/ 36,900원 부가세 별도", "40,590원 부가세 포함 입니다."])   # 별도/포함 두 줄

unittest.main()
