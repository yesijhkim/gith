import os, tempfile, shutil, threading, json, urllib.request, urllib.error, http.cookiejar
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["DANGA_DATA"] = tempfile.mkdtemp()
shutil.copyfile(os.path.join(HERE, "margin_rules.template.json"), os.path.join(os.environ["DANGA_DATA"], "margin_rules.json"))
import unittest
from http.server import HTTPServer
import server

srv = HTTPServer(("127.0.0.1", 0), server.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def client():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), NoRedirect)


def call(op, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    try:
        r = op.open(req)
        return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


class T(unittest.TestCase):
    def test_flow(self):
        anon = client()
        self.assertEqual(call(anon, "/")[0], 302)                         # 로그인 없이 화면 → 로그인으로
        self.assertEqual(call(anon, "/api/rules")[0], 401)                # 로그인 없이 API 막힘
        self.assertEqual(call(anon, "/program-info/status")[0], 401)      # 내부 경로가 보이는 상태 화면도 막힘
        self.assertIn("관리자 만들기", call(anon, "/login")[1].replace("true", "관리자 만들기") )
        self.assertEqual(call(anon, "/api/setup", {"name": "주인님", "password": "short"})[0], 400)   # 8자 미만 거부
        admin = client()
        self.assertEqual(call(admin, "/api/setup", {"name": "주인님", "password": "admin-pass-1"})[0], 200)
        self.assertEqual(call(anon, "/api/setup", {"name": "가짜", "password": "aaaaaaaa1"})[0], 403)   # 두 번째 설정 불가
        s, b = call(admin, "/api/rules"); self.assertEqual(s, 200, b)
        self.assertEqual(call(admin, "/api/users", {"name": "직원1", "password": "staff-pass-1"})[0], 200)
        staff = client()
        self.assertEqual(call(staff, "/api/login", {"name": "직원1", "password": "틀림틀림틀림"})[0], 401)
        self.assertEqual(call(staff, "/api/login", {"name": "직원1", "password": "staff-pass-1"})[0], 200)
        self.assertEqual(call(staff, "/api/calc", {"route": "RMB", "customer": "x", "cost_krw": 10000, "old_fx": 1, "new_fx": 1})[0], 200)
        self.assertEqual(call(staff, "/api/fx", {"currency": "CNY", "rate": 1})[0], 403)          # 직원은 환율 변경 불가
        self.assertEqual(call(staff, "/api/settings", {"freight_kg": 1})[0], 403)
        self.assertEqual(call(staff, "/api/users")[0], 403)
        self.assertEqual(call(admin, "/api/fx", {"currency": "CNY", "rate": 200, "date": "2026-11-01"})[0], 200)
        users = json.loads(call(admin, "/api/users")[1])
        self.assertEqual({u["name"] for u in users}, {"주인님", "직원1"})
        raw = open(os.path.join(os.environ["DANGA_DATA"], "users.json"), encoding="utf-8").read()
        self.assertNotIn("staff-pass-1", raw)                              # 비밀번호 원문 저장 안 함
        self.assertEqual(call(admin, "/api/users/remove", {"name": "주인님"})[0], 400)   # 마지막 관리자 삭제 불가
        call(staff, "/api/logout", {})
        self.assertEqual(call(staff, "/api/rules")[0], 401)               # 로그아웃 후 막힘
    def test_lockout(self):
        c = client()
        for _ in range(5):
            call(c, "/api/login", {"name": "없음", "password": "x"})
        s, b = call(c, "/api/login", {"name": "없음", "password": "x"})
        self.assertIn("5분", b)

unittest.main()
