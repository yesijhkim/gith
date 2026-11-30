"""시놀로지 자동 배포(deploy/run_nas.py) 시험: GitHub 대신 이 저장소의 압축본을 흉내 낸다."""
import io, os, sys, tempfile, zipfile, subprocess, time, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "deploy"))
os.environ.update(PORT="0", BUNDLED=tempfile.mkdtemp(), DANGA_REPO="o/r", DANGA_BRANCH="b", DANGA_DATA=tempfile.mkdtemp(), RELEASES=tempfile.mkdtemp())
import run_nas


def fake_zip(extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in ("server.py", "core.py"):
            z.write(os.path.join(HERE, f), f"o-r-abc/danga/{f}")
        z.writestr("o-r-abc/README.md", "다른 폴더는 무시")
        for name, body in (extra or {}).items():
            z.writestr(f"o-r-abc/danga/{name}", body)
    return buf.getvalue()


class T(unittest.TestCase):
    def setUp(self):
        self.started = []
        run_nas.start = lambda d, sha: self.started.append(sha) or type("P", (), {"poll": lambda s: None, "terminate": lambda s: None, "wait": lambda s, timeout=0: 0})()
    def test_update_only_when_tests_pass(self):
        sha1, sha2 = "a" * 40, "b" * 40
        zips = {sha1: fake_zip({"test_ok.py": "print('ok')"}), sha2: fake_zip({"test_bad.py": "raise SystemExit(1)"})}
        cur = {"sha": sha1}
        run_nas.latest_sha = lambda: cur["sha"]
        run_nas._get = lambda url, accept=None: zips[url.rsplit("/", 1)[1]]
        st = run_nas.step({})
        self.assertEqual((st["sha"], self.started), (sha1, [sha1]))                     # 통과 → 교체·시작
        self.assertTrue(os.path.exists(os.path.join(st["dir"], "server.py")))
        self.assertFalse(os.path.exists(os.path.join(st["dir"], "README.md")))           # danga 폴더만 풀림
        cur["sha"] = sha2
        st = run_nas.step(st)
        self.assertEqual((st["sha"], st["failed"], self.started), (sha1, sha2, [sha1]))  # 테스트 실패 → 기존 유지
        run_nas.fetch = lambda sha: self.fail("실패한 커밋을 다시 받으면 안 됨")
        run_nas.step(st)
    def test_github_down_keeps_running(self):
        def boom(): raise OSError("네트워크 없음")
        run_nas.latest_sha = boom
        st = run_nas.step({"sha": "c" * 40, "dir": "/x"})
        self.assertEqual(st["sha"], "c" * 40)
        self.assertIn("GitHub 에서 코드를 받지 못함", open(os.path.join(os.environ["DANGA_DATA"], "deploy.log"), encoding="utf-8").read())

unittest.main()
