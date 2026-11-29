"""단가 화면 서버. 실행: python3 server.py [포트]  -> http://localhost:8765  (표준 라이브러리만 사용)
DANGA_HOST 로 접속 주소 변경(기본 127.0.0.1=이 컴퓨터만). 로그인 기능이 아직 없으므로 사내망에 열기 전에 반드시 접근 제한을 붙일 것."""
import json, os, sys, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
import core, sources, program_info_py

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
    st = {"공유폴더(데이터)": core.data_dir()}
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


class H(BaseHTTPRequestHandler):
    def _send(self, obj, code=200, ctype="application/json"):
        body = obj.encode() if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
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
                return self._send(sources.candidates(q.get("product", ""), core.load_rules(), fr))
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
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path == "/api/calc":
                return self._send(core.calculate(data))
            if self.path == "/api/save":
                return self._send(core.save_quote(DB, data["p"], data["meta"]))
            if self.path == "/api/settings":   # 부가세/운송료/가산계수 기본값 변경
                r = core.load_rules()
                for k in ("RMB", "PUND", "USD_LCL", "USD_FCL"):
                    if k in data.get("vat_default", {}): r["vat_default"][k] = float(data["vat_default"][k])
                for k in ("freight_kg", "usd_uplift"):
                    if data.get(k) not in (None, ""): r[k] = float(data[k])
                json.dump(r, open(core.rules_path(), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                return self._send({"ok": True})
            if self.path == "/api/fx":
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
