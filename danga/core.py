"""단가 계산 핵심 로직 (표준 라이브러리만 사용).

규칙(사용자 확정):
- 매출단가 = 매입원가 × (1 + 마진%/100)   예) 10% -> ×1.10
- 구간 기준 = 마진 적용 전 순수 매입원가(원). 1만원 미만도 최저 구간(10%) 적용.
- 구간 경계: 30,000 이하 = 10% / 30,000 초과~50,000 미만 = 9% / 50,000 이상 = 8%
  (경계 판정 전 원가를 '반올림'해서 원 단위로 맞춘다)
- 부가세 포함 배율은 설정값(현재 1.1)
"""
import json
import os
import sqlite3
from decimal import Decimal, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))

# ---- 데이터 저장 위치 (규정: 모든 데이터는 회사 공유폴더에 저장해서 집/회사에서 이어서 쓴다) ----
# 경로는 저장소에 적지 않는다. DANGA_DATA 환경변수 또는 danga_local.json({"data_dir": "..."}; 저장소에서 제외됨)로 지정.
LOCAL_CFG = os.path.join(HERE, "danga_local.json")


def data_dir():
    """데이터 폴더. 지정이 없거나 연결이 안 되면 오류를 낸다(내 컴퓨터에 몰래 저장하지 않음)."""
    d = os.environ.get("DANGA_DATA")
    if not d and os.path.exists(LOCAL_CFG):
        with open(LOCAL_CFG, encoding="utf-8") as f:
            d = json.load(f).get("data_dir")
    if not d:
        raise RuntimeError("데이터 폴더가 지정되지 않았습니다.\n"
                           "server.py 옆에 danga_local.json 파일을 만들고 {\"data_dir\": \"공유폴더 경로\"} 를 적으세요.")
    if d.startswith("\\\\") and os.name != "nt":      # 윈도우가 아닌 곳에서 \\서버\공유 경로는 로컬 폴더로 오인된다
        raise RuntimeError("윈도우 공유 경로는 윈도우에서만 쓸 수 있습니다.\n"
                           "다른 환경에서는 공유폴더를 마운트한 뒤 그 경로를 DANGA_DATA 환경변수로 지정하세요.")
    try:
        os.makedirs(d, exist_ok=True)
        if not os.access(d, os.W_OK):
            raise OSError("쓰기 권한 없음")
    except OSError as e:
        raise RuntimeError(f"데이터 폴더에 연결할 수 없습니다: {d}\n공유폴더가 연결돼 있는지 확인한 뒤 다시 실행하세요. ({e})")
    return d


def data_path(name):
    return os.path.join(data_dir(), name)


def rules_path():
    """마진 규칙은 공유폴더의 margin_rules.json 에서만 읽는다. (거래처별 마진은 저장소에 두지 않음)
    없으면 임의 기본값으로 계산하지 않고 오류로 알린다."""
    p = data_path("margin_rules.json")
    if not os.path.exists(p):
        raise RuntimeError(f"{p} 파일이 없습니다. 거래처 마진 설정 파일(margin_rules.json)을 공유폴더에 넣으세요.\n"
                           "형식은 저장소의 margin_rules.template.json 을 참고하세요.")
    return p


def load_rules(path=None):
    with open(path or rules_path(), encoding="utf-8") as f:
        return json.load(f)


def round_half_up(x, unit=1):
    """반올림(0.5는 올림). unit=1이면 원 단위, 10이면 10원 단위."""
    d = Decimal(str(x)) / Decimal(unit)
    return int(d.quantize(Decimal(1), rounding=ROUND_HALF_UP)) * unit


def margin_rate(customer, cost_krw, rules):
    """거래처·매입원가에 따른 기본 마진율(%) 반환."""
    if customer in rules["fixed_rate"]:
        return rules["fixed_rate"][customer]
    if customer in rules["tiered_customers"]:
        c = round_half_up(cost_krw)  # 근사치는 반올림 후 경계 판정
        t = rules["tier_rates"]
        if c <= rules["tier_low"]:
            return t["low"]
        if c < rules["tier_high"]:
            return t["mid"]
        return t["high"]
    return rules["default_rate"]


def sell_price(cost_krw, rate_pct, vat_pct=0, rules=None):
    """매출단가. rate_pct, vat_pct는 사람이 바꾼 값도 그대로 사용."""
    rules = rules or load_rules()
    p = Decimal(str(cost_krw)) * (Decimal(100) + Decimal(str(rate_pct))) / Decimal(100)
    p *= (Decimal(100) + Decimal(str(vat_pct))) / Decimal(100)
    return round_half_up(p, rules.get("price_round_unit", 1))


# ---------------- 환율 (지정 시점부터 적용, 변경창에서 수동 변경) ----------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS product_manager(product TEXT PRIMARY KEY COLLATE NOCASE, manager TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fx_rate(
  id INTEGER PRIMARY KEY, currency TEXT NOT NULL, rate REAL NOT NULL,
  effective_from TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS quote_history(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  customer TEXT NOT NULL, product TEXT NOT NULL, manager TEXT,
  route TEXT NOT NULL, cost_krw REAL, usd REAL, old_fx REAL, new_fx REAL,
  cost_source TEXT, source_date TEXT,
  margin_rate REAL NOT NULL, default_margin REAL NOT NULL, margin_changed INTEGER NOT NULL DEFAULT 0,
  vat_pct REAL NOT NULL, freight REAL, price_ex INTEGER NOT NULL, price_inc INTEGER NOT NULL, note TEXT);
"""


def connect(path):
    db = sqlite3.connect(path, timeout=30, check_same_thread=False)   # 잠금 대기 30초. 서버는 요청을 하나씩 처리
    db.executescript(SCHEMA)
    return db


def set_fx(db, currency, rate, effective_from, note=""):
    db.execute("INSERT INTO fx_rate(currency,rate,effective_from,note) VALUES(?,?,?,?)",
               (currency, rate, effective_from, note))
    db.commit()


def fx_on(db, currency, date):
    """date(YYYY-MM-DD) 시점에 유효한 환율 = 그 날짜 이전 가장 최근에 지정된 값."""
    r = db.execute("SELECT rate FROM fx_rate WHERE currency=? AND effective_from<=? "
                   "ORDER BY effective_from DESC, id DESC LIMIT 1", (currency, date)).fetchone()
    if not r:
        raise LookupError(f"{currency} 환율이 {date} 이전에 지정된 적이 없습니다. 환율 변경창에서 먼저 지정하세요.")
    return r["rate"] if isinstance(r, dict) else r[0]


# ---------------- 엑셀 '단가계산식' 시트의 계산식 (그대로 이식) ----------------
FREIGHT_KG = 4200      # 운송료(KG당) - LCL/중국경로에만 가산 (FCL은 가산 안 함)
RMB_VAT = 1.18         # 위안 경로 부가세포함 배율(엑셀 J열 =I*1.18)
USD_UPLIFT = 1.18      # 달러 단가에 곱하는 계수(엑셀 C10/C14)
LB_PER_KG = 2.2046     # 파운드 단가 -> kg 환산


def rmb_route(cost_krw, old_fx, new_fx, margin_mult, freight=FREIGHT_KG, pound=False):
    """위안 경로. cost_krw=찾은 매입가(원), old_fx=기존적용환율, new_fx=변경환율.
    엑셀: D=B/C, F=E*D (파운드는 /2.2046), I=F*G+H, J=I*1.18"""
    rmb = cost_krw / old_fx
    now = new_fx * rmb
    if pound:
        now /= LB_PER_KG
    ex_vat = now * margin_mult + freight
    return {"rmb": rmb, "cost_now": now, "ex_vat": ex_vat, "inc_vat": ex_vat * RMB_VAT}


def usd_route(usd, fx, margin_mult, mode, uplift=USD_UPLIFT):
    """달러 경로. mode='LCL' 또는 'FCL'.
    엑셀: D=B*C, F14=E*D (=부가세 포함액으로 취급)
      LCL : 별도 = F/1.1*G+4200 , 포함 = F*G+4200
      FCL: 별도 = F/1.1*G      , 포함 = F*G   (운송료 없음)"""
    if mode not in ("LCL", "FCL"):
        raise ValueError("달러 구분은 LCL 또는 FCL 이어야 합니다.")
    usd_up = usd * uplift
    f = fx * usd_up
    fr = FREIGHT_KG if mode == "LCL" else 0
    return {"usd_uplifted": usd_up, "cost_now": f,
            "ex_vat": f / 1.1 * margin_mult + fr, "inc_vat": f * margin_mult + fr}


ROUTES = ("RMB", "PUND", "USD_LCL", "USD_FCL")


def calculate(p, rules=None):
    """화면 입력 한 묶음(p)으로 계산. 마진/부가세/환율/운송료를 모두 입력값으로 바꿀 수 있다.
    p: route, customer, cost_krw(RMB/PUND), old_fx, new_fx, usd(USD), usd_uplift,
       margin_pct(None=거래처 기본), vat_pct(None=경로 기본), freight(None=경로 기본)"""
    rules = rules or load_rules()
    route = p["route"]
    if route not in ROUTES:
        raise ValueError("경로는 RMB, PUND, USD_LCL, USD_FCL 중 하나")
    vat = rules["vat_default"][route] if p.get("vat_pct") in (None, "") else float(p["vat_pct"])
    frt = p.get("freight")
    if route in ("RMB", "PUND"):
        cost = float(p["cost_krw"])
        old_fx, new_fx = float(p["old_fx"]), float(p["new_fx"])
        basis = cost                                   # 구간 판정: 환율 바꾸기 전 매입원가
        now = new_fx * (cost / old_fx) / (LB_PER_KG if route == "PUND" else 1)
        frt = rules["freight_kg"] if frt in (None, "") else float(frt)
    else:
        uplift = float(p.get("usd_uplift") or rules["usd_uplift"])
        new_fx = float(p["new_fx"]); old_fx = None
        now = new_fx * float(p["usd"]) * uplift        # 부가세 포함액으로 취급(엑셀 F14)
        basis = now
        if frt in (None, ""):
            frt = rules["freight_kg"] if route == "USD_LCL" else 0
        frt = float(frt)
    default = margin_rate(p["customer"], basis, rules)
    m = default if p.get("margin_pct") in (None, "") else float(p["margin_pct"])
    mult = 1 + m / 100
    unit = rules.get("price_round_unit", 1)
    if route in ("RMB", "PUND"):
        ex = now * mult + frt
        inc = ex * (1 + vat / 100)
    else:
        ex = now / (1 + vat / 100) * mult + frt
        inc = now * mult + frt
    return {"route": route, "cost_now": now, "basis_cost": basis, "margin_pct": m,
            "default_margin": default, "margin_changed": m != default, "vat_pct": vat,
            "freight": frt, "old_fx": old_fx, "new_fx": new_fx,
            "price_ex": round_half_up(ex, unit), "price_inc": round_half_up(inc, unit)}


def save_quote(db, p, meta, rules=None):
    """계산 후 이력 저장. meta: product, manager, cost_source, source_date, note"""
    r = calculate(p, rules)
    db.execute(
        "INSERT INTO quote_history(customer,product,manager,route,cost_krw,usd,old_fx,new_fx,cost_source,"
        "source_date,margin_rate,default_margin,margin_changed,vat_pct,freight,price_ex,price_inc,note) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (p["customer"], meta["product"], meta.get("manager"), r["route"], p.get("cost_krw") or None,
         p.get("usd") or None, r["old_fx"], r["new_fx"], meta.get("cost_source"), meta.get("source_date"),
         r["margin_pct"], r["default_margin"], int(r["margin_changed"]), r["vat_pct"], r["freight"],
         r["price_ex"], r["price_inc"], meta.get("note")))
    if meta.get("manager") and meta.get("product"):
        set_manager(db, meta["product"], meta["manager"])   # 화면에서 지정한 담당자를 상품에 기억
    db.commit()
    return r


# ---------------- 상품 담당자 (TE품목 시트 = 이과장 TE 담당) ----------------
def init_products(db, csv_path):
    """상품-담당자 표가 비어 있으면 data/te_products.csv로 채운다."""
    import csv
    if _count(db):
        return
    with open(csv_path, encoding="utf-8") as f:
        rows = [(r["product"], r["manager"]) for r in csv.DictReader(f)]
    db.executemany("INSERT OR IGNORE INTO product_manager VALUES(?,?)", rows)
    db.commit()


def _count(db):
    r = db.execute("SELECT COUNT(*) AS n FROM product_manager").fetchone()
    return r["n"] if isinstance(r, dict) else r[0]


def manager_of(db, product):
    r = db.execute("SELECT manager FROM product_manager WHERE product=?", (product.strip(),)).fetchone()
    return (r["manager"] if isinstance(r, dict) else r[0]) if r else None


def find_manager(db, name):
    """품명으로 담당자 찾기(화면의 상품별 '담당' 칸). 순서: 그대로 일치 -> 띄어쓰기·기호 무시 일치
    -> 상품표의 품명(3자 이상)이 글 속에 들어 있으면 가장 긴 것. 못 찾으면 None."""
    import re
    name = (name or "").strip()
    if not name:
        return None
    m = manager_of(db, name)
    if m:
        return m
    n = lambda s: re.sub(r"[\s\-_·]", "", s or "").lower()
    key, best = n(name), None
    for r in db.execute("SELECT product, manager FROM product_manager"):
        p, code = (r["product"], r["manager"]) if isinstance(r, dict) else r
        k = n(p)
        if k == key:
            return code
        if len(k) >= 3 and k in key and (best is None or len(k) > best[0]):
            best = (len(k), code)
    return best[1] if best else None


def set_manager(db, product, code):
    db.execute("INSERT INTO product_manager VALUES(?,?) ON CONFLICT(product) DO UPDATE SET manager=excluded.manager",
               (product.strip(), code))
    db.commit()
