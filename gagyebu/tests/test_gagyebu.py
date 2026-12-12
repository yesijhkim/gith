# -*- coding: utf-8 -*-
"""개인 가계부 1차 테스트 (가상 자료만 사용 — 실제 개인 정보 없음)

실행:  cd gagyebu && python -m pytest tests -q
"""
import json
import os
import shutil
import sys
import threading
import time
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer

import openpyxl
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import analysis as A  # noqa: E402
import auth  # noqa: E402
import classify as C  # noqa: E402
import config  # noqa: E402
import make_test_data as M  # noqa: E402
import parsers as P  # noqa: E402
import store as S  # noqa: E402

FILES = ["우리은행_거래내역_시험.xls", "카카오뱅크_거래내역_시험.xlsx", "현대카드_이용내역_시험.xlsx", "국민은행_거래내역_시험.csv"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    ledger = tmp_path / "일계표"
    ledger.mkdir()
    monkeypatch.setenv("GAGYEBU_DATA", str(data))
    s = config.load()
    s.update(owner_name=M.OWNER, salary_keywords=[M.COMPANY], ledger_root=str(ledger))
    config.save(s)
    files = tmp_path / "files"
    M.write_all(str(files))
    auth._fails.clear()
    auth._global[0] = 0
    auth._used_codes.clear()
    auth._sessions.clear()
    return dict(tmp=tmp_path, data=data, ledger=ledger, files=files, out=ledger / "개인 월간표")


def read(env, name):
    return (env["files"] / name).read_bytes()


def load_all(env):
    st = S.Store()
    for n in FILES:
        st.import_file(n, read(env, n), M.KAKAO_PW if "카카오" in n else None)
    return st


def find(st, text, **kw):
    out = [t for t in st.state()["txns"] if text in t["내용"]]
    for k, v in kw.items():
        out = [t for t in out if t.get(k) == v]
    return out


# ───────────────────────── 파일 읽기 ─────────────────────────
def test_parse_each_bank(env):
    for n in FILES:
        pw = M.KAKAO_PW if "카카오" in n else None
        src, txns = P.parse_file(read(env, n), n, pw)
        assert txns, n
        assert all(isinstance(t["일시"], datetime) for t in txns)
        assert all(t["출금"] >= 0 and t["입금"] >= 0 or t["출처"] == "현대카드" for t in txns)
    assert P.parse_file(read(env, FILES[0]), FILES[0])[0] == "우리은행"
    assert P.parse_file(read(env, FILES[3]), FILES[3])[0] == "국민은행"


def test_kakao_password(env):
    b = read(env, FILES[1])
    with pytest.raises(P.NeedPassword):
        P.parse_file(b, FILES[1])
    with pytest.raises(P.NeedPassword):
        P.parse_file(b, FILES[1], "0000")
    src, t = P.parse_file(b, FILES[1], M.KAKAO_PW)
    assert src == "카카오뱅크" and len(t) > 100


def test_not_bank_file(env):
    with pytest.raises(P.NotBankFile):
        P.parse_file(b"hello world", "x.xlsx")
    wb = openpyxl.Workbook()
    wb.active.append(["이름", "나이"])
    wb.active.append(["가", 3])
    p = env["tmp"] / "other.xlsx"
    wb.save(p)
    with pytest.raises(P.NotBankFile):
        P.parse_file(p.read_bytes(), "other.xlsx")


def test_card_cancel_negative(env):
    st = load_all(env)
    cgv = find(st, "CGV")
    cancel = [t for t in cgv if t["입금"] > 0]
    assert cancel and A.spend_amount(cancel[0]) == -cancel[0]["입금"], "카드 취소는 지출에서 빠짐"


# ───────────────────────── 분류 (가장 중요: 주식 오간 돈 제외) ─────────────────────────
def test_stock_money_excluded_both_ways(env):
    st = load_all(env)
    txns = st.state()["txns"]
    stock_out = [t for t in txns if "카카오페이" in t["내용"] or "토뱅" in t["내용"]]
    assert stock_out and all(t["구분"] == C.GU_INVEST for t in stock_out)
    back = [t for t in txns if t["출처"] == "카카오뱅크" and t["내용"] == M.OWNER and t["입금"] == 300000]
    assert len(back) == 4 and all(t["구분"] == C.GU_RETURN for t in back)
    months = A.by_month(txns)
    for k in ("2026-01", "2026-02", "2026-03", "2026-04"):
        s, _, _ = A.summarize(months[k])
        assert s["투자회수"] == 300000
        # 수입은 급여(+이자)뿐 — 주식에서 다시 가져온 30만원은 수입이 아님
        assert s["수입"] in (3500000, 3501234), (k, s["수입"])
        for t in months[k]:
            if t["구분"] in C.GU_EXCLUDED:
                assert A.spend_amount(t) == 0


def test_own_transfer_and_card_payment(env):
    st = load_all(env)
    txns = st.state()["txns"]
    own = [t for t in txns if t["내용"] == M.OWNER and (t["출금"] == 2000000 or t["입금"] == 2000000)]
    assert len(own) == 8 and all(t["구분"] == C.GU_OWN for t in own)
    pay = [t for t in txns if t["출처"] == "우리은행" and t["내용"] == "현대카드"]
    assert pay and all(t["구분"] == C.GU_CARDPAY for t in pay)


def test_salary_cycle_weekend(env):
    st = load_all(env)
    s = st.state()
    # 2026-01-10은 토요일 → 9일(금)에 급여 → 1월 주기는 9일부터
    p = C.period_of("2026-01", s["starts"], s["settings"])
    assert p[0].date() == datetime(2026, 1, 9).date()
    sal = find(st, M.COMPANY, 구분=C.GU_INCOME)
    assert {t["월"] for t in sal} == {"2026-01", "2026-02", "2026-03", "2026-04"}


def test_small_company_deposit_not_salary(env):
    st = load_all(env)
    t = find(st, "가나상사경비")
    assert t and all(x["구분"] == C.GU_CHECK for x in t)
    s, _, _ = A.summarize([x for x in st.state()["txns"] if x["월"] == "2026-03"])
    assert s["수입"] == 3500000  # 경비 3만원은 수입에 안 들어감


def test_medical_refund_nets(env):
    st = load_all(env)
    t = find(st, "실비")
    assert t and A.spend_amount(t[0]) < 0 and t[0]["계정"] == "의료"


def test_unknowns_detected_with_guess_and_howto(env):
    st = load_all(env)
    leaks = st.state()["leaks"]
    titles = " ".join(x["제목"] for x in leaks)
    for w in ("김철수", "에이비씨렌탈", "XYZCLOUD", "이영희", "주식회사 하늘", "맘스터치", "이마트"):
        assert w in titles, w
    for x in leaks:
        assert x["추정"] and x["확인방법"]


def test_subscriptions(env):
    st = load_all(env)
    subs = {s["가맹점"]: s for s in st.state()["subs"]}
    assert "NETFLIX.COM" in subs and subs["NETFLIX.COM"]["월평균"] == 17000


# ───────────────────────── 엑셀 저장소 ─────────────────────────
def test_excel_layout(env):
    load_all(env)
    p = env["out"] / "개인월간표_2026.xlsx"
    wb = openpyxl.load_workbook(p)
    names = wb.sheetnames
    assert names[0] == "연간요약" and names[-1] == "계정사전"
    assert "03월" in names and "거래원장" in names and "확인필요" in names
    ws = wb["03월"]
    vals = [c.value for row in ws.iter_rows(max_row=12) for c in row if c.value]
    assert any("① 입금" in str(v) for v in vals), "입금이 맨 위"


def test_duplicate_import(env):
    st = load_all(env)
    n = len(st.state()["txns"])
    r = st.import_file(FILES[0], read(env, FILES[0]))
    assert r["dup"]
    # 같은 내용, 다른 파일 이름 → 새 거래 0건
    r = st.import_file("우리은행_다시받음.xls", read(env, FILES[0]))
    assert not r["dup"] and r["new"] == 0
    assert len(st.state()["txns"]) == n


def test_learning_persists_in_excel(env):
    st = load_all(env)
    t = find(st, "에이비씨렌탈")
    st.set_account([t[0]["ID"]], C.GU_SPEND, "렌탈", "all")
    st2 = S.Store()  # 새로 켠 것처럼 — 엑셀에서 다시 읽기
    assert all(x["계정"] == "렌탈" for x in find(st2, "에이비씨렌탈"))
    wb = openpyxl.load_workbook(env["out"] / "개인월간표_2026.xlsx")
    d = wb["계정사전"]
    assert d.cell(2, 2).value == "에이비씨렌탈" and d.cell(2, 7).value == "렌탈"


def test_one_txn_only(env):
    st = load_all(env)
    t = find(st, "김철수")
    st.set_account([t[0]["ID"]], C.GU_SPEND, "경조사", "one", "결혼 축의금")
    xs = sorted(find(S.Store(), "김철수"), key=lambda x: x["일시"])
    assert xs[0]["계정"] == "경조사" and xs[0]["내메모"] == "결혼 축의금"
    assert xs[1]["구분"] == C.GU_CHECK


def test_user_edits_excel_directly(env):
    load_all(env)
    p = env["out"] / "개인월간표_2026.xlsx"
    wb = openpyxl.load_workbook(p)
    L = wb["거래원장"]
    head = [c.value for c in L[1]]
    ci, cg, ca = head.index("내용") + 1, head.index("지정구분") + 1, head.index("지정계정") + 1
    for r in range(2, L.max_row + 1):
        if L.cell(r, ci).value == "XYZCLOUD.IO":
            L.cell(r, cg).value, L.cell(r, ca).value = "지출", "구독서비스"
    # 직접 한 줄 추가 (ID 없이)
    row = [None] * len(head)
    row[head.index("일시")] = datetime(2026, 3, 30, 12)
    row[head.index("출처")] = "수기"
    row[head.index("내용")] = "현금 시장"
    row[head.index("출금")] = 12000
    row[head.index("입금")] = 0
    row[head.index("지정구분")] = "지출"
    row[head.index("지정계정")] = "마트·생필품"
    L.append(row)
    # 계정사전에 규칙 추가
    D = wb["계정사전"]
    D.insert_rows(2)
    for i, v in enumerate([1, "행복가든", "포함", "전체", "전체", "지출", "외식", "직접입력", "", 0, ""], 1):
        D.cell(2, i).value = v
    wb.save(p)
    st = S.Store()
    assert all(t["계정"] == "구독서비스" and t["구분"] == "지출" for t in find(st, "XYZCLOUD"))
    m = find(st, "현금 시장")
    assert len(m) == 1 and m[0]["ID"].startswith("M") and m[0]["계정"] == "마트·생필품"
    assert find(st, "행복가든")[0]["추정"] == ""
    # 저장해도 직접 넣은 줄이 그대로 남음
    st.set_status([m[0]["ID"]], "확인완료")
    assert len(find(S.Store(), "현금 시장")) == 1


def test_excel_open_lock_goes_pending_then_flushes(env):
    st = load_all(env)
    lock = env["out"] / "~$개인월간표_2026.xlsx"
    lock.write_bytes(b"x")
    r = st.add_manual(datetime(2026, 3, 20), "현금 경조사비", 50000, "출금", "지출", "경조사")
    assert r["saved"] is False and "열려" in r["reason"]
    assert os.path.exists(st.pending_path())
    assert find(S.Store(), "현금 경조사비"), "대기 중에도 화면에는 보임"
    assert S.Store().pending_reason or S.Store().state() and True
    lock.unlink()
    r = st.flush()
    assert r["saved"] and not os.path.exists(st.pending_path())
    assert find(S.Store(), "현금 경조사비")


def test_corrupt_excel_restore(env):
    st = load_all(env)
    st.add_manual(datetime(2026, 3, 21), "백업확인용", 1000, "출금", "지출", "기타")
    p = env["out"] / "개인월간표_2026.xlsx"
    p.write_bytes(b"broken file")
    with pytest.raises(S.StoreError) as e:
        S.Store().state()
    assert e.value.kind == "corrupt" and e.value.backups
    good = [b for b in e.value.backups if b["이름"].startswith("개인월간표_2026_")][0]
    S.Store().restore_backup(good["이름"])
    assert len(S.Store().state()["txns"]) > 100


def test_folder_missing(env):
    load_all(env)
    shutil.rmtree(env["ledger"])
    with pytest.raises(S.StoreError) as e:
        S.Store().state()
    assert e.value.kind == "disconnected"


def test_no_folder_set(env):
    s = config.load()
    s["ledger_root"] = ""
    config.save(s)
    with pytest.raises(S.StoreError) as e:
        S.Store().state()
    assert e.value.kind == "no_folder"


def test_migrate_old_program(env):
    st = S.Store()
    old = {"txns": [
        {"출처": "우리은행", "일시": "2025-11-10T09:00:00", "내용": "가나상사", "출금": 0, "입금": 3500000, "거래구분": "급여"},
        {"출처": "카카오뱅크", "일시": "2025-11-12T12:00:00", "내용": "동네빵집", "출금": 8000, "입금": 0},
        {"출처": "카카오뱅크", "일시": "2025-11-12T12:00:00", "내용": "동네빵집", "출금": 8000, "입금": 0},
        {"출처": "깨진", "일시": "아님"}],
        "files": {"a.xls|100": {"파일": "a.xls", "출처": "우리은행", "거래": 2}}}
    rules = "출처,방향,키워드,구분,분류\n전체,출금,동네빵집,소비,카페\n카드,출금,,소비,식비\n"
    r = st.migrate_old(json.dumps(old, ensure_ascii=False), rules)
    assert r["added"] == 3 and r["rules"] == 1
    t = find(S.Store(), "동네빵집")
    assert len(t) == 2 and all(x["계정"] == "카페" for x in t)
    r = st.migrate_old(json.dumps(old, ensure_ascii=False), rules)  # 두 번 넣어도 중복 없음
    assert r["added"] == 0 and r["rules"] == 0


# ───────────────────────── 보안 ─────────────────────────
def test_totp_rfc6238():
    sec = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890"
    assert auth.totp(sec, 59, digits=8) == "94287082"
    assert auth.totp(sec, 1111111109, digits=8) == "07081804"
    assert auth.verify_totp(sec, auth.totp(sec, 1000), now=1000 + 25)
    assert not auth.verify_totp(sec, auth.totp(sec, 1000), now=1000 + 120)


def test_ip_rules(monkeypatch):
    monkeypatch.setattr(auth, "local_ipv4s", lambda: ["192.168.0.15"])
    s = {"allowed_ips": ["127.0.0.1", "auto"]}
    ok = lambda ip: auth.ip_allowed(ip, s)  # noqa: E731
    assert ok("127.0.0.1") and ok("192.168.0.15") and ok("192.168.0.100") and ok("192.168.0.199")
    assert not ok("192.168.0.99") and not ok("192.168.0.200") and not ok("192.168.1.150") and not ok("8.8.8.8")
    s = {"allowed_ips": ["10.1.2.100-199", "10.0.0.0/30"]}
    assert ok("10.1.2.150") and not ok("10.1.2.20") and ok("10.0.0.2") and not ok("10.0.0.9")
    assert ok("127.0.0.1"), "이 PC 자신은 항상 허용"


def setup_auth(pw="Test-pass-123"):
    b = auth.setup_begin()
    auth.setup_finish(pw, pw, auth.totp(b["secret"]))
    return b["secret"]


def test_login_lockout_and_replay(env):
    sec = setup_auth()
    with pytest.raises(PermissionError):
        auth.login("Test-pass-123", "000000", "192.168.0.150")
    tok = auth.login("Test-pass-123", auth.totp(sec), "192.168.0.150")
    assert auth.check(auth.cookie(tok).split(";")[0])
    with pytest.raises(PermissionError):  # 같은 OTP 숫자 다시 쓰기
        auth.login("Test-pass-123", auth.totp(sec), "192.168.0.150")
    for _ in range(5):
        with pytest.raises(PermissionError):
            auth.login("wrong", "123456", "192.168.0.151")
    with pytest.raises(PermissionError) as e:
        auth.login("Test-pass-123", auth.totp(sec, time.time() + 30), "192.168.0.151")
    assert "분 동안" in str(e.value)
    assert "totp" not in json.dumps(config.public_settings())
    assert "hash" not in json.dumps(config.public_settings())


# ───────────────────────── 웹 서버 ─────────────────────────
@pytest.fixture
def server(env):
    import server as SV
    SV.STORE = S.Store()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), SV.Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield SV, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def req(url, data=None, headers=None, method=None):
    h = dict(headers or {})
    body = None
    if data is not None:
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        h.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(url, data=body, headers=h, method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def test_http_security(server, monkeypatch):
    SV, base = server
    # 설정 전: 다른 기기에서는 처음 설정 불가
    monkeypatch.setattr(auth, "is_local", lambda ip: False)
    code, body, _ = req(base + "/")
    assert code == 403 and "처음 설정" in body.decode()
    code, body, _ = req(base + "/api/setup/begin", {}, {"X-App": "1"})
    assert code == 403
    monkeypatch.setattr(auth, "is_local", lambda ip: True)
    sec = setup_auth()
    # 로그인 없이 데이터 볼 수 없음
    code, body, _ = req(base + "/api/overview")
    assert code == 401
    code, _, h = req(base + "/")
    assert code == 302 or code == 200
    # X-App 머리글 없는 POST(다른 사이트에서 몰래 보내는 요청) 차단
    code, _, _ = req(base + "/api/login", {"password": "x", "code": "1"})
    assert code == 403
    code, _, _ = req(base + "/api/login", {"password": "x", "code": "1"}, {"X-App": "1", "Origin": "http://evil.example"})
    assert code == 403
    # 로그인
    code, body, h = req(base + "/api/login", {"password": "Test-pass-123", "code": auth.totp(sec)}, {"X-App": "1"})
    assert code == 200
    ck = h["Set-Cookie"]
    assert "HttpOnly" in ck and "SameSite=Strict" in ck
    cookie = {"Cookie": ck.split(";")[0], "X-App": "1"}
    code, body, _ = req(base + "/api/overview", headers=cookie)
    assert code == 200 and json.loads(body)["empty"]
    # 업로드
    up = dict(cookie, **{"X-Filename": urllib.parse.quote(FILES[1]), "Content-Type": "application/octet-stream"})
    env = SV.config
    code, body, _ = req(base + "/api/upload", (server_files() / FILES[1]).read_bytes(), up)
    assert json.loads(body).get("need_password")
    up["X-Password"] = M.KAKAO_PW
    code, body, _ = req(base + "/api/upload", (server_files() / FILES[1]).read_bytes(), up)
    j = json.loads(body)
    assert j["ok"] and j["new"] > 100
    assert os.listdir(os.path.join(env.output_dir(), "원본")), "원본 파일 보관"
    up["X-Filename"] = "virus.exe"
    code, body, _ = req(base + "/api/upload", b"MZ", up)
    assert "엑셀" in json.loads(body)["error"]
    # 화면 데이터
    for path in ("/api/overview", "/api/leaks", "/api/subs", "/api/dict", "/api/meta", "/api/files", "/api/settings", "/api/backups"):
        code, body, _ = req(base + path, headers=cookie)
        assert code == 200, path
        assert "totp" not in body.decode() and '"hash"' not in body.decode(), path
    ov = json.loads(req(base + "/api/overview", headers=cookie)[1])
    code, body, _ = req(base + "/api/month?key=" + ov["month"], headers=cookie)
    assert json.loads(body)["rows"]
    code, body, h = req(base + "/api/download?year=2026", headers=cookie)
    assert code == 200 and body[:2] == b"PK"
    # 경로 넘어가기 막기
    code, _, _ = req(base + "/static/../server.py", headers=cookie)
    assert code == 404
    # 허용 안 된 주소
    monkeypatch.setattr(auth, "ip_allowed", lambda ip, s=None: False)
    code, body, _ = req(base + "/api/overview", headers=cookie)
    assert code == 403 and "허용되지 않은" in body.decode()


_FILES_DIR = {}


def server_files():
    from pathlib import Path
    return Path(_FILES_DIR["d"])


@pytest.fixture(autouse=True)
def _remember_files(request):
    if "env" in request.fixturenames:
        e = request.getfixturevalue("env")
        _FILES_DIR["d"] = str(e["files"])
    yield
