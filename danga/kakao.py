"""카톡 매출단가 관련 계산 도우미. (카톡 수집은 기존 프로그램이 하므로 여기서는 수집하지 않는다)

- norm        : 품명 비교용 정규화
- _prices     : 단가 문장에서 (금액, 별도/포함) 찾기
- back_cost   : 거래처에 준 매출단가 -> 그 거래처 마진으로 매입원가 역산
- format_quote: 거래처에 보내는 양식 문구
"""
import re
import core

_PRICE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*원")
_VAT = re.compile(r"(별도|포함)")
_FIBER = re.compile(r"COTTON|NYLON|MODAL|RAYON|POLY|SPAN|SILK|CASH|LINEN|WOOL|ACRYL|VISCOSE|TENCEL|LIN|면|나일론|폴리|레이온|모달|스판", re.I)


def norm(s):
    return re.sub(r"[\s\-_·]", "", (s or "")).lower()


def is_mix(line):
    # 'XXX2/48' 같은 번수 표기(2/48)는 혼용율이 아니다: 괄호 안 비율, %, 또는 섬유명 2개 이상일 때만
    return bool(re.search(r"\(\s*\d+(\s*/\s*\d+)+\s*\)", line) or "%" in line or len(_FIBER.findall(line)) >= 2)


def _prices(text):
    """한 단가 문장에서 (금액, 별도/포함) 쌍을 찾는다. 금액 가까이 있는 별도/포함 단어를 짝지음."""
    out = {}
    pr = [(m.start(), m.end(), float(m.group(1).replace(",", ""))) for m in _PRICE.finditer(text)]
    vt = [(m.start(), m.group(1)) for m in _VAT.finditer(text)]
    for s, e, v in pr:
        after = [(p - e, w) for p, w in vt if p >= e and p - e <= 14]
        before = [(s - p, w) for p, w in vt if p < s and s - p <= 14]
        pick = min(after)[1] if after else (min(before)[1] if before else None)
        if pick is None and len(vt) == 1 and len(pr) == 1:
            pick = vt[0][1]
        if pick:
            out["ex" if pick == "별도" else "inc"] = v
    return out


# ---------------------------------------------------------------- 역산: 매출단가 -> 매입원가
def back_cost(customer, price_ex, rules, freight=None):
    """거래처에 준 (부가세 별도, 운임 포함) 매출단가에서 그 거래처 마진으로 매입원가를 거꾸로 구한다.
    return (cost_krw, margin_pct, ambiguous)"""
    f = rules["freight_kg"] if freight is None else freight
    net = price_ex - f
    if customer in rules["fixed_rate"]:
        m = rules["fixed_rate"][customer]
        return net / (1 + m / 100), m, False
    if customer in rules["tiered_customers"]:
        ok = []
        for m in (rules["tier_rates"]["low"], rules["tier_rates"]["mid"], rules["tier_rates"]["high"]):
            c = net / (1 + m / 100)
            if core.margin_rate(customer, c, rules) == m:
                ok.append((c, m))
        if len(ok) == 1:
            return ok[0][0], ok[0][1], False
        if ok:                                         # 경계에서 둘 다 성립
            return ok[0][0], ok[0][1], True
        m = rules["tier_rates"]["mid"]                 # 어느 구간과도 안 맞음: 사람이 마진을 바꿔 준 단가일 수 있음
        return net / (1 + m / 100), m, True
    m = rules["default_rate"]
    return net / (1 + m / 100), m, False


def format_quote(cust_name, our_name, mix, unit, price_ex, price_inc, vat_mode, qdate):
    """거래처에 보내는 양식. vat_mode: ex | inc | both"""
    if vat_mode == "ex":
        p = f"{unit}/ {price_ex:,}원 부가세 별도 입니다."
    elif vat_mode == "inc":
        p = f"{unit}/ {price_inc:,}원 부가세 포함 입니다."
    else:
        p = f"{unit}/ {price_ex:,}원 부가세 별도\n{price_inc:,}원 부가세 포함 입니다."   # 두 줄
    lines = [cust_name, our_name, mix, p, qdate, "감사합니다."]
    return "\n".join(l for l in lines if l)
