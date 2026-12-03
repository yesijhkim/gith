import os, sys, tempfile, shutil, sqlite3
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["DANGA_DATA"] = tempfile.mkdtemp()
shutil.copyfile(os.path.join(HERE, "margin_rules.template.json"), os.path.join(os.environ["DANGA_DATA"], "margin_rules.json"))
sys.path.insert(0, os.path.join(HERE, "tools"))
import unittest, core, sources, make_test_data

TD = tempfile.mkdtemp()
KP, BP = make_test_data.make(TD)
os.environ["KAKAO_DB"], os.environ["BOT_DB"] = KP, BP
R = core.load_rules()


class T(unittest.TestCase):
    def test_read_only(self):
        db = sources.open_ro(KP)
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("DELETE FROM our_replies")
        db.close()
    def test_parse_post(self):
        p = sources.parse_price_post("NEW ABC123 <새로운 업체>\nTEN/N/Lin(83/12/5) 1/28\nRMB : 94원\nKRW : 18,800원")
        self.assertEqual((p["name"], p["is_new"], p["prices"]), ("ABC123", True, [(94.0, 18800.0)]))
        p = sources.parse_price_post("M261127-1\nMOH/W/N(20/47/33) 1/15\nRMB : 255 / 273\nKRW : 51,000 / 54,600")
        self.assertEqual(p["prices"], [(255.0, 51000.0), (273.0, 54600.0)])      # 색별 두 벌
        self.assertEqual(p["comp"], "MOH/W/N(20/47/33) 1/15")
        self.assertIsNone(sources.parse_price_post(""))                          # 글 없는 항목(사진)
    def test_merge_latest_first_with_sources(self):
        r = sources.candidates("abc123", R)
        self.assertEqual([w for w in r["warnings"] if not w.startswith("위챗")], [])   # 위챗 수집 전 경고만 허용
        rows = r["rows"]
        self.assertEqual([x["ts"] for x in rows], sorted([x["ts"] for x in rows], reverse=True))   # 최신 순
        self.assertEqual({x["source"] for x in rows}, {"카톡 매출", "텔레그램 단가방"})             # 출처 구분
        self.assertEqual(rows[0]["source"], "텔레그램 단가방")                                       # 11-27 이 최신
        self.assertNotIn("1,000", " ".join(x["detail"] for x in rows))                             # 매입자료 방(role!=price)은 제외
        tg = [x for x in rows if x["source"] == "텔레그램 단가방"]
        self.assertEqual((tg[0]["cost_krw"], tg[0]["old_fx"]), (18800.0, 200.0))                  # 원화값이 매입원가, 기존환율=원화/위안
    def test_kakao_backcalc_and_name_map(self):
        kk = [x for x in sources.candidates("abc123", R)["rows"] if x["source"] == "카톡 매출"]
        self.assertEqual([x["customer"] for x in kk], ["구간업체B", "고정업체A", "고정업체A"])      # 사종(고객품명X)로 준 것도 같은 상품
        self.assertEqual(kk[0]["margin_used"], 9)                                                  # 47,800 -> 9% 구간 -> 원가 40,000
        self.assertEqual(round(kk[0]["cost_krw"]), 40000)
        self.assertEqual(kk[1]["margin_used"], 11)
        by_saj = sources.candidates("고객품명 X", R)["rows"]                                          # 거래처 품명으로 검색해도 같은 결과
        self.assertEqual(len(by_saj), len(sources.candidates("abc123", R)["rows"]))
    def test_missing_config_does_not_crash(self):
        old = os.environ.pop("BOT_DB")
        try:
            r = sources.candidates("abc123", R)
            self.assertTrue(any("텔레그램" in w for w in r["warnings"]))
            self.assertTrue(r["rows"] and all(x["source"] == "카톡 매출" for x in r["rows"]))      # 한쪽이 없어도 나머지는 동작
        finally:
            os.environ["BOT_DB"] = old
    def test_best_comp_ignores_ocr_garbage(self):
        it = sources.candidates("abc123", R)["item"]
        self.assertEqual((it["comp"], it["from"]), ("W/N(70/30)", "확인값"))          # 확인값 우선
        self.assertIn("CO표oN(100)꽈2", it["others"])                                  # 깨진 값은 따로 표시
        it = sources.candidates("zzz999", R)["item"]
        self.assertEqual(it["comp"], "C/N(60/40)")                                    # 확인값 없으면 정상 모양 중 최다(띄어쓰기 정리)
        self.assertTrue(sources.comp_suspect("CO표oN(100)꽈2"))
        self.assertFalse(sources.comp_suspect("COTTON(100)32/2"))
    def test_vat_assumed_flag(self):
        x = [x for x in sources.candidates("ZZZ999", R)["rows"]][0]
        self.assertTrue(x["vat_assumed"])                                                          # raw 에 표시가 없으면 별도 가정

unittest.main()
