# -*- coding: utf-8 -*-
"""합계·비교·새는 돈 점검 (엑셀과 웹이 같은 계산을 씀)"""
import re
import statistics
from collections import defaultdict
from datetime import datetime, timedelta

from classify import (GU_INCOME, GU_SPEND, GU_SAVE, GU_INVEST, GU_RETURN, GU_OWN, GU_CARDPAY, GU_ASSET, GU_LOAN,
                      GU_CHECK, is_card_txn, norm_name)

CHECK_ACCT = "확인필요(모르는 출금)"
CARD_NODETAIL = "카드대금(이용내역 없음)"


def spend_amount(t):
    """지출 합계에 들어가는 금액 (확인필요 출금도 일단 나간 돈으로 넣음)
    카드대금·페이 충전은 사용내역과 맞춘 뒤 '내역없음' 부분만 (나머지는 사용 건이 지출로 잡힘)"""
    if "_내역없음" in t:
        return t["_내역없음"]
    if t["구분"] == GU_SPEND:
        return t["금액"]
    if t["구분"] == GU_CHECK and t["출금"] > 0:
        return t["출금"]
    return 0


def spend_account(t):
    if t["구분"] == GU_CARDPAY:
        return CARD_NODETAIL
    return CHECK_ACCT if t["구분"] == GU_CHECK else t["계정"]


def summarize(txns):
    """한 달(또는 아무 묶음) 합계"""
    s = defaultdict(int)
    acct = defaultdict(lambda: [0, 0])  # 계정 → [금액, 건수]
    group = defaultdict(int)
    for t in txns:
        g = t["구분"]
        if g == GU_INCOME:
            s["수입"] += t["입금"] - t["출금"]
        elif g in (GU_SPEND, GU_CHECK):
            a = spend_amount(t)
            if g == GU_CHECK:
                if t["출금"] > 0:
                    s["확인필요출금"] += t["출금"]
                else:
                    s["확인필요입금"] += t["입금"]
                s["확인필요건수"] += 1
            if a:
                s["지출"] += a
                k = spend_account(t)
                acct[k][0] += a
                acct[k][1] += 1
                group[t.get("대분류") if g == GU_SPEND else "확인필요"] += a
                if g == GU_SPEND and t.get("고정변동") == "고정":
                    s["고정비"] += a
                else:
                    s["변동비"] += a
        elif g == GU_SAVE:
            s["저축"] += t["금액"]
        elif g == GU_INVEST:
            s["투자투입"] += t["금액"]
        elif g == GU_RETURN:
            s["투자회수"] += -t["금액"]
        elif g == GU_LOAN:
            s["대출상환"] += t["금액"]
        elif g == GU_ASSET:
            s["자산거래"] += t["금액"]
        elif g == GU_CARDPAY:
            s["카드대금"] += t["금액"]
            a = spend_amount(t)
            if a:  # 카드 이용내역으로 설명되지 않는 카드대금 → 일단 지출, 확인 필요
                s["지출"] += a
                s["변동비"] += a
                s["카드내역없음"] += a
                s["확인필요출금"] += a
                s["확인필요건수"] += 1
                acct[CARD_NODETAIL][0] += a
                acct[CARD_NODETAIL][1] += 1
                group["확인필요"] += a
        elif g == GU_OWN:
            s["본인이체"] += abs(t["금액"])
        if t.get("추정") and g == GU_SPEND:
            s["추정건수"] += 1
    s["순투자"] = s["투자투입"] - s["투자회수"]
    s["수입-지출"] = s["수입"] - s["지출"]
    s["저축률"] = round(s["수입-지출"] / s["수입"] * 100, 1) if s["수입"] > 0 else None
    accts = sorted(([k, v[0], v[1]] for k, v in acct.items()), key=lambda r: -r[1])
    groups = sorted(group.items(), key=lambda r: -r[1])
    return dict(s), accts, groups


def by_month(txns):
    m = defaultdict(list)
    for t in txns:
        m[t["월"]].append(t)
    return dict(sorted(m.items()))


def balance_flow(txns, start, end):
    """급여 주기 동안 통장 잔액(잔액 칸이 있는 계좌 합) 흐름과 주식 투입·회수 표시"""
    days = []
    d = datetime(start.year, start.month, start.day)
    last = {}
    seq = sorted((t for t in txns if t.get("잔액") is not None and not is_card_txn(t)), key=lambda t: t["일시"])
    # 시작 전 잔액: 주기 안 첫 거래의 거래 전 잔액
    for t in seq:
        if t["출처"] not in last:
            last[t["출처"]] = t["잔액"] + t["출금"] - t["입금"]
    if not last:
        return []
    i = 0
    marks = defaultdict(lambda: [0, 0, 0])
    for t in txns:
        k = t["일시"].strftime("%Y-%m-%d")
        if t["구분"] == GU_INVEST:
            marks[k][0] += t["금액"]
        elif t["구분"] == GU_RETURN:
            marks[k][1] += -t["금액"]
        elif t["구분"] == GU_INCOME:
            marks[k][2] += t["입금"] - t["출금"]
    while d <= end:
        nd = d + timedelta(days=1)
        while i < len(seq) and seq[i]["일시"] < nd:
            last[seq[i]["출처"]] = seq[i]["잔액"]
            i += 1
        k = d.strftime("%Y-%m-%d")
        days.append(dict(날짜=k, 잔액=sum(last.values()), 투자=marks[k][0], 회수=marks[k][1], 수입=marks[k][2]))
        d = nd
    return days


# ───────────────────────── 정기 결제 탐지 ─────────────────────────
def _merchant_key(t):
    n = norm_name(t["내용"])
    n = re.sub(r"\d{2,}", "", n)          # 승인번호·날짜 꼬리 제거
    n = re.sub(r"\(.*?\)|\[.*?\]", "", n)
    return n.strip()


def subscriptions(txns, today=None):
    """같은 곳에 비슷한 금액(±15%)이 3개월 이상 나가면 정기 결제로 본다"""
    out_t = [t for t in txns if spend_amount(t) > 0]
    groups = defaultdict(list)
    for t in out_t:
        groups[(_merchant_key(t), t["출처"])].append(t)
    res = []
    last_month = max((t["월"] for t in txns), default=None)
    for (name, src), ts in groups.items():
        if not name:
            continue
        months = defaultdict(list)
        for t in ts:
            months[t["월"]].append(spend_amount(t))
        if len(months) < 3:
            continue
        per = [sum(v) for _, v in sorted(months.items())]
        med = statistics.median(per)
        if med < 3000:
            continue
        # 정기결제는 한 달에 한 번: 대부분의 달에 1건이어야 함 (편의점·카페처럼 자주 가는 곳 제외)
        once = sum(1 for v in months.values() if len(v) == 1)
        if once < max(3, int(len(months) * 0.6)):
            continue
        steady = [p for p in per if abs(p - med) <= med * 0.15]
        if len(steady) < max(3, int(len(per) * 0.6)):
            continue
        ms = sorted(months)
        recent = per[-1]
        res.append(dict(
            가맹점=ts[-1]["내용"], 출처=src, 계정=spend_account(ts[-1]), 구분=ts[-1]["구분"],
            개월수=len(months), 처음=ms[0], 최근=ms[-1], 월평균=int(med), 연간=int(med * 12),
            최근금액=int(recent), 인상=(recent > med * 1.15 and len(per) >= 4),
            새로시작=(ms[0] >= _shift_month(last_month, -2)) if last_month else False,
            진행중=(ms[-1] >= _shift_month(last_month, -1)) if last_month else True,
            ids=[t["ID"] for t in ts],
        ))
    res.sort(key=lambda r: (-r["진행중"], -r["월평균"]))
    return res


def _shift_month(key, n):
    y, m = int(key[:4]), int(key[5:7]) + n
    while m < 1:
        y, m = y - 1, m + 12
    while m > 12:
        y, m = y + 1, m - 12
    return f"{y:04d}-{m:02d}"


# ───────────────────────── 새는 돈 점검 ─────────────────────────
HOW = {
    "송금": "은행 앱 → 거래내역 → 이 날짜의 거래를 눌러 '받는 분 계좌·이름'을 확인하세요. 식사비 정산·경조사·중고거래·빌려준 돈인지 떠올려 보고 계정을 정해 주세요.",
    "받은돈": "은행 앱 → 거래내역 → 이 거래를 눌러 '보낸 분'을 확인하세요. 용돈·정산받은 돈·환불·중고판매 중 무엇인지 정해 주세요. 정하기 전까지는 수입에 넣지 않습니다.",
    "자동이체": "금융결제원 '어카운트인포'(앱 또는 payinfo.or.kr)에서 내 모든 계좌의 자동이체를 한 번에 조회·해지할 수 있습니다. 출금 기관 이름으로 어디인지 확인하세요.",
    "카드": "카드사 앱 → 이용내역 → 이 가맹점을 누르면 업종·주소·전화번호가 나옵니다. 모르는 곳이면 카드사에 '이용 확인'을 요청하세요(부정사용 신고 가능).",
    "해외": "영문·해외 결제는 대부분 앱·온라인 구독입니다. 휴대폰의 Google Play/App Store → 구독, 그리고 카드사 앱의 '해외 이용내역'·'정기결제 관리'에서 확인·해지하세요.",
    "페이": "해당 페이 앱(네이버페이·카카오페이·토스 등) → 결제내역에서 실제로 무엇을 샀는지 확인하세요.",
    "현금": "현금 인출은 어디에 썼는지 기록이 남지 않습니다. 쓴 곳을 기억하면 계정을 정해 주세요(자주 나가면 체크카드 사용을 권장).",
    "수수료": "수수료·연체료는 줄일 수 있는 돈입니다. 은행 앱에서 수수료 면제 조건(급여이체·실적)이나 연체 원인을 확인하세요.",
    "중복": "같은 날 같은 곳에서 같은 금액이 두 번 결제되었습니다. 실제로 두 번 산 것이 아니면 카드사·가맹점에 취소를 요청하세요.",
    "큰지출": "이 계정의 평소 금액보다 훨씬 큽니다. 맞는 결제인지, 할부·잘못된 금액은 아닌지 확인하세요.",
    "정기": "매달 같은 금액이 나갑니다. 지금도 쓰고 있는 서비스인지 확인하고, 안 쓰면 해지하세요. 1년이면 연간 금액만큼 나갑니다.",
    "새가맹점": "이번에 처음 나온 곳입니다. 아는 결제인지만 확인하면 됩니다.",
    "카드대금": "카드사 앱(현대카드 앱 등) → 이용내역 → 이 결제 전 기간을 조회 → 엑셀로 저장해 [내역 넣기]에 넣으면 자동으로 맞춰집니다. "
              "선결제·즉시결제(일부 입금)는 카드 앱 → 결제 → 선결제/즉시결제 내역에서 어떤 이용 건을 갚았는지 볼 수 있습니다. "
              "연회비·할부수수료·리볼빙(일부결제금액 이월) 이자도 여기에 섞일 수 있으니 카드 명세서의 '수수료/이자' 칸도 확인하세요.",
    "추정": "이름만 보고 계정을 추정했습니다. 맞으면 [맞음]을, 다르면 계정을 골라 주세요. 한 번 정하면 계정사전에 저장되어 다음부터 자동으로 분류됩니다.",
}

PAY_HOW = {
    "쿠팡페이": "쿠팡 앱 → 마이쿠팡 → 쿠페이(쿠팡페이) → 쿠페이 머니 → 이용내역에서 충전·사용 내역을 봅니다. 산 물건은 마이쿠팡 → 주문목록.",
    "네이버페이": "네이버 앱 → 네이버페이 → 결제내역(또는 PC의 pay.naver.com → 결제내역). 충전금은 '포인트·머니 → 머니 이용내역'.",
    "카카오페이": "카카오톡 → 더보기 → 페이(또는 카카오페이 앱) → 페이머니/자산 → 거래내역. 결제한 곳은 '결제내역'.",
    "토스페이": "토스 앱 → 전체 → 토스페이 → 결제 내역(토스머니 충전은 토스 앱 → 내 계좌 → 토스머니 내역).",
    "스마일페이": "G마켓·옥션 앱 → 나의 쇼핑 → 스마일페이 → 이용내역(스마일캐시 충전·사용).",
    "온누리상품권": "온누리상품권 앱(또는 충전한 페이 앱) → 이용내역.",
}
PAY_HOW_COMMON = ("메뉴 이름은 앱 버전에 따라 조금 다를 수 있습니다. 사용내역을 화면에서 복사해 [카드·페이 맞추기 → 사용내역 붙여넣기]에 붙이거나 "
                  "하나씩 직접 넣으면, 충전한 돈이 어디에 쓰였는지 자동으로 맞춰집니다. (페이에 연결한 신용카드로 낸 건은 카드 명세서에 이미 있으니 넣지 마세요.)")


def pay_how(name):
    for k, v in PAY_HOW.items():
        if k[:2] in name:
            return v + " " + PAY_HOW_COMMON
    return "해당 페이 앱 → 결제내역/충전금(머니) 이용내역에서 확인하세요. " + PAY_HOW_COMMON


def acknowledged(t):
    """카드대금·페이 충전 줄을 사용자가 확인한 것: [정상 — 확인했음]을 눌렀거나,
    [계정 정하기]에서 직접 정했음(같은 이름 모두 → 계정사전 '정확' 항목). 이런 줄은 다시 묻지 않음."""
    st = t.get("확인상태") or ""
    return st == "확인완료" or (st != "다시확인" and user_decided(t))


def match_leaks(txns, matches):
    """카드대금·페이 충전 중 사용내역으로 설명되지 않는 돈"""
    by_id = {t["ID"]: t for t in txns}
    items = []
    for m in matches:
        funds = [by_id[i] for i in m["fund_ids"] if i in by_id and by_id[i].get("_내역없음", 0) >= 1000]
        if not funds:
            continue
        if m["종류"] == "카드":
            first = datetime.strptime(m["사용기간"][0], "%Y-%m-%d") if m["사용기간"] else None
            last = datetime.strptime(m["사용기간"][1], "%Y-%m-%d") if m["사용기간"] else None
            for t in funds:
                x = t["_내역없음"]
                if not first:
                    g = f"{m['이름']} 이용내역 파일을 아직 넣지 않아 무엇에 쓴 돈인지 모름"
                elif t["일시"] <= first + timedelta(days=45):
                    g = f"카드 이용내역 파일 시작({m['사용기간'][0]}) 전에 쓴 금액의 결제로 보임 — 그 전 달 이용내역을 넣으면 맞춰짐"
                elif t["일시"] > last + timedelta(days=20):
                    g = f"마지막 이용내역({m['사용기간'][1]}) 이후 기간의 카드 이용내역 파일이 빠짐"
                else:
                    g = "이용내역 중 빠진 기간이 있거나 연회비·할부수수료·이자"
                items.append(dict(종류="카드대금 내역 없음", 중요도="높음",
                                  제목=f"{m['이름']} 결제 {t['출금']:,}원 중 {x:,}원", 추정=g, 확인방법=HOW["카드대금"], 금액=x,
                                  날짜=t["일시"].strftime("%Y-%m-%d"), 월=t["월"], ids=[t["ID"]],
                                  확인완료=acknowledged(t)))
        else:
            x = sum(t["_내역없음"] for t in funds)
            g = ("충전한 돈으로 무엇을 샀는지 아직 입력되지 않음" if not m["사용건수"] else
                 "아직 안 쓴 충전금(페이에 남은 돈)이거나 사용내역 입력이 빠짐")
            items.append(dict(종류="페이 사용내역 없음", 중요도="보통",
                              제목=f"{m['이름']} 충전·결제 {len(funds)}건 중 {x:,}원", 추정=g, 확인방법=pay_how(m["이름"]), 금액=x,
                              날짜=min(t["일시"] for t in funds).strftime("%Y-%m-%d"), 월=funds[-1]["월"],
                              ids=[t["ID"] for t in funds], 확인완료=all(acknowledged(t) for t in funds)))
    return items


CARD_WORD = re.compile(r"카드|CARD", re.I)
# 거래구분이 이런 것이면 '카드로 물건을 산 것'(체크카드 결제 등)이지 카드 대금을 낸 것이 아님
CARD_PURCHASE = re.compile(r"체크|카드결제|카드승인|승인|일시불|할부|해외결제|간편결제")


def user_decided(t):
    """사용자가 화면에서 직접 정한 거래 (이 거래만 지정, 또는 계정사전 '정확' 항목)"""
    return bool(t.get("지정구분")) or str(t.get("근거", "")).startswith(("직접 지정", "계정사전(정확)"))


def double_check(txns, matches):
    """카드 이중 계산 점검: 카드 사용 건은 지출로 한 번, 통장의 카드대금은 '내역 없음' 부분만 지출에 들어가는지.
    또 통장 출금 중 카드대금 같아 보이는데 다른 계정으로 잡혀 이중 계산될 위험이 있는 것(의심)을 찾는다."""
    from match import card_company, is_card_file_txn
    out = []
    for m in matches:
        if m["종류"] != "카드":
            continue
        co = m["키"].split(":", 1)[1]
        use = [t for t in txns if is_card_file_txn(t) and t.get("_묶음") == m["키"]]
        pays = [t for t in txns if t["구분"] == GU_CARDPAY and t.get("_묶음") == m["키"] and t["출금"] > 0]
        use_spend = sum(spend_amount(t) for t in use)
        pay_total = sum(t["출금"] for t in pays)
        pay_counted = sum(spend_amount(t) for t in pays)
        nodetail = sum(t.get("_내역없음", 0) for t in pays)
        matched = sum(t.get("_맞춤", 0) for t in pays)
        ok = pay_counted == nodetail and matched + nodetail == pay_total
        out.append(dict(키=m["키"], 이름=m["이름"], 회사=co, 사용합계=use_spend, 사용건수=len(use), 대금합계=pay_total, 대금건수=len(pays),
                        맞춤=matched, 내역없음=nodetail, 지출에든대금=pay_counted, 정상=ok))
    sus = []
    for t in txns:
        if t["출금"] <= 0 or t["구분"] in (GU_CARDPAY,) or is_card_file_txn(t) or t.get("거래구분") == "페이사용":
            continue
        if user_decided(t):        # 사용자가 이미 정한 것은 다시 묻지 않음
            continue
        kind = t.get("거래구분", "") or ""
        if CARD_PURCHASE.search(kind):   # 예: 카카오뱅크 '체크카드'로 삼성전자(주)에서 결제 → 삼성카드 대금 아님
            continue
        text = f"{t['내용']} {t.get('메모', '')} {kind}"
        if CARD_WORD.search(text) and card_company(text) and t["구분"] in (GU_SPEND, GU_CHECK):
            sus.append(t)
    return dict(cards=out, suspects=sus)


def double_leaks(txns, matches):
    items = []
    for t in double_check(txns, matches)["suspects"]:
        items.append(dict(종류="카드대금 의심(이중 계산 위험)", 중요도="높음", 제목=f"{t['내용']} {t['출금']:,}원",
                          추정="카드 대금 같은데 '카드대금'으로 잡히지 않아, 카드 사용 건과 함께 두 번 지출로 계산될 수 있음",
                          확인방법="카드대금이 맞으면 [계정 정하기] → 구분 '카드대금'. 다음부터 같은 이름은 자동으로 카드대금이 됩니다.",
                          금액=t["출금"], 날짜=t["일시"].strftime("%Y-%m-%d"), 월=t["월"], ids=[t["ID"]],
                          확인완료=t.get("확인상태") == "확인완료"))
    return items


def sort_leaks(items):
    order = {"높음": 0, "보통": 1, "낮음": 2}
    items.sort(key=lambda x: (x["확인완료"], order[x["중요도"]], x["날짜"]))
    return items


PERSON_RE = re.compile(r"^[가-힣]{2,4}$")


def leaks(txns, subs=None, settings=None):
    """확인해야 할 거래 목록. 각 항목: 종류, 중요도(높음/보통/낮음), 추정, 확인방법, 거래들"""
    settings = settings or {}
    items = []

    def add(kind, level, title, guess, how, ts, amount=None):
        items.append(dict(종류=kind, 중요도=level, 제목=title, 추정=guess, 확인방법=how,
                          금액=int(amount if amount is not None else sum(abs(t["금액"]) for t in ts)),
                          날짜=min(t["일시"] for t in ts).strftime("%Y-%m-%d"),
                          월=ts[0]["월"], ids=[t["ID"] for t in ts],
                          확인완료=all(t.get("확인상태") == "확인완료" for t in ts)))

    # 모르는 거래: 같은 곳(이름)·같은 종류는 한 항목으로 묶음 → 한 번에 정하기
    groups = {}

    def add_unknown(kind, level, title, guess, how, ts):
        k = (kind, norm_name(title), guess)
        if k in groups:
            groups[k][5].extend(ts)
        else:
            groups[k] = [kind, level, title, guess, how, list(ts)]

    for t in txns:
        if t["구분"] != GU_CHECK:
            continue
        name, kind = t["내용"], t.get("거래구분", "")
        up = name.upper()
        if t["입금"] > 0:
            g = ("회사에서 들어온 급여 외 돈 (경비 정산·상여?)" if "회사 이름" in t.get("근거", "") else
                 "개인에게서 받은 돈으로 보임" if PERSON_RE.match(name) else "들어온 이유를 모르는 돈")
            add_unknown("모르는 입금", "보통", name, g, HOW["받은돈"], [t])
        elif is_card_txn(t):
            if re.search(r"[A-Z]{3,}", up) and not re.search(r"[가-힣]", name):
                add_unknown("모르는 결제", "높음", name, "해외·온라인 결제(구독 가능성)", HOW["해외"], [t])
            elif re.search(r"PAY|페이", up):
                add_unknown("모르는 결제", "보통", name, "간편결제로 산 물건", HOW["페이"], [t])
            else:
                add_unknown("모르는 결제", "높음", name, "업종을 알 수 없는 가맹점", HOW["카드"], [t])
        else:
            if re.search(r"CMS|자동이체|출금이체|펌뱅킹|자동납부", up + kind.upper()):
                add_unknown("모르는 출금", "높음", name, "자동이체로 빠져나간 돈", HOW["자동이체"], [t])
            elif re.search(r"ATM|현금|CD", up + kind.upper()):
                add_unknown("모르는 출금", "보통", name, "현금 인출", HOW["현금"], [t])
            elif PERSON_RE.match(name):
                add_unknown("모르는 출금", "높음", name, "개인에게 보낸 송금", HOW["송금"], [t])
            elif re.search(r"PAY|페이", up):
                add_unknown("모르는 출금", "보통", name, "간편결제 충전", HOW["페이"], [t])
            else:
                add_unknown("모르는 출금", "높음", name, "어디로 나갔는지 모르는 돈", HOW["송금"], [t])
    # 추정 분류 (계정은 정했지만 확실하지 않음) — 같은 곳은 한 항목
    for t in txns:
        if t["구분"] == GU_SPEND and t.get("추정") and t.get("추정") != "환불":
            add_unknown("추정 분류", "낮음", t["내용"], f"{t['계정']}로 추정 — {t['추정']}", HOW["추정"], [t])
    for kind, level, title, guess, how, ts in groups.values():
        add(kind, level, title, guess, how, ts)

    # 수수료·연체
    for t in txns:
        if t["구분"] == GU_SPEND and (t["계정"] in ("수수료", "대출이자") or re.search(r"연체|수수료", t["내용"])) and t["출금"] > 0:
            add("수수료", "보통", t["내용"], "줄일 수 있는 수수료·이자", HOW["수수료"], [t])

    # 중복 결제
    seen = defaultdict(list)
    for t in txns:
        if t["구분"] in (GU_SPEND, GU_CHECK) and t["출금"] > 0 and is_card_txn(t):
            seen[(t["출처"], norm_name(t["내용"]), t["출금"], t["일시"].date())].append(t)
    for (src, n, amt, d), ts in seen.items():
        if len(ts) >= 2:
            cancel = any(x["입금"] == amt and norm_name(x["내용"]) == n and abs((x["일시"].date() - d).days) <= 7
                         for x in txns)
            if not cancel:
                add("중복 결제 의심", "높음", ts[0]["내용"], f"같은 날 {len(ts)}번 결제", HOW["중복"], ts, amount=amt * (len(ts) - 1))

    # 평소보다 큰 지출
    per_acct = defaultdict(list)
    for t in txns:
        if t["구분"] == GU_SPEND and t["출금"] > 0:
            per_acct[t["계정"]].append(t["출금"])
    for t in txns:
        if t["구분"] != GU_SPEND or t["출금"] <= 0:
            continue
        vals = per_acct[t["계정"]]
        if len(vals) < 6:
            continue
        med = statistics.median(vals)
        if t["출금"] >= max(med * 5, 100000):
            add("큰 지출", "보통", t["내용"], f"{t['계정']} 평소(중간값 {med:,.0f}원)보다 큼", HOW["큰지출"], [t])

    # 정기 결제 (새로 생겼거나 금액이 오른 것만 경고, 나머지는 정기결제 목록에)
    for s in subs or []:
        if not s["진행중"]:
            continue
        ts = [t for t in txns if t["ID"] in set(s["ids"][-1:])]
        if not ts:
            continue
        if s["새로시작"]:
            add("새 정기결제", "높음", s["가맹점"], f"최근 시작된 매달 {s['월평균']:,}원 결제 (1년 {s['연간']:,}원)", HOW["정기"], ts, s["월평균"])
        elif s["인상"]:
            add("정기결제 금액 오름", "보통", s["가맹점"], f"평소 {s['월평균']:,}원 → 최근 {s['최근금액']:,}원", HOW["정기"], ts, s["최근금액"])

    order = {"높음": 0, "보통": 1, "낮음": 2}
    items.sort(key=lambda x: (x["확인완료"], order[x["중요도"]], x["날짜"]), reverse=False)
    return items


# 계정이 이미 정해졌으면 '확인됨'으로 한 번에 바꿀 수 있는 항목. 계정을 모르는 거래(확인필요)와
# 실제로 돈이 두 번 나갔을 수 있는 중복 결제 의심은 빼고 남김
ACK_SKIP_KINDS = ("중복 결제 의심",)


def decided_open_items(items, txns):
    """아직 확인 안 된 항목 중, 들어 있는 거래의 계정이 모두 정해진 것"""
    by_id = {t["ID"]: t for t in txns}
    out = []
    for x in items:
        if x["확인완료"] or x["종류"] in ACK_SKIP_KINDS:
            continue
        ts = [by_id[i] for i in x["ids"] if i in by_id]
        if ts and all(t["구분"] != GU_CHECK and (t.get("계정") or t["구분"]) not in ("", "미분류") for t in ts):
            out.append(x)
    return out


def year_rows(months_txns, year):
    """연간요약 행: 1~12월"""
    rows = []
    cum_in = cum_out = 0
    for m in range(1, 13):
        key = f"{year:04d}-{m:02d}"
        s, _, _ = summarize(months_txns.get(key, []))
        cum_in += s.get("수입", 0)
        cum_out += s.get("지출", 0)
        rows.append(dict(월=key, 수입=s.get("수입", 0), 지출=s.get("지출", 0), 고정비=s.get("고정비", 0),
                         변동비=s.get("변동비", 0), 수입_지출=s.get("수입-지출", 0), 저축=s.get("저축", 0),
                         대출상환=s.get("대출상환", 0), 투자투입=s.get("투자투입", 0), 투자회수=s.get("투자회수", 0),
                         순투자=s.get("순투자", 0), 확인필요=s.get("확인필요건수", 0), 확인필요출금=s.get("확인필요출금", 0),
                         누적수입=cum_in, 누적지출=cum_out, 거래수=len(months_txns.get(key, [])),
                         저축률=s.get("저축률")))
    return rows
