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
RULES_PATH = os.path.join(HERE, "margin_rules.json")


def load_rules(path=RULES_PATH):
    with open(path, encoding="utf-8") as f:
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


def sell_price(cost_krw, rate_pct, vat=False, rules=None):
    """매출단가. rate_pct는 사람이 바꾼 값도 그대로 사용."""
    rules = rules or load_rules()
    p = Decimal(str(cost_krw)) * (Decimal(100) + Decimal(str(rate_pct))) / Decimal(100)
    if vat:
        p *= Decimal(str(rules["vat_multiplier"]))
    return round_half_up(p, rules.get("price_round_unit", 1))


# ---------------- 환율 (지정 시점부터 적용, 변경창에서 수동 변경) ----------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS fx_rate(
  id INTEGER PRIMARY KEY, currency TEXT NOT NULL, rate REAL NOT NULL,
  effective_from TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS quote_history(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  customer TEXT NOT NULL, product TEXT NOT NULL, manager TEXT,
  cost_krw REAL NOT NULL, cost_source TEXT NOT NULL, source_date TEXT,
  currency TEXT DEFAULT 'KRW', fx_rate REAL, usd_mode TEXT,
  margin_rate REAL NOT NULL, margin_changed INTEGER NOT NULL DEFAULT 0,
  vat_included INTEGER NOT NULL DEFAULT 0, price INTEGER NOT NULL, note TEXT,
  old_fx REAL, route TEXT);
"""


def connect(path):
    db = sqlite3.connect(path)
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
    return r[0]


# ---------------- 엑셀 '단가계산식' 시트의 계산식 (그대로 이식) ----------------
FREIGHT_KG = 4200      # 운송료(KG당) - HY/중국경로에만 가산 (FCL은 가산 안 함)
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
    """달러 경로. mode='HY' 또는 'FCL'.
    엑셀: D=B*C, F14=E*D (=부가세 포함액으로 취급)
      HY : 별도 = F/1.1*G+4200 , 포함 = F*G+4200
      FCL: 별도 = F/1.1*G      , 포함 = F*G   (운송료 없음)"""
    if mode not in ("HY", "FCL"):
        raise ValueError("달러 구분은 HY 또는 FCL 이어야 합니다.")
    usd_up = usd * uplift
    f = fx * usd_up
    fr = FREIGHT_KG if mode == "HY" else 0
    return {"usd_uplifted": usd_up, "cost_now": f,
            "ex_vat": f / 1.1 * margin_mult + fr, "inc_vat": f * margin_mult + fr}


def make_quote(db, customer, product, cost_krw, cost_source, source_date=None, manager=None,
               vat=False, rate_override=None, currency="KRW", fx_rate=None, usd_mode=None,
               note="", rules=None):
    """계산 + 이력 저장. rate_override가 있으면 수동 변경(이력에 표시)."""
    rules = rules or load_rules()
    base = margin_rate(customer, cost_krw, rules)
    rate = base if rate_override is None else rate_override
    price = sell_price(cost_krw, rate, vat, rules)
    db.execute(
        "INSERT INTO quote_history(customer,product,manager,cost_krw,cost_source,source_date,"
        "currency,fx_rate,usd_mode,margin_rate,margin_changed,vat_included,price,note) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (customer, product, manager, cost_krw, cost_source, source_date, currency, fx_rate,
         usd_mode, rate, int(rate != base), int(vat), price, note))
    db.commit()
    return {"price": price, "margin_rate": rate, "default_rate": base, "changed": rate != base}
