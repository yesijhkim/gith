# -*- coding: utf-8 -*-
"""'이것 아닌가요?' 추천 — 확인필요·추정 거래에 계정 후보를 3개까지 붙인다.

후보를 찾는 곳 (점수가 높은 순)
 1) 예전에 내가 정한 것: 이름이 같은 거래(지점·괄호·(주) 빼고 비교)를 이미 정했으면 그 계정
 2) 웹에서 찾은 업종: 카카오 지도 검색 결과(설정에 카카오 REST 키를 넣었을 때만, 결과는 이 PC에 보관)
 3) 카드 파일의 업종 칸 (있을 때)
 4) 이름이 비슷한 가맹점을 예전에 정한 것 (앞 3글자 이상 같음)
 5) 이름 속 글자 (어묵·전자·꽃집 …)
 6) 거래 모양 (사람 이름 송금, 현금 인출, 자동이체, 들어온 돈)
모르면 화면에서 직접 고르면 되고, 고른 것은 계정사전에 저장돼 다음부터 자동으로 분류된다.
"""
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict

import classify as C
import config

BIZ_MAP = C.BIZ_MAP

# 이름 속 글자 → 계정 (기본 규칙·이름 추정에 없는 것 위주)
NAME_HINTS = [
    (r"어묵|빵|호떡|와플|마카롱|쿠키|케이크|젤라또|빙수|떡|제과|과자|크로플|타코야끼|츄러스", C.GU_SPEND, "베이커리·간식", "간식 가게 이름으로 보임"),
    (r"삼성전자|엘지전자|LG전자|하이마트|전자랜드|디지털프라자|베스트샵|애플|APPLE|컴퓨터|휴대폰|DELL|레노버", C.GU_SPEND, "가전·디지털", "전자제품 회사·매장 이름으로 보임"),
    (r"코웨이|청호|SK매직|쿠쿠|렌탈|정수기", C.GU_SPEND, "구독서비스", "렌탈(정기 결제) 회사로 보임"),
    (r"꽃|플라워|화원", C.GU_SPEND, "경조사·선물", "꽃집 이름으로 보임"),
    (r"동물병원|애견|펫|PET", C.GU_SPEND, "반려동물", "반려동물 관련 이름으로 보임"),
    (r"안경|렌즈|OPTIC", C.GU_SPEND, "의료", "안경점 이름으로 보임"),
    (r"우체국|택배|대한통운|로젠|한진|퀵", C.GU_SPEND, "미용·생활서비스", "택배·우편 이름으로 보임"),
    (r"휴게소", C.GU_SPEND, "외식", "고속도로 휴게소"),
    (r"문구|아트박스|오피스|철물|공구|이케아|IKEA|한샘|가구|인테리어|생활용품|모던하우스|자주", C.GU_SPEND, "마트·생필품", "생활용품 가게 이름으로 보임"),
    (r"게임|STEAM|스팀|닌텐도|NINTENDO|플레이스테이션|PLAYSTATION|구글플레이", C.GU_SPEND, "문화·여가", "게임·앱 결제로 보임"),
    (r"교회|성당|성결|사찰|선원|불교", C.GU_SPEND, "경조사·선물", "헌금·기부로 보임"),
    (r"재단|후원|기부|월드비전|유니세프|굿네이버스|적십자|복지회", C.GU_SPEND, "경조사·선물", "기부·후원으로 보임"),
    (r"도시가스|가스공사|한국전력|수도사업", C.GU_SPEND, "공과금", "공과금 기관 이름"),
    (r"아파트|관리사무소", C.GU_SPEND, "관리비", "아파트 관리비로 보임"),
    (r"\(주\)|주식회사|㈜|\(유\)|유한회사|CO\.|INC|LTD|CORP", C.GU_SPEND, "온라인쇼핑", "회사 이름 — 온라인 결제·쇼핑몰일 수 있음"),
]

_BRANCH = re.compile(r"\(.*?\)|\[.*?\]|㈜|주식회사|\(주\)|\(유\)|유한회사")
_TAIL = re.compile(r"(본점|지점|[가-힣A-Za-z0-9]{1,8}점|\d+호점|\d+)$")
_TAIL1 = re.compile(r"(?<=[가-힣])(\d+호점|\d+)$")


def core_name(s):
    """'부산어묵 해운대점' → '부산어묵', '삼성전자(주)' → '삼성전자' (비교용)"""
    s = _BRANCH.sub(" ", str(s or "")).upper().strip()
    parts = [p for p in re.split(r"[\s_\-/·.,]+", s) if p]
    if not parts:
        return ""
    if len(parts) > 1 and _TAIL.fullmatch(parts[-1]):
        parts = parts[:-1]
    s = "".join(parts)
    return _TAIL1.sub("", s) or s


# ───────── 웹 검색(카카오 지도) — 설정에 REST 키가 있을 때만 ─────────
_cache_lock = threading.Lock()
_cache = None


def _cache_path():
    return os.path.join(config.data_dir(), "장소찾기.json")


def place_cache():
    global _cache
    with _cache_lock:
        p = _cache_path()
        if _cache is None or _cache.get("_path") != p:
            data = {}
            try:
                with open(p, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                pass
            _cache = {"_path": p, "items": data if isinstance(data, dict) else {}}
        return _cache["items"]


def _save_cache():
    with _cache_lock:
        items = _cache["items"] if _cache else {}
        tmp = _cache_path() + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=0)
        os.replace(tmp, _cache_path())


def kakao_search(name, key, timeout=6):
    """카카오 지도 키워드 검색. 반환 dict(분류, 장소, 주소, 전화, 링크) 또는 None(못 찾음). 연결 실패는 예외."""
    url = "https://dapi.kakao.com/v2/local/search/keyword.json?" + urllib.parse.urlencode({"query": name, "size": 3})
    req = urllib.request.Request(url, headers={"Authorization": "KakaoAK " + key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    docs = data.get("documents") or []
    if not docs:
        return None
    d = docs[0]
    return dict(분류=d.get("category_name", ""), 장소=d.get("place_name", ""),
                주소=d.get("road_address_name") or d.get("address_name", ""), 전화=d.get("phone", ""),
                링크=d.get("place_url", ""))


def web_lookup(names, settings, search=kakao_search, limit=150):
    """이름 목록을 웹에서 찾아 보관. 반환 dict(찾음, 못찾음, 이미, 오류)"""
    key = (settings.get("kakao_rest_key") or "").strip()
    if not key:
        raise ValueError("설정에 카카오 REST 키가 없습니다 — [설정 → 웹에서 업종 찾기]에 넣으면 자동으로 찾습니다")
    items = place_cache()
    res = dict(찾음=0, 못찾음=0, 이미=0, 오류="")
    done = 0
    for n in names:
        c = core_name(n) or n
        if c in items:
            res["이미"] += 1
            continue
        if done >= limit:
            break
        try:
            r = search(n, key)
        except Exception as e:  # 연결 실패(회사 방화벽 등) — 처음 한 번만 알리고 멈춤
            code = getattr(e, "code", None)
            if code in (401, 403) and not isinstance(getattr(e, "reason", None), OSError):
                res["오류"] = f"카카오가 키를 받아 주지 않습니다(오류 {code}) — 설정의 키가 'REST API 키'인지, 카카오 개발자 사이트에서 '카카오맵' 사용을 켰는지 확인하세요"
            else:
                res["오류"] = ("카카오 지도에 연결하지 못했습니다(회사 인터넷이 외부 연결을 막았을 수 있음) — "
                             f"각 항목의 [네이버에서 찾기]·[카카오맵] 버튼으로 직접 찾아보세요. ({e})")
            break
        done += 1
        items[c] = dict(r or {}, 검색어=n, 시각=time.strftime("%Y-%m-%d"))
        res["찾음" if r else "못찾음"] += 1
        time.sleep(0.05)
    if done:
        _save_cache()
    return res


def web_info(name):
    it = place_cache().get(core_name(name) or name)
    return it if it and it.get("분류") is not None and it.get("장소") else None


def links(name):
    q = urllib.parse.quote(str(name or ""))
    return dict(네이버=f"https://search.naver.com/search.naver?query={q}", 카카오맵=f"https://map.kakao.com/?q={q}")


def _biz(text):
    return C.biz_account(text)


# ───────── 추천 ─────────
class Suggester:
    """한 번 만들고 여러 거래에 쓴다 (정한 거래 목록을 이름별로 모아 둠)"""

    def __init__(self, txns, dictionary=None):
        self.exact = defaultdict(Counter)   # 이름(핵심) → (구분,계정) 횟수
        self.by_prefix = defaultdict(Counter)
        for t in txns:
            if t["구분"] == C.GU_CHECK or t.get("추정"):
                continue
            if not t.get("근거") or t["근거"].startswith(("추정", "설정")):
                continue  # 이름 추정·설정 규칙(급여 회사 이름 등)으로 잡힌 것은 '내가 정한 것'이 아님
            c = core_name(t["내용"])
            if not c:
                continue
            key = (t["구분"], t["계정"])
            self.exact[c][key] += 1
            if len(c) >= 3:
                self.by_prefix[c[:3]][(key, c)] += 1
        for e in dictionary or []:
            if e.get("일치") == "정확" and e.get("구분") and e.get("구분") != C.GU_CHECK:
                c = core_name(e.get("키워드"))
                if c:
                    self.exact[c][(e["구분"], e.get("계정") or "")] += 1

    def suggest(self, t, n=3):
        name = t.get("내용", "")
        c = core_name(name)
        out = []

        def add(gu, acct, why, score):
            if not acct or gu == C.GU_CHECK:
                return
            for x in out:
                if (x["구분"], x["계정"]) == (gu, acct):
                    x["점수"] = max(x["점수"], score)
                    return
            out.append(dict(구분=gu, 계정=acct, 이유=why, 점수=score))

        income = t.get("입금", 0) > 0 and t.get("출금", 0) == 0
        card = C.is_card_txn(t)
        if "경비 정산" in (t.get("근거") or ""):  # 회사 이름 입금인데 급여보다 적음
            add(C.GU_INCOME, "기타수입", "회사에서 돌려받은 경비(출장비·법인카드 대신 낸 돈)", 75)
            add(C.GU_INCOME, "상여", "상여·수당", 70)
        company = "경비 정산" in (t.get("근거") or "")
        # 1) 같은 이름을 예전에 정함
        if c in self.exact:
            for (gu, acct), k in self.exact[c].most_common(2):
                add(gu, acct, f"예전에 같은 곳({k}번)을 '{acct}'(으)로 정했음", 95 if k > 1 else 90)
        # 2) 웹에서 찾은 업종
        w = web_info(name)
        if w:
            b = _biz(w.get("분류", ""))
            if b:
                add(b[0], b[1], f"웹 검색: {w.get('장소')} — {w.get('분류')}", 85)
        # 3) 카드 파일 업종
        if t.get("기관") and card:
            b = _biz(t["기관"])
            if b:
                add(b[0], b[1], f"카드사 업종: {t['기관']}", 80)
        # 4) 같은 가게의 다른 지점 / 비슷한 이름
        for other, cnt in ([] if company else self.exact.items()):
            if other != c and len(other) >= 3 and len(c) >= 3 and (c.startswith(other) or other.startswith(c)):
                for (gu, acct), k in cnt.most_common(1):
                    add(gu, acct, f"같은 가게(다른 지점) '{other}'을(를) '{acct}'(으)로 정했음", 88)
        if len(c) >= 3 and not company:
            for ((gu, acct), other), k in self.by_prefix.get(c[:3], Counter()).most_common(3):
                if other != c:
                    add(gu, acct, f"비슷한 이름 '{other}'을(를) '{acct}'(으)로 정했음", 70)
        # 5) 이름 글자
        flat = name.replace(" ", "")
        if not income:
            for pat, gu, acct, why in NAME_HINTS:
                if re.search(pat, flat, re.I):
                    add(gu, acct, why, 60 if acct != "온라인쇼핑" else 40)
            if re.search(r"\.(IO|COM|AI|NET|CO|APP|ME)\b|\bAWS\b|CLOUD|SOFTWARE|SUBSCR", name.upper()):
                add(C.GU_SPEND, "구독서비스", "해외 사이트 결제 — 구독(매달 결제)일 가능성", 55)
            elif card and re.fullmatch(r"[A-Z0-9 .*&'/_-]{3,}", name.upper()):
                add(C.GU_SPEND, "온라인쇼핑", "영문 이름 — 해외·온라인 결제로 보임", 35)
                add(C.GU_SPEND, "구독서비스", "매달 나가면 구독", 30)
            if re.search(r"PAY|페이", name.upper()):
                add(C.GU_SPEND, "온라인쇼핑", "간편결제로 산 물건", 35)
            for pat, acct, why in C.GUESS_HINTS:
                if re.search(pat, flat, re.I):
                    add(C.GU_SPEND, acct, why, 55)
        # 6) 거래 모양
        kind = (t.get("거래구분", "") + " " + name).upper()
        person = bool(re.fullmatch(r"[가-힣]{2,4}", name.strip()))
        if income:
            if person:
                add(C.GU_INCOME, "용돈·지원", "개인에게서 받은 돈", 50)
                add(C.GU_SPEND, "외식(송금)", "같이 먹은 밥값을 돌려받음(지출에서 빠짐)", 45)
            if card:
                add(C.GU_SPEND, "식비·기타", "카드 취소·환불", 45)
            add(C.GU_INCOME, "기타수입", "기타 수입", 20)
            add(C.GU_OWN, "내 계좌 이체", "내 다른 계좌에서 옮겨 온 돈", 15)
        else:
            if re.search(r"ATM|현금|CD", kind) and not card:
                add(C.GU_SPEND, "현금인출", "현금 인출", 60)
            if person and not card:
                add(C.GU_SPEND, "타인송금", "개인에게 보낸 돈", 50)
                add(C.GU_SPEND, "외식(송금)", "밥값·회비 나눠 냄", 40)
                add(C.GU_OWN, "내 계좌 이체", "가족·내 다른 계좌", 25)
            if re.search(r"CMS|자동이체|출금이체|자동납부", kind):
                add(C.GU_SPEND, "구독서비스", "매달 자동으로 나가는 돈", 40)
            if card:
                t_ = t.get("일시")
                h = getattr(t_, "hour", 0)
                amt = t.get("출금", 0)
                if 11 <= h <= 14 and 5000 <= amt <= 30000 or 17 <= h <= 21 and 10000 <= amt <= 80000:
                    add(C.GU_SPEND, "외식", f"{h}시·{amt:,}원 — 식사 시간대 금액", 35)
                elif amt <= 6000:
                    add(C.GU_SPEND, "베이커리·간식", f"{amt:,}원 — 작은 금액(간식·음료)", 25)
            add(C.GU_SPEND, "기타지출", "어디에도 안 맞으면", 10)
        out.sort(key=lambda x: -x["점수"])
        return out[:n]
