# -*- coding: utf-8 -*-
"""개인 가계부 웹 서버.

웹사이트는 (1) 은행·카드 거래내역을 받는 창구, (2) 엑셀(개인 월간표)에 저장된 데이터를 그래프·표로 보여 주는 화면.
데이터는 모두 엑셀에 저장된다 (store.py).

실행:  python server.py            (설치하면 '가계부 실행' 바로가기가 이것을 실행)
       python server.py --reset-auth   (비밀번호·OTP 초기화 — 이 PC에서만)
"""
import json
import logging
import os
import sys
import threading
import traceback
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analysis as A  # noqa: E402
import auth  # noqa: E402
import classify as C  # noqa: E402
import config  # noqa: E402
import match as MT  # noqa: E402
import parsers as P  # noqa: E402
import store as S  # noqa: E402
import suggest as SG  # noqa: E402
import winprobe as WP  # noqa: E402
import updater as UP  # noqa: E402

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
MAX_BODY = 40 * 1024 * 1024
STORE = S.Store()
log = logging.getLogger("gagyebu")

MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json; charset=utf-8"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def setup_logging():
    log.setLevel(logging.INFO)
    if not log.handlers:
        h = RotatingFileHandler(os.path.join(config.data_dir(), "server.log"), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(h)


# ───────────────────────── 화면용 데이터 ─────────────────────────
def row_json(t):
    return dict(id=t["ID"], 일시=t["일시"].strftime("%Y-%m-%d %H:%M"), 월=t["월"], 출처=t["출처"], 내용=t["내용"],
                거래구분=t.get("거래구분", ""), 메모=t.get("메모", ""), 출금=t["출금"], 입금=t["입금"], 잔액=t.get("잔액"),
                구분=t["구분"], 계정=t["계정"], 대분류=t.get("대분류", ""), 고정변동=t.get("고정변동", ""), 근거=t["근거"],
                추정=t.get("추정", ""), 확인상태=t.get("확인상태", ""), 내메모=t.get("내메모", ""),
                지정=bool(t.get("지정구분")), 원본파일=t.get("원본파일", ""), 지출=A.spend_amount(t),
                카드=C.is_card_txn(t), 직접=t["ID"].startswith("M"),
                맞춤=t.get("_맞춤"), 내역없음=t.get("_내역없음"), 미결제=t.get("_미결제"), 묶음=t.get("_묶음", ""))


PAY_NAMES = ["쿠팡페이", "네이버페이", "카카오페이", "토스페이", "스마일페이", "온누리상품권"]


def matches_json():
    st = STORE.state()
    by_id = {t["ID"]: t for t in st["txns"]}
    out = []
    for m in st.get("matches", []):
        funds = []
        for i in m["fund_ids"]:
            t = by_id.get(i)
            if t:
                funds.append(dict(row_json(t), 맞춘내역=MT.describe_links(t, by_id, 12),
                                  links=[[uid, amt] for uid, amt in t.get("_맞춘내역", [])]))
        open_use = sorted((t for t in st["txns"] if t.get("_묶음") == m["키"] and t.get("_미결제")), key=lambda t: t["일시"])
        how = A.HOW["카드대금"] if m["종류"] == "카드" else A.pay_how(m["이름"])
        out.append(dict({k: v for k, v in m.items() if k != "fund_ids"}, funds=funds,
                        open_use=[row_json(t) for t in open_use], how=how))
    wallets = PAY_NAMES + [m["이름"] for m in st.get("matches", []) if m["종류"] == "페이" and m["이름"] not in PAY_NAMES]
    dc = A.double_check(st["txns"], st.get("matches", []))
    return dict(groups=out, wallets=wallets, pay_how={w: A.pay_how(w) for w in wallets},
                double=dict(cards=dc["cards"], suspects=[row_json(t) for t in dc["suspects"]]))


def overview(month=None, year=None):
    st = STORE.state()
    s = st["settings"]
    txns = st["txns"]
    months = A.by_month(txns)
    keys = sorted(months)
    if not keys:
        return dict(empty=True, status=status_json())
    if month not in months:
        month = keys[-1]
    year = int(year or month[:4])
    period = C.period_of(month, st["starts"], s)
    mt = months.get(month, [])
    summ, accts, groups = A.summarize(mt)
    pk = A._shift_month(month, -1)
    prev = A.summarize(months[pk]) if pk in months else None
    ly = A._shift_month(month, -12)
    last_year = A.summarize(months[ly])[0] if ly in months else None
    rows = A.year_rows(months, year)
    open_leaks = [x for x in st["leaks"] if not x["확인완료"]]
    budget = int(s.get("monthly_budget") or 0)
    today = datetime.now()
    pace = None
    if budget:
        days = (period[1] - period[0]).days + 1
        done = max(0, min(days, (today - period[0]).days + 1)) if period[0] <= today else days
        pace = dict(예산=budget, 사용=summ.get("지출", 0), 남음=budget - summ.get("지출", 0), 일수=days, 지난일=done,
                    적정사용=int(budget * done / days) if days else 0)
    flow = A.balance_flow(mt, period[0], min(period[1], max(t["일시"] for t in mt)) if mt else period[1])
    return dict(
        empty=False, month=month, year=year, months=[dict(key=k, n=len(months[k])) for k in keys],
        years=sorted({int(k[:4]) for k in keys}), period=[period[0].strftime("%Y-%m-%d"), period[1].strftime("%Y-%m-%d")],
        summary=summ, accounts=accts, groups=groups, prev=(prev[0] if prev else None),
        prev_accounts=(prev[1] if prev else None), last_year=last_year, year_rows=rows,
        leaks_open=len(open_leaks), leaks_high=sum(1 for x in open_leaks if x["중요도"] == "높음"),
        leaks_top=open_leaks[:5], subs=st["subs"][:12], pace=pace, flow=flow,
        basis=s.get("month_basis", "급여"), status=status_json())


CAUSE = dict(result=None, running=False)
SERVER = [None]   # 지금 돌고 있는 서버 (다시 켤 때 닫음)
_cause_lock = threading.Lock()


def recent_save_errors(n=15):
    p = os.path.join(config.data_dir(), "server.log")
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-3000:]
    except OSError:
        return []
    return [x.rstrip() for x in lines if "저장 못함" in x or "저장 시험" in x][-n:]


def find_cause():
    """저장이 막힌 진짜 원인 찾기 (윈도우). 결과는 CAUSE 와 바탕화면 '가계부_저장원인.txt'"""
    out = config.output_dir()
    if not out:
        return None
    if not _cause_lock.acquire(blocking=False):
        return CAUSE["result"]
    CAUSE["running"] = True
    try:
        folder = out if os.path.isdir(out) else os.path.dirname(out)
        r = WP.diagnose(folder, recent_save_errors())
        res = {k: r[k] for k in ("제목", "설명", "해결", "확실함", "파일")}
        res["시각"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        CAUSE["result"] = res
        log.info("저장 원인 찾기: %s (%s) — %s / 보고서 %s", res["제목"], res["확실함"], res["설명"], res["파일"])
        log.info("저장 원인 보고서\n%s", r["보고서"])
        return res
    except Exception as e:
        log.error("저장 원인 찾기 실패: %s\n%s", e, traceback.format_exc())
        return None
    finally:
        CAUSE["running"] = False
        _cause_lock.release()


def status_json():
    try:
        out = config.output_dir()
    except Exception:
        out = ""
    return dict(pending=STORE.pending_reason, last_saved=STORE.last_saved, output_dir=out, version=config.version(),
                folder_set=bool(out), login=auth.login_enabled(),
                cause=CAUSE["result"] if STORE.pending_reason else None, cause_running=CAUSE["running"])


SUGGEST_KINDS = ("모르는 입금", "모르는 결제", "모르는 출금", "추정 분류")


def leaks_json():
    st = STORE.state()
    by_id = {t["ID"]: t for t in st["txns"]}
    sg = SG.Suggester(st["txns"], st["dictionary"])
    out = []
    for it in st["leaks"]:
        d = dict(it)
        ts = [by_id[i] for i in it["ids"] if i in by_id]
        d["rows"] = [row_json(t) for t in ts]
        if ts and it["종류"] in SUGGEST_KINDS:
            t = ts[0]
            d["추천"] = sg.suggest(t)
            if not A.PERSON_RE.match(t["내용"]):
                d["링크"] = SG.links(t["내용"])
                d["웹"] = SG.web_info(t["내용"])
        out.append(d)
    return out


def unknown_names():
    """웹에서 찾아볼 이름 (모르는 결제·출금 중 사람 이름이 아닌 것)"""
    seen, out = set(), []
    for it in STORE.state()["leaks"]:
        if it["종류"] in ("모르는 결제", "모르는 출금", "추정 분류") and not A.PERSON_RE.match(it["제목"]):
            c = SG.core_name(it["제목"])
            if c and c not in seen:
                seen.add(c)
                out.append(it["제목"])
    return out


def accounts_list():
    st = STORE.state()
    names = set(C.ACCOUNTS)
    names |= {t["계정"] for t in st["txns"] if t["계정"] and t["계정"] != "미분류"}
    names |= {e.get("계정") for e in st["dictionary"] if e.get("계정")}
    return sorted(n for n in names if n)


# ───────────────────────── HTTP ─────────────────────────
class Handler(BaseHTTPRequestHandler):
    server_version = "gagyebu"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    @property
    def ip(self):
        return self.client_address[0]

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def _json(self, obj, code=200, headers=None):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str), headers=headers)

    def _file(self, name):
        p = os.path.normpath(os.path.join(WEB, name))
        if not p.startswith(os.path.normpath(WEB) + os.sep) or not os.path.isfile(p):
            return self._send(404, "없는 페이지", "text/plain; charset=utf-8")
        with open(p, "rb") as f:
            self._send(200, f.read(), MIME.get(os.path.splitext(p)[1], "application/octet-stream"))

    def _guard(self):
        """IP 제한. 통과하면 True"""
        if not auth.ip_allowed(self.ip):
            log.warning("차단된 주소 접속: %s %s", self.ip, self.path)
            self._send(403, BLOCKED.replace("__IP__", self.ip), "text/html; charset=utf-8")
            return False
        return True

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._guard():
            return
        u = urlparse(self.path)
        path, q = u.path, {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if path in ("/favicon.ico",):
                return self._file("icon.svg")
            if path.startswith("/static/"):
                return self._file(path[len("/static/"):])
            if not auth.login_enabled():
                if path in ("/", "/login"):
                    return self._file("index.html") if path == "/" else self._send(302, "", headers={"Location": "/"})
            elif not auth.is_setup():
                if path == "/":
                    return self._file("setup.html") if auth.is_local(self.ip) else self._send(
                        403, NOT_SETUP, "text/html; charset=utf-8")
                return self._json({"error": "처음 설정이 필요합니다", "setup": True}, 401)
            if path == "/login":
                return self._file("login.html")
            if auth.login_enabled() and not auth.check(self.headers.get("Cookie")):
                if path == "/":
                    return self._send(302, "", headers={"Location": "/login"})
                return self._json({"error": "로그인이 필요합니다", "login": True}, 401)
            if path == "/":
                return self._file("index.html")
            if path == "/api/overview":
                return self._json(overview(q.get("month"), q.get("year")))
            if path == "/api/month":
                st = STORE.state()
                key = q.get("key")
                rows = [row_json(t) for t in sorted(st["txns"], key=lambda t: t["일시"]) if t["월"] == key]
                p = C.period_of(key, st["starts"], st["settings"]) if key else None
                return self._json(dict(rows=rows, period=[p[0].strftime("%Y-%m-%d"), p[1].strftime("%Y-%m-%d")] if p else None))
            if path == "/api/search":
                st = STORE.state()
                words = [w for w in (q.get("q") or "").upper().split() if w]
                res = []
                for t in sorted(st["txns"], key=lambda t: t["일시"], reverse=True):
                    hay = " ".join([t["내용"], t["계정"], t["출처"], t.get("메모", ""), t.get("내메모", ""), t["구분"]]).upper()
                    if all(w in hay for w in words):
                        res.append(row_json(t))
                    if len(res) >= 500:
                        break
                return self._json(dict(rows=res))
            if path == "/api/matches":
                return self._json(matches_json())
            if path == "/api/leaks":
                return self._json(dict(items=leaks_json()))
            if path == "/api/subs":
                return self._json(dict(items=STORE.state()["subs"]))
            if path == "/api/dict":
                st = STORE.state()
                return self._json(dict(entries=[{k: v for k, v in e.items() if not k.startswith("_")} | {"사용": e.get("_사용", 0)}
                                                for e in st["dictionary"]], gus=C.GU_ALL, accounts=accounts_list()))
            if path == "/api/meta":
                return self._json(dict(gus=C.GU_ALL, accounts=accounts_list(), sources=P.SOURCES, status=status_json(), wallets=PAY_NAMES))
            if path == "/api/files":
                return self._json(dict(files=sorted(STORE.state()["files"], key=lambda f: f.get("가져온시각", ""), reverse=True)))
            if path == "/api/settings":
                s = config.public_settings()
                s["ip_rules"] = [d for d, _ in auth.expand_rules(s.get("allowed_ips"))]
                s["your_ip"] = self.ip
                s["is_local"] = auth.is_local(self.ip)
                s["login_setup"] = auth.is_setup()
                port = self.server.server_address[1]
                s["urls"] = [f"http://{ip}:{port}/" for ip in auth.local_ipv4s()]
                s["local_url"] = f"http://127.0.0.1:{port}/"
                return self._json(s)
            if path == "/api/update/check":
                return self._json(UP.check())
            if path == "/api/backups":
                return self._json(dict(backups=STORE.backups()))
            if path == "/api/download":
                year = int(q.get("year") or 0)
                p = os.path.join(config.output_dir(), f"개인월간표_{year}.xlsx")
                if not os.path.exists(p):
                    return self._json({"error": "파일이 없습니다"}, 404)
                with open(p, "rb") as f:
                    from urllib.parse import quote
                    return self._send(200, f.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                      {"Content-Disposition": f"attachment; filename=\"gagyebu_{year}.xlsx\"; filename*=UTF-8''{quote(os.path.basename(p))}"})
            return self._send(404, "없는 페이지", "text/plain; charset=utf-8")
        except S.StoreError as e:
            return self._json({"error": str(e), "kind": e.kind, "backups": e.backups}, 503)
        except Exception as e:
            log.error("GET %s 오류: %s\n%s", path, e, traceback.format_exc())
            return self._json({"error": f"처리 중 오류: {e}"}, 500)

    def do_POST(self):
        if not self._guard():
            return
        path = urlparse(self.path).path
        # 다른 사이트에서 몰래 보내는 요청 차단: 이 화면만 붙이는 머리글 + 같은 출처 확인
        if self.headers.get("X-App") != "1":
            return self._json({"error": "forbidden"}, 403)
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return self._json({"error": "forbidden origin"}, 403)
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._json({"error": "파일이 너무 큽니다 (40MB까지)"}, 413)
        body = self.rfile.read(n) if n else b""
        try:
            if path == "/api/pick_folder":
                if not auth.is_local(self.ip) or (auth.login_enabled() and auth.is_setup()
                                                  and not auth.check(self.headers.get("Cookie"))):
                    return self._json({"error": "폴더 고르기는 가계부가 설치된 PC에서만 됩니다"}, 403)
                return self._json(pick_folder())
            if path == "/api/setup/begin":
                if auth.is_setup():
                    return self._json({"error": "이미 설정되어 있습니다"}, 400)
                if not auth.is_local(self.ip):
                    return self._json({"error": "처음 설정은 가계부를 설치한 이 PC에서만 할 수 있습니다"}, 403)
                return self._json(auth.setup_begin())
            if path == "/api/setup/finish":
                if not auth.is_local(self.ip):
                    return self._json({"error": "처음 설정은 이 PC에서만 할 수 있습니다"}, 403)
                d = json.loads(body or b"{}")
                # 폴더부터 확인 (문제가 있으면 비밀번호·OTP도 저장하지 않음 → 고쳐서 다시 누르면 됨)
                folder = (d.get("folder") or "").strip().strip('"')
                out = ""
                if folder:
                    out = check_folder(folder, config.load().get("output_folder_name") or "개인 월간표")
                    d["folder"] = folder
                try:
                    auth.setup_finish(d.get("password"), d.get("password2"), d.get("code"))
                except Exception as e:
                    log.info("처음 설정 실패: %s", e)
                    raise
                self._save_settings({k: d[k] for k in ("folder", "owner", "salary") if k in d})
                tok = auth.start_session(d.get("code"))
                log.info("처음 설정 완료 (저장 위치: %s)", out or "아직 없음")
                return self._json({"ok": True, "logged_in": True, "output": out}, headers={"Set-Cookie": auth.cookie(tok)})
            if path == "/api/login":
                d = json.loads(body or b"{}")
                tok = auth.login(d.get("password"), d.get("code"), self.ip)
                log.info("로그인 성공: %s", self.ip)
                return self._json({"ok": True}, headers={"Set-Cookie": auth.cookie(tok)})
            tok = auth.check(self.headers.get("Cookie")) or ("" if auth.login_enabled() else "로그인 꺼짐")
            if not tok:
                return self._json({"error": "로그인이 필요합니다", "login": True}, 401)
            if path == "/api/logout":
                auth.logout(tok)
                return self._json({"ok": True}, headers={"Set-Cookie": auth.cookie("", 0)})
            if path == "/api/upload":
                name = os.path.basename(unquote(self.headers.get("X-Filename", "")))
                pw = unquote(self.headers.get("X-Password", "")) or None
                src = unquote(self.headers.get("X-Source", "")) or "자동"
                if not name.lower().endswith((".xls", ".xlsx", ".csv", ".txt", ".htm", ".html")):
                    return self._json({"error": f"{name}: 엑셀(.xls/.xlsx) 또는 CSV 파일만 넣을 수 있습니다"})
                try:
                    r = STORE.import_file(name, body, pw, src)
                except P.NeedPassword as e:
                    return self._json({"need_password": True, "msg": str(e)})
                except P.NotBankFile as e:
                    return self._json({"error": f"{name}: {e}"})
                self._keep_original(name, body, r)
                log.info("가져오기 %s: %s", name, {k: v for k, v in r.items() if k != "locked"})
                return self._json(dict(ok=True, **r))
            if path in ("/api/update/apply", "/api/update/upload"):
                if not auth.is_local(self.ip):
                    return self._json({"error": "업데이트는 가계부가 설치된 PC에서만 할 수 있습니다"}, 403)
                try:
                    r = UP.update_from_github() if path == "/api/update/apply" else UP.apply_zip(body)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                except Exception as e:
                    log.error("업데이트 실패: %s\n%s", e, traceback.format_exc())
                    return self._json({"error": f"업데이트하지 못했습니다(지금 버전 그대로): {e}"}, 500)
                log.info("업데이트 %s → %s, 다시 켭니다", r["old"], r["new"])
                self._json(dict(ok=True, restart=SERVER[0] is not None, **r))
                if SERVER[0] is not None:
                    UP.restart_soon(SERVER[0])
                return
            d = json.loads(body or b"{}")
            if path == "/api/classify":
                r = STORE.set_account(d.get("ids") or [], d.get("구분"), (d.get("계정") or "").strip(), d.get("scope", "all"), d.get("memo"))
                return self._json(dict(ok=True, **r))
            if path == "/api/leaks_ack_decided":
                # 새는 돈 점검: 계정이 정해진 항목 모두 '확인완료' (dry=True 면 몇 개인지만)
                st = STORE.state()
                xs = A.decided_open_items(st["leaks"], st["txns"])
                kinds = {}
                for x in xs:
                    kinds[x["종류"]] = kinds.get(x["종류"], 0) + 1
                if d.get("dry") or not xs:
                    return self._json(dict(ok=True, count=len(xs), kinds=kinds))
                ids = sorted({i for x in xs for i in x["ids"]})
                r = STORE.set_status(ids, "확인완료")
                log.info("새는 돈: 계정 정해진 항목 %d개(거래 %d건) 모두 확인완료", len(xs), len(ids))
                return self._json(dict(ok=True, count=len(xs), kinds=kinds, **r))
            if path == "/api/status":
                return self._json(dict(ok=True, **STORE.set_status(d.get("ids") or [], d.get("status") or "")))
            if path == "/api/lookup":
                names = d.get("names") or unknown_names()
                r = SG.web_lookup(names, config.load())
                log.info("웹 업종 찾기: %s", r)
                return self._json(dict(ok=True, **r))
            if path == "/api/manual":
                dt = P.parse_dt(d.get("date"))
                amt = abs(P.num(d.get("amount")))
                if not dt or not amt or not (d.get("desc") or "").strip():
                    return self._json({"error": "날짜·내용·금액을 넣어 주세요"})
                gu = d.get("구분") or ""
                if gu and gu not in C.GU_ALL:
                    return self._json({"error": "구분이 올바르지 않습니다"})
                r = STORE.add_manual(dt, d["desc"], amt, "입금" if d.get("direction") == "입금" else "출금", gu,
                                     (d.get("계정") or "").strip(), (d.get("memo") or "").strip(), (d.get("source") or "").strip())
                return self._json(dict(ok=True, **r))
            if path == "/api/paste_parse":
                rows, skipped = P.parse_paste(d.get("text") or "", int(d.get("year") or 0) or None)
                return self._json(dict(rows=[dict(date=r["일시"].strftime("%Y-%m-%d"), desc=r["내용"], amount=r["금액"]) for r in rows],
                                       skipped=skipped))
            if path == "/api/pay_add":
                src = (d.get("source") or "").strip()
                if not src or src.endswith("카드") or src in ("수기", "현금"):
                    return self._json({"error": "어느 페이의 사용내역인지 골라 주세요"})
                rows = []
                for r in d.get("rows") or []:
                    dt = P.parse_dt(r.get("date"))
                    amt = P.num(r.get("amount"))
                    desc = (r.get("desc") or "").strip()
                    if dt and amt and desc:
                        rows.append(dict(일시=dt, 내용=desc, 금액=amt, 계정=(r.get("계정") or "").strip()))
                if not rows:
                    return self._json({"error": "넣을 내역이 없습니다 (날짜·내용·금액 확인)"})
                return self._json(dict(ok=True, **STORE.add_many(rows, src)))
            if path == "/api/delete":
                ids = [i for i in d.get("ids") or [] if str(i).startswith("M")]  # 은행 자료는 지우지 않음(다시 들어옴)
                if not ids:
                    return self._json({"error": "직접 입력한 거래만 지울 수 있습니다"})
                return self._json(dict(ok=True, **STORE.delete_txns(ids)))
            if path == "/api/dict":
                return self._json(dict(ok=True, **STORE.dict_save(d.get("entries") or [])))
            if path == "/api/settings":
                self._save_settings(d)
                if set(d) <= {"kakao_rest_key"}:
                    return self._json({"ok": True, "has_kakao_key": bool(d.get("kakao_rest_key"))})
                if set(d) <= {"login_enabled"}:
                    log.info("로그인 %s (%s) — 연결 범위를 바꾸려고 다시 켭니다", "켬" if d.get("login_enabled") else "끔", self.ip)
                    restart = SERVER[0] is not None and not os.environ.get("GAGYEBU_BIND")
                    self._json({"ok": True, "login": auth.login_enabled(), "setup": auth.is_setup(), "restart": restart})
                    if restart:
                        UP.restart_soon(SERVER[0])
                    return
                r = STORE.rebuild() if config.output_dir() else dict(saved=False, reason="저장 폴더를 정해 주세요")
                return self._json(dict(ok=True, **r))
            if path == "/api/password":
                auth.change_password(d.get("old"), d.get("new"), d.get("new2"), d.get("code"))
                return self._json({"ok": True})
            if path == "/api/migrate":
                r = STORE.migrate_old((d.get("store") or "").encode("utf-8") or None, d.get("rules") or None)
                return self._json(dict(ok=True, **r))
            if path == "/api/flush":
                return self._json(dict(ok=True, **STORE.flush()))
            if path == "/api/save_test":
                out = config.output_dir()
                if not out:
                    return self._json({"error": "저장 폴더가 정해지지 않았습니다 — 위에서 일계표 폴더를 고르세요"}, 400)
                lines = []
                if not os.path.isdir(os.path.dirname(out)):
                    lines.append(f"✗ 일계표 폴더에 연결할 수 없습니다: {os.path.dirname(out)} (네트워크 드라이브라면 탐색기에서 먼저 열어 주세요)")
                else:
                    try:
                        os.makedirs(out, exist_ok=True)
                    except OSError as e:
                        lines.append(f"✗ '개인 월간표' 폴더를 만들 수 없습니다: {e}")
                    res = S.diagnose_folder(out if os.path.isdir(out) else os.path.dirname(out))
                    lines += [("✓ " if ok else "✗ ") + n + ("" if ok else f" — {err}") for n, ok, err in res]
                    lines.append("→ " + S.folder_verdict(res))
                r = STORE.flush()
                lines.append("✓ 가계부 엑셀을 일계표 폴더에 저장했습니다" if r.get("saved") else f"✗ 아직 저장 대기: {r.get('reason')}")
                log.info("저장 시험 (%s): %s", out, " | ".join(lines))
                cause = None
                if any(x.startswith("✗") for x in lines):
                    cause = find_cause()
                return self._json(dict(ok=True, lines=lines, saved=r.get("saved"), cause=cause))
            if path == "/api/save_cause":
                return self._json(dict(ok=True, cause=find_cause()))
            if path == "/api/discard_pending":
                STORE.discard_pending()
                return self._json({"ok": True})
            if path == "/api/restore":
                STORE.restore_backup(d.get("name") or "")
                return self._json({"ok": True})
            if path == "/api/open":
                if not auth.is_local(self.ip):
                    return self._json({"error": "폴더 열기는 가계부가 설치된 PC에서만 됩니다"})
                target = config.output_dir()
                if d.get("what") == "excel":
                    name = f"개인월간표_{int(d.get('year') or datetime.now().year)}.xlsx"
                    target = os.path.join(target, name)
                    local = os.path.join(STORE.local_dir(), name)
                    if STORE.pending_reason and os.path.exists(local):
                        target = local   # 일계표 폴더에 못 쓴 동안은 이 PC 보관본(최신)을 엶
                if not os.path.exists(target):
                    return self._json({"error": "아직 파일이 없습니다"})
                if hasattr(os, "startfile"):
                    os.startfile(target)  # noqa — 윈도우
                return self._json({"ok": True})
            return self._json({"error": "없는 기능"}, 404)
        except (PermissionError, ValueError) as e:
            return self._json({"error": str(e)}, 400 if isinstance(e, ValueError) else 403)
        except S.StoreError as e:
            return self._json({"error": str(e), "kind": e.kind, "backups": e.backups}, 503)
        except Exception as e:
            log.error("POST %s 오류: %s\n%s", path, e, traceback.format_exc())
            return self._json({"error": f"처리 중 오류: {e}"}, 500)

    def _save_settings(self, d):
        s = config.load()
        lst = lambda v: [x.strip() for x in (v if isinstance(v, list) else str(v or "").replace("\n", ",").split(",")) if x.strip()]
        if "folder" in d:
            f = (d.get("folder") or "").strip().strip('"')
            if f:
                check_folder(f, s.get("output_folder_name") or "개인 월간표")
            s["ledger_root"] = f
        if "owner" in d:
            s["owner_name"] = (d.get("owner") or "").strip()
        if "salary" in d:
            s["salary_keywords"] = lst(d.get("salary"))
        if "stock" in d:
            s["stock_keywords"] = lst(d.get("stock"))
        if "own" in d:
            s["own_account_keywords"] = lst(d.get("own"))
        if "basis" in d and d["basis"] in ("급여", "달력"):
            s["month_basis"] = d["basis"]
        if "salary_day" in d:
            s["salary_day"] = max(1, min(28, int(d.get("salary_day") or 10)))
        if "salary_min" in d:
            s["salary_min"] = max(0, P.num(d.get("salary_min")))
        if "budget" in d:
            s["monthly_budget"] = max(0, P.num(d.get("budget")))
        if "kakao_rest_key" in d:
            s["kakao_rest_key"] = (d.get("kakao_rest_key") or "").strip()
        if "login_enabled" in d:
            if not auth.is_local(self.ip):
                raise ValueError("로그인 켜기·끄기는 가계부가 설치된 PC에서만 할 수 있습니다")
            s["login_enabled"] = bool(d.get("login_enabled"))
        if "ips" in d:
            ips = lst(d.get("ips"))
            if not auth.is_local(self.ip):
                # 다른 기기에서 바꿀 때 자기 자신을 막지 않도록
                test = dict(s, allowed_ips=ips)
                if not auth.ip_allowed(self.ip, test):
                    raise ValueError(f"이렇게 바꾸면 지금 쓰는 기기({self.ip})가 막힙니다")
            s["allowed_ips"] = ips
        config.save(s)

    def _keep_original(self, name, body, r):
        """넣은 원본 파일을 '개인 월간표/원본' 폴더에 보관 (비밀번호 파일은 그대로 — 비밀번호는 저장 안 함)"""
        if r.get("dup"):
            return
        try:
            d = os.path.join(config.output_dir(), "원본", datetime.now().strftime("%Y"))
            os.makedirs(d, exist_ok=True)
            base, ext = os.path.splitext(name)
            p = os.path.join(d, name)
            if os.path.exists(p):
                p = os.path.join(d, f"{base}_{datetime.now():%Y%m%d_%H%M%S}{ext}")
            with open(p, "wb") as f:
                f.write(body)
        except OSError as e:
            log.warning("원본 보관 실패: %s", e)


class AppServer(ThreadingHTTPServer):
    """윈도우에서 같은 포트에 두 번 켜지지 않도록 (SO_REUSEADDR 대신 단독 사용)"""
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def server_bind(self):
        import socket
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def already_running(port):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def check_folder(folder, sub):
    """고른 폴더가 있는지, 그 안에 '개인 월간표' 폴더를 만들고 쓸 수 있는지 확인. 만든 폴더 경로를 돌려줌"""
    if not os.path.isdir(folder):
        raise ValueError(f"폴더를 찾을 수 없습니다: {folder}  (네트워크 드라이브라면 탐색기에서 먼저 열어 연결해 주세요)")
    out = os.path.join(folder, sub)
    try:
        os.makedirs(out, exist_ok=True)
        S.probe_folder(out)
    except S.SaveBlocked as e:
        res = S.diagnose_folder(out) if os.path.isdir(out) else []
        raise ValueError(f"이 폴더에 엑셀을 저장할 수 없습니다: {out}  [{e.step}] — " + (S.folder_verdict(res) if res else
                         "백신·보안(문서보안) 프로그램이 막는지 확인해 주세요"))
    except OSError as e:
        raise ValueError(f"이 폴더에 저장할 수 없습니다 (권한 확인): {out}  [{e.strerror or e}]")
    return out


def pick_folder():
    """윈도우 폴더 선택 창 (PowerShell)"""
    if os.name != "nt":
        return {"error": "폴더 고르기 창은 윈도우에서만 됩니다. 경로를 직접 넣어 주세요."}
    import subprocess
    ps = ("Add-Type -AssemblyName System.Windows.Forms;"
          "$f=New-Object System.Windows.Forms.FolderBrowserDialog;"
          "$f.Description='일계표가 저장되는 폴더를 고르세요 (그 안에 개인 월간표 폴더를 만듭니다)';"
          "$w=New-Object System.Windows.Forms.Form;$w.TopMost=$true;"
          "if($f.ShowDialog($w) -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8;Write-Output $f.SelectedPath}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True, timeout=300,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = r.stdout.decode("utf-8", "ignore").strip()
        return {"folder": out} if out else {"error": ""}
    except Exception as e:
        return {"error": f"폴더 고르기 창을 열 수 없습니다: {e}"}


BLOCKED = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>접속 불가</title><body style="font:16px system-ui,'Malgun Gothic';padding:32px;max-width:520px;margin:auto">
<h2>허용되지 않은 주소입니다</h2><p>이 기기의 주소(__IP__)는 개인 가계부에 접속할 수 없습니다.</p>
<p>지금이 시험 기간(로그인 꺼짐)이면 가계부를 설치한 PC에서만 열립니다. 로그인을 켠 뒤에는 허용된 주소의 기기에서 열 수 있습니다
(가계부 PC의 [설정 → 접속 허용 주소]).</p></body>"""
NOT_SETUP = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>설정 전</title><body style="font:16px system-ui,'Malgun Gothic';padding:32px;max-width:520px;margin:auto">
<h2>아직 처음 설정을 하지 않았습니다</h2><p>보안을 위해 처음 설정(비밀번호·OTP 등록)은 가계부를 설치한 PC에서만 할 수 있습니다.
그 PC에서 바탕화면의 '개인 가계부'를 실행해 주세요.</p></body>"""


def main():
    if sys.stdout is None or sys.stderr is None:  # pythonw(창 없이 실행) — 출력은 data 폴더 파일로
        out = open(os.path.join(config.data_dir(), "console.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or out
        sys.stderr = sys.stderr or out
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    no_browser = bool(os.environ.get("GAGYEBU_NO_BROWSER")) or "--no-browser" in sys.argv
    if "--save-cause" in sys.argv:
        setup_logging()
        out = config.output_dir()
        if not out:
            print("저장 폴더가 아직 정해지지 않았습니다. 가계부 화면 [설정]에서 일계표 폴더를 먼저 정하세요.")
            return
        print("저장 원인을 찾는 중입니다 (1분쯤 걸립니다)…")
        r = WP.diagnose(out if os.path.isdir(out) else os.path.dirname(out), recent_save_errors())
        print(r["보고서"])
        print("보고서 파일:", r["파일"] or "(저장 못 함)")
        return
    if "--reset-auth" in sys.argv:
        auth.reset_auth()
        print("비밀번호와 OTP를 초기화했습니다. 가계부를 다시 실행하면 처음 설정 화면이 나옵니다. (데이터는 그대로입니다)")
        return
    setup_logging()
    s = config.load()
    port = int(os.environ.get("GAGYEBU_PORT") or s.get("port") or 8785)
    bind = os.environ.get("GAGYEBU_BIND") or s.get("bind") or "0.0.0.0"
    if not s.get("login_enabled") and not os.environ.get("GAGYEBU_BIND"):
        bind = "127.0.0.1"   # 시험 기간: 다른 PC·휴대폰은 연결 자체가 안 되게 이 PC 안쪽 주소로만 엶
    if "--restart" in sys.argv:   # 업데이트·로그인 켜기 뒤 다시 켜짐: 이전 프로그램이 끝날 때까지 기다림
        for _ in range(60):
            if not already_running(port):
                break
            threading.Event().wait(0.5)
    url = f"http://127.0.0.1:{port}/"
    try:
        if already_running(port):
            raise OSError("running")
        srv = AppServer((bind, port), Handler)
    except OSError:
        print("가계부가 이미 실행 중입니다. 화면을 엽니다.")
        if not no_browser:
            webbrowser.open(url)
        return
    srv.daemon_threads = True
    SERVER[0] = srv
    print(f"개인 가계부 {config.version()} 실행 중")
    print(f"  이 PC에서:      {url}   (= http://localhost:{port}/)")
    if bind == "127.0.0.1":
        print("  시험 기간(로그인 꺼짐): 이 PC에서만 열립니다. 다른 PC·휴대폰은 연결되지 않습니다.")
    else:
        for ip in auth.local_ipv4s():
            print(f"  휴대폰(같은 와이파이): http://{ip}:{port}/")
        print("  허용 주소:", ", ".join(d for d, _ in auth.expand_rules(s.get("allowed_ips"))) or "(이 PC만)")
    print("이 창을 닫으면 가계부가 꺼집니다.")
    log.info("서버 시작 %s:%s", bind, port)
    # 저장 대기 중인 것이 있으면 주기적으로 다시 저장 시도
    def retry():
        while True:
            threading.Event().wait(60)
            try:
                if STORE.pending_reason or os.path.exists(STORE.pending_path()):
                    r = STORE.flush()
                    # 처음 막혔을 때 한 번 자동으로 원인 찾기 (바탕화면에 보고서)
                    if not r.get("saved") and r.get("busy") and CAUSE["result"] is None:
                        find_cause()
            except Exception as e:
                log.warning("대기 저장 재시도 실패: %s", e)
    threading.Thread(target=retry, daemon=True).start()
    if not no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
