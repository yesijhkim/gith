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
    assert "다른 프로그램" in r["reason"] and "엑셀에서 열려" not in r["reason"], "엑셀 탓으로 잘못 알리지 않음"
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
    monkeypatch.setattr(auth, "ip_allowed", lambda ip, s=None: False)
    assert req(base + "/api/overview")[0] == 403
    monkeypatch.undo()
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
