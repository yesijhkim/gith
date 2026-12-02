"""단가 화면 서버. 실행: python3 server.py [포트]  -> http://localhost:8765  (표준 라이브러리만 사용)
DANGA_HOST 로 접속 주소 변경(기본 127.0.0.1=이 컴퓨터만, 시놀로지 도커에서는 0.0.0.0).
로그인 필수(auth.py): 로그인 화면·로그인 API 말고는 모두 로그인해야 열린다. 기본값 설정·계정 관리는 관리자만."""
import json, os, sys, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
import core, sources, program_info_py, auth, quick

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    DB = core.connect(core.data_path("danga.db"))   # 모든 데이터는 공유폴더(AI업무)에 저장
except RuntimeError as e:
    sys.exit(str(e))
if os.path.exists(core.data_path("te_products.csv")):   # 상품-담당자 표도 공유폴더에서 읽는다
    core.init_products(DB, core.data_path("te_products.csv"))
DB.row_factory = lambda cur, row: {d[0]: v for d, v in zip(cur.description, row)}


def program_status():
    """제작 정보 화면 맨 위 '지금 상태' 칸 (요청마다 새로 확인)."""
    st = {"배포 버전": os.environ.get("DANGA_VERSION", "직접 실행(배포기 아님)"), "공유폴더(데이터)": core.data_dir()}
    for name in ("danga.db", "margin_rules.json", "te_products.csv", "wechat.db"):
        st[name] = "있음" if os.path.exists(core.data_path(name)) else "없음"
    for key, label in (("kakao_db", "카톡 수집 DB"), ("bot_db", "텔레그램 DB")):
        try:
            sources.open_ro(sources.setting(key)).close(); st[label] = "연결됨(읽기 전용)"
        except Exception as e:
            st[label] = f"연결 안 됨: {e}"
    r = DB.execute("SELECT COUNT(*) AS n, MAX(created_at) AS last FROM quote_history").fetchone()
    st["저장된 견적"] = f"{r['n']}건 (마지막 {r['last'] or '-'})"
    fx = DB.execute("SELECT currency, rate, effective_from FROM fx_rate f WHERE id=(SELECT id FROM fx_rate g WHERE g.currency=f.currency "
                    "ORDER BY effective_from DESC, id DESC LIMIT 1) ORDER BY currency").fetchall()
    st["현재 환율"] = ", ".join(f"{x['currency']} {x['rate']} ({x['effective_from']}부터)" for x in fx) or "없음"
    return st


PUBLIC = ("/login", "/api/login", "/api/setup")
ADMIN_POST = ("/api/settings", "/api/fx", "/api/users", "/api/users/remove")   # 기본값·환율·계정은 관리자만


class H(BaseHTTPRequestHandler):
    user = None

    def _gate(self, path):
        """로그인 확인. 통과하면 True, 막았으면 응답을 보내고 False."""
        if path in PUBLIC:
            return True
        w = auth.who(self.headers.get("Cookie"))
        if not w:
            if path.startswith("/api/") or path.startswith("/program-info/"):
                self._send({"error": "로그인이 필요합니다", "login": True}, 401)
            else:
                self.send_response(302); self.send_header("Location", "/login"); self.end_headers()
            return False
        self.user = w
        return True

    def _send(self, obj, code=200, ctype="application/json", headers=None):
        body = obj.encode() if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if not self._gate(u.path):
            return
        try:
            if u.path == "/login":
                return self._send(auth.login_page(), ctype="text/html")
            if u.path == "/api/me":
                return self._send({"name": self.user[0], "role": self.user[1]})
            if u.path == "/api/users":
                if self.user[1] != "admin":
                    return self._send({"error": "관리자만 볼 수 있습니다"}, 403)
                return self._send(auth.list_users())
            pi = program_info_py.handle(u.path, HERE, program_status)   # 오른쪽 위 '제작 정보' (모든 프로그램 기본 규정)
            if pi:
                return self._send(pi[0], ctype=pi[1])
            if u.path == "/":
                return self._send(open(os.path.join(HERE, "index.html"), encoding="utf-8").read(), ctype="text/html")
            if u.path == "/api/rules":
                r = core.load_rules()
                custs = list(r["fixed_rate"]) + r["tiered_customers"]
                old = [x["customer"] for x in DB.execute("SELECT DISTINCT customer FROM quote_history")]
                return self._send({"customers": sorted(set(custs + old)), "vat_default": r["vat_default"],
                                   "freight": r["freight_kg"], "uplift": r["usd_uplift"], "managers": r["managers"]})
            if u.path == "/api/candidates":
                fr = float(q["freight"]) if q.get("freight") else None
                c = sources.candidates(q.get("product", ""), core.load_rules(), fr)
                mine = core.find_manager(DB, q.get("product", ""))      # 상품별 담당 칸: 위챗 방 담당 > 상품표 > 찾은 상품
                for r in c["rows"]:
                    r["manager"] = r.get("manager") or core.find_manager(DB, r.get("product")) or mine
                return self._send(c)
            if u.path == "/api/pref":
                return self._send({"vat_mode": sources.last_vat_pref(q.get("customer", ""))})
            if u.path == "/api/manager":
                return self._send({"manager": core.manager_of(DB, q.get("product", ""))})
            if u.path == "/api/settings":
                return self._send(core.load_rules())
            if u.path == "/api/fx":
                cur = q.get("currency")
                if q.get("date"):
                    return self._send({"rate": core.fx_on(DB, cur, q["date"])})
                return self._send(DB.execute("SELECT * FROM fx_rate ORDER BY effective_from DESC, id DESC LIMIT 30").fetchall())
            if u.path == "/api/history":
                w, a = [], []
                for k in ("customer", "product"):
                    if q.get(k): w.append(f"{k} LIKE ?"); a.append(f"%{q[k]}%")
                sql = "SELECT * FROM quote_history" + (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY id DESC LIMIT 200"
                return self._send(DB.execute(sql, a).fetchall())
            self._send({"error": "not found"}, 404)
        except Exception as e:
            self._send({"error": str(e)}, 400)

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._gate(path):
            return
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            ip = self.client_address[0]
            if path == "/api/setup":                       # 계정이 하나도 없을 때만: 첫 관리자 만들기
                if auth.has_users():
                    return self._send({"error": "이미 설정되었습니다. 로그인하세요."}, 403)
                auth.add_user(data.get("name"), data.get("password"), "admin")
                return self._send({"ok": True}, headers={"Set-Cookie": auth.cookie(auth.login(data["name"], data["password"], ip))})
            if path == "/api/login":
                try:
                    tok = auth.login(data.get("name"), data.get("password"), ip)
                except PermissionError as e:
                    return self._send({"error": str(e)}, 401)
                return self._send({"ok": True}, headers={"Set-Cookie": auth.cookie(tok)})
            if path == "/api/logout":
                auth.logout(self.user[2])
                return self._send({"ok": True}, headers={"Set-Cookie": auth.COOKIE + "=; Path=/; Max-Age=0"})
            if path in ADMIN_POST and self.user[1] != "admin":
                return self._send({"error": "관리자만 할 수 있습니다"}, 403)
            if path == "/api/users":
                auth.add_user(data.get("name"), data.get("password"), data.get("role", "staff"))
                return self._send({"ok": True})
            if path == "/api/users/remove":
                auth.remove_user(data.get("name"))
                return self._send({"ok": True})
            if path == "/api/calc":
                return self._send(core.calculate(data))
            if path == "/api/quick":                       # 맨 아래 '단가 계산하기' 칸
                res = quick.run(data)
                for r in res["rows"]:
                    r["manager"] = core.find_manager(DB, r.get("name"))     # 품목마다 담당자(상품표)
                return self._send(res)
            if path == "/api/manager":                     # 품목 담당자 지정(상품표에 기억)
                if not (data.get("product") or "").strip():
                    return self._send({"error": "품명이 없습니다"}, 400)
                codes = [m["code"] for m in core.load_rules()["managers"]]
                if data.get("manager") not in codes:
                    return self._send({"error": "담당자를 고르세요"}, 400)
                core.set_manager(DB, data["product"], data["manager"])
                return self._send({"ok": True})
            if path == "/api/save":
                data["meta"]["note"] = ((data["meta"].get("note") or "") + f" [작성:{self.user[0]}]").strip()
                return self._send(core.save_quote(DB, data["p"], data["meta"]))
            if path == "/api/settings":   # 부가세/운송료/가산계수 기본값 변경
                r = core.load_rules()
                for k in ("RMB", "PUND", "USD_LCL", "USD_FCL"):
                    if k in data.get("vat_default", {}): r["vat_default"][k] = float(data["vat_default"][k])
                for k in ("freight_kg", "usd_uplift"):
                    if data.get(k) not in (None, ""): r[k] = float(data[k])
                json.dump(r, open(core.rules_path(), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                return self._send({"ok": True})
            if path == "/api/fx":
                core.set_fx(DB, data["currency"], float(data["rate"]),
                            data.get("date") or datetime.date.today().isoformat(), data.get("note", ""))
                return self._send({"ok": True})
            self._send({"error": "not found"}, 404)
        except Exception as e:
            self._send({"error": str(e)}, 400)

    def log_message(self, *a): pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"데이터 폴더: {core.data_dir()}\nhttp://localhost:{port}")
    HTTPServer((os.environ.get("DANGA_HOST", "127.0.0.1"), port), H).serve_forever()
