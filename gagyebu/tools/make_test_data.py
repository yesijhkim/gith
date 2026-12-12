# -*- coding: utf-8 -*-
"""가상 시험 자료 만들기 (실제 개인 정보 없음).

가상 인물 '홍길동', 가상 회사 '가나상사'(급여 10일). 2026년 1~4월.
 - 우리은행(xls): 급여, 카카오로 생활비 이체, 관리비·통신·보험·청약, 현대카드 대금, 모르는 송금·CMS
 - 카카오뱅크(비밀번호 걸린 xlsx, 비번 1234): 매일 카카오페이 자동이체(주식), 토뱅 자동이체(주식),
   15일쯤 잔액 부족 → 주식(토스뱅크)에서 본인 이름으로 다시 가져옴, 체크카드, 실비 보험금, 모르는 입금
 - 현대카드(xlsx): 일반 가맹점, 넷플릭스(정기), 새 해외 구독, 중복 결제, 모르는 가맹점, 이름 추정 가맹점, 취소
 - 국민은행(csv): 다른 은행 형식
사용: python make_test_data.py <출력폴더>
"""
import io
import os
import random
import sys
from datetime import datetime, timedelta

import openpyxl

OWNER = "홍길동"
COMPANY = "가나상사"
KAKAO_PW = "1234"


def salary_date(y, m):
    d = datetime(y, m, 10, 9, 0, 5)
    while d.weekday() >= 5:  # 주말이면 앞당김
        d -= timedelta(days=1)
    return d


def build(seed=7):
    rnd = random.Random(seed)
    woori, kakao, card, kb = [], [], [], []
    for m in (1, 2, 3, 4):
        y = 2026
        sd = salary_date(y, m)
        woori.append((sd, "급여", f"{COMPANY}", 0, 3500000))
        woori.append((sd + timedelta(hours=1), "모바일", OWNER, 2000000, 0))
        kakao.append((sd + timedelta(hours=1, minutes=1), "입금", OWNER, 0, 2000000, "일반입금"))
        woori.append((datetime(y, m, 12, 7), "CMS", "SKT통신요금", 65000, 0))
        woori.append((datetime(y, m, 14, 7), "CMS", "DB손해보험", 120000, 0))
        woori.append((datetime(y, m, 20, 7), "자동이체", "아파트관리비", 230000, 0))
        woori.append((datetime(y, m, 25, 7), "자동이체", "주택청약", 100000, 0))
        if m in (2, 3):
            woori.append((datetime(y, m, 18, 13), "모바일", "김철수", 50000, 0))           # 모르는 송금
        if m >= 3:
            woori.append((datetime(y, m, 21, 6), "CMS", "에이비씨렌탈", 39900, 0))         # 모르는 자동이체
        if m == 2:
            woori.append((datetime(y, m, 3, 10), "이자", "예금이자", 0, 1234))
        # 카카오: 매일 주식 자동이체 1만원, 토뱅 10만원(11일)
        start = datetime(y, m, 1)
        for d in range(28):
            day = start + timedelta(days=d, hours=8, minutes=30)
            kakao.append((day, "출금", "자동이체 카카오페이", 10000, 0, "자동이체"))
        kakao.append((datetime(y, m, 11, 8), "출금", "토뱅 홍길동", 100000, 0, "자동이체"))
        # 15일쯤 바닥 → 주식계좌(토스뱅크)에서 본인 이름으로 30만원 다시 가져옴
        kakao.append((datetime(y, m, 16, 12), "입금", OWNER, 0, 300000, "일반입금"))
        for i in range(6):
            d = datetime(y, m, 2 + i * 4, 12, 30)
            kakao.append((d, "출금", rnd.choice(["메가MGC커피", "GS25 역삼점", "김밥천국", "다이소"]), rnd.randrange(3, 30) * 1000, 0, "체크카드"))
        kakao.append((datetime(y, m, 8, 21), "출금", "네이버페이", 45000, 0, "간편결제"))
        if m == 3:
            kakao.append((datetime(y, m, 22, 15), "입금", "DB손보실비", 0, 86370, "일반입금"))
        if m == 2:
            kakao.append((datetime(y, m, 14, 19), "입금", "이영희", 0, 50000, "일반입금"))  # 모르는 입금
        # 현대카드
        for i in range(8):
            d = datetime(y, m, 3 + i * 3, 19)
            name, amt = rnd.choice([("스타벅스 강남점", 6500), ("이마트 성수점", 87000), ("쿠팡", 32000), ("GS25 역삼점", 4800),
                                    ("CGV 용산", 28000), ("올리브영 강남", 23000), ("명동칼국수", 11000)])
            card.append((d, name, amt, "정상"))
        card.append((datetime(y, m, 5, 0), "NETFLIX.COM", 17000, "정상"))
        if m >= 3:
            card.append((datetime(y, m, 7, 0), "XYZCLOUD.IO", 12900, "정상"))           # 새 해외 구독
        if m == 2:
            card.append((datetime(y, m, 9, 12, 10), "맘스터치 역삼점", 8900, "정상"))
            card.append((datetime(y, m, 9, 12, 11), "맘스터치 역삼점", 8900, "정상"))    # 중복 결제
            card.append((datetime(y, m, 13, 20), "주식회사 하늘", 150000, "정상"))       # 모르는 가맹점
            card.append((datetime(y, m, 19, 19), "행복가든", 64000, "정상"))             # 이름으로 추정(외식)
            card.append((datetime(y, m, 21, 15), "이마트 성수점", 800000, "정상"))       # 큰 지출
        if m == 3:
            card.append((datetime(y, m, 11, 18), "CGV 용산", 28000, "정상"))
            card.append((datetime(y, m, 12, 9), "CGV 용산", -28000, "취소"))            # 취소
        # 국민은행 (다른 은행 형식)
        kb.append((datetime(y, m, 27, 10), "타행이체", "가나상사경비", 0, 30000))
        kb.append((datetime(y, m, 28, 10), "체크카드", "올리브영 강남", 15000, 0))
    # 현대카드 대금: 15일에 지난달 사용액 결제. 1월 결제분은 이용내역 파일 시작 전(12월) 사용분.
    # 2월 21일 큰 결제(이마트 80만원) 다음 날 카카오뱅크에서 50만원 선결제(일부 입금) → 3월 결제액이 그만큼 줄어듦.
    use = {}
    for d, name, amt, st in card:
        use[d.month] = use.get(d.month, 0) + amt
    woori.append((datetime(2026, 1, 15, 9), "자동이체", "현대카드", 420000, 0))
    woori.append((datetime(2026, 2, 15, 9), "자동이체", "현대카드", use[1], 0))
    kakao.append((datetime(2026, 2, 22, 10), "출금", "현대카드선결제", 500000, 0, "일반출금"))
    woori.append((datetime(2026, 3, 15, 9), "자동이체", "현대카드", use[2] - 500000, 0))
    woori.append((datetime(2026, 4, 15, 9), "자동이체", "현대카드", use[3], 0))
    # 쿠팡페이 충전 (통장엔 '쿠팡페이 100,000'만 남음) — 사용내역은 화면에서 붙여넣기로 넣어 시험
    kakao.append((datetime(2026, 2, 3, 20), "출금", "쿠팡페이", 100000, 0, "간편결제"))
    kakao.append((datetime(2026, 3, 6, 20), "출금", "쿠팡페이", 100000, 0, "간편결제"))
    return woori, kakao, card, kb


# 쿠팡페이 사용내역 (앱에서 복사해 붙여넣는 글 흉내)
COUPANG_PASTE = """2026.02.04 쿠팡 생수 2L 12개 12,900원
2026.02.10
쿠팡 세탁세제
23,500원
2026.02.18 쿠팡 휴지 30롤 27,800원
2026.02.25 쿠팡 상품 취소 -12,900원
2026.03.08 쿠팡 운동화 59,000원
2026.03.09 쿠페이 머니 충전 100,000원
"""


def woori_xls(rows):
    import xlwt
    wb = xlwt.Workbook()
    ws = wb.add_sheet("거래내역")
    ws.write(0, 0, "우리은행 거래내역조회")
    ws.write(1, 0, "계좌번호: 1002-000-000000")
    head = ["No", "거래일시", "적요", "기재내용", "찾으신금액", "맡기신금액", "거래후잔액", "취급기관", "메모"]
    for j, h in enumerate(head):
        ws.write(3, j, h)
    bal = 500000
    for i, (dt, kind, desc, out, inn) in enumerate(sorted(rows)):
        bal += inn - out
        for j, v in enumerate([i + 1, dt.strftime("%Y.%m.%d %H:%M:%S"), kind, desc, out, inn, bal, "우리은행", ""]):
            ws.write(4 + i, j, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def kakao_xlsx(rows, password=KAKAO_PW):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["카카오뱅크 거래내역"])
    ws.append(["성명", OWNER])
    ws.append([])
    ws.append(["거래일시", "구분", "거래금액", "거래 후 잔액", "거래구분", "내용", "메모"])
    bal = 100000
    for dt, gb, desc, out, inn, kind in sorted(rows):
        bal += inn - out
        ws.append([dt.strftime("%Y.%m.%d %H:%M:%S"), gb, -out if out else inn, bal, kind, desc, ""])
    buf = io.BytesIO()
    wb.save(buf)
    plain = buf.getvalue()
    if not password:
        return plain
    import msoffcrypto
    from msoffcrypto.format.ooxml import OOXMLFile
    enc = io.BytesIO()
    OOXMLFile(io.BytesIO(plain)).encrypt(password, enc)
    return enc.getvalue()


def hyundai_xlsx(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["현대카드 이용내역"])
    ws.append([])
    ws.append(["이용일", "카드번호", "가맹점명", "이용금액", "승인금액", "할부", "상태"])
    for dt, name, amt, st in sorted(rows):
        ws.append([dt.strftime("%Y.%m.%d"), "1234-****-****-5678", name, amt, abs(amt), "", st])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def kb_csv(rows):
    lines = ["거래일자,거래시간,적요,보낸분/받는분,출금액,입금액,잔액,메모"]
    bal = 200000
    for dt, kind, desc, out, inn in sorted(rows):
        bal += inn - out
        lines.append(f"{dt:%Y.%m.%d},{dt:%H:%M:%S},{kind},{desc},{out},{inn},{bal},")
    return ("\n".join(lines) + "\n").encode("cp949")


def write_all(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    w, k, c, kb = build()
    files = {
        "우리은행_거래내역_시험.xls": woori_xls(w),
        "카카오뱅크_거래내역_시험.xlsx": kakao_xlsx(k),
        "현대카드_이용내역_시험.xlsx": hyundai_xlsx(c),
        "국민은행_거래내역_시험.csv": kb_csv(kb),
    }
    for n, b in files.items():
        with open(os.path.join(out_dir, n), "wb") as f:
            f.write(b)
    return [os.path.join(out_dir, n) for n in files]


if __name__ == "__main__":
    for p in write_all(sys.argv[1] if len(sys.argv) > 1 else "시험자료"):
        print(p)
