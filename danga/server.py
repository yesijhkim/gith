"""단가 화면 서버. 실행: python3 server.py  -> http://localhost:8765  (표준 라이브러리만 사용)"""
import json, os, sys, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
import core, kakao

HERE = os.path.dirname(os.path.abspath(__file__))
DB = core.connect(os.path.join(HERE, "danga.db"))
core.init_products(DB, os.path.join(HERE, "data", "te_products.csv"))
DB.row_factory = lambda cur, row: {d[0]: v for d, v in zip(cur.description, row)}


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
                return self._send(kakao.candidates(DB, q.get("product", ""), core.load_rules(), fr))
            if u.path == "/api/pref":
                return self._send({"vat_mode": kakao.last_vat_pref(DB, q.get("customer", ""))})
            if u.path == "/api/product_info":
                return self._send(kakao.product_info(DB, q.get("product", "")))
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
            if self.path == "/api/import_kakao":   # 카톡 내보내기 txt 내용 -> 거래처별 과거 매출단가
                rules = core.load_rules()
                return self._send(kakao.import_chat(DB, data["text"], data["customer"].strip(),
                                                    rules.get("kakao_our_senders") or None))
            if self.path == "/api/settings":   # 부가세/운송료/가산계수 기본값 변경
                r = core.load_rules()
                for k in ("RMB", "PUND", "USD_LCL", "USD_FCL"):
                    if k in data.get("vat_default", {}): r["vat_default"][k] = float(data["vat_default"][k])
                for k in ("freight_kg", "usd_uplift"):
                    if data.get(k) not in (None, ""): r[k] = float(data[k])
                json.dump(r, open(core.RULES_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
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
    print(f"http://localhost:{port}")
    HTTPServer(("127.0.0.1", port), H).serve_forever()
