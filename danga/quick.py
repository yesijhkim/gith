"""맨 아래 '단가 계산하기' 칸: 위챗으로 받은 매입 단가 글을 붙여넣으면 거래처 단가로 계산해서
카톡에 바로 붙여넣을 문구를 만든다. (계산은 core.calculate 를 그대로 사용)

- 매입 통화: 줄마다 표시(元/¥/RMB, $/USD, 원/₩/KRW)를 보고 자동 구분. 표시가 없으면 화면에서 고른 기본 통화.
- 위안(RMB) : 위안 × 위안환율 = 원가(원) -> 위안 경로(운송료 KG당 가산)
- 원화(KRW) : 원가 그대로 -> 위안 경로와 같은 식, 운송료 기본 0
- 달러(USD) : 달러 경로(LCL/FCL, 가산계수 1.18)
- 거래처에 달러로 줄 때: 원화 매출단가 ÷ 달러환율 (소수 둘째 자리 반올림)
"""
import re
from decimal import Decimal, ROUND_HALF_UP
import core

NUM = r"(\d[\d,]*(?:\.\d+)?)"
# (통화, 숫자 앞에 오는 표시, 숫자 뒤에 오는 표시). ¥ $ ₩ 는 앞에만 본다('2/48 ¥31' 에서 48을 잡지 않도록)
_CUR_MARK = [
    ("RMB", r"RMB|CNY|人民币|¥|￥", r"RMB|CNY|元|块|위안"),
    ("USD", r"USD|US\$|美金|美元|\$", r"USD|美金|美元|달러|불"),
    ("KRW", r"KRW|₩", r"KRW|韩币|원"),
]
# 통화 표시가 숫자 앞 또는 뒤에 붙은 금액
_WITH_CUR = [(c, re.compile(rf"(?:{a})\s*[:：]?\s*{NUM}|{NUM}\s*(?:{b})", re.I)) for c, a, b in _CUR_MARK]
# '단가: 23.5', '价格 23.5' 처럼 단가 단어 뒤 금액
_KEYWORD = re.compile(rf"(?:单价|價格|价格|价|단가|가격|price)\s*[:：=]?\s*{NUM}", re.I)
# 이름 속 숫자(70D, 2/48, 40S, 150cm)가 아닌 맨 끝 숫자
_LAST = re.compile(rf"{NUM}(?![\w/%.])\s*(?:/\s*(?:kg|KG|公斤|米|m|M|码|yd|YD))?\s*$")
_UNIT = [("KG", r"kg|公斤|千克|킬로"), ("YD", r"码|yd|야드"), ("M", r"米|(?<![a-z])m(?![a-z])|미터")]
_MODE = re.compile(r"FCL|整柜|LCL|拼柜", re.I)


def _num(s):
    return float(s.replace(",", ""))


def parse_line(line):
    """한 줄 -> (금액, 통화 or None, 금액 위치(start,end)) 또는 None"""
    hits = []
    for cur, p in _WITH_CUR:
        for m in p.finditer(line):
            g = m.group(1) or m.group(2)
            hits.append((m.start(), m.end(), _num(g), cur))
    if hits:
        # 원(KRW)은 '위안' 같은 글자 일부와 겹칠 수 있어 다른 통화가 있으면 그쪽을 쓴다
        hits.sort(key=lambda h: (h[3] == "KRW", -h[0]))
        s, e, v, cur = hits[0]
        return v, cur, (s, e)
    m = _KEYWORD.search(line) or _LAST.search(line)
    if m:
        return _num(m.group(1)), None, (m.start(), m.end())
    return None


def _unit(line):
    for u, p in _UNIT:
        if re.search(rf"/\s*(?:{p})", line, re.I):
            return u
    return None


def _mode(text):
    m = _MODE.search(text or "")
    if not m:
        return None
    return "FCL" if m.group(0).upper() in ("FCL", "整柜") else "LCL"


def parse(text, default_cur="RMB"):
    """붙여넣은 글 -> [{name, price, cur, cur_auto, unit, mode, line}]
    금액이 없는 줄은 품명으로 보고 바로 다음 금액 줄의 이름으로 쓴다."""
    items, pending = [], []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        hit = parse_line(line)
        if not hit:
            pending.append(line)
            continue
        price, cur, (s, e) = hit
        name = (line[:s] + " " + line[e:])
        name = re.sub(r"/\s*(?:kg|公斤|千克|米|m|码|yd)\b", " ", name, flags=re.I)
        name = re.sub(r"(?:单价|價格|价格|价|단가|가격|price)\s*[:：=]?", " ", name, flags=re.I)
        name = _MODE.sub(" ", name)
        name = re.sub(r"\s+", " ", name).strip(" :：-=,，|/")
        if not name and pending:
            name = " ".join(pending)
        pending = []
        items.append({"name": name, "price": price, "cur": cur or default_cur, "cur_auto": cur is not None,
                      "unit": _unit(line), "mode": _mode(line), "line": line})
    return items


def _r2(x):
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def calc_item(it, o, rules):
    """한 품목 계산. o: customer, margin_pct, vat_pct, freight, cny_fx, usd_fx, usd_mode, sell_cur"""
    cur = it["cur"]
    base = {"customer": o.get("customer") or "", "margin_pct": o.get("margin_pct"), "vat_pct": o.get("vat_pct"),
            "freight": o.get("freight")}
    if cur == "USD":
        if not o.get("usd_fx"):
            raise ValueError("달러 환율을 넣으세요")
        mode = it.get("mode") or o.get("usd_mode") or "FCL"
        p = dict(base, route="USD_" + mode, usd=it["price"], new_fx=float(o["usd_fx"]))
    elif cur == "RMB":
        if not o.get("cny_fx"):
            raise ValueError("위안 환율을 넣으세요")
        fx = float(o["cny_fx"])
        p = dict(base, route="RMB", cost_krw=it["price"] * fx, old_fx=fx, new_fx=fx)
    elif cur == "KRW":
        p = dict(base, route="RMB", cost_krw=it["price"], old_fx=1, new_fx=1)
        if p["freight"] in (None, ""):
            p["freight"] = 0              # 국내(원화) 매입은 중국 운송료를 기본으로 넣지 않음
    else:
        raise ValueError(f"알 수 없는 통화: {cur}")
    r = core.calculate(p, rules)
    out = {"cost_krw": r["cost_now"], "margin_pct": r["margin_pct"], "vat_pct": r["vat_pct"],
           "freight": r["freight"], "route": r["route"], "price_ex": r["price_ex"], "price_inc": r["price_inc"]}
    if o.get("sell_cur") == "USD":
        if not o.get("usd_fx"):
            raise ValueError("달러로 줄 때는 달러 환율을 넣으세요")
        fx = float(o["usd_fx"])
        out["usd_ex"], out["usd_inc"] = _r2(r["price_ex"] / fx), _r2(r["price_inc"] / fx)
    return out


def money(v, sell_cur):
    return f"${v:,.2f}" if sell_cur == "USD" else f"{v:,.0f}원"


def kakao_text(rows, o):
    """카톡에 붙여넣을 문구"""
    sc, vm = o.get("sell_cur") or "KRW", o.get("vat_mode") or "ex"
    lines = []
    for r in rows:
        if r.get("error"):
            continue
        ex = r["usd_ex"] if sc == "USD" else r["price_ex"]
        inc = r["usd_inc"] if sc == "USD" else r["price_inc"]
        u = r.get("unit") or o.get("unit") or "KG"
        if vm == "inc":
            p = f"{money(inc, sc)} (부가세 포함)"
        elif vm == "both":
            p = f"{money(ex, sc)} (부가세 별도) / {money(inc, sc)} (부가세 포함)"
        else:
            p = f"{money(ex, sc)} (부가세 별도)"
        lines.append(f"{r['name'] or '-'} : {u}/ {p}")
    if not lines:
        return ""
    return "\n".join(lines + ["감사합니다."])


def run(o, rules=None):
    """화면 요청 한 번 -> {rows, text}. o['overrides']: {줄번호: 통화} 사람이 바꾼 통화"""
    rules = rules or core.load_rules()
    items = parse(o.get("text", ""), o.get("default_cur") or "RMB")
    ov = {int(k): v for k, v in (o.get("overrides") or {}).items()}
    rows = []
    for i, it in enumerate(items):
        if i in ov:
            it["cur"], it["cur_auto"] = ov[i], False
        try:
            it.update(calc_item(it, o, rules))
        except (ValueError, KeyError, LookupError) as e:
            it["error"] = str(e)
        rows.append(it)
    return {"rows": rows, "text": kakao_text(rows, o)}
