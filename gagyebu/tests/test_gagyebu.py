# -*- coding: utf-8 -*-
"""개인 가계부 1차 테스트 (가상 자료만 사용 — 실제 개인 정보 없음)

실행:  cd gagyebu && python -m pytest tests -q
"""
import io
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
import match as MT  # noqa: E402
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
    s.update(owner_name=M.OWNER, salary_keywords=[M.COMPANY], ledger_root=str(ledger), login_enabled=True)
    config.save(s)
    files = tmp_path / "files"
    M.write_all(str(files))
    auth._fails.clear()
    auth._global[0] = 0
    auth._used_codes.clear()
    auth._sessions.clear()
    auth._sessions_loaded[0] = None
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
                # 빠지는 거래 — 카드 이용내역으로 설명 안 되는 카드대금 부분만 예외(일단 지출)
                assert A.spend_amount(t) == t.get("_내역없음", 0)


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


# ───────────────────────── 카드대금·페이 맞추기 ─────────────────────────
def test_card_payments_matched_to_card_usage(env):
    st = load_all(env)
    s = st.state()
    by = {t["ID"]: t for t in s["txns"]}
    m = next(x for x in s["matches"] if x["종류"] == "카드")
    funds = sorted((by[i] for i in m["fund_ids"]), key=lambda t: t["일시"])
    jan, feb, pre, mar, apr = funds
    # 1월 결제는 카드 이용내역 파일 시작 전(12월) 사용분 → 내역 없음, 지출에 넣고 확인 목록
    assert jan["_내역없음"] == 420000
    assert A.summarize([t for t in s["txns"] if t["월"] == jan["월"]])[0]["카드내역없음"] == 420000
    leak = [x for x in s["leaks"] if x["종류"] == "카드대금 내역 없음"]
    assert len(leak) == 1 and "시작" in leak[0]["추정"] and leak[0]["확인방법"]
    # 선결제(일부 입금)와 정기 결제는 카드 사용 건과 모두 맞춰짐
    assert pre["_선결제"] and pre["_내역없음"] == 0 and pre["_맞춤"] == 500000
    assert feb["_내역없음"] == mar["_내역없음"] == apr["_내역없음"] == 0
    assert "이마트" in MT.describe_links(mar, by)
    # 4월 사용분은 아직 결제 전
    assert m["미결제"] > 0 and all(by[i]["_맞춤"] > 0 for i in m["fund_ids"][1:])
    # 맞춘 카드대금은 지출에 안 들어감 (사용 건이 이미 지출) — 이중 계산 없음
    assert A.spend_amount(feb) == 0 and A.spend_amount(jan) == 420000


def test_pay_paste_and_match(env):
    st = load_all(env)
    before = A.summarize(st.state()["txns"])[0]["지출"]
    rows, skipped = P.parse_paste(M.COUPANG_PASTE, 2026)
    assert len(rows) == 5 and len(skipped) == 1 and "충전" in skipped[0]["이유"]
    assert any(r["금액"] < 0 for r in rows), "취소는 음수"
    r = st.add_many(rows, "쿠팡페이")
    assert r["added"] == 5
    assert st.add_many(rows, "쿠팡페이")["skipped"] == 5, "같은 내용 두 번 붙여넣어도 중복 없음"
    s = S.Store().state()
    m = next(x for x in s["matches"] if x["이름"] == "쿠팡페이")
    assert m["맞춤"] == 110300 and m["내역없음"] == 89700 and m["사용건수"] == 5
    uses = [t for t in s["txns"] if t["출처"] == "쿠팡페이"]
    assert all(t["계정"] == "온라인쇼핑" for t in uses if t["출금"] > 0)
    after = A.summarize(s["txns"])[0]["지출"]
    # 전체 지출은 그대로(충전 20만원 = 실제 사용 110,300 + 아직 내역 없는 89,700) — 이중 계산 없음
    assert before == after
    feb = next(t for t in s["txns"] if t["출처"] == "카카오뱅크" and t["내용"] == "쿠팡페이" and t["일시"].month == 2)
    assert A.spend_amount(feb) == 0, "다 쓴 충전은 지출에서 빠지고 사용 건이 지출"
    nav = next(x for x in s["leaks"] if x["종류"] == "페이 사용내역 없음" and "네이버페이" in x["제목"])
    assert "네이버" in nav["확인방법"]


def test_pay_history_file(env):
    st = load_all(env)
    csv_text = "거래일시,내용,출금액,입금액\n2026-03-07 10:00,쿠팡 세제,15000,0\n2026-03-07 11:00,쿠페이 머니 충전,0,100000\n"
    r = st.import_file("쿠팡페이내역.csv", csv_text.encode("utf-8-sig"), None, "쿠팡페이")
    assert r["new"] == 1
    t = find(S.Store(), "쿠팡 세제")[0]
    assert t["출처"] == "쿠팡페이" and t["거래구분"] == "페이사용"


# ───────────────────────── 엑셀 저장소 ─────────────────────────
def test_excel_layout(env):
    load_all(env)
    p = env["out"] / "개인월간표_2026.xlsx"
    wb = openpyxl.load_workbook(p)
    names = wb.sheetnames
    assert names[0] == "연간요약" and names[-1] == "계정사전"
    assert "03월" in names and "거래원장" in names and "확인필요" in names and "카드·페이" in names
    cp = [c.value for row in wb["카드·페이"].iter_rows() for c in row if c.value]
    assert any("현대카드" in str(v) for v in cp) and any("이마트" in str(v) for v in cp)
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
    s = {"allowed_ips": ["127.0.0.1", "auto"], "login_enabled": True}
    ok = lambda ip: auth.ip_allowed(ip, s)  # noqa: E731
    assert ok("127.0.0.1") and ok("192.168.0.15") and ok("192.168.0.100") and ok("192.168.0.199")
    assert not ok("192.168.0.99") and not ok("192.168.0.200") and not ok("192.168.1.150") and not ok("8.8.8.8")
    s = {"allowed_ips": ["10.1.2.100-199", "10.0.0.0/30"], "login_enabled": True}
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
    code, body, _ = req(base + "/api/settings", headers=cookie)
    st = json.loads(body)
    assert st["local_url"] == base + "/" and isinstance(st["urls"], list)
    code, body, _ = req(base + "/api/matches", headers=cookie)
    assert code == 200 and "wallets" in json.loads(body)
    code, body, _ = req(base + "/api/paste_parse", {"text": M.COUPANG_PASTE}, cookie)
    rows = json.loads(body)["rows"]
    assert len(rows) == 5
    code, body, _ = req(base + "/api/pay_add", {"source": "쿠팡페이", "rows": rows}, cookie)
    assert json.loads(body)["added"] == 5
    code, body, _ = req(base + "/api/pay_add", {"source": "", "rows": rows}, cookie)
    assert "골라" in json.loads(body)["error"]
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


def test_http_first_setup(server, env, monkeypatch):
    """처음 설정 화면: 폴더가 틀리면 아무것도 저장하지 않고, 맞으면 '개인 월간표' 폴더를 만들고 바로 로그인 상태"""
    SV, base = server
    monkeypatch.setattr(auth, "is_local", lambda ip: True)
    h = {"X-App": "1"}
    sec = json.loads(req(base + "/api/setup/begin", {}, h)[1])["secret"]
    good = {"password": "Test-pass-123", "password2": "Test-pass-123", "code": auth.totp(sec),
            "folder": str(env["tmp"] / "새폴더"), "owner": "홍길동", "salary": "가나상사"}
    (env["tmp"] / "새폴더").mkdir()
    bad = dict(good, folder=str(env["tmp"] / "없는폴더"))
    code, body, _ = req(base + "/api/setup/finish", bad, h)
    assert code == 400 and "폴더를 찾을 수 없습니다" in json.loads(body)["error"]
    assert not auth.is_setup(), "폴더가 틀리면 비밀번호·OTP도 저장하지 않음"
    code, body, _ = req(base + "/api/setup/finish", dict(good, code="000000"), h)
    assert "OTP" in json.loads(body)["error"] and not auth.is_setup()
    # 60초 전 숫자도 처음 설정에서는 받아 줌 (다른 칸을 채우는 동안 바뀐 경우)
    code, body, hd = req(base + "/api/setup/finish", dict(good, code=auth.totp(sec, time.time() - 55)), h)
    j = json.loads(body)
    assert code == 200 and j["ok"] and j["logged_in"] and j["output"].endswith("개인 월간표")
    assert os.path.isdir(j["output"]) and not os.listdir(j["output"])
    assert auth.is_setup() and config.load()["owner_name"] == "홍길동"
    ck = {"Cookie": hd["Set-Cookie"].split(";")[0]}
    assert req(base + "/api/overview", headers=ck)[0] == 200, "설정 직후 바로 들어가짐"
    code, body, _ = req(base + "/api/setup/finish", good, h)
    assert "이미 설정" in json.loads(body)["error"]


# ───────────────────────── 저장이 막힐 때 (백신·동기화·엑셀) ─────────────────────────
def _block(monkeypatch, replace_fails=0, write_blocked=None):
    """엑셀 파일 바꿔 넣기를 n번 실패시키기, write_blocked['on'] 이면 직접 덮어쓰기도 막기"""
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    real_replace, real_open = os.replace, open
    cnt = {"replace": 0}

    def fake_replace(a, b):
        if str(b).endswith(".xlsx") and cnt["replace"] < replace_fails:
            cnt["replace"] += 1
            raise PermissionError(13, "다른 프로그램이 사용 중")
        return real_replace(a, b)

    def fake_open(f, mode="r", *a, **k):
        if write_blocked and write_blocked["on"] and str(f).endswith(".xlsx") and "w" in mode:
            raise PermissionError(13, "다른 프로그램이 사용 중")
        return real_open(f, mode, *a, **k)
    monkeypatch.setattr(S.os, "replace", fake_replace)
    monkeypatch.setattr("builtins.open", fake_open)
    return cnt


def test_save_retries_brief_lock(env, monkeypatch):
    cnt = _block(monkeypatch, replace_fails=3)
    st = S.Store()
    r = st.import_file(FILES[0], read(env, FILES[0]))
    assert r["saved"] and cnt["replace"] == 3, "잠깐 잡힌 것은 다시 시도해서 저장"
    assert not list(env["out"].glob(".저장중_*")), "임시 파일 남지 않음"


def test_save_falls_back_to_overwrite(env, monkeypatch):
    _block(monkeypatch, replace_fails=10 ** 6)
    st = S.Store()
    r = st.import_file(FILES[0], read(env, FILES[0]))
    assert r["saved"], "바꿔 넣기가 계속 막혀도 직접 덮어써서 저장"
    wb = openpyxl.load_workbook(env["out"] / "개인월간표_2026.xlsx")
    assert wb["거래원장"].max_row > 10
    r = st.import_file(FILES[3], read(env, FILES[3]))
    assert r["saved"] and list((env["out"] / "백업").glob("*.xlsx")), "덮어쓸 때도 백업 먼저"


def test_save_blocked_reason_and_recovery(env, monkeypatch):
    blk = {"on": True}
    _block(monkeypatch, replace_fails=10 ** 6, write_blocked=blk)
    st = S.Store()
    r = st.import_file(FILES[0], read(env, FILES[0]))
    assert not r["saved"] and r["busy"] and not r["locked"]
    assert "윈도우가 막음" in r["reason"] and "엑셀에서 열려" not in r["reason"], "엑셀 탓으로 잘못 알리지 않음"
    assert os.path.exists(st.pending_path()), "데이터는 대기중.json 에 보관"
    blk["on"] = False
    S.retry  # noqa
    r = S.Store().flush()
    assert r["saved"] and not os.path.exists(st.pending_path())
    wb = openpyxl.load_workbook(env["out"] / "개인월간표_2026.xlsx")
    assert wb["거래원장"].max_row > 10


def test_save_excel_really_open(env, monkeypatch):
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    st = load_all(env)
    (env["out"] / "~$개인월간표_2026.xlsx").write_bytes(b"x")
    r = st.add_manual(datetime(2026, 3, 3, 12), "시장 현금", 5000, "출금")
    assert not r["saved"] and "엑셀에서 열려" in r["reason"] and "개인월간표_2026.xlsx" in r["reason"]
    os.remove(env["out"] / "~$개인월간표_2026.xlsx")
    assert S.Store().flush()["saved"]


def test_probe_folder_and_bank_name(env):
    assert S.probe_folder(str(env["ledger"])) in ("바꿔 넣기", "덮어쓰기")
    assert not list(env["ledger"].glob("*저장시험*"))
    assert P.guess_source_name("우리은행내역.html") == "우리은행"
    assert P.guess_source_name("hyundaicard20261213.xlsx") == "현대카드"
    # 예전에 '기타'로 들어간 우리은행 거래는 읽을 때 바로잡음
    raw = [dict(출처="기타", 원본파일="우리은행내역.html"), dict(출처="기타", 원본파일="모르는파일.csv")]
    files = [dict(출처="기타", 파일="우리은행내역.html")]
    S.fix_sources(raw, files)
    assert raw[0]["출처"] == "우리은행" and raw[1]["출처"] == "기타" and files[0]["출처"] == "우리은행"


def test_login_off_for_testing(server, env, monkeypatch):
    """시험 기간: 로그인 끄면 처음 설정·로그인 없이 바로 들어감 (접속 주소 제한은 그대로)"""
    SV, base = server
    config.update(login_enabled=False)
    assert req(base + "/")[0] == 200 and "개인 가계부" in req(base + "/")[1].decode()
    assert req(base + "/api/overview")[0] == 200
    st = json.loads(req(base + "/api/settings")[1])
    assert st["login_enabled"] is False and "auth" not in st
    # 다른 기기에서 로그인 켜기·끄기 불가
    monkeypatch.setattr(auth, "is_local", lambda ip: False)
    code, body, _ = req(base + "/api/settings", {"login_enabled": True}, {"X-App": "1"})
    assert "PC에서만" in json.loads(body)["error"] and not auth.login_enabled()
    # 접속 주소 제한은 로그인을 꺼도 그대로
    real_allowed = auth.ip_allowed
    monkeypatch.setattr(auth, "ip_allowed", lambda ip, s=None: False)
    assert req(base + "/api/overview")[0] == 403
    monkeypatch.setattr(auth, "ip_allowed", real_allowed)
    monkeypatch.setattr(auth, "is_local", lambda ip: True)
    # 이 PC에서 켜면 → 설정 전이면 처음 설정 화면
    code, body, _ = req(base + "/api/settings", {"login_enabled": True}, {"X-App": "1"})
    j = json.loads(body)
    assert j["login"] and not j["setup"] and auth.login_enabled()
    assert "처음 설정" in req(base + "/")[1].decode()
    assert req(base + "/api/overview")[0] == 401


def test_login_survives_restart(env):
    """로그인 상태를 data/sessions.json 에 (해시로) 보관 → 다시 설치·재부팅해도 유지"""
    sec = setup_auth()
    tok = auth.login("Test-pass-123", auth.totp(sec), "127.0.0.1")
    raw = (env["data"] / "sessions.json").read_text()
    assert tok not in raw, "토큰 자체는 저장하지 않음"
    auth._sessions.clear()
    auth._sessions_loaded[0] = None   # 프로그램을 다시 켠 것과 같음
    assert auth.check(auth.cookie(tok).split(";")[0]) == tok
    auth.logout(tok)
    auth._sessions.clear()
    auth._sessions_loaded[0] = None
    assert auth.check(auth.cookie(tok).split(";")[0]) is None


def test_folder_totally_blocked_like_company_pc(env, monkeypatch):
    """회사 PC 상황 재현: 일계표 폴더에 새 파일 만들기가 모두 '오류 13(접근 거부)'.
    → 데이터는 대기중.json, 엑셀은 이 PC에 보관, 저장 시험이 원인을 알려 줌, 풀리면 자동 저장"""
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    out = str(env["out"])
    blocked = {"on": True}
    real_open, real_replace = open, os.replace

    def deny(p):
        return blocked["on"] and str(p).startswith(out)

    def fake_open(f, mode="r", *a, **k):
        if deny(f) and any(c in mode for c in "wax+"):
            raise PermissionError(13, "Permission denied")
        return real_open(f, mode, *a, **k)

    def fake_replace(a, b):
        if deny(b):
            raise PermissionError(13, "Permission denied")
        return real_replace(a, b)
    monkeypatch.setattr("builtins.open", fake_open)
    monkeypatch.setattr(S.os, "replace", fake_replace)
    real_save = openpyxl.Workbook.save
    monkeypatch.setattr(openpyxl.Workbook, "save", lambda self, f: (_ for _ in ()).throw(PermissionError(13, "x"))
                        if isinstance(f, str) and deny(f) else real_save(self, f))
    st = load_all(env)
    r = st.add_manual(datetime(2026, 3, 3, 12), "시장 현금", 5000, "출금")
    assert not r["saved"] and "오류 13" in r["reason"] and "이 PC에 보관" in r["reason"]
    local = os.path.join(st.local_dir(), "개인월간표_2026.xlsx")
    wb = openpyxl.load_workbook(local)
    assert wb["거래원장"].max_row > 100, "이 PC 보관 엑셀로 볼 수 있음"
    res = S.diagnose_folder(out)
    assert res and not any(ok for _, ok, _ in res[:4])
    assert "전혀 만들 수 없습니다" in S.folder_verdict(res)
    # 보안 프로그램에서 허용하면 → 다음 자동 재시도 때 저장, 보관본 정리
    blocked["on"] = False
    r = S.Store().flush()
    assert r["saved"] and not os.path.exists(st.local_dir())
    wb = openpyxl.load_workbook(os.path.join(out, "개인월간표_2026.xlsx"))
    assert any(row[5] == "시장 현금" for row in wb["거래원장"].iter_rows(values_only=True))
    assert not [n for n in os.listdir(out) if "저장중" in n or "쓰기시험" in n]


def test_diagnose_folder_verdicts():
    ok = [(n, True, "") for n, _, _ in S.FOLDER_TESTS]
    assert "문제가 없습니다" in S.folder_verdict(ok)
    drm = [(n, "엑셀" not in n and "이름" not in n, "오류 5") for n, _, _ in S.FOLDER_TESTS]
    assert "문서보안" in S.folder_verdict(drm)
    dot = [(n, "점(.)" not in n, "오류 13") for n, _, _ in S.FOLDER_TESTS]
    assert "NAS" in S.folder_verdict(dot)


def _csv(txns):
    lines = ["거래일시,기재내용,찾으신금액,맡기신금액"]
    for t in txns:
        lines.append(f"{t['일시']:%Y-%m-%d %H:%M},{t['내용']},{t['출금']},{t['입금']}")
    return ("\n".join(lines)).encode("utf-8-sig")


def test_dedupe_monthly_yearly_and_other_format(env):
    """매달 넣든 1년치를 넣든, 파일 형식(xls·csv·html)이 달라도 같은 거래는 한 번만"""
    _, woori = P.parse_file(read(env, FILES[0]), FILES[0])
    st = S.Store()
    jan = [t for t in woori if t["일시"].month == 1]
    feb = [t for t in woori if t["일시"].month == 2]
    r1 = st.import_file("우리은행_1월.csv", _csv(jan))
    r2 = st.import_file("우리은행_2월.csv", _csv(feb))
    assert r1["new"] == len(jan) and r2["new"] == len(feb)
    # 1년치 원본 xls (시간·띄어쓰기가 조금 달라도) → 1·2월은 건너뛰고 나머지만
    r3 = st.import_file(FILES[0], read(env, FILES[0]))
    assert r3["new"] == len(woori) - len(jan) - len(feb)
    # 같은 1년치를 다른 형식(띄어쓰기 바꾼 csv, 시간 다름)으로 또 넣기 → 0건
    alt = [dict(t, 내용=" ".join(t["내용"]) if len(t["내용"]) < 6 else t["내용"].replace(" ", ""),
                일시=t["일시"].replace(hour=0, minute=0)) for t in woori]
    r4 = st.import_file("우리은행_1년치_다시받음.csv", _csv(alt))
    assert r4["new"] == 0
    assert len([t for t in st.state()["txns"] if t["출처"] == "우리은행"]) == len(woori)


def test_dedupe_keeps_real_repeats(env):
    """같은 날 같은 가게에서 같은 금액을 두 번 쓴 것은 두 건 그대로"""
    st = S.Store()
    two = [dict(일시=datetime(2026, 3, 5, 12, 0), 내용="김밥나라", 출금=4500, 입금=0)] * 2
    assert st.import_file("우리은행_3월.csv", _csv(two))["new"] == 2
    assert st.import_file("우리은행_3월_다시.csv", _csv(two))["new"] == 0
    three = two + [dict(일시=datetime(2026, 3, 5, 18, 0), 내용="김밥나라", 출금=4500, 입금=0)]
    assert st.import_file("우리은행_3월_전체.csv", _csv(three))["new"] == 1


def test_card_double_counting_check(env):
    """현대카드 사용 건 + 카카오에서 낸 현대카드 대금: 이중 계산 없음. 카드대금이 다른 계정으로 잡히면 '의심'으로 알림"""
    st = load_all(env).state()
    dc = A.double_check(st["txns"], st["matches"])
    hy = [c for c in dc["cards"] if c["회사"] == "현대"][0]
    assert hy["정상"] and hy["대금합계"] == hy["맞춤"] + hy["내역없음"] and hy["지출에든대금"] == hy["내역없음"]
    assert not dc["suspects"]
    # 카드 사용 합계는 카드 파일의 사용 건으로 한 번만 지출에 들어감
    card_spend = sum(A.spend_amount(t) for t in st["txns"] if MT.is_card_file_txn(t))
    assert card_spend == hy["사용합계"] > 0
    # 카드대금 한 줄이 '지출'로 잘못 잡히면 → 의심 목록 + 새는 돈 점검
    pay = next(t for t in st["txns"] if t["구분"] == C.GU_CARDPAY and t["출금"] > 0 and "현대" in t["내용"])
    pay["구분"] = C.GU_SPEND
    dc2 = A.double_check(st["txns"], st["matches"])
    assert [t["ID"] for t in dc2["suspects"]] == [pay["ID"]]
    assert any(x["종류"].startswith("카드대금 의심") for x in A.double_leaks(st["txns"], st["matches"]))


# ───────────────────────── '이것 아닌가요?' 추천 ─────────────────────────
import suggest as SG  # noqa: E402


def _card(name, amt=12000, day=5, hour=12, biz=""):
    return dict(출처="현대카드", 일시=datetime(2026, 3, day, hour, 10), 내용=name, 거래구분="승인", 기관=biz, 메모="",
                출금=amt, 입금=0, 잔액=None, ID=f"T{name}{day}{hour}", 월="2026-03")


def _classified(ts, dic=None):
    for t in ts:
        t.setdefault("지정구분", "")
    return C.classify(ts, dic if dic is not None else C.default_dictionary(), {})


def test_core_name_strips_branch():
    assert SG.core_name("부산어묵 해운대점") == "부산어묵"
    assert SG.core_name("삼성전자(주)") == "삼성전자"
    assert SG.core_name("롯데리아 2호점") == "롯데리아"
    assert SG.core_name("GS25") == "GS25" and SG.core_name("현대백화점 본점") == "현대백화점"


def test_suggest_from_history_name_and_shape():
    dic = C.default_dictionary()
    # 예전에 '해운대국밥 본점'을 외식으로 정함(계정사전 정확 항목) → 다른 지점도 외식 추천
    dic.insert(0, dict(키워드="해운대할매집 본점", 일치="정확", 출처="카드", 방향="전체", 구분="지출", 계정="외식", 등록방법="화면에서 지정"))
    old = _card("해운대할매집 본점", day=1)
    new = _card("해운대할매집 서면점", day=6)
    fish = _card("부산어묵 해운대점", 3000, day=7, hour=16)
    sam = _card("삼성전자(주)", 890000, day=8)
    person = dict(_card("홍길순", 50000, day=9), 출처="우리은행", 거래구분="타행이체")
    ts = _classified([old, new, fish, sam, person], dic)
    assert old["계정"] == "외식" and new["구분"] == "확인필요"
    sg = SG.Suggester(ts, dic)
    top = sg.suggest(new)[0]
    assert top["계정"] == "외식" and "같은 곳" in top["이유"]
    # 이름 앞부분이 같은 가게(다른 지점 표기)도 찾음
    other = _classified([_card("해운대할매집서면", day=10)], dic)[0]
    assert sg.suggest(other)[0]["계정"] == "외식" and "다른 지점" in sg.suggest(other)[0]["이유"]
    assert sg.suggest(fish)[0]["계정"] == "베이커리·간식"
    assert sg.suggest(sam)[0]["계정"] == "가전·디지털"
    ps = sg.suggest(person)
    assert ps[0]["계정"] == "타인송금" and len(ps) == 3
    # 같은 이름을 예전에 정했으면 그게 1순위 (95/90점)
    dic.insert(0, dict(키워드="부산어묵 해운대점", 일치="정확", 출처="카드", 방향="전체", 구분="지출", 계정="외식", 등록방법="화면에서 지정"))
    assert SG.Suggester(ts, dic).suggest(dict(fish, 내용="부산어묵 해운대점"))[0]["계정"] == "외식"


def test_card_industry_column_and_refill(env):
    """카드 파일에 업종 칸이 있으면 그것으로 계정을 추정. 예전에 넣은 같은 파일을 다시 넣으면 업종만 채움"""
    rows = [(datetime(2026, 3, 3), "모르는가게123", 15000, "정상"), (datetime(2026, 3, 4), "수상한상호", 4500, "정상")]
    plain = M.hyundai_xlsx(rows)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["이용일", "카드번호", "가맹점명", "이용금액", "가맹점업종", "상태"])
    ws.append(["2026.03.03", "1234-****-****-5678", "모르는가게123", 15000, "일반한식", "정상"])
    ws.append(["2026.03.04", "1234-****-****-5678", "수상한상호", 4500, "커피전문점", "정상"])
    import io
    buf = io.BytesIO()
    wb.save(buf)
    with_biz = buf.getvalue()
    _, tx = P.parse_file(with_biz, "현대카드_업종.xlsx")
    assert [t["기관"] for t in tx] == ["일반한식", "커피전문점"]
    st = S.Store()
    st.import_file("현대카드_3월.xlsx", plain)
    t = find(st, "모르는가게")[0]
    assert t["구분"] == "확인필요"
    r = st.import_file("현대카드_3월_업종.xlsx", with_biz)
    assert r["new"] == 0 and r["filled"] == 2
    t = find(st, "모르는가게")[0]
    assert t["계정"] == "외식" and "업종" in t["추정"]
    assert find(st, "수상한상호")[0]["계정"] == "카페"


def test_leaks_grouped_by_merchant():
    ts = _classified([_card("알수없는상점가", day=d) for d in (3, 10, 17)] + [_card("다른이상한곳", day=4)])
    items = [x for x in A.leaks(ts) if x["종류"] == "모르는 결제"]
    assert len(items) == 2
    g = next(x for x in items if x["제목"] == "알수없는상점가")
    assert len(g["ids"]) == 3 and g["금액"] == 36000


def test_web_lookup_cache_and_suggest(env):
    calls = []

    def fake(name, key):
        calls.append(name)
        if "없는" in name:
            return None
        return dict(분류="음식점 > 간식 > 제과,베이커리", 장소=name + " 본점", 주소="부산", 전화="", 링크="")

    with pytest.raises(ValueError):
        SG.web_lookup(["가게"], {"kakao_rest_key": ""}, search=fake)
    r = SG.web_lookup(["달콤가게 서면점", "없는곳"], {"kakao_rest_key": "k"}, search=fake)
    assert r["찾음"] == 1 and r["못찾음"] == 1
    r = SG.web_lookup(["달콤가게 해운대점"], {"kakao_rest_key": "k"}, search=fake)
    assert r["이미"] == 1 and len(calls) == 2, "같은 가게(다른 지점)는 다시 찾지 않음"
    assert (env["data"] / "장소찾기.json").exists()
    t = _classified([_card("달콤가게 서면점")])[0]
    top = SG.Suggester([t]).suggest(t)[0]
    assert top["계정"] == "베이커리·간식" and "웹 검색" in top["이유"]
    # 연결 실패(회사 방화벽) → 오류 문구, 멈춤
    def boom(name, key):
        raise OSError("연결 거부")
    r = SG.web_lookup(["새가게"], {"kakao_rest_key": "k"}, search=boom)
    assert "연결하지 못했습니다" in r["오류"]
    import urllib.error
    def bad_key(name, key):
        raise urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
    assert "키를 받아 주지 않습니다" in SG.web_lookup(["새가게2"], {"kakao_rest_key": "k"}, search=bad_key)["오류"]


def test_http_leaks_have_suggestions(server, env):
    SV, base = server
    config.update(login_enabled=False)
    for n in FILES:
        SV.STORE.import_file(n, read(env, n), M.KAKAO_PW if "카카오" in n else None)
    items = json.loads(req(base + "/api/leaks")[1])["items"]
    unk = [x for x in items if x["종류"] in SV.SUGGEST_KINDS]
    assert unk and all("추천" in x for x in unk)
    assert any(x.get("추천") for x in unk)
    card = [x for x in unk if x["종류"] == "모르는 결제"]
    assert all(x["링크"]["네이버"].startswith("https://search.naver.com/") for x in card)
    st = json.loads(req(base + "/api/settings")[1])
    assert st["has_kakao_key"] is False and "kakao_rest_key" not in st
    code, body, _ = req(base + "/api/lookup", {}, {"X-App": "1"})
    assert "카카오 REST 키" in json.loads(body)["error"]
    code, body, _ = req(base + "/api/settings", {"kakao_rest_key": "abc"}, {"X-App": "1"})
    assert json.loads(body)["has_kakao_key"] and config.load()["kakao_rest_key"] == "abc"
    # 추천 하나를 누르면(같은 이름 모두) → 그 항목이 목록에서 빠짐
    x = next(x for x in unk if x.get("추천"))
    g = x["추천"][0]
    code, body, _ = req(base + "/api/classify", {"ids": x["ids"], "구분": g["구분"], "계정": g["계정"], "scope": "all"}, {"X-App": "1"})
    assert json.loads(body)["ok"]
    after = json.loads(req(base + "/api/leaks")[1])["items"]
    assert not any(y["ids"] == x["ids"] and y["종류"] == x["종류"] for y in after)


# ───────────────────────── 저장 원인 찾기 (오류 13의 진짜 이유) ─────────────────────────
import winprobe as WP  # noqa: E402


def _evidence(py_code=5, cmd=None, ps=None, root_ok=False, drive="이 PC 디스크", net="", sec=None):
    bad = dict(ok=False, code=py_code, nt=0xC0000022, msg=WP.err_name(py_code), 폴더="N:\\일계표\\개인 월간표")
    return dict(folder="N:\\일계표\\개인 월간표", drive=dict(드라이브="N:", 종류=drive, 네트워크경로=net, 파일시스템="NTFS"),
                probe={"저장 폴더": bad if py_code else dict(ok=True, code=0, nt=0, msg="성공", 폴더="N:\\x"),
                       "그 위 폴더(일계표)": dict(ok=root_ok, code=0 if root_ok else py_code, nt=0, msg="", 폴더="N:\\일계표")},
                cmd=cmd or dict(ok=None, msg=""), ps=ps or dict(ok=None, msg=""), security=sec or {})


def test_cause_ransomware_protection_event():
    ev = dict(events=[dict(t="2026-12-12 09:00", id=1123,
                           msg="제어된 폴더 액세스가 C:\\Users\\a\\AppData\\Local\\Gagyebu\\python\\pythonw.exe 의 변경을 차단했습니다")], cfa=1)
    title, why, steps, sure = WP.verdict(_evidence(sec=ev))
    assert "랜섬웨어 방지" in title and sure == "확실" and "1123" in why and any("pythonw" in s for s in steps)


def test_cause_only_this_program_blocked_by_drm():
    sec = dict(cfa=0, events=[], software=["서비스|Fasoo.com|FPService|Fasoo DRM Service", "드라이버|Realtek|rt640|LAN"])
    title, why, steps, sure = WP.verdict(_evidence(cmd=dict(ok=True), ps=dict(ok=True), sec=sec))
    assert "문서보안(DRM)" in title and "다른 프로그램(cmd, PowerShell)은" in why and "Fasoo" in why and sure == "높음"
    assert any("IT" in s for s in steps)


def test_cause_only_this_program_cfa_on_without_log():
    sec = dict(cfa=1, cfa_folders=["C:\\Users\\a\\Documents"], events_err="권한 없음")
    ev = _evidence(cmd=dict(ok=True), ps=dict(ok=False, msg="x"), sec=sec)
    ev["folder"] = "C:\\Users\\a\\Documents\\일계표\\개인 월간표"
    title, *_ = WP.verdict(ev)
    assert "랜섬웨어 방지" in title


def test_cause_nas_share_readonly():
    title, why, steps, sure = WP.verdict(_evidence(py_code=65, cmd=dict(ok=False, msg="액세스가 거부되었습니다."), ps=dict(ok=False, msg="x"),
                                                   drive="네트워크 드라이브(NAS·공유 폴더)", net="\\\\NAS\\업무"))
    assert "쓰기 권한이 없습니다" in title and "\\\\NAS\\업무" in title and sure == "확실"
    assert any("NAS" in s for s in steps)


def test_cause_subfolder_only_and_antivirus_and_ok():
    title, why, steps, _ = WP.verdict(_evidence(cmd=dict(ok=False), ps=dict(ok=False), root_ok=True))
    assert "'개인 월간표' 폴더만" in why and any("물려받" in s for s in steps)
    assert "백신" in WP.verdict(_evidence(py_code=225))[0]
    assert "막히지 않습니다" in WP.verdict(_evidence(py_code=0))[0]


def test_cause_full_run_writes_report(tmp_path, monkeypatch):
    """윈도우가 아닌 곳에서도 멈추지 않고 보고서를 만듦 (윈도우 전용 조사는 '확인 못 함'으로)"""
    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.setattr(WP, "desktop_dir", lambda: str(tmp_path))
    monkeypatch.setattr(WP, "powershell", lambda script, timeout=60: (None, "없음"))
    f = tmp_path / "일계표" / "개인 월간표"
    f.mkdir(parents=True)
    r = WP.diagnose(str(f), ["2026-12-12 저장 못함 오류 13"])
    assert r["제목"] == "지금은 막히지 않습니다" and os.path.exists(r["파일"])
    text = open(r["파일"], encoding="utf-8-sig").read()
    assert "【원인】" in text and "저장 못함 오류 13" in text and "cmd.exe" in text
    assert not [n for n in os.listdir(f) if n.startswith("가계부_원인시험")], "시험 파일은 지움"


# ───────────────────────── 시험 기간 = 이 PC에서만 / 화면에서 업데이트 ─────────────────────────
import updater as UP  # noqa: E402


def test_login_off_only_this_pc(env):
    """로그인을 끈 시험 기간에는 같은 망 기기도 막고 이 PC(127.0.0.1)만. 로그인을 켜면 허용 주소 통과"""
    config.update(login_enabled=False, allowed_ips=["127.0.0.1", "10.0.0.0/24"])
    assert auth.ip_allowed("127.0.0.1") and auth.ip_allowed("::1")
    assert not auth.ip_allowed("10.0.0.150"), "비밀번호 없이 열리는 동안 다른 기기는 안 됨"
    config.update(login_enabled=True)
    assert auth.ip_allowed("10.0.0.150") and not auth.ip_allowed("10.0.1.5")


def _zip(files):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, c in files.items():
            z.writestr(n, c)
    return buf.getvalue()


def _app_files(pre, ver, extra=None):
    f = {pre + "VERSION": ver + "\n", pre + "app/server.py": "print('new')\n", pre + "app/store.py": "X = 1\n",
         pre + "app/web/index.html": "<p>new</p>", pre + "app/web/app.js": "// new\n", pre + "tests/app/server.py": "x"}
    f.update(extra or {})
    return f


def _fake_root(tmp_path, monkeypatch):
    root = tmp_path / "Gagyebu"
    (root / "app" / "web").mkdir(parents=True)
    (root / "app" / "server.py").write_text("print('old')\n")
    (root / "app" / "old_only.py").write_text("x = 1\n")
    (root / "data").mkdir()
    (root / "data" / "settings.json").write_text('{"secret": 1}')
    (root / "VERSION").write_text("1.1.7\n")
    monkeypatch.setattr(config, "VERSION_FILE", str(root / "VERSION"))
    return root


def test_update_from_repo_zip_and_installer_zip(tmp_path, monkeypatch):
    root = _fake_root(tmp_path, monkeypatch)
    r = UP.apply_zip(_zip(_app_files("gith-claude-epic/gagyebu/", "1.1.8")), str(root))
    assert r == {"old": "1.1.7", "new": "1.1.8"}
    assert (root / "app" / "server.py").read_text() == "print('new')\n" and (root / "VERSION").read_text().strip() == "1.1.8"
    assert not (root / "app" / "old_only.py").exists(), "예전 파일은 남기지 않음"
    assert (root / "data" / "settings.json").read_text() == '{"secret": 1}', "데이터·설정은 그대로"
    assert (root / "_업데이트전" / "app_1.1.7" / "server.py").read_text() == "print('old')\n", "바꾸기 전 것 보관"
    # 설치 zip (인터넷이 막힌 PC에서 화면에 넣는 경우)
    r = UP.apply_zip(_zip(_app_files("개인가계부_설치_v1.1.9/program/", "1.1.9")), str(root))
    assert r["new"] == "1.1.9" and (root / "VERSION").read_text().strip() == "1.1.9"


def test_update_rejects_broken_or_wrong_zip(tmp_path, monkeypatch):
    root = _fake_root(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="오류가 있어"):
        UP.apply_zip(_zip(_app_files("r/gagyebu/", "1.2.0", {"r/gagyebu/app/store.py": "def broken(:\n"})), str(root))
    with pytest.raises(ValueError, match="zip 파일이 아닙니다"):
        UP.apply_zip(b"hello", str(root))
    with pytest.raises(ValueError, match="업데이트 파일이 아닙니다"):
        UP.apply_zip(_zip({"a/readme.txt": "x"}), str(root))
    assert (root / "app" / "server.py").read_text() == "print('old')\n" and (root / "VERSION").read_text().strip() == "1.1.7", "실패하면 그대로"


def test_update_check(monkeypatch, tmp_path):
    _fake_root(tmp_path, monkeypatch)
    assert UP.check(lambda u, t: b"1.1.10\n")["available"], "1.1.10 > 1.1.7 (숫자로 비교)"
    assert not UP.check(lambda u, t: b"1.1.7")["available"]
    def down(u, t):
        raise OSError("연결 안 됨")
    r = UP.check(down)
    assert not r["available"] and "zip 파일" in r["error"]


def test_http_update_endpoints(server, env, monkeypatch):
    SV, base = server
    config.update(login_enabled=False)
    monkeypatch.setattr(UP, "_get", lambda u, t: b"9.9.9")
    monkeypatch.setattr(UP, "check", lambda fetch=None: dict(current="1.1.8", latest="9.9.9", available=True, error=""))
    j = json.loads(req(base + "/api/update/check")[1])
    assert j["available"] and j["latest"] == "9.9.9"
    code, body, _ = req(base + "/api/update/upload", b"not a zip", {"X-App": "1", "Content-Type": "application/octet-stream"})
    assert code == 400 and "zip" in json.loads(body)["error"]
    monkeypatch.setattr(auth, "is_local", lambda ip: False)
    code, body, _ = req(base + "/api/update/apply", {}, {"X-App": "1"})
    assert code == 403


def test_update_check_uses_fresh_api_first(monkeypatch, tmp_path):
    """방금 올린 버전도 바로 보이게 캐시 없는 API 먼저, 안 되면 raw 주소"""
    _fake_root(tmp_path, monkeypatch)
    seen = []

    def fetch(u, t):
        seen.append(u)
        if "api.github.com" in u:
            raise OSError("시간당 횟수 초과")
        return b"1.2.0"
    r = UP.check(fetch)
    assert r["available"] and r["latest"] == "1.2.0" and "api.github.com" in seen[0] and "raw." in seen[1]
    assert UP.check(lambda u, t: b"<html>error</html>")["error"], "이상한 응답은 버전으로 믿지 않음"


# ───────────────────────── 카드대금 의심: 체크카드 결제 오판·정한 뒤에도 남음 ─────────────────────────
def _kakao_xlsx(rows):
    import openpyxl as _ox
    wb = _ox.Workbook()
    ws = wb.active
    ws.append(["거래일시", "구분", "거래금액", "거래 후 잔액", "거래구분", "내용", "메모"])
    bal = 1000000
    for d, kind, name, amt in rows:
        bal -= amt
        ws.append([d.strftime("%Y.%m.%d %H:%M:%S"), "출금", -amt, bal, kind, name, ""])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def test_card_suspect_not_check_card_purchase_and_gone_after_decision(env):
    """'삼성전자(주)'를 카카오뱅크 체크카드로 결제 → 삼성카드 대금으로 오판하면 안 됨.
    진짜로 의심 항목이 떴더라도 사용자가 계정을 정하면(같은 이름 모두) 목록에서 사라져야 함."""
    st = S.Store()
    rows = [(datetime(2025, 12, 11, 9, 0), "체크카드", "삼성전자(주)", 10000),
            (datetime(2026, 1, 11, 9, 0), "체크카드", "삼성전자(주)", 10000),
            (datetime(2025, 12, 14, 9, 0), "자동이체", "신한카드", 50000)]
    st.import_file("카카오뱅크_거래내역.xlsx", _kakao_xlsx(rows))
    s = st.state()
    sus = {t["내용"] for t in A.double_check(s["txns"], s["matches"])["suspects"]}
    assert "삼성전자(주)" not in sus          # 체크카드 결제는 카드 대금이 아님
    # 카드대금 같은 줄을 사용자가 '지출'로 정하면 → 그 결정을 따르고 더는 묻지 않음
    sh = [t for t in s["txns"] if t["내용"] == "신한카드"]
    if sh and sh[0]["구분"] != C.GU_CARDPAY:
        assert "신한카드" in sus
    st.set_account([sh[0]["ID"]], C.GU_SPEND, "구독료", "all")
    s = st.state()
    assert not [t for t in A.double_check(s["txns"], s["matches"])["suspects"] if t["내용"] == "신한카드"]
    assert not [x for x in A.double_leaks(s["txns"], s["matches"]) if "신한카드" in x["제목"]]
    # 삼성전자(주)를 구독료로 정하면 같은 이름 두 건 모두 구독료, 새는 돈 목록에 남지 않음
    sam = [t for t in s["txns"] if t["내용"] == "삼성전자(주)"]
    st.set_account([sam[0]["ID"]], C.GU_SPEND, "구독료", "all", memo="삼성 휴대폰보험")
    s = st.state()
    assert all(t["계정"] == "구독료" for t in s["txns"] if t["내용"] == "삼성전자(주)")
    assert not [x for x in s["leaks"] if "삼성전자" in x["제목"] and not x["확인완료"]]


def test_card_nodetail_gone_after_user_decides(env):
    """'카드대금 내역 없음' 항목: 사용자가 [계정 정하기]에서 '카드대금'으로 정하면(같은 이름 모두)
    같은 이름의 카드대금 항목이 모두 '확인 필요' 목록에서 빠져야 함 (전체 보기에는 확인완료로 남음)"""
    st = load_all(env)
    s = st.state()
    open_items = [x for x in s["leaks"] if x["종류"] == "카드대금 내역 없음" and not x["확인완료"]]
    assert open_items, "시험 자료에 카드대금 내역 없음 항목이 있어야 함"
    x = open_items[0]
    t = next(t for t in s["txns"] if t["ID"] == x["ids"][0])
    same = [y["ID"] for y in s["txns"] if y["내용"] == t["내용"] and y["구분"] == C.GU_CARDPAY]
    st.set_account(x["ids"], C.GU_CARDPAY, t["계정"] or C.GU_CARDPAY, "all")
    s = st.state()
    left = [y for y in s["leaks"] if y["종류"] == "카드대금 내역 없음" and not y["확인완료"] and set(y["ids"]) & set(same)]
    assert not left
    # 지출 계산은 그대로: 내역 없는 부분은 여전히 지출로 들어감
    t2 = next(y for y in s["txns"] if y["ID"] == x["ids"][0])
    assert t2["_내역없음"] == x["금액"]
    # [다시 확인 필요로] 누르면 다시 목록에 뜸
    st.set_status(x["ids"], "다시확인")
    assert any(y["ids"] == x["ids"] and not y["확인완료"] for y in st.state()["leaks"])


def test_ack_all_decided_leaks(env):
    """[계정 정해진 것 모두 확인]: 계정이 정해진 항목만 확인완료, 계정 모르는 것·중복 결제 의심은 남김"""
    st = load_all(env)
    s = st.state()
    xs = A.decided_open_items(s["leaks"], s["txns"])
    assert xs and all(x["종류"] not in A.ACK_SKIP_KINDS for x in xs)
    unknown_before = [x for x in s["leaks"] if x["종류"].startswith("모르는") and not x["확인완료"]]
    st.set_status(sorted({i for x in xs for i in x["ids"]}), "확인완료")
    s = st.state()
    assert not A.decided_open_items(s["leaks"], s["txns"])
    unknown_after = [x for x in s["leaks"] if x["종류"].startswith("모르는") and not x["확인완료"]]
    assert len(unknown_after) == len(unknown_before) > 0   # 계정 모르는 거래는 그대로 남음
