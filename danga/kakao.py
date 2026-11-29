"""카톡 내보내기 -> 거래처별 과거 매출단가 이력, 그리고 매입원가 역산/재계산.

우리가 거래처에 보내는 양식(앞으로는 항상 전부 포함):
    거래처가 부르는 품명
    우리 품명
    혼용율
    KG/ 36,900원 부가세 별도 입니다.   (별도 / 포함 / 둘 다)
    2026-11-29                          (없으면 카톡 메시지 날짜 사용)
    감사합니다.
옛 메시지는 일부 줄이 빠져 있을 수 있어 줄 위치가 아니라 내용으로 구분한다.
"""
import hashlib, re
from datetime import date, datetime
import core

SCHEMA = """
CREATE TABLE IF NOT EXISTS kakao_quote(
  id TEXT PRIMARY KEY, customer TEXT NOT NULL, quote_date TEXT NOT NULL, msg_dt TEXT NOT NULL,
  sender TEXT, cust_name TEXT NOT NULL DEFAULT '', our_name TEXT NOT NULL DEFAULT '',
  cust_key TEXT NOT NULL DEFAULT '', our_key TEXT NOT NULL DEFAULT '', mix TEXT,
  unit TEXT NOT NULL DEFAULT 'KG', price_ex REAL, price_inc REAL,
  vat_given TEXT NOT NULL, raw TEXT, imported_at TEXT DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS kq_our ON kakao_quote(our_key);
CREATE INDEX IF NOT EXISTS kq_cust ON kakao_quote(cust_key);
"""

# ---------------------------------------------------------------- 카톡 파일 읽기
_R_PC = re.compile(r"^(\d{4})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})\D{0,2}\s*(오전|오후)\s*(\d{1,2}):(\d{2}),\s*([^:]+?)\s:\s?(.*)$")
_R_MOB = re.compile(r"^\[([^\]]+)\]\s*\[(오전|오후)\s*(\d{1,2}):(\d{2})\]\s?(.*)$")
_R_SEP = re.compile(r"^-*\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일(?:\s*\S*요일)?\s*-*$")


def _h24(ap, h):
    h = int(h) % 12
    return h + 12 if ap == "오후" else h


def parse_chat(text):
    """-> [{'dt': datetime, 'sender': str, 'body': str}]  (여러 줄 메시지는 한 메시지로 합침)"""
    msgs, cur_day = [], None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = _R_PC.match(line)
        if m:
            y, mo, d, ap, h, mi, who, body = m.groups()
            msgs.append({"dt": datetime(int(y), int(mo), int(d), _h24(ap, h), int(mi)), "sender": who.strip(), "body": body})
            continue
        s = _R_SEP.match(line.strip())
        if s:
            cur_day = date(*map(int, s.groups()))
            continue
        m = _R_MOB.match(line)
        if m and cur_day:
            who, ap, h, mi, body = m.groups()
            msgs.append({"dt": datetime(cur_day.year, cur_day.month, cur_day.day, _h24(ap, h), int(mi)),
                         "sender": who.strip(), "body": body})
            continue
        if msgs:
            msgs[-1]["body"] += "\n" + line
    return msgs


# ---------------------------------------------------------------- 단가 메시지 해석
_PRICE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*원")
_VAT = re.compile(r"(별도|포함)")
_DATE = re.compile(r"^(\d{4})[-./년]\s*(\d{1,2})[-./월]\s*(\d{1,2})일?$")
_UNIT = re.compile(r"(?<![A-Za-z])(KG|YD|M)(?![A-Za-z])|(야드)|(롤)", re.I)
_FIBER = re.compile(r"COTTON|NYLON|MODAL|RAYON|POLY|SPAN|SILK|CASH|LINEN|WOOL|ACRYL|VISCOSE|TENCEL|면|나일론|폴리|레이온|모달|스판", re.I)


def norm(s):
    return re.sub(r"[\s\-_·]", "", (s or "")).lower()


def _is_mix(line):
    # 'XXX2/48' 같은 품명의 번수 표기(2/48)는 혼용율이 아니다: 괄호 안 비율, %, 또는 섬유명 2개 이상일 때만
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


def parse_block(block):
    lines = [l.strip() for l in block.split("\n") if l.strip()]
    lines = [l for l in lines if not re.fullmatch(r"감사합니다\.?|고맙습니다\.?", l)]
    doc_date, price_lines, other = None, [], []
    for l in lines:
        d = _DATE.match(l)
        if d:
            try:
                doc_date = date(*map(int, d.groups())).isoformat()
            except ValueError:
                pass
        elif _PRICE.search(l):
            price_lines.append(l)
        else:
            other.append(l)
    if not price_lines:
        return None
    ptxt = " ".join(price_lines)
    pr = _prices(ptxt)
    if not pr:                       # 별도/포함 표시가 없으면 단가 문장으로 보지 않음(고객 잡담 방지)
        return None
    mix = next((l for l in other if _is_mix(l)), None)
    names = [l for l in other if l != mix]
    cust, our = (names[0], names[1]) if len(names) >= 2 else ("", names[0] if names else "")
    um = _UNIT.search(ptxt)
    unit = "KG"
    if um:
        t = um.group(0).upper()
        unit = "YD" if t in ("YD", "야드") else "M" if t == "M" else "롤" if t == "롤" else "KG"
    given = "both" if len(pr) == 2 else ("ex" if "ex" in pr else "inc")
    return {"cust_name": cust, "our_name": our, "mix": mix, "unit": unit, "doc_date": doc_date,
            "price_ex": pr.get("ex"), "price_inc": pr.get("inc"), "vat_given": given}


def split_blocks(body):
    """메시지 하나에 여러 상품이 있을 수 있다: '감사합니다'/빈 줄로 나누고, 단가 없는 조각은 다음 조각에 붙인다."""
    parts = re.split(r"감사합니다\.?|\n\s*\n", body)
    blocks, carry = [], ""
    for p in parts:
        if not p.strip():
            continue
        txt = (carry + "\n" + p) if carry else p
        if _PRICE.search(txt):
            blocks.append(txt); carry = ""
        else:
            carry = txt
    return blocks


def extract_quotes(text, customer, our_senders=None):
    res = []
    for m in parse_chat(text):
        if our_senders and m["sender"] not in our_senders:
            continue
        body = m["body"]
        if not our_senders and not (re.search(r"감사합니다", body) or body.count("\n") >= 2):
            continue                                  # 보낸 사람 지정이 없으면 양식 모양(감사합니다/여러 줄)만 인정
        for b in split_blocks(body):
            q = parse_block(b)
            if q:
                q.update(customer=customer, msg_dt=m["dt"].isoformat(timespec="minutes"), sender=m["sender"],
                         quote_date=q["doc_date"] or m["dt"].date().isoformat(), raw=b.strip())
                res.append(q)
    return res


def import_chat(db, text, customer, our_senders=None):
    db.executescript(SCHEMA)
    n_new = 0
    qs = extract_quotes(text, customer, our_senders)
    for q in qs:
        rid = hashlib.sha1("|".join(map(str, (customer, q["msg_dt"], q["our_name"], q["cust_name"], q["price_ex"],
                                              q["price_inc"]))).encode()).hexdigest()
        cur = db.execute(
            "INSERT OR IGNORE INTO kakao_quote(id,customer,quote_date,msg_dt,sender,cust_name,our_name,cust_key,our_key,"
            "mix,unit,price_ex,price_inc,vat_given,raw) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, customer, q["quote_date"], q["msg_dt"], q["sender"], q["cust_name"], q["our_name"],
             norm(q["cust_name"]), norm(q["our_name"]), q["mix"], q["unit"], q["price_ex"], q["price_inc"],
             q["vat_given"], q["raw"]))
        n_new += cur.rowcount
    db.commit()
    return {"found": len(qs), "new": n_new}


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


def candidates(db, product, rules, freight=None, today=None):
    """상품명(거래처 품명 또는 우리 품명, 띄어쓰기/대소문자 무시)으로 카톡 매출 이력을 찾아 매입원가 후보로 환산.
    최신 날짜가 먼저. 각 후보에 출처('카톡 매출')와 어떤 거래처 마진으로 역산했는지를 붙인다."""
    db.executescript(SCHEMA)
    k = norm(product)
    if not k:
        return []
    rows = db.execute("SELECT * FROM kakao_quote WHERE our_key=? OR cust_key=?", (k, k)).fetchall()
    ours = {r["our_key"] for r in rows if r["our_key"]}
    if ours:                                           # 거래처마다 부르는 이름이 달라도 우리 품명으로 묶는다
        q = ",".join("?" * len(ours))
        rows = db.execute(f"SELECT * FROM kakao_quote WHERE our_key IN ({q}) OR cust_key=?", (*ours, k)).fetchall()
    excl = set(rules.get("kakao_base_exclude", []))
    vat_def = rules["vat_default"]["RMB"]
    out = []
    for r in sorted(rows, key=lambda r: (r["quote_date"], r["msg_dt"]), reverse=True):
        if r["customer"] in excl:
            continue
        ex, inc = r["price_ex"], r["price_inc"]
        if ex is None:
            ex = inc / (1 + vat_def / 100)             # 포함만 준 경우: 기본 부가세율로 별도 환산
        elif inc is not None and ex:
            pass
        cost, m, amb = back_cost(r["customer"], ex, rules, freight)
        out.append({"source": "카톡 매출", "customer": r["customer"], "date": r["quote_date"], "unit": r["unit"],
                    "given_ex": r["price_ex"], "given_inc": r["price_inc"], "vat_given": r["vat_given"],
                    "cust_name": r["cust_name"], "our_name": r["our_name"], "mix": r["mix"],
                    "cost_krw": round(cost, 2), "margin_used": m, "ambiguous": amb,
                    "inc_only": r["price_ex"] is None})
    return out


def last_vat_pref(db, customer):
    """그 거래처에 마지막으로 보낸 부가세 표기(ex/inc/both). 없으면 None."""
    db.executescript(SCHEMA)
    r = db.execute("SELECT vat_given FROM kakao_quote WHERE customer=? ORDER BY quote_date DESC, msg_dt DESC LIMIT 1",
                   (customer,)).fetchone()
    return (r["vat_given"] if isinstance(r, dict) else r[0]) if r else None


def product_info(db, product):
    """상품명으로 가장 최근에 쓴 혼용율/우리 품명/거래처 품명들."""
    c = candidates(db, product, core.load_rules())
    if not c:
        return {}
    ours = next((x["our_name"] for x in c if x["our_name"]), "")
    mix = next((x["mix"] for x in c if x["mix"]), "")
    return {"our_name": ours, "mix": mix}


def format_quote(cust_name, our_name, mix, unit, price_ex, price_inc, vat_mode, qdate):
    """거래처에 보내는 양식. vat_mode: ex | inc | both"""
    if vat_mode == "ex":
        p = f"{unit}/ {price_ex:,}원 부가세 별도 입니다."
    elif vat_mode == "inc":
        p = f"{unit}/ {price_inc:,}원 부가세 포함 입니다."
    else:
        p = f"{unit}/ {price_ex:,}원 부가세 별도, {price_inc:,}원 부가세 포함 입니다."
    lines = [cust_name, our_name, mix, p, qdate, "감사합니다."]
    return "\n".join(l for l in lines if l)
