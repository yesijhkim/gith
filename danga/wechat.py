"""위챗 3개 방의 단가 답변 -> 단가 후보. (해석/저장/조회. 수집은 wechat_collect.py 가 HDAON 컴퓨터에서 실행)

방 -> 담당자: T.W -> 이과장(TE), K.T -> 사장님(DK), M.J -> 마자(JM)
수집 원문은 공유폴더 data_dir 의 wechat.db 에 저장(규정: 모든 데이터는 AI업무).
"""
import hashlib, re, sqlite3
from datetime import datetime, timedelta
import kakao

ROOMS = [  # (방 이름에 들어있는 표시, 담당자 코드)
    ("T.W", "TE"),
    ("K.T", "DK"),
    ("M.J", "JM"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS wechat_msg(
  id TEXT PRIMARY KEY, room TEXT NOT NULL, manager TEXT, ts TEXT NOT NULL, sender TEXT,
  text TEXT NOT NULL, via TEXT NOT NULL,           -- via: 'wxauto'(글자 직접) | 'ocr'(화면 캡처 글자인식)
  collected_at TEXT DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS wm_ts ON wechat_msg(ts);
"""


def manager_of_room(room):
    for mark, code in ROOMS:
        if mark.lower() in room.lower():
            return code
    return None


def save_messages(db, room, msgs, via):
    """msgs: [{'ts':'YYYY-MM-DD HH:MM', 'sender':.., 'text':..}] -> 새로 저장한 개수 (같은 글은 한 번만)"""
    db.executescript(SCHEMA)
    n = 0
    for m in msgs:
        t = (m.get("text") or "").strip()
        if not t:
            continue
        rid = hashlib.sha1(f"{room}|{m['ts']}|{m.get('sender','')}|{t}".encode()).hexdigest()
        n += db.execute("INSERT OR IGNORE INTO wechat_msg(id,room,manager,ts,sender,text,via) VALUES(?,?,?,?,?,?,?)",
                        (rid, room, manager_of_room(room), m["ts"], m.get("sender", ""), t, via)).rowcount
    db.commit()
    return n


# ---------------------------------------------------------------- OCR 글자 -> 메시지
_T_FULL = re.compile(r"^(?:(\d{4})[年/\-.])?\s*(\d{1,2})[月/\-.](\d{1,2})日?\s+(\d{1,2}):(\d{2})$")
_T_DAY = re.compile(r"^(昨天|어제|今天|오늘)?\s*(\d{1,2}):(\d{2})$")
_T_WEEK = re.compile(r"^(星期[一二三四五六日天]|周[一二三四五六日天])\s+(\d{1,2}):(\d{2})$")


def ocr_to_messages(text, captured_at):
    """캡처 화면 OCR 글자 -> 메시지 목록. 위챗 화면의 가운데 시간 표시(예: '11月27日 16:04', '昨天 16:04', '16:04')를
    기준으로 뒤따르는 줄들을 그 시각의 메시지로 본다. 시간 표시가 없으면 캡처 시각을 쓴다."""
    cap = datetime.fromisoformat(captured_at)
    cur, out, buf = cap, [], []

    def flush():
        if buf:
            out.append({"ts": cur.strftime("%Y-%m-%d %H:%M"), "sender": "", "text": "\n".join(buf)})
            buf.clear()

    for line in (l.strip() for l in text.splitlines()):
        if not line:
            continue
        m = _T_FULL.match(line)
        if m:
            flush()
            y = int(m.group(1)) if m.group(1) else cap.year
            cur = datetime(y, int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
            if cur > cap + timedelta(days=1):       # 연도 없는 날짜가 미래로 가면 작년
                cur = cur.replace(year=y - 1)
            continue
        m = _T_DAY.match(line)
        if m:
            flush()
            d = cap.date() - (timedelta(days=1) if m.group(1) in ("昨天", "어제") else timedelta(0))
            cur = datetime(d.year, d.month, d.day, int(m.group(2)), int(m.group(3)))
            continue
        m = _T_WEEK.match(line)
        if m:
            flush()
            cur = cap.replace(hour=int(m.group(2)), minute=int(m.group(3)))   # 요일 표시: 날짜는 캡처일 기준 근사
            continue
        buf.append(line)
    flush()
    return out


# ---------------------------------------------------------------- 메시지 -> 단가
_RMB = [re.compile(p, re.I) for p in (
    r"(?:RMB|CNY|¥|￥|人民币|单价|价格|위안)\s*[:：]?\s*(\d+(?:\.\d+)?)",
    r"(\d+(?:\.\d+)?)\s*(?:元|块|RMB|위안)(?:\s*/\s*(?:kg|公斤|KG))?")]
_USD = [re.compile(p, re.I) for p in (
    r"(?:USD|US\$|\$|美金|美元|달러)\s*[:：]?\s*(\d+(?:\.\d+)?)",
    r"(\d+(?:\.\d+)?)\s*(?:USD|美金|美元|달러|\$)")]


def _first(pats, s):
    for p in pats:
        m = p.search(s)
        if m:
            return float(m.group(1))
    return None


def extract_prices(text, names):
    """메시지 글에서 (품명, 위안, 달러, FCL/LCL) 찾기. names: 정규화한 품명 모음(이 상품인지 확인용)."""
    out = []
    lines = [l for l in text.splitlines() if l.strip()]
    for i, l in enumerate(lines):
        rmb, usd = _first(_RMB, l), _first(_USD, l)
        if rmb is None and usd is None:
            continue
        window = " ".join(lines[max(0, i - 2): i + 1])        # 같은 줄 또는 바로 위 2줄에 품명
        key = kakao.norm(window)
        hit = next((n for n in sorted(names, key=len, reverse=True) if n and n in key), None)
        if not hit:
            continue
        mode = "FCL" if re.search(r"FCL|整柜", window, re.I) else "LCL" if re.search(r"LCL|拼柜|HY", window, re.I) else None
        out.append({"name": hit, "rmb": rmb, "usd": usd, "mode": mode, "line": l})
    return out


def candidates(db, names):
    """wechat.db 에서 이 상품의 위안/달러 단가. 최신 순은 합치는 쪽에서 정렬."""
    out = []
    for r in db.execute("SELECT * FROM wechat_msg ORDER BY ts DESC"):
        for p in extract_prices(r["text"], names):
            if p["usd"] is not None:
                detail = f"달러 {p['usd']:g}" + (f" ({p['mode']})" if p["mode"] else " (FCL/LCL 선택 필요)")
            else:
                detail = f"위안 {p['rmb']:g}"
            out.append({"source": "위챗", "customer": "", "ts": r["ts"], "date": r["ts"][:10],
                        "product": p["name"], "comp": "", "detail": detail + f" · {r['room']} ({r['via']})",
                        "cost_krw": None, "margin_used": None, "ambiguous": False, "old_fx": None,
                        "vat_assumed": False, "rmb": p["rmb"], "usd": p["usd"], "usd_mode": p["mode"],
                        "manager": r["manager"]})
    return out
