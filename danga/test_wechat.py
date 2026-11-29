import os, tempfile, shutil, sqlite3, sys
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["DANGA_DATA"] = tempfile.mkdtemp()
shutil.copyfile(os.path.join(HERE, "margin_rules.template.json"), os.path.join(os.environ["DANGA_DATA"], "margin_rules.json"))
sys.path.insert(0, os.path.join(HERE, "tools"))
import unittest, core, wechat, sources, make_test_data

KP, BP = make_test_data.make(tempfile.mkdtemp())
os.environ["KAKAO_DB"], os.environ["BOT_DB"] = KP, BP
R = core.load_rules()

# 지어낸 OCR 결과(위챗 화면 캡처를 글자로 읽은 모양)
OCR = """(M.J)시험방3
11月27日 16:04
ABC123 这个多少钱
马姐
ABC123 单价 95元/kg
昨天 10:20
ZZZ999 FCL 12.3美金
16:30
你好
DEF456 报价 USD 11.5 拼柜
"""


class T(unittest.TestCase):
    def test_room_manager(self):
        self.assertEqual(wechat.manager_of_room("(T.W)시험방1"), "TE")
        self.assertEqual(wechat.manager_of_room("(K.T)시험방2"), "DK")
        self.assertEqual(wechat.manager_of_room("(M.J)시험방3"), "JM")
    def test_ocr_time_parsing(self):
        m = wechat.ocr_to_messages(OCR, "2026-11-29T09:00")
        ts = [x["ts"] for x in m]
        self.assertIn("2026-11-27 16:04", ts)
        self.assertIn("2026-11-28 10:20", ts)              # 昨天 = 캡처 전날
        self.assertIn("2026-11-29 16:30", ts)              # 시각만 = 캡처 당일
    def test_extract(self):
        p = wechat.extract_prices("ABC123 单价 95元/kg", {"abc123"})
        self.assertEqual((p[0]["rmb"], p[0]["usd"]), (95.0, None))
        p = wechat.extract_prices("ZZZ999 FCL 12.3美金", {"zzz999"})
        self.assertEqual((p[0]["usd"], p[0]["mode"]), (12.3, "FCL"))
        p = wechat.extract_prices("DEF456 报价 USD 11.5 拼柜", {"def456"})
        self.assertEqual((p[0]["usd"], p[0]["mode"]), (11.5, "LCL"))
        self.assertEqual(wechat.extract_prices("你好 95元", {"abc123"}), [])     # 품명 없는 금액은 무시(상품 확인)
    def test_save_dedupe_and_merge(self):
        db = sqlite3.connect(core.data_path("wechat.db"))
        msgs = wechat.ocr_to_messages(OCR, "2026-11-29T09:00")
        room = "(M.J)시험방3"
        self.assertGreater(wechat.save_messages(db, room, msgs, "ocr"), 0)
        self.assertEqual(wechat.save_messages(db, room, msgs, "ocr"), 0)          # 매시간 다시 읽어도 중복 저장 안 함
        db.close()
        rows = sources.candidates("abc123", R)["rows"]
        wc = [x for x in rows if x["source"] == "위챗"]
        self.assertEqual((wc[0]["rmb"], wc[0]["manager"], wc[0]["date"]), (95.0, "JM", "2026-11-27"))
        self.assertEqual({x["source"] for x in rows}, {"카톡 매출", "텔레그램 단가방", "위챗"})   # 3곳 합쳐 최신 순
        self.assertEqual([x["ts"] for x in rows], sorted([x["ts"] for x in rows], reverse=True))

unittest.main()
