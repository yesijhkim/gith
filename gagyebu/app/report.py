# -*- coding: utf-8 -*-
"""연도별 엑셀(개인월간표_YYYY.xlsx) 만들기.

시트 순서: 연간요약 → 01월 … 12월(월계표) → 확인필요 → 정기결제 → 카드·페이 → 거래원장 → 가져온파일 → 계정사전(맨 끝)
 - 월계표: 맨 위 몇 줄은 입금(수입), 그 아래는 계정별 지출 요약과 지출 상세 (지출이 대부분이므로)
 - 거래원장·계정사전이 이 프로그램의 데이터(DB)입니다. 월계표·연간요약은 거기서 매번 새로 만듭니다.
"""
from collections import defaultdict
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import analysis as A
import match as MT
from classify import (GU_ALL, GU_CHECK, GU_EXCLUDED, GU_INCOME, GU_LOAN, GU_SAVE, GU_ASSET, GU_SPEND, account_group)

LEDGER = "거래원장"
DICT = "계정사전"
FILES = "가져온파일"
LEDGER_COLS = ["ID", "월", "일시", "출처", "거래구분", "내용", "기관", "메모", "출금", "입금", "잔액", "구분", "계정",
               "대분류", "근거", "지정구분", "지정계정", "확인상태", "내메모", "원본파일", "가져온시각"]
DICT_COLS = ["순서", "키워드", "일치", "출처", "방향", "구분", "계정", "등록방법", "등록일", "사용횟수", "메모"]
FILE_COLS = ["서명", "파일", "출처", "거래", "신규", "기간", "가져온시각"]

NAVY = "1F3A5F"
HEAD_FILL = PatternFill("solid", fgColor=NAVY)
HEAD_FONT = Font(color="FFFFFF", bold=True)
SEC_FONT = Font(bold=True, size=13, color=NAVY)
TITLE_FONT = Font(bold=True, size=16, color=NAVY)
SUB_FILL = PatternFill("solid", fgColor="DCE6F1")
KPI_FILL = PatternFill("solid", fgColor="F2F5F9")
WARN_FILL = PatternFill("solid", fgColor="FCE4D6")
GUESS_FILL = PatternFill("solid", fgColor="FFF4CC")
GRAY_FILL = PatternFill("solid", fgColor="EFEFEF")
INC_FILL = PatternFill("solid", fgColor="E2F0D9")
MUTED = Font(italic=True, color="666666", size=9)
MONEY = '#,##0;[Red]-#,##0;"-"'
PCT = '0.0"%"'
THIN = Side(style="thin", color="D0D7E2")
BOX = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)


def _hdr(ws, row, headers, col=1):
    for j, h in enumerate(headers, col):
        c = ws.cell(row, j, h)
        c.fill, c.font, c.alignment = HEAD_FILL, HEAD_FONT, Alignment(horizontal="center", vertical="center")


def _money(c):
    c.number_format = MONEY


def _sum_row(ws, row, first, last, cols, label_col=1, label="합계"):
    ws.cell(row, label_col, label)
    for j in range(1, ws.max_column + 1):
        ws.cell(row, j).fill = SUB_FILL
        ws.cell(row, j).font = Font(bold=True)
    for j in cols:
        L = get_column_letter(j)
        c = ws.cell(row, j, f"=SUM({L}{first}:{L}{last})" if last >= first else 0)
        _money(c)


def _widths(ws, widths):
    for j, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(j)].width = w


def _kpis(ws, row, items):
    """[(이름, 값, 형식)] → 두 줄(이름/값) 칸"""
    for j, (name, val, fmt) in enumerate(items, 1):
        a = ws.cell(row, j, name)
        a.font, a.fill, a.alignment = Font(color="555555", size=9, bold=True), KPI_FILL, Alignment(horizontal="center")
        b = ws.cell(row + 1, j, val)
        b.font, b.fill, b.alignment = Font(bold=True, size=13), KPI_FILL, Alignment(horizontal="center")
        b.number_format = fmt or MONEY
        a.border = b.border = BOX


def _d(t):
    return t["일시"].strftime("%m-%d")


# ───────────────────────── 월계표 ─────────────────────────
def month_sheet(wb, key, mt, prev_accts, ytd_accts, ytd, period, settings):
    y, m = int(key[:4]), int(key[5:7])
    ws = wb.create_sheet(f"{m:02d}월")
    s, accts, _ = A.summarize(mt)
    basis = "급여 기준" if settings.get("month_basis", "급여") == "급여" else "달력 기준"
    ws.cell(1, 1, f"{y}년 {m}월 월계표").font = TITLE_FONT
    ws.cell(2, 1, f"기간 {period[0]:%Y-%m-%d} ~ {period[1]:%Y-%m-%d} ({basis})   ·   거래 {len(mt)}건   ·   "
                  f"자동 생성 — 고칠 때는 화면에서 하거나 '거래원장'의 지정계정 칸/'계정사전'을 고치세요").font = MUTED
    _kpis(ws, 4, [("수입", s.get("수입", 0), None), ("지출", s.get("지출", 0), None),
                  ("수입-지출", s.get("수입-지출", 0), None), ("고정비", s.get("고정비", 0), None),
                  ("변동비", s.get("변동비", 0), None), ("저축", s.get("저축", 0), None),
                  ("주식 순투자(제외)", s.get("순투자", 0), None), ("확인필요(건)", s.get("확인필요건수", 0), "0"),
                  ("연 누적 지출", ytd.get("지출", 0), None)])
    prev_total = sum(v for _, v, _ in prev_accts) if prev_accts else None
    note = f"연 누적 수입 {ytd.get('수입', 0):,}원 · 연 누적 지출 {ytd.get('지출', 0):,}원"
    if prev_total is not None:
        diff = s.get("지출", 0) - prev_total
        note += f" · 전월 대비 지출 {'+' if diff >= 0 else ''}{diff:,}원"
    if s.get("투자회수"):
        note += f" · 주식에서 다시 가져온 돈 {s['투자회수']:,}원(수입 아님)"
    ws.cell(6, 1, note).font = Font(color="333333", size=10)

    r = 8
    # ① 입금
    ws.cell(r, 1, "① 입금 (수입) — 들어온 돈").font = SEC_FONT
    r += 1
    _hdr(ws, r, ["날짜", "출처", "계정", "", "내용", "금액", "", "메모/근거"])
    r += 1
    inc = [t for t in mt if t["구분"] == GU_INCOME]
    first = r
    for t in inc:
        vals = [_d(t), t["출처"], t["계정"], "", t["내용"], t["입금"] - t["출금"], "", t.get("내메모") or t["근거"]]
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v)
            c.fill = INC_FILL
        _money(ws.cell(r, 6))
        r += 1
    if not inc:
        ws.cell(r, 5, "(이 달 수입 없음)").font = MUTED
        r += 1
    _sum_row(ws, r, first, r - 1 if inc else first - 1, [6], label="수입 합계")
    r += 1
    unk_in = [t for t in mt if t["구분"] == GU_CHECK and t["입금"] > 0]
    if unk_in:
        ws.cell(r, 1, f"※ 수입에 넣지 않은 모르는 입금 {len(unk_in)}건 {sum(t['입금'] for t in unk_in):,}원 — '확인필요' 시트에서 확인").font = Font(color="C0504D", size=10)
        r += 1
    r += 1
    # ② 계정별 지출 요약
    ws.cell(r, 1, "② 계정별 지출 요약 — 어디에 얼마 썼나").font = SEC_FONT
    r += 1
    _hdr(ws, r, ["대분류", "계정", "고정/변동", "건수", "", "금액", "비중", "전월", "증감", "연 누적"])
    r += 1
    prev = {k: v for k, v, _ in (prev_accts or [])}
    ytdm = {k: v for k, v, _ in (ytd_accts or [])}
    total = s.get("지출", 0) or 1
    first = r
    for acct, amt, cnt in accts:
        grp, fv = (("확인필요", "") if acct == A.CHECK_ACCT else account_group(acct))
        pv = prev.get(acct, 0) if prev_accts is not None else None
        vals = [grp, acct, fv, cnt, "", amt, round(amt / total * 100, 1), pv, (amt - pv) if pv is not None else None, ytdm.get(acct, 0)]
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v)
            if acct == A.CHECK_ACCT:
                c.fill = WARN_FILL
        for j in (6, 8, 9, 10):
            _money(ws.cell(r, j))
        ws.cell(r, 7).number_format = PCT
        r += 1
    _sum_row(ws, r, first, r - 1, [6, 8, 9, 10], label="지출 합계")
    ws.cell(r, 4, f"=SUM(D{first}:D{r - 1})" if r > first else 0)
    r += 2
    # ③ 지출 상세
    ws.cell(r, 1, "③ 지출 상세 (주황 = 모르는 돈 · 노랑 = 이름으로 추정)").font = SEC_FONT
    r += 1
    _hdr(ws, r, ["날짜", "출처", "대분류", "계정", "내용", "금액", "고정/변동", "근거", "확인"])
    hdr_row = r
    r += 1
    sp = sorted((t for t in mt if A.spend_amount(t) != 0 or t["구분"] == GU_SPEND), key=lambda t: t["일시"])
    first = r
    for t in sp:
        chk = t["구분"] == GU_CHECK
        if "_내역없음" in t:
            chk = chk or t["_내역없음"] > 0 and t["구분"] != GU_SPEND
            note = (f"{t['출금']:,}원 중 사용내역과 맞춘 {t['_맞춤']:,}원 빼고 남은 {t['_내역없음']:,}원 ('카드·페이' 시트)"
                    if t["_맞춤"] else f"{t['출금']:,}원 — 사용내역 없음 ('카드·페이' 시트)")
        else:
            note = t.get("내메모") or t["근거"]
        vals = [_d(t), t["출처"], "확인필요" if chk else t.get("대분류", ""), A.spend_account(t), t["내용"],
                A.spend_amount(t), "" if chk else t.get("고정변동", ""), note, t.get("확인상태", "")]
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v)
            if chk:
                c.fill = WARN_FILL
            elif t.get("추정") and t["추정"] != "환불":
                c.fill = GUESS_FILL
        _money(ws.cell(r, 6))
        r += 1
    _sum_row(ws, r, first, r - 1, [6], label="지출 합계")
    if r > first:
        ws.auto_filter.ref = f"A{hdr_row}:I{r - 1}"
    r += 2
    # ④ 저축·대출·자산
    keep = [t for t in mt if t["구분"] in (GU_SAVE, GU_LOAN, GU_ASSET)]
    if keep:
        ws.cell(r, 1, "④ 저축·대출상환·자산거래 (지출 합계와 따로)").font = SEC_FONT
        r += 1
        _hdr(ws, r, ["날짜", "출처", "구분", "계정", "내용", "금액", "", "근거"])
        r += 1
        first = r
        for t in sorted(keep, key=lambda t: t["일시"]):
            for j, v in enumerate([_d(t), t["출처"], t["구분"], t["계정"], t["내용"], t["금액"], "", t["근거"]], 1):
                ws.cell(r, j, v)
            _money(ws.cell(r, 6))
            r += 1
        _sum_row(ws, r, first, r - 1, [6], label="합계")
        r += 2
    # ⑤ 합계에서 뺀 거래
    exc = [t for t in mt if t["구분"] in GU_EXCLUDED]
    ws.cell(r, 1, "⑤ 합계에서 뺀 거래 — 주식 투입·회수, 내 계좌끼리 이체, 카드대금 (수입·지출 아님)").font = SEC_FONT
    r += 1
    _hdr(ws, r, ["날짜", "출처", "구분", "계정", "내용", "출금", "입금", "이유"])
    r += 1
    first = r
    for t in sorted(exc, key=lambda t: t["일시"]):
        why = t["근거"]
        if "_내역없음" in t:
            why = f"카드 이용내역과 맞춤 {t['_맞춤']:,}원" + (f" · 내역 없음 {t['_내역없음']:,}원은 지출에 넣음" if t["_내역없음"] else "")
        for j, v in enumerate([_d(t), t["출처"], t["구분"], t["계정"], t["내용"], t["출금"], t["입금"], why], 1):
            c = ws.cell(r, j, v)
            c.fill = GRAY_FILL
        _money(ws.cell(r, 6))
        _money(ws.cell(r, 7))
        r += 1
    if exc:
        _sum_row(ws, r, first, r - 1, [6, 7], label="합계")
        r += 1
    ws.cell(r + 1, 1, f"주식 투입 {s.get('투자투입', 0):,}원 − 주식에서 가져온 돈 {s.get('투자회수', 0):,}원 = 순투자 {s.get('순투자', 0):,}원. "
                      "주식에서 다시 가져와 쓴 돈은 수입이 아니고, 그 돈으로 쓴 것만 지출에 들어갑니다.").font = MUTED
    _widths(ws, [13, 13, 14, 20, 36, 14, 15, 30, 14, 14])
    ws.freeze_panes = "A7"
    ws.sheet_view.zoomScale = 90
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    return ws


# ───────────────────────── 연간요약 ─────────────────────────
def year_sheet(ws, year, months_txns, periods, settings):
    rows = A.year_rows(months_txns, year)
    ws.title = "연간요약"
    basis = (f"급여 기준 (매달 급여일 {settings.get('salary_day', 10)}일 전후 실제 입금일부터 다음 급여 전날까지가 한 달)"
             if settings.get("month_basis", "급여") == "급여" else "달력 기준 (1일~말일)")
    ws.cell(1, 1, f"{year}년 개인 월간표 — 연간 요약").font = TITLE_FONT
    ws.cell(2, 1, f"월 기준: {basis}   ·   만든 시각 {datetime.now():%Y-%m-%d %H:%M}").font = MUTED
    yi = sum(r["수입"] for r in rows)
    yo = sum(r["지출"] for r in rows)
    nm = sum(1 for r in rows if r["거래수"]) or 1
    _kpis(ws, 4, [("연간 수입", yi, None), ("연간 지출", yo, None), ("수입-지출", yi - yo, None),
                  ("월평균 지출", int(yo / nm), None), ("저축률", round((yi - yo) / yi * 100, 1) if yi > 0 else 0, PCT),
                  ("주식 순투자(제외)", sum(r["순투자"] for r in rows), None),
                  ("확인필요(건)", sum(r["확인필요"] for r in rows), "0")])
    r = 8
    ws.cell(r - 1, 1, "월별 합계").font = SEC_FONT
    cols = ["월", "기간", "수입", "지출", "고정비", "변동비", "수입-지출", "저축률", "저축", "대출상환", "주식 투입",
            "주식 회수", "순투자", "누적 수입", "누적 지출", "확인필요(건)", "확인필요 출금"]
    _hdr(ws, r, cols)
    first = r + 1
    for i, row in enumerate(rows):
        rr = first + i
        p = periods.get(row["월"])
        vals = [f"{int(row['월'][5:])}월", f"{p[0]:%m/%d}~{p[1]:%m/%d}" if p else "", row["수입"], row["지출"], row["고정비"],
                row["변동비"], row["수입_지출"], row["저축률"], row["저축"], row["대출상환"], row["투자투입"], row["투자회수"],
                row["순투자"], row["누적수입"], row["누적지출"], row["확인필요"], row["확인필요출금"]]
        for j, v in enumerate(vals, 1):
            c = ws.cell(rr, j, v)
            if j >= 3 and j != 8 and j != 16:
                _money(c)
        ws.cell(rr, 8).number_format = PCT
        if row["확인필요"]:
            ws.cell(rr, 16).fill = WARN_FILL
    last = first + 11
    _sum_row(ws, last + 1, first, last, [3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 17], label="합계")
    ws.cell(last + 1, 16, f"=SUM(P{first}:P{last})")
    ws.cell(last + 1, 14, None)
    ws.cell(last + 1, 15, None)
    # 계정별 월 지출
    r = last + 4
    ws.cell(r - 1, 1, "계정별 월 지출 — 줄일 곳 찾기 (큰 순서)").font = SEC_FONT
    piv = defaultdict(lambda: [0] * 12)
    for key, mt in months_txns.items():
        if int(key[:4]) != year:
            continue
        for t in mt:
            a = A.spend_amount(t)
            if a:
                piv[A.spend_account(t)][int(key[5:]) - 1] += a
    _hdr(ws, r, ["대분류", "계정"] + [f"{m}월" for m in range(1, 13)] + ["합계", "월평균"])
    first = r + 1
    for i, (acct, vals) in enumerate(sorted(piv.items(), key=lambda kv: -sum(kv[1]))):
        rr = first + i
        grp = "확인필요" if acct == A.CHECK_ACCT else account_group(acct)[0]
        ws.cell(rr, 1, grp)
        ws.cell(rr, 2, acct)
        for m in range(12):
            _money(ws.cell(rr, 3 + m, vals[m]))
        _money(ws.cell(rr, 15, f"=SUM(C{rr}:N{rr})"))
        _money(ws.cell(rr, 16, round(sum(vals) / nm)))
        if acct == A.CHECK_ACCT:
            for j in range(1, 17):
                ws.cell(rr, j).fill = WARN_FILL
    lastp = first + len(piv) - 1
    _sum_row(ws, lastp + 1, first, lastp, list(range(3, 17)), label="합계")
    r = lastp + 3
    for i, n in enumerate([
        "※ 지출 = 카드 사용(취소·환불 차감) + 체크카드 + 페이충전 + 계좌 이체 지출 + 모르는 출금(확인필요) − 실비 보험금",
        "※ 주식으로 보낸 돈(투자)과 주식에서 다시 가져온 돈(투자회수)은 수입·지출 어디에도 넣지 않습니다. 가져온 돈으로 쓴 것만 지출입니다.",
        "※ 내 계좌끼리 이체(본인이체)와 카드대금 납부(카드 사용액과 이중 계산)도 뺍니다. 모르는 입금은 확인 전까지 수입에 넣지 않습니다.",
        "※ 이 시트와 월 시트는 프로그램이 매번 새로 만듭니다. 데이터는 '거래원장'과 '계정사전'에 있습니다.",
        "※ 거래원장의 '지정구분/지정계정' 칸에 적으면 그 거래만 바뀌고, 계정사전에 줄을 넣으면 같은 거래가 모두 바뀝니다.",
    ]):
        ws.cell(r + i, 1, n).font = MUTED
    _widths(ws, [14, 22, 14, 14, 14, 15, 17, 14, 12, 12, 12, 12, 12, 13, 13, 12, 13])
    ws.freeze_panes = "A4"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.sheet_view.zoomScale = 90


# ───────────────────────── 확인필요 / 정기결제 ─────────────────────────
def check_sheet(wb, items, year):
    ws = wb.create_sheet("확인필요")
    ws.cell(1, 1, f"{year}년 확인할 거래 — 모르는 돈·새는 돈").font = TITLE_FONT
    ws.cell(2, 1, "화면의 [새는 돈 점검]에서 계정을 정하거나 '정상'으로 표시하면 여기서 빠지거나 '확인완료'로 바뀝니다.").font = MUTED
    _hdr(ws, 4, ["중요도", "종류", "날짜", "내용", "금액", "추정", "확인 방법", "상태"])
    r = 5
    for it in items:
        if int(it["월"][:4]) != year:
            continue
        vals = [it["중요도"], it["종류"], it["날짜"], it["제목"], it["금액"], it["추정"], it["확인방법"],
                "확인완료" if it["확인완료"] else "확인 필요"]
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v)
            c.alignment = Alignment(vertical="top", wrap_text=(j == 7))
            if not it["확인완료"]:
                c.fill = WARN_FILL if it["중요도"] == "높음" else (GUESS_FILL if it["중요도"] == "보통" else PatternFill())
        _money(ws.cell(r, 5))
        r += 1
    if r == 5:
        ws.cell(5, 4, "확인할 거래가 없습니다.")
    else:
        ws.auto_filter.ref = f"A4:H{r - 1}"
    _widths(ws, [8, 14, 11, 30, 13, 34, 70, 10])
    ws.freeze_panes = "A5"


def subs_sheet(wb, subs):
    ws = wb.create_sheet("정기결제")
    ws.cell(1, 1, "매달 나가는 돈 (정기결제·자동이체 자동 탐지)").font = TITLE_FONT
    ws.cell(2, 1, "같은 곳에 비슷한 금액이 3개월 이상 나간 것. 안 쓰는 서비스는 해지하면 '연간' 금액만큼 아낍니다.").font = MUTED
    _hdr(ws, 4, ["가맹점/내용", "출처", "계정", "개월수", "처음", "최근", "월평균", "1년이면", "최근 금액", "상태"])
    r = 5
    for s in subs:
        st = "새로 시작" if s["새로시작"] else ("금액 오름" if s["인상"] else ("진행 중" if s["진행중"] else "끝난 것 같음"))
        for j, v in enumerate([s["가맹점"], s["출처"], s["계정"], s["개월수"], s["처음"], s["최근"], s["월평균"], s["연간"],
                               s["최근금액"], st], 1):
            c = ws.cell(r, j, v)
            if st in ("새로 시작", "금액 오름"):
                c.fill = WARN_FILL
            elif st == "끝난 것 같음":
                c.font = Font(color="999999")
        for j in (7, 8, 9):
            _money(ws.cell(r, j))
        r += 1
    if r > 5:
        _sum_row(ws, r, 5, r - 1, [7, 8], label="합계(끝난 것 포함)")
    _widths(ws, [32, 11, 18, 8, 10, 10, 12, 13, 12, 13])
    ws.freeze_panes = "A5"


def match_sheet(wb, matches, all_txns, year):
    ws = wb.create_sheet("카드·페이")
    ws.cell(1, 1, "카드대금·페이 충전 맞추기 — 통장에서 나간 큰 돈이 실제로 무엇에 쓰였는지").font = TITLE_FONT
    ws.cell(2, 1, "통장의 카드대금(일부·선결제·전체결제)과 페이 충전을 카드 이용내역·페이 사용내역과 날짜 순서로 맞춥니다. "
                  "맞춘 만큼은 사용 건이 지출로 잡히고, '내역 없음'은 일단 지출에 넣고 확인 목록에 올립니다.").font = MUTED
    by_id = {t["ID"]: t for t in all_txns}
    r = 4
    shown = False
    for m in matches:
        funds = [by_id[i] for i in m["fund_ids"] if i in by_id and int(by_id[i]["월"][:4]) == year]
        if not funds:
            continue
        shown = True
        ws.cell(r, 1, f"{m['이름']} ({m['종류']}) — 위 합계는 전체 기간, 아래 표는 {year}년분").font = SEC_FONT
        r += 1
        last_lbl = "아직 안 낸 사용액" if m["종류"] == "카드" else "충전 없이 쓴 금액(포인트 등)"
        _kpis(ws, r, [("사용내역 합계", m["사용합계"], None), ("결제·충전 합계", m["결제합계"], None), ("맞춘 금액", m["맞춤"], None),
                      ("내역 없음", m["내역없음"], None), (last_lbl, m["미결제"], None),
                      ("사용내역 기간", " ~ ".join(m["사용기간"]) if m["사용기간"] else "없음", "@")])
        r += 3
        _hdr(ws, r, ["날짜", "통장", "내용", "결제·충전", "맞춘 금액", "내역 없음", "맞춘 사용내역 (날짜 가맹점 금액)"])
        r += 1
        first = r
        for t in funds:
            vals = [_d(t), t["출처"], t["내용"], t["출금"], t["_맞춤"], t["_내역없음"], MT.describe_links(t, by_id, 15)]
            for j, v in enumerate(vals, 1):
                c = ws.cell(r, j, v)
                c.alignment = Alignment(vertical="top", wrap_text=(j == 7))
                if t["_내역없음"]:
                    c.fill = WARN_FILL
            for j in (4, 5, 6):
                _money(ws.cell(r, j))
            r += 1
        _sum_row(ws, r, first, r - 1, [4, 5, 6], label="합계")
        r += 3
    if not shown:
        ws.cell(4, 1, "통장에서 나간 카드대금·페이 충전이 없습니다.")
    _widths(ws, [16, 16, 22, 15, 15, 15, 90])
    ws.freeze_panes = "A4"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


# ───────────────────────── 데이터 시트 ─────────────────────────
def ledger_sheet(wb, txns):
    ws = wb.create_sheet(LEDGER)
    ws.append(LEDGER_COLS)
    _hdr(ws, 1, LEDGER_COLS)
    for t in sorted(txns, key=lambda t: (t["일시"], t["출처"], t["ID"])):
        ws.append([t.get(c) if c != "일시" else t["일시"] for c in LEDGER_COLS])
    n = ws.max_row
    for row in ws.iter_rows(min_row=2, max_row=n):
        row[2].number_format = "yyyy-mm-dd hh:mm:ss"
        for j in (8, 9, 10):
            row[j].number_format = MONEY
        if row[11].value == GU_CHECK:
            row[11].fill = WARN_FILL
        for j in (15, 16, 17, 18):  # 사람이 적는 칸
            row[j].fill = GUESS_FILL
    _widths(ws, [14, 9, 18, 11, 12, 30, 12, 16, 12, 12, 12, 10, 20, 12, 30, 10, 14, 10, 18, 26, 16])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(LEDGER_COLS))}{max(n, 2)}"
    dv = DataValidation(type="list", formula1='"' + ",".join(GU_ALL) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"P2:P{max(n, 2) + 500}")
    dv2 = DataValidation(type="list", formula1='"확인완료"', allow_blank=True)
    ws.add_data_validation(dv2)
    dv2.add(f"R2:R{max(n, 2) + 500}")


def files_sheet(wb, files):
    ws = wb.create_sheet(FILES)
    ws.append(FILE_COLS)
    _hdr(ws, 1, FILE_COLS)
    for f in sorted(files, key=lambda f: f.get("가져온시각", "")):
        ws.append([f.get(c) for c in FILE_COLS])
    _widths(ws, [30, 40, 12, 8, 8, 26, 17])
    ws.freeze_panes = "A2"


def dict_sheet(wb, dictionary):
    ws = wb.create_sheet(DICT)
    ws.append(DICT_COLS)
    _hdr(ws, 1, DICT_COLS)
    for i, e in enumerate(dictionary, 1):
        ws.append([i] + [e.get(c, "") if c != "사용횟수" else e.get("_사용", e.get("사용횟수", 0)) for c in DICT_COLS[1:]])
    n = max(ws.max_row, 2) + 1000
    for col, opts in (("C", "포함,정확"), ("D", "전체,계좌,카드,우리은행,카카오뱅크,현대카드"), ("E", "전체,입금,출금"),
                      ("F", ",".join(GU_ALL))):
        dv = DataValidation(type="list", formula1=f'"{opts}"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{n}")
    _widths(ws, [6, 46, 7, 11, 7, 10, 24, 11, 17, 9, 30])
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:K{max(ws.max_row, 2)}"
    ws.sheet_properties.tabColor = "1F3A5F"


def build_workbook(year, all_txns, starts, dictionary, files, leaks_items, subs, settings, matches=None):
    """한 해 엑셀 통합문서를 만든다. all_txns: 분류·월 배정이 끝난 전체 거래(전년 비교용 포함)"""
    from classify import period_of
    months_all = A.by_month(all_txns)
    year_txns = [t for t in all_txns if int(t["월"][:4]) == year]
    months = {k: v for k, v in months_all.items() if int(k[:4]) == year}
    periods = {k: period_of(k, starts, settings) for k in [f"{year:04d}-{m:02d}" for m in range(1, 13)]}
    wb = Workbook()
    year_sheet(wb.active, year, months_all, periods, settings)
    ytd = defaultdict(int)
    ytd_acct = defaultdict(lambda: [0, 0])
    for key in sorted(months):
        mt = months[key]
        s, accts, _ = A.summarize(mt)
        ytd["수입"] += s.get("수입", 0)
        ytd["지출"] += s.get("지출", 0)
        for k, v, c in accts:
            ytd_acct[k][0] += v
            ytd_acct[k][1] += c
        pk = A._shift_month(key, -1)
        prev = A.summarize(months_all[pk])[1] if pk in months_all else None
        month_sheet(wb, key, mt, prev, [[k, v[0], v[1]] for k, v in ytd_acct.items()], ytd, periods[key], settings)
    check_sheet(wb, leaks_items, year)
    subs_sheet(wb, subs)
    match_sheet(wb, matches or [], all_txns, year)
    ledger_sheet(wb, year_txns)
    files_sheet(wb, files)
    dict_sheet(wb, dictionary)
    wb.active = 0
    return wb
