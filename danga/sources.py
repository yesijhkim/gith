"""기존 수집 자료를 '읽기 전용'으로 읽어 단가 후보를 만든다. (수집/내려받기/보내기는 하지 않는다)

설정값(환경변수 또는 danga_local.json): KAKAO_DB / kakao_db , BOT_DB / bot_db
  - KAKAO_DB: 카톡 수집 DB (our_replies = 우리가 거래처에 알려준 단가, item_map = 사종<->품명)
  - BOT_DB  : 텔레그램 저장 DB (chats role='price' 인 단가방의 messages)
후보는 항상 출처를 달고, 최신 날짜 순으로 돌려준다.
"""
import json, os, pathlib, re, sqlite3
import core, kakao, wechat


def setting(key):
    v = os.environ.get(key.upper())
    if not v and os.path.exists(core.LOCAL_CFG):
        with open(core.LOCAL_CFG, encoding="utf-8") as f:
            v = json.load(f).get(key)
    return v


def open_ro(path):
    """읽기 전용으로 연다(쓰기 시도는 오류). 윈도우 공유경로(UNC)도 file: 주소로 안전하게 변환.
    다른 프로그램이 쓰는 중(WAL)이거나 읽기 전용 폴더라 바로 못 열면, 사본을 임시 폴더에 떠서 그 사본을 연다(원본은 건드리지 않음)."""
    if not path or not os.path.exists(path):
        raise FileNotFoundError(f"파일을 찾을 수 없습니다: {path}")
    try:
        db = sqlite3.connect(pathlib.Path(path).as_uri() + "?mode=ro", uri=True, timeout=30)
        db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
    except sqlite3.OperationalError:
        db = sqlite3.connect(pathlib.Path(_fresh_copy(path)).as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _fresh_copy(path):
    """원본(+ -wal)이 바뀌었을 때만 새로 복사하는 읽기용 사본."""
    import hashlib, shutil, tempfile
    d = os.path.join(tempfile.gettempdir(), "danga_ro_" + hashlib.sha1(path.encode()).hexdigest()[:10])
    os.makedirs(d, exist_ok=True)
    stamp = "|".join(str(os.path.getmtime(p)) for p in (path, path + "-wal") if os.path.exists(p))
    mark = os.path.join(d, "stamp")
    if not (os.path.exists(mark) and open(mark).read() == stamp):
        for ext in ("", "-wal"):
            if os.path.exists(path + ext):
                shutil.copy2(path + ext, os.path.join(d, "copy.db" + ext))
        with open(mark, "w") as f:
            f.write(stamp)
    return os.path.join(d, "copy.db")


# ---------------------------------------------------------------- 상품명 3단계 (거래처 사종 <-> 현재 품명)
def name_set(product, kakao_db):
    """입력한 이름과 같은 상품으로 볼 이름 모음. item_map: saj_key(거래처가 부르는 이름) <-> yarn_name(현재 품명)."""
    k = kakao.norm(product)
    names = {k}
    if kakao_db:
        for r in kakao_db.execute("SELECT saj_key, yarn_name FROM item_map"):
            a, b = kakao.norm(r["saj_key"]), kakao.norm(r["yarn_name"])
            if k in (a, b):
                names |= {a, b}
    names.discard("")
    return names


# ---------------------------------------------------------------- 혼용률 대표값 (OCR 오류 거르기)
_HANGUL = re.compile(r"[가-힣]")
_LATIN = re.compile(r"[A-Za-z]")


def clean_comp(s):
    """괄호 안쪽 띄어쓰기 정리: 'CO( 100)' -> 'CO(100)'"""
    s = re.sub(r"\(\s+", "(", (s or "").strip())
    return re.sub(r"\s+\)", ")", s)


def comp_suspect(s):
    """사진 발주서 글자인식(OCR) 오류 의심: 영문 혼용률 사이에 한글이 끼어 있음(예: 'CO표oN(100)꽈2')."""
    return bool(s and _LATIN.search(s) and _HANGUL.search(s))


def best_comp(db, names):
    """이 상품의 대표 혼용률. 1) 사람이 '확인'한 값(최신) 2) 정상 모양 중 가장 많이 나온 값 3) 가장 최근 값(⚠).
    return {'comp','from','suspect','others':[깨진 값들]}"""
    rows = []
    if db is not None:
        for r in db.execute("SELECT saj_key, yarn_name, comp, updated, source FROM item_map"):
            if r["comp"] and (kakao.norm(r["saj_key"]) in names or kakao.norm(r["yarn_name"]) in names):
                rows.append((clean_comp(r["comp"]), r["source"] or "", r["updated"] or ""))
    if not rows:
        return {"comp": "", "from": "", "suspect": False, "others": []}
    bad = sorted({c for c, _, _ in rows if comp_suspect(c)})
    ok = [x for x in rows if not comp_suspect(x[0])]
    conf = sorted((x for x in ok if x[1] == "확인"), key=lambda x: x[2], reverse=True)
    if conf:
        return {"comp": conf[0][0], "from": "확인값", "suspect": False, "others": bad}
    if ok:
        from collections import Counter
        cnt = Counter(c for c, _, _ in ok)
        top = max(cnt, key=lambda c: (cnt[c], max(u for cc, _, u in ok if cc == c)))
        return {"comp": top, "from": f"가장 많이 쓴 값({cnt[top]}번)", "suspect": False, "others": bad}
    latest = max(rows, key=lambda x: x[2])
    return {"comp": latest[0], "from": "최근 값(글자인식 오류 의심)", "suspect": True, "others": bad}


# ---------------------------------------------------------------- 카톡 매출 (our_replies)
def kakao_candidates(product, rules, freight=None, db=None, names=None):
    out = []
    names = names or name_set(product, db)
    vat_def = rules["vat_default"]["RMB"]
    for r in db.execute("SELECT * FROM our_replies ORDER BY ts DESC"):
        if kakao.norm(r["item_name"]) not in names:
            continue
        pr = kakao._prices(r["raw"] or "")
        assumed = False
        if "ex" in pr:
            ex = pr["ex"]
        elif "inc" in pr:                                  # 포함으로 알려준 단가: 기본 부가세율로 별도 환산
            ex = pr["inc"] / (1 + vat_def / 100)
        else:                                              # 표시 없음: 별도(운임포함)로 간주하고 표시
            ex, assumed = float(r["price"]), True
        cost, m, amb = kakao.back_cost(r["vendor"], ex, rules, freight)
        out.append({"source": "카톡 매출", "customer": r["vendor"], "ts": r["ts"], "date": (r["ts"] or "")[:10],
                    "product": r["item_name"], "comp": r["comp"] or "",
                    "detail": f"{int(r['price']):,}원/KG" + (" (별도 가정)" if assumed else ""),
                    "cost_krw": round(cost, 2), "margin_used": m, "ambiguous": amb, "old_fx": None,
                    "vat_assumed": assumed})
    return out


# ---------------------------------------------------------------- 텔레그램 단가방 (bot.db)
def parse_price_post(text):
    """단가방 글 1개 -> {name, is_new, comp, prices:[(위안|None, 원화), ...]}. 단가 없으면 None.
    첫 줄=품명(앞 NEW / 뒤 <새로운 업체> 가능), 혼용률·수 줄, 'RMB : 100원', 'KRW : 20,000원'(색별로 두 벌 가능)."""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if len(lines) < 2:
        return None
    raw_name = lines[0]
    is_new = bool(re.search(r"<[^>]*(새|신규)[^>]*>|^NEW\b", raw_name, re.I))
    name = re.sub(r"<[^>]*>|^NEW\s+", "", raw_name, flags=re.I).strip()
    comp, rmb, krw = "", [], []
    for l in lines[1:]:
        num = lambda t: [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", t)]
        m = re.match(r"(?:RMB|CNY|위안)\s*[:：]?\s*(.*)", l, re.I)
        if m:
            rmb = num(m.group(1)); continue
        m = re.match(r"(?:KRW|원화)\s*[:：]?\s*(.*)", l, re.I)
        if m:
            krw = num(m.group(1)); continue
        if not comp and kakao.is_mix(l):
            comp = l
    if not krw:
        return None
    prices = [(rmb[i] if i < len(rmb) else None, v) for i, v in enumerate(krw)]
    return {"name": name, "is_new": is_new, "comp": comp, "prices": prices}


def bot_candidates(product, db, names):
    out = []
    q = ("SELECT m.*, c.title FROM messages m JOIN chats c ON c.chat_id=m.chat_id "
         "WHERE c.role='price' AND m.text IS NOT NULL AND m.text<>'' ORDER BY m.sent_at DESC")
    for r in db.execute(q):
        p = parse_price_post(r["text"])
        if not p or kakao.norm(p["name"]) not in names:
            continue
        for i, (rmb, krw) in enumerate(p["prices"]):
            out.append({"source": "텔레그램 단가방", "customer": "", "ts": r["sent_at"], "date": (r["sent_at"] or "")[:10],
                        "product": p["name"], "comp": p["comp"],
                        "detail": (f"위안 {rmb:g} / " if rmb else "") + f"원화 {int(krw):,}"
                                  + (f" (색상 {i + 1})" if len(p["prices"]) > 1 else "") + (" · 새 업체" if p["is_new"] else ""),
                        "cost_krw": float(krw), "margin_used": None, "ambiguous": False,
                        "old_fx": round(krw / rmb, 4) if rmb else None, "vat_assumed": False})
    return out


# ---------------------------------------------------------------- 합치기
def candidates(product, rules, freight=None):
    """4곳 중 연결된 곳에서 후보를 모아 최신 순 정렬. 연결 안 된 곳은 warnings 로 알리고 계속 진행."""
    rows, warns = [], []
    k = kakao.norm(product)
    if not k:
        return {"rows": [], "warnings": [], "item": {"comp": "", "from": "", "suspect": False, "others": []}}
    kdb = bdb = None
    item = {"comp": "", "from": "", "suspect": False, "others": []}
    try:
        kdb = open_ro(setting("kakao_db"))
    except Exception as e:
        warns.append(f"카톡 자료 연결 안 됨: {e}")
    try:
        bdb = open_ro(setting("bot_db"))
    except Exception as e:
        warns.append(f"텔레그램 자료 연결 안 됨: {e}")
    try:
        names = name_set(product, kdb) if kdb else {k}
        if kdb:
            item = best_comp(kdb, names)
            rows += kakao_candidates(product, rules, freight, kdb, names)
        if bdb:
            rows += bot_candidates(product, bdb, names)
        wp = core.data_path("wechat.db")              # 위챗 수집분(wechat_collect.py 가 공유폴더에 저장)
        if os.path.exists(wp):
            wdb = open_ro(wp)
            try:
                rows += wechat.candidates(wdb, names)
            finally:
                wdb.close()
        else:
            warns.append("위챗 자료 없음: HDAON 컴퓨터에서 wechat_collect.py 가 아직 실행되지 않음")
    finally:
        for d in (kdb, bdb):
            if d: d.close()
    rows.sort(key=lambda r: r["ts"] or "", reverse=True)
    for r in rows:                                     # 후보 줄의 혼용률도 깨진 값이면 표시
        r["comp"] = clean_comp(r.get("comp"))
        r["comp_suspect"] = comp_suspect(r["comp"])
    return {"rows": rows, "warnings": warns, "item": item}


def last_vat_pref(customer):
    """그 거래처에 마지막으로 알려준 단가 글의 부가세 표기(ex/inc/both). 연결 안 됐거나 표시 없으면 None."""
    try:
        db = open_ro(setting("kakao_db"))
    except Exception:
        return None
    try:
        for r in db.execute("SELECT raw FROM our_replies WHERE vendor=? ORDER BY ts DESC LIMIT 20", (customer,)):
            pr = kakao._prices(r["raw"] or "")
            if pr:
                return "both" if len(pr) == 2 else next(iter(pr))
    finally:
        db.close()
    return None
