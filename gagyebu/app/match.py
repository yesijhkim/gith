# -*- coding: utf-8 -*-
"""카드대금·페이 충전 ↔ 실제 사용내역 맞추기

통장에는 '현대카드 900,000' / '쿠팡페이 100,000' 처럼 한 줄만 찍혀서 무엇에 쓴 돈인지 알 수 없다.
 - 카드: 통장의 카드대금(일부결제·선결제·전체결제)을 카드 이용내역 파일의 사용 건과 날짜 순서로 맞춘다.
 - 페이: 통장의 페이 충전(또는 페이 계좌결제)을 그 페이의 사용내역(붙여넣기·직접입력·파일)과 맞춘다.

합계 계산:
 - 사용내역이 있는 만큼은 사용 건(가맹점별 계정)으로 지출에 들어가고, 통장의 카드대금·충전은 빠진다(이중 계산 방지).
 - 사용내역으로 설명되지 않는 금액(내역없음)은 일단 나간 돈으로 지출에 넣고 '확인' 목록에 올린다.
결과는 거래에 _맞춤, _내역없음, _맞춘내역(카드대금·충전 쪽), _미결제(사용 쪽) 으로 붙는다.
"""
import re
from collections import Counter, deque
from datetime import timedelta

from classify import GU_CARDPAY, GU_SPEND, is_card_txn

CARD_COS = [("현대", ("현대",)), ("삼성", ("삼성",)), ("신한", ("신한",)), ("국민", ("국민", "KB")), ("롯데", ("롯데",)),
            ("하나", ("하나",)), ("우리", ("우리카드",)), ("비씨", ("비씨", "BC")), ("농협", ("농협", "NH")),
            ("씨티", ("씨티",)), ("카카오", ("카카오뱅크카드",))]
PAY_PREFIX = "페이충전-"
PAY_USE = "페이사용"


def card_company(text):
    up = (text or "").upper()
    for co, kws in CARD_COS:
        if any(k.upper() in up for k in kws):
            return co
    return ""


def is_card_file_txn(t):
    """카드사 이용내역 파일에서 온 거래 (통장의 체크카드 결제는 아님)"""
    return t.get("출처", "").endswith("카드") and t.get("구분") != GU_CARDPAY


def is_pay_use(t):
    return t.get("거래구분") == PAY_USE


def wallet_of(t):
    a = t.get("계정") or ""
    return a[len(PAY_PREFIX):] if a.startswith(PAY_PREFIX) else ""


def reconcile(txns):
    """모든 카드·페이 묶음을 맞추고 묶음별 요약 목록을 돌려준다"""
    for t in txns:
        for k in ("_맞춤", "_내역없음", "_맞춘내역", "_미결제", "_묶음", "_선결제"):
            t.pop(k, None)
    groups = {}

    def grp(key, kind, name):
        return groups.setdefault(key, dict(이름=name, 종류=kind, fund=[], use=[]))

    card_sources = {}
    for t in txns:
        if is_card_file_txn(t):
            co = card_company(t["출처"]) or t["출처"]
            card_sources.setdefault(co, t["출처"])
            grp("카드:" + co, "카드", t["출처"])["use"].append(t)
        elif is_pay_use(t):
            grp("페이:" + t["출처"], "페이", t["출처"])["use"].append(t)
    for t in txns:
        if is_card_txn(t) or t["출금"] <= 0:
            continue
        if t["구분"] == GU_CARDPAY:
            co = card_company(t["내용"] + " " + (t.get("계정") or "") + " " + (t.get("메모") or ""))
            if not co and len(card_sources) == 1:
                co = next(iter(card_sources))
            co = co or "카드"
            grp("카드:" + co, "카드", card_sources.get(co, co + "카드" if co != "카드" else "카드(회사 모름)"))["fund"].append(t)
        elif t["구분"] == GU_SPEND and wallet_of(t):
            w = wallet_of(t)
            grp("페이:" + w, "페이", w)["fund"].append(t)

    out = []
    for key, g in sorted(groups.items()):
        if not g["fund"]:
            for u in g["use"]:
                u["_묶음"] = key
            continue  # 통장 쪽 결제가 없으면 맞출 것이 없음 (예: 카드 파일만 넣음 → 사용 건이 그대로 지출)
        out.append(_match(key, g))
    return out


PREPAY_RE = re.compile(r"선결제|즉시결제|일부결제|가상계좌|미리")
BILL_LAG = timedelta(days=14)  # 정기 결제일 대금은 대략 결제일 2주 전까지 쓴 것


def _card_match(g):
    """카드: 결제(정기·선결제)가 그 전까지 쓴 사용 건을 오래된 것부터 갚는다.
    정기 결제일 대금은 결제일 2주 전까지 쓴 것만, 선결제(일부 입금)는 그날까지 쓴 것을 갚는다."""
    funds = sorted(g["fund"], key=lambda t: t["일시"])
    days = Counter(t["일시"].day for t in funds)
    usual = days.most_common(1)[0][0] if days else 0
    uses = sorted(g["use"], key=lambda t: t["일시"])
    unpaid = []   # [거래, 남은 금액]
    credit = 0
    ui = 0
    for f in funds:
        prepay = bool(PREPAY_RE.search(f["내용"] + " " + (f.get("메모") or ""))) or (
            len(funds) >= 3 and min(abs(f["일시"].day - usual), 31 - abs(f["일시"].day - usual)) > 3)
        cut = f["일시"] if prepay else f["일시"] - BILL_LAG
        f["_선결제"] = prepay
        while ui < len(uses) and uses[ui]["일시"] <= cut:
            u = uses[ui]
            ui += 1
            u["_묶음"] = g["키"]
            amt = u["출금"] - u["입금"]
            if amt < 0:
                r = -amt
                while r > 0 and unpaid:
                    last = unpaid[-1]
                    take = min(r, last[1])
                    last[1] -= take
                    r -= take
                    if last[1] == 0:
                        unpaid.pop()
                credit += r
                continue
            if credit:
                take = min(credit, amt)
                credit -= take
                amt -= take
            if amt:
                unpaid.append([u, amt])
        amt = f["출금"]
        f["_맞춘내역"] = []
        f["_묶음"] = g["키"]
        while amt > 0 and unpaid:
            u = unpaid[0]
            take = min(amt, u[1])
            u[1] -= take
            amt -= take
            f["_맞춘내역"].append([u[0]["ID"], take])
            if u[1] == 0:
                unpaid.pop(0)
        f["_내역없음"] = amt
        f["_맞춤"] = f["출금"] - amt
    for u in uses[ui:]:
        u["_묶음"] = g["키"]
        unpaid.append([u, u["출금"] - u["입금"]])
    left = 0
    for u, a in unpaid:
        if a > 0:
            u["_미결제"] = a
            left += a
    return left


def _match(key, g):
    g["키"] = key
    card = g["종류"] == "카드"
    if card:
        left = _card_match(g)
        return _summary(key, g, left)
    ev = [(t["일시"], (0 if card else 1), 0, t) for t in g["use"]] + [(t["일시"], (1 if card else 0), 1, t) for t in g["fund"]]
    ev.sort(key=lambda e: (e[0], e[1]))
    fq, uq = deque(), deque()   # [거래, 남은 금액]
    credit = 0
    for _, _, is_fund, t in ev:
        t["_묶음"] = key
        if is_fund:
            amt = t["출금"]
            t["_맞춘내역"] = []
            while amt > 0 and uq:
                u = uq[0]
                take = min(amt, u[1])
                u[1] -= take
                amt -= take
                t["_맞춘내역"].append([u[0]["ID"], take])
                if u[1] == 0:
                    uq.popleft()
            if amt > 0:
                fq.append([t, amt])
            continue
        amt = t["출금"] - t["입금"]
        if amt < 0:  # 취소·환불: 아직 안 낸 사용액에서 빼고, 이미 냈으면 다음 결제가 줄어듦(적립)
            r = -amt
            while r > 0 and uq:
                last = uq[-1]
                take = min(r, last[1])
                last[1] -= take
                r -= take
                if last[1] == 0:
                    uq.pop()
            credit += r
            continue
        if credit:
            take = min(credit, amt)
            credit -= take
            amt -= take
        while amt > 0 and fq:
            f = fq[0]
            take = min(amt, f[1])
            f[1] -= take
            amt -= take
            f[0]["_맞춘내역"].append([t["ID"], take])
            if f[1] == 0:
                fq.popleft()
        if amt > 0:
            uq.append([t, amt])
    left = {id(f[0]): f[1] for f in fq}
    for t in g["fund"]:
        t["_내역없음"] = left.get(id(t), 0)
        t["_맞춤"] = t["출금"] - t["_내역없음"]
    for u in uq:
        u[0]["_미결제"] = u[1]
    return _summary(key, g, sum(u[1] for u in uq))


def _summary(key, g, left):
    uses = [t for t in g["use"]]
    funds = sorted(g["fund"], key=lambda t: t["일시"])
    use_sum = sum(t["출금"] - t["입금"] for t in uses)
    return dict(
        키=key, 이름=g["이름"], 종류=g["종류"],
        사용합계=use_sum, 사용건수=len(uses),
        결제합계=sum(t["출금"] for t in funds), 결제건수=len(funds),
        맞춤=sum(t["_맞춤"] for t in funds), 내역없음=sum(t["_내역없음"] for t in funds),
        미결제=left,
        사용기간=[min(t["일시"] for t in uses).strftime("%Y-%m-%d"), max(t["일시"] for t in uses).strftime("%Y-%m-%d")] if uses else None,
        결제기간=[funds[0]["일시"].strftime("%Y-%m-%d"), funds[-1]["일시"].strftime("%Y-%m-%d")],
        fund_ids=[t["ID"] for t in funds],
    )


def describe_links(t, by_id, limit=6):
    """카드대금·충전 한 건이 갚은(쓴) 사용 건 요약 글"""
    links = t.get("_맞춘내역") or []
    parts = []
    for i, (uid, amt) in enumerate(links):
        u = by_id.get(uid)
        if not u:
            continue
        if i >= limit:
            parts.append(f"외 {len(links) - limit}건")
            break
        full = u["출금"] - u["입금"]
        parts.append(f"{u['일시']:%m-%d} {u['내용']} {amt:,}" + ("" if amt == full else f"(/{full:,})"))
    return " · ".join(parts)
