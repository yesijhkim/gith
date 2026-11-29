"""제작 정보(오른쪽 위 링크) 시험: 주소 4개가 나오고, PROGRAM_INFO.md 를 고치면 바로 반영되며, 상태 오류에도 화면이 열린다."""
import json, os, shutil, tempfile, unittest
import program_info_py

HERE = os.path.dirname(os.path.abspath(__file__))


class T(unittest.TestCase):
    def test_routes(self):
        page, ct = program_info_py.handle("/program-info", HERE)
        self.assertEqual(ct, "text/html"); self.assertIn('id="pi-root"', page)
        md, _ = program_info_py.handle("/program-info.md", HERE)
        for sec in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7.", "## 8."):
            self.assertIn(sec, md)                       # 규정의 8개 절이 모두 있어야 함
        js, ct = program_info_py.handle("/program-info.js", HERE)
        self.assertEqual(ct, "application/javascript"); self.assertIn("pi-slot", js)
        self.assertIsNone(program_info_py.handle("/other", HERE))

    def test_md_live_and_status_error(self):
        d = tempfile.mkdtemp()
        try:
            shutil.copy(os.path.join(HERE, "program_info.js"), d)
            with open(os.path.join(d, "PROGRAM_INFO.md"), "w", encoding="utf-8") as f: f.write("# A")
            self.assertEqual(program_info_py.handle("/program-info.md", d)[0], "# A")
            with open(os.path.join(d, "PROGRAM_INFO.md"), "w", encoding="utf-8") as f: f.write("# B")
            self.assertEqual(program_info_py.handle("/program-info.md", d)[0], "# B")   # 고치면 바로 반영
            def bad(): raise RuntimeError("시험 오류")
            s = json.loads(program_info_py.handle("/program-info/status", d, bad)[0])
            self.assertIn("상태 확인 오류", s)
        finally:
            shutil.rmtree(d)

    def test_no_internal_secrets_in_info(self):
        md = open(os.path.join(HERE, "PROGRAM_INFO.md"), encoding="utf-8").read()
        for bad in ("172.30.", "\\\\\\\\", "G:\\\\", "password", "token="):
            self.assertNotIn(bad, md)                    # 공개 저장소: 내부 경로·비밀 금지


if __name__ == "__main__":
    unittest.main()
