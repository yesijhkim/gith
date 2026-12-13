# -*- coding: utf-8 -*-
"""거래 분류 (계정 정하기).

순서
 1) 거래원장에서 직접 지정한 계정 (이 거래만)
 2) 계정사전 '정확' 항목 — 가맹점·내용 이름이 똑같으면 (화면에서 고친 것이 여기 쌓임)
 3) 계정사전 '포함' 항목 — 키워드가 들어 있으면 (위에 있는 줄이 먼저)
 4) 본인 이름 이체 짝맞추기 (우리↔카카오 = 본인이체, 짝 없는 카카오 본인이체 = 주식 투입/회수)
 5) 이름으로 추정 (식당·약국 같은 글자) → '추정' 표시, 맞는지 확인 목록에 올림
 6) 그래도 모르면 '확인필요' — 내가 모르는 돈이 나가거나 들어온 것

합계에서 빼는 것 (수입도 지출도 아님)
 - 투자(주식 계좌로 보냄) / 투자회수(주식 계좌에서 다시 가져옴) → 10만 원 보냈다 10만 원 가져와도 수입이 아님
 - 본인이체(내 계좌끼리), 카드대금(카드 사용액과 이중 계산 방지)
"""
import re
from collections import defaultdict
from datetime import datetime, timedelta

# 구분: 합계에 어떻게 들어가는지
GU_INCOME = "수입"
GU_SPEND = "지출"
GU_SAVE = "저축"
GU_INVEST = "투자"
GU_RETURN = "투자회수"
GU_OWN = "본인이체"
GU_CARDPAY = "카드대금"
GU_ASSET = "자산거래"
GU_LOAN = "대출상환"
GU_CHECK = "확인필요"
GU_ALL = [GU_INCOME, GU_SPEND, GU_SAVE, GU_INVEST, GU_RETURN, GU_OWN, GU_CARDPAY, GU_ASSET, GU_LOAN, GU_CHECK]
GU_EXCLUDED = (GU_INVEST, GU_RETURN, GU_OWN, GU_CARDPAY)  # 수입·지출 합계에서 빼는 것

# 계정 → (대분류, 고정/변동). 여기 없는 계정은 '기타'/'변동'
ACCOUNTS = {
    # 수입
    "급여": ("급여", ""), "상여": ("급여", ""), "이자": ("금융수입", ""), "캐시백": ("금융수입", ""),
    "용돈·지원": ("기타수입", ""), "환급": ("기타수입", ""), "중고판매": ("기타수입", ""), "기타수입": ("기타수입", ""),
    # 지출
    "외식": ("식비", "변동"), "카페": ("식비", "변동"), "베이커리·간식": ("식비", "변동"), "편의점": ("식비", "변동"),
    "배달": ("식비", "변동"), "식비·기타": ("식비", "변동"), "외식(송금)": ("식비", "변동"),
    "마트·생필품": ("생활", "변동"), "온라인쇼핑": ("생활", "변동"), "의류·백화점": ("생활", "변동"),
    "미용·생활서비스": ("생활", "변동"),
    "관리비": ("주거·통신", "고정"), "공과금": ("주거·통신", "고정"), "통신비": ("주거·통신", "고정"),
    "보험료": ("보험·의료", "고정"), "의료": ("보험·의료", "변동"),
    "교통·차량": ("교통·차량", "변동"), "교통": ("교통·차량", "변동"),
    "세금": ("세금·공과", "변동"), "세금·공과": ("세금·공과", "변동"),
    "구독서비스": ("구독", "고정"),
    "문화·여가": ("여가", "변동"), "운동": ("여가", "변동"), "여행·숙박": ("여가", "변동"),
    "경조사·선물": ("경조사", "변동"),
    "타인송금": ("송금", "변동"), "현금인출": ("현금", "변동"),
    "수수료": ("수수료·이자", "변동"), "대출이자": ("수수료·이자", "고정"),
    "가전·디지털": ("생활", "변동"), "반려동물": ("생활", "변동"),
    "교육": ("교육", "변동"), "기타지출": ("기타", "변동"),
    # 지출 아님
    "주택청약": ("저축", "고정"), "노란우산공제": ("저축", "고정"), "적금": ("저축", "고정"),
    "대출 원리금": ("대출", "고정"),
}


def account_group(acct):
    if not acct:
        return "기타", "변동"
    if acct in ACCOUNTS:
        return ACCOUNTS[acct]
    if acct.startswith("페이충전"):
        return "간편결제", "변동"
    if acct.startswith("고정비"):
        return acct.split("-", 1)[-1], "고정"
    return "기타", "변동"


# 기본 규칙 (공개 저장소에 두는 일반 규칙 — 본인 이름·회사 이름은 설정에서 따로 넣음)
# (키워드, 출처, 방향, 구분, 계정)  키워드: | = 여러 개 중 하나,  & = 모두 포함
#   출처 '카드' = 카드사 사용내역 + 체크카드 결제건(가맹점 분류용), '계좌' = 통장 거래(이체·자동이체),
#   '전체' = 둘 다, 은행 이름(예: 카카오뱅크) = 그 은행 통장 거래만
DEFAULT_RULES = [
    ("현대카드|HYUNDAICARD|HYUNDAI CARD|HDCARD", "계좌", "전체", GU_CARDPAY, "현대카드 대금"),
    ("우리카드결제|삼성카드|신한카드|국민카드|KB카드|롯데카드|하나카드|BC카드|비씨카드|NH카드|농협카드", "계좌", "전체", GU_CARDPAY, "카드 대금"),
    ("엔카|헤이딜러|K카", "계좌", "전체", GU_ASSET, "차량 매매"),
    ("타행자동이체 취소|자동이체 취소", "계좌", "입금", GU_INVEST, "자동이체 취소(잔액부족)"),
    ("증권|키움|미래에셋|한국투자|나무|NH투자|삼성증권|자산운용|토스증권|카카오페이증권|대신증권|신한투자|KB증권|하나증권|메리츠",
     "계좌", "전체", GU_INVEST, "주식·펀드 계좌"),
    ("자동이체&카카오페이", "카카오뱅크", "출금", GU_INVEST, "카카오페이 자동이체(주식)"),
    ("토뱅", "카카오뱅크", "출금", GU_INVEST, "토스뱅크 자동이체(주식)"),
    ("네이버페이", "계좌", "전체", GU_SPEND, "페이충전-네이버페이"),
    ("쿠팡", "계좌", "전체", GU_SPEND, "페이충전-쿠팡페이"),
    ("스마일", "계좌", "전체", GU_SPEND, "페이충전-스마일페이"),
    ("토스페이", "계좌", "전체", GU_SPEND, "페이충전-토스페이"),
    ("카카오페이|카카오T포인트", "계좌", "전체", GU_SPEND, "페이충전-카카오페이"),
    ("온누리", "계좌", "전체", GU_SPEND, "페이충전-온누리상품권"),
    ("이자", "계좌", "입금", GU_INCOME, "이자"),
    ("캐시백", "계좌", "입금", GU_INCOME, "캐시백"),
    ("DB손보|보험금|실비", "계좌", "입금", GU_SPEND, "의료"),  # 실비 보험금 = 의료비에서 차감
    ("환급|국세환급|지방세환급", "계좌", "입금", GU_INCOME, "환급"),
    ("DB손|삼성화|KB생|화재|생명|손보|보험", "계좌", "출금", GU_SPEND, "보험료"),
    ("SKT|KT|LGU|통신|알뜰폰", "계좌", "출금", GU_SPEND, "통신비"),
    ("가스|전기|수도|한전", "계좌", "출금", GU_SPEND, "공과금"),
    ("관리비", "계좌", "출금", GU_SPEND, "관리비"),
    ("지방세|재산세|국세|세금|등록면허세|자동차세|위택스", "계좌", "출금", GU_SPEND, "세금"),
    ("대출이자", "계좌", "출금", GU_SPEND, "대출이자"),
    ("원리금|대출", "계좌", "출금", GU_LOAN, "대출 원리금"),
    ("청약", "계좌", "출금", GU_SAVE, "주택청약"),
    ("노란", "계좌", "출금", GU_SAVE, "노란우산공제"),
    ("적금", "계좌", "출금", GU_SAVE, "적금"),
    ("수수료", "계좌", "출금", GU_SPEND, "수수료"),
    ("생일|선물|축의|부의|조의|결혼|돌잔치", "계좌", "출금", GU_SPEND, "경조사·선물"),
    ("티머니|교통", "계좌", "출금", GU_SPEND, "교통"),
    ("저녁|점심|회식|1인분|밥값", "계좌", "출금", GU_SPEND, "외식(송금)"),
    # 카드 가맹점
    ("선결제|일부결제|결제대금|카드대금", "카드", "전체", GU_CARDPAY, "카드 결제 입금(제외)"),
    ("커피|스타벅스|빽다방|메가엠지씨|메가MGC|컴포즈|이디야|투썸|카페|매머드|커피나리|데일리빈|폴바셋|엔제리너스|다방|찻집|오설록|할리스|공차|파스쿠찌",
     "카드", "전체", GU_SPEND, "카페"),
    ("파리바게뜨|뚜레쥬르|식빵|제빵|도넛|태극당|호두과자|베이커리|배스킨|아이스크림|인절미|던킨|노티드|떡집|호떡|꽈배기|성심당",
     "카드", "전체", GU_SPEND, "베이커리·간식"),
    ("세븐일레븐|GS25|씨유|CU|이마트24|편의점|미니스톱", "카드", "전체", GU_SPEND, "편의점"),
    ("배달의민족|배민|요기요|쿠팡이츠|땡겨요", "카드", "전체", GU_SPEND, "배달"),
    ("코스트코|트레이더스|이마트|홈플러스|롯데마트|마트|식자재|다이소|하나로|컬리|노브랜드|올리브영",
     "카드", "전체", GU_SPEND, "마트·생필품"),
    ("쿠팡|11번가|옥션|G마켓|지마켓|네이버페이|카페24|토스페이|비바리퍼블리|페이코|카카오페이|무신사|SSG|에이블리|알리|테무",
     "카드", "전체", GU_SPEND, "온라인쇼핑"),
    ("의원|병원|약국|내과|치과|한의원|정형|안과|피부과|이비인후과|소아과|클리닉", "카드", "전체", GU_SPEND, "의료"),
    ("카카오모빌|카카오T|택시|티머니|주유|오일|SK에너지|GS칼텍스|S-OIL|주차|파킹|아마노|카센터|하이패스|세차|워시|나이스파크|코레일|SRT|고속버스",
     "카드", "전체", GU_SPEND, "교통·차량"),
    ("관리비", "카드", "전체", GU_SPEND, "관리비"),
    ("시청|구청|법원|등록면허세|세무|공단|민원", "카드", "전체", GU_SPEND, "세금·공과"),
    ("화재|손보|생명|보험", "카드", "전체", GU_SPEND, "보험료"),
    ("ANTHROPIC|CLAUDE|OPENAI|넷플릭스|NETFLIX|유튜브|YOUTUBE|구독|피클플러스|멜론|지니|스포티파이|SPOTIFY|티빙|웨이브|쿠팡와우|디즈니|APPLE.COM|GOOGLE",
     "카드", "전체", GU_SPEND, "구독서비스"),
    ("헤어|미용|사우나|스파|네일|바버|세탁|클리닝", "카드", "전체", GU_SPEND, "미용·생활서비스"),
    ("패션|데상트|신성통상|유니클로|자라|ZARA|백화점|아울렛|엄브로|케이투|나이키|아디다스|뉴발란스",
     "카드", "전체", GU_SPEND, "의류·백화점"),
    ("씨지브이|CGV|시네마|메가박스|영화|교보문고|예스이십사|YES24|알라딘|서점|당구장|볼링|노래|PC방|피씨방",
     "카드", "전체", GU_SPEND, "문화·여가"),
    ("헬스|휘트니스|피트니스|필라테스|요가|골프|수영", "카드", "전체", GU_SPEND, "운동"),
    ("호텔|모텔|펜션|리조트|항공|여행|야놀자|여기어때|에어비앤비|AIRBNB|아고다", "카드", "전체", GU_SPEND, "여행·숙박"),
    ("식당|횟집|통닭|치킨|호프|초밥|설렁탕|순대|삼계탕|돈까스|카츠|샤브|김밥|곱창|닭볶음|고기|아웃백|써브웨이|서브웨이|맥도날드|맘스터치|롯데리아|버거킹|쉐이크쉑|맥주|국밥|냉면|칼국수|분식|떡볶이|피자|족발|보쌈|갈비",
     "카드", "전체", GU_SPEND, "외식"),
]

# 이름으로 추정 (규칙·사전에 없을 때) — '추정'으로 표시하고 확인 목록에 올림
GUESS_HINTS = [
    (r"가든|반점|면옥|식당|한식|중식|일식|양식|스시|라멘|우동|쌀국수|포차|주점|이자카야|비스트로|키친|다이닝|그릴|푸드|국수|찌개|백반|해장|막창|집$|옥$|정$|각$|루$", "외식", "음식점 이름으로 보임"),
    (r"COFFEE|CAFE|커피|카페|티하우스|로스터", "카페", "카페 이름으로 보임"),
    (r"마켓|상회|슈퍼|정육|청과|수산|농산|축산", "마트·생필품", "가게·마트 이름으로 보임"),
    (r"의원|병원|약국|클리닉|메디", "의료", "병원·약국 이름으로 보임"),
    (r"주유소|충전소|정비|타이어|모터스|오토", "교통·차량", "차량 관련 이름으로 보임"),
    (r"학원|교육|아카데미|스쿨|클래스", "교육", "교육 관련 이름으로 보임"),
    (r"뷰티|살롱|헤어", "미용·생활서비스", "미용 관련 이름으로 보임"),
]


# 업종 글자 → 계정 (카드 파일 업종, 카카오 지도 분류 둘 다)
BIZ_MAP = [
    (r"커피|카페|음료|찻집|디저트카페", GU_SPEND, "카페"),
    (r"제과|베이커리|빵|떡,|떡집|한과|아이스크림|간식|디저트|도넛", GU_SPEND, "베이커리·간식"),
    (r"편의점", GU_SPEND, "편의점"),
    (r"배달", GU_SPEND, "배달"),
    (r"한식|중식|일식|양식|분식|음식|식당|주점|술집|패스트푸드|뷔페|치킨|피자|고기|육류|해물|생선|국수|요리", GU_SPEND, "외식"),
    (r"슈퍼|마트|할인점|식료품|정육|농산|수산|축산|청과|생활용품|생필품|잡화점|문구|철물|인테리어|가구", GU_SPEND, "마트·생필품"),
    (r"이동통신|통신서비스|인터넷서비스|통신사", GU_SPEND, "통신비"),
    (r"인터넷|통신판매|전자상거래|온라인|쇼핑몰|오픈마켓|홈쇼핑", GU_SPEND, "온라인쇼핑"),
    (r"백화점|의류|패션|신발|가방|아울렛|스포츠용품", GU_SPEND, "의류·백화점"),
    (r"가전|전자제품|컴퓨터|휴대폰|핸드폰|디지털|카메라", GU_SPEND, "가전·디지털"),
    (r"동물병원|애견|반려|펫", GU_SPEND, "반려동물"),
    (r"병원|의원|약국|치과|한의|안경|검진|의료", GU_SPEND, "의료"),
    (r"주유|충전소|정비|자동차|주차|택시|버스|철도|교통|세차|카센터|렌터카", GU_SPEND, "교통·차량"),
    (r"숙박|호텔|모텔|펜션|콘도|리조트|여행|항공", GU_SPEND, "여행·숙박"),
    (r"학원|교육|학교|강습", GU_SPEND, "교육"),
    (r"서점|도서|영화|공연|오락|노래|게임|PC방|전시|문화|레저|놀이", GU_SPEND, "문화·여가"),
    (r"헬스|체육|스포츠시설|골프|수영|필라테스|요가|운동", GU_SPEND, "운동"),
    (r"미용|이용원|이발|헤어|네일|피부관리|세탁|사진관|목욕|사우나", GU_SPEND, "미용·생활서비스"),
    (r"보험", GU_SPEND, "보험료"),
    (r"꽃|화원|플라워|선물", GU_SPEND, "경조사·선물"),
    (r"관공서|구청|시청|세무|공공기관", GU_SPEND, "세금·공과"),
]


def biz_account(text):
    """카드 업종 글자로 계정 찾기 → (구분, 계정) 또는 None"""
    for pat, gu, acct in BIZ_MAP:
        if re.search(pat, text or "", re.I):
            return gu, acct
    return None


def norm_name(s):
    """가맹점·내용 이름 비교용 (공백·괄호 속 지점명·숫자 꼬리 제거하지 않고 공백만 정리, 대문자)"""
    return re.sub(r"\s+", " ", str(s or "")).strip().upper()


def default_dictionary():
    """처음 만들 때 계정사전에 넣는 기본 규칙"""
    return [dict(키워드=k, 일치="포함", 출처=s, 방향=d, 구분=g, 계정=a, 등록방법="기본규칙", 등록일="", 사용횟수=0, 메모="")
            for k, s, d, g, a in DEFAULT_RULES]


def settings_rules(settings):
    """설정에서 만드는 규칙 (급여 키워드, 주식 계좌 키워드) — 사전보다 먼저 적용"""
    out = []
    kws = "|".join(k.strip() for k in settings.get("salary_keywords", []) if k.strip())
    if kws:
        out.append(dict(키워드=kws, 일치="포함", 출처="계좌", 방향="입금", 구분=GU_INCOME, 계정="급여", 등록방법="설정"))
    kws = "|".join(k.strip() for k in settings.get("stock_keywords", []) if k.strip())
    if kws:
        out.append(dict(키워드=kws, 일치="포함", 출처="계좌", 방향="전체", 구분=GU_INVEST, 계정="주식 계좌", 등록방법="설정"))
    kws = "|".join(k.strip() for k in settings.get("own_account_keywords", []) if k.strip())
    if kws:
        out.append(dict(키워드=kws, 일치="포함", 출처="계좌", 방향="전체", 구분=GU_OWN, 계정="내 계좌 이체", 등록방법="설정"))
    return out


def src_ok(src, t, card):
    src = src or "전체"
    if src == "전체":
        return True
    if src == "카드":
        return card
    if src == "계좌":
        return not card
    return (not card) and src == t.get("출처")


def is_card_txn(t):
    src = t.get("출처", "")
    return src.endswith("카드") or "체크" in t.get("거래구분", "") or t.get("거래구분") == "페이사용"


def _match(kw_field, text):
    kws = [k.strip() for k in str(kw_field or "").split("|") if k.strip()]
    if not kws:
        return "(기본)"
    up = text.upper()
    for k in kws:
        if all(p.strip().upper() in up for p in k.split("&") if p.strip()):
            return k
    return None


def classify(txns, dictionary, settings=None):
    """txns(dict 목록)에 구분·계정·근거·추정 칸을 채운다. dictionary: 계정사전 항목 목록(시트 순서)."""
    settings = settings or {}
    owner = (settings.get("owner_name") or "").strip()
    pre = settings_rules(settings)
    exact = {}
    contains = []
    for e in dictionary:
        if not e.get("구분"):
            continue
        if e.get("일치") == "정확":
            exact.setdefault(norm_name(e.get("키워드")), []).append(e)
        else:
            contains.append(e)
    used = defaultdict(int)

    for t in txns:
        t["구분"], t["계정"], t["근거"], t["추정"] = GU_CHECK, "미분류", "", ""
        text = " ".join([t.get("내용", ""), t.get("거래구분", ""), t.get("기관", ""), t.get("메모", "")])
        direction = "출금" if t.get("출금", 0) > 0 else "입금"
        card = is_card_txn(t)
        # 1) 직접 지정
        if t.get("지정구분"):
            t["구분"] = t["지정구분"]
            t["계정"] = t.get("지정계정") or t["계정"]
            t["근거"] = "직접 지정(이 거래만)"
            continue
        # 2) 정확 일치
        hit = None
        for e in exact.get(norm_name(t.get("내용")), []):
            if e.get("방향", "전체") not in ("전체", direction):
                continue
            if not src_ok(e.get("출처"), t, card):
                continue
            hit = e
            break
        if hit:
            t["구분"], t["계정"], t["근거"] = hit["구분"], hit.get("계정") or "", f"계정사전(정확): {hit.get('키워드')}"
            used[id(hit)] += 1
        else:
            # 3) 설정 규칙 → 사전 포함 규칙
            for e in pre + contains:
                if not src_ok(e.get("출처"), t, card):
                    continue
                if e.get("방향", "전체") not in ("전체", direction):
                    continue
                k = _match(e.get("키워드"), text)
                if k:
                    t["구분"], t["계정"] = e["구분"], e.get("계정") or ""
                    t["근거"] = ("설정: " if e.get("등록방법") == "설정" else "계정사전: ") + k
                    used[id(e)] += 1
                    break
        if t["구분"] == GU_INVEST and t.get("입금", 0) > 0 and "취소" not in t["계정"]:
            t["구분"], t["계정"] = GU_RETURN, "주식계좌→통장 재입금"

    pair_own_transfers(txns, owner)

    # 회사 이름이 찍혔지만 급여보다 훨씬 적은 입금 = 경비 정산·상여 등 → 확인 목록으로
    salary_min = int(settings.get("salary_min") or 1000000)
    for t in txns:
        if t["구분"] == GU_INCOME and t["계정"] == "급여" and t["근거"].startswith("설정") and t.get("입금", 0) < salary_min:
            t["구분"], t["계정"] = GU_CHECK, "미분류"
            t["근거"] = f"회사 이름 입금이지만 {salary_min:,}원 미만 — 경비 정산·상여인지 확인"

    for t in txns:
        if t["구분"] != GU_CHECK:
            continue
        name = t.get("내용", "")
        if is_card_txn(t):
            for pat, acct, why in GUESS_HINTS:
                if re.search(pat, name.replace(" ", ""), re.I):
                    t["구분"], t["계정"], t["추정"] = GU_SPEND, acct, why
                    t["근거"] = f"추정: {why}"
                    break
            else:
                b = biz_account(t.get("기관")) if t.get("기관") else None
                if b:
                    why = f"카드사 업종: {t['기관']}"
                    t["구분"], t["계정"], t["추정"], t["근거"] = b[0], b[1], why, f"추정: {why}"
                elif t.get("입금", 0) > 0:  # 카드 취소·환불
                    t["구분"], t["계정"], t["근거"] = GU_SPEND, "식비·기타", "카드 취소·환불(가맹점 미분류)"
                    t["추정"] = "환불"
    for t in txns:
        t["금액"] = t.get("출금", 0) - t.get("입금", 0)  # 지출 쪽에서 본 순금액(환불·회수는 음수)
        t["대분류"], t["고정변동"] = account_group(t["계정"]) if t["구분"] in (GU_SPEND, GU_INCOME, GU_SAVE) else (t["구분"], "")
    for e in dictionary:
        e["_사용"] = used.get(id(e), 0)
    return txns


def pair_own_transfers(txns, owner):
    """본인 이름 이체: 다른 계좌끼리 같은 금액·±1일이면 본인이체.
    짝이 없는 카카오뱅크 본인이체: 출금 = 주식 계좌로 보냄(투자), 입금 = 주식 계좌에서 가져옴(투자회수)."""
    if not owner:
        return
    own = [t for t in txns if t["구분"] == GU_CHECK and owner in t.get("내용", "") and not is_card_txn(t)]
    used = set()
    for a in own:
        if id(a) in used:
            continue
        for b in own:
            if b is a or id(b) in used or b["출처"] == a["출처"]:
                continue
            if (a["출금"] and a["출금"] == b["입금"]) or (a["입금"] and a["입금"] == b["출금"]):
                if abs(a["일시"] - b["일시"]) <= timedelta(days=1):
                    for t in (a, b):
                        t["구분"], t["계정"], t["근거"] = GU_OWN, f"{a['출처']}↔{b['출처']}", "양쪽 계좌 금액 일치"
                    used.update((id(a), id(b)))
                    break
    for t in own:
        if id(t) in used:
            continue
        if t["출처"] == "카카오뱅크":
            if t["출금"]:
                t["구분"], t["계정"], t["근거"] = GU_INVEST, "주식계좌(본인명의 이체)", "본인 이름 이체, 다른 내 계좌에 짝 없음"
            else:
                t["구분"], t["계정"], t["근거"] = GU_RETURN, "주식→통장 재입금(생활비)", "본인 이름 입금, 다른 내 계좌에 짝 없음"
        else:
            t["구분"] = GU_OWN
            t["계정"] = f"{t['출처']}→다른 내 계좌" if t["출금"] else f"다른 내 계좌→{t['출처']}"
            t["근거"] = "본인 이름 이체" + ("" if t["출금"] else " (어느 계좌인지 확인 권장)")


# ───────────────────────── 월 기준 (급여일 주기) ─────────────────────────
def cycle_starts(txns, settings):
    """급여 기준이면 달마다 실제 급여 입금일(예정일 -5일~+3일 사이)부터 새 달로 본다.
    급여가 주말 때문에 하루 이틀 앞당겨 들어와도 그날부터 새 달. 급여가 없으면 예정일(기본 10일)."""
    day = int(settings.get("salary_day") or 10)
    found = {}
    for t in txns:
        if t.get("구분") == GU_INCOME and t.get("계정") == "급여":
            d = t["일시"]
            for y, m in ((d.year, d.month), _next_ym(d.year, d.month)):
                base = _safe_date(y, m, day)
                if base - timedelta(days=5) <= d.replace(hour=0, minute=0, second=0, microsecond=0) <= base + timedelta(days=3):
                    key = (y, m)
                    day0 = datetime(d.year, d.month, d.day)
                    if key not in found or day0 < found[key]:
                        found[key] = day0
    return found


def _next_ym(y, m):
    return (y + 1, 1) if m == 12 else (y, m + 1)


def _prev_ym(y, m):
    return (y - 1, 12) if m == 1 else (y, m - 1)


def _safe_date(y, m, d):
    import calendar
    return datetime(y, m, min(d, calendar.monthrange(y, m)[1]))


def cycle_start(y, m, starts, settings):
    if settings.get("month_basis", "급여") != "급여":
        return datetime(y, m, 1)
    return starts.get((y, m)) or _safe_date(y, m, int(settings.get("salary_day") or 10))


def month_key(dt, starts, settings):
    """거래 일시 → 'YYYY-MM' (급여 기준이면 급여일부터 다음 급여일 전날까지가 한 달)"""
    if settings.get("month_basis", "급여") != "급여":
        return f"{dt.year:04d}-{dt.month:02d}"
    y, m = dt.year, dt.month
    if dt < cycle_start(y, m, starts, settings):
        y, m = _prev_ym(y, m)
    else:
        ny, nm = _next_ym(y, m)
        if dt >= cycle_start(ny, nm, starts, settings):
            y, m = ny, nm
    return f"{y:04d}-{m:02d}"


def period_of(key, starts, settings):
    """'YYYY-MM' → (시작일, 끝일) 표시용"""
    y, m = int(key[:4]), int(key[5:7])
    s = cycle_start(y, m, starts, settings)
    ny, nm = _next_ym(y, m)
    e = cycle_start(ny, nm, starts, settings) - timedelta(days=1)
    return s, e


def assign_months(txns, settings):
    starts = cycle_starts(txns, settings)
    for t in txns:
        t["월"] = month_key(t["일시"], starts, settings)
    return starts
