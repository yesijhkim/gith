# -*- coding: utf-8 -*-
"""은행·카드 내역 파일 읽기.

지원: 우리은행(xls/xlsx), 카카오뱅크(비밀번호 걸린 xlsx), 현대카드, 그 밖의 은행·카드(머리글 자동 판별), CSV.
읽은 결과는 거래 dict 목록: 출처, 일시, 내용, 거래구분, 기관, 메모, 출금, 입금, 잔액
(이전 가계부 프로그램 '가계부정리.py'의 읽기 방식을 그대로 옮기고, 다른 은행 형식을 더함)
"""
import csv
import io
import re
import unicodedata
from datetime import datetime, date, timedelta

import openpyxl


class NeedPassword(Exception):
    """비밀번호 걸린 엑셀(카카오뱅크) — 비밀번호가 없거나 틀림"""


class NotBankFile(ValueError):
    """은행·카드 내역 형식이 아님"""


def clean(s):
    """은행 파일의 전각 문자(ＣＭＳ, ＤＢ손)를 일반 문자로 맞추고 공백 정리"""
    s = unicodedata.normalize("NFKC", str(s if s is not None else ""))
    return re.sub(r"\s+", " ", s).strip()


def num(v):
    if v is None or v == "":
        return 0
    if isinstance(v, bool):
        return 0
    if isinstance(v, (int, float)):
        return int(round(v))
    s = str(v).strip()
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^\d\-.]", "", s)
    if s in ("", "-", ".", "-."):
        return 0
    try:
        n = int(round(float(s)))
    except ValueError:
        return 0
    return -abs(n) if neg else n


DT_FORMATS = ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y.%m.%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
              "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d", "%Y%m%d%H%M%S", "%Y%m%d",
              "%Y.%m.%d.", "%y.%m.%d", "%y-%m-%d", "%y/%m/%d")


def parse_dt(v, time_v=None):
    if isinstance(v, datetime):
        d = v
    elif isinstance(v, date):
        d = datetime(v.year, v.month, v.day)
    elif isinstance(v, float) and 20000 < v < 80000:  # 엑셀 날짜 일련번호
        from datetime import timedelta
        d = datetime(1899, 12, 30) + timedelta(days=v)
    else:
        s = clean(v)
        if not s:
            return None
        s = re.sub(r"\s*\(.\)\s*", " ", s).strip()  # 2026.01.05(월) 같은 요일 표기 제거
        d = None
        for fmt in DT_FORMATS:
            try:
                d = datetime.strptime(s, fmt)
                break
            except ValueError:
                pass
        if d is None:
            m = re.match(r"(\d{4})[.\-/년 ]\s*(\d{1,2})[.\-/월 ]\s*(\d{1,2})", s)
            if not m:
                return None
            try:
                d = datetime(int(m[1]), int(m[2]), int(m[3]))
            except ValueError:
                return None
    if time_v not in (None, "") and d.hour == 0 and d.minute == 0:
        t = clean(time_v)
        m = re.match(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", t)
        if m:
            d = d.replace(hour=int(m[1]), minute=int(m[2]), second=int(m[3] or 0))
    if not (2000 <= d.year <= 2100):
        return None
    return d


# ───────────────────────── 파일 → 행 ─────────────────────────
def read_rows(content, password=None, filename=""):
    """xls / xlsx / 암호 걸린 xlsx / csv (파일 내용 bytes)를 행 리스트로 읽는다."""
    if not content:
        raise NotBankFile("빈 파일입니다")
    if content.startswith(b"PK"):
        try:
            wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        except Exception as e:
            raise NotBankFile(f"엑셀 파일을 열 수 없습니다 ({e.__class__.__name__})")
        rows = _best_sheet_rows(wb)
        wb.close()
        return rows
    if content[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":  # OLE: 옛 xls 또는 암호화 xlsx
        try:
            import xlrd
            book = xlrd.open_workbook(file_contents=content)
            best = max((book.sheet_by_index(i) for i in range(book.nsheets)), key=lambda s: s.nrows)
            rows = []
            for i in range(best.nrows):
                r = []
                for j, c in enumerate(best.row(i)):
                    if c.ctype == xlrd.XL_CELL_DATE:
                        try:
                            r.append(xlrd.xldate.xldate_as_datetime(c.value, book.datemode))
                            continue
                        except Exception:
                            pass
                    r.append(c.value)
                rows.append(r)
            return rows
        except Exception:
            pass
        import msoffcrypto
        try:
            of = msoffcrypto.OfficeFile(io.BytesIO(content))
            encrypted = of.is_encrypted()
        except Exception:
            raise NotBankFile("엑셀 파일을 열 수 없습니다 (손상되었거나 다른 형식)")
        if not encrypted:
            raise NotBankFile("엑셀 파일을 열 수 없습니다")
        if not password:
            raise NeedPassword("비밀번호가 걸린 파일입니다")
        try:
            of.load_key(password=password)
            buf = io.BytesIO()
            of.decrypt(buf)
        except Exception:
            raise NeedPassword("비밀번호가 맞지 않습니다")
        return read_rows(buf.getvalue(), None, filename)
    if content.lstrip()[:1] in (b"<",):
        # 일부 은행이 xls 확장자로 주는 HTML 표
        return _html_rows(content)
    # CSV / 텍스트
    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        raise NotBankFile("파일 글자를 읽을 수 없습니다")
    if "\x00" in text:
        raise NotBankFile("엑셀/CSV 파일이 아닙니다")
    delim = "\t" if text.count("\t") > text.count(",") else ","
    return [r for r in csv.reader(io.StringIO(text), delimiter=delim)]


def _best_sheet_rows(wb):
    best = []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        if len(rows) > len(best):
            best = rows
    return best


def _html_rows(content):
    from html.parser import HTMLParser
    for enc in ("utf-8", "cp949"):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            text = content.decode("utf-8", "ignore")

    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.rows, self.row, self.cell, self.inc = [], None, [], False

        def handle_starttag(self, tag, a):
            if tag == "tr":
                self.row = []
            elif tag in ("td", "th"):
                self.inc, self.cell = True, []

        def handle_endtag(self, tag):
            if tag in ("td", "th") and self.row is not None:
                self.row.append("".join(self.cell).strip())
                self.inc = False
            elif tag == "tr" and self.row is not None:
                self.rows.append(self.row)
                self.row = None

        def handle_data(self, d):
            if self.inc:
                self.cell.append(d)

    p = P()
    p.feed(text)
    if not p.rows:
        raise NotBankFile("표를 찾지 못했습니다")
    return p.rows


# ───────────────────────── 머리글 찾기 ─────────────────────────
def _norm_cells(r):
    return [clean(c).replace(" ", "") if c is not None else "" for c in r]


def find_header(rows, must, limit=40):
    for i, r in enumerate(rows[:limit]):
        cells = _norm_cells(r)
        if all(any(m in c for c in cells) for m in must):
            return i, cells
    raise NotBankFile(f"머리글({', '.join(must)})을 찾지 못했습니다")


def col(cells, *names):
    for n in names:
        for j, c in enumerate(cells):
            if c == n:
                return j
    for n in names:
        for j, c in enumerate(cells):
            if n and n in c:
                return j
    return None


def _g(r, j):
    return r[j] if j is not None and j < len(r) else None


def txn(src, dt, desc, out, inn, kind="", inst="", memo="", bal=None):
    return dict(출처=src, 일시=dt, 내용=clean(desc), 거래구분=clean(kind), 기관=clean(inst),
                메모=clean(memo), 출금=int(out), 입금=int(inn), 잔액=(None if bal is None else int(bal)))


# ───────────────────────── 은행별 ─────────────────────────
def load_woori(rows):
    h, cells = find_header(rows, ["거래일시", "찾으신금액"])
    c_dt, c_kind, c_desc = col(cells, "거래일시"), col(cells, "적요"), col(cells, "기재내용")
    c_out, c_in, c_bal = col(cells, "찾으신금액"), col(cells, "맡기신금액"), col(cells, "거래후잔액")
    c_inst, c_memo = col(cells, "취급기관"), col(cells, "메모")
    out = []
    for r in rows[h + 1:]:
        dt = parse_dt(_g(r, c_dt))
        if not dt:
            continue
        out.append(txn("우리은행", dt, _g(r, c_desc), num(_g(r, c_out)), num(_g(r, c_in)), _g(r, c_kind),
                       _g(r, c_inst), _g(r, c_memo), num(_g(r, c_bal)) if c_bal is not None else None))
    return out


def load_kakao(rows):
    h, cells = find_header(rows, ["거래일시", "거래금액"])
    c_dt, c_gb, c_amt = col(cells, "거래일시"), col(cells, "구분"), col(cells, "거래금액")
    c_bal, c_kind = col(cells, "거래후잔액"), col(cells, "거래구분")
    c_desc, c_memo = col(cells, "내용", "적요"), col(cells, "메모")
    out = []
    for r in rows[h + 1:]:
        dt = parse_dt(_g(r, c_dt))
        if not dt:
            continue
        amt = num(_g(r, c_amt))
        gb = clean(_g(r, c_gb)) if c_gb is not None else ""
        is_out = amt < 0 or "출금" in gb
        a = abs(amt)
        out.append(txn("카카오뱅크", dt, _g(r, c_desc), a if is_out else 0, 0 if is_out else a,
                       _g(r, c_kind) if c_kind is not None else gb, "", _g(r, c_memo),
                       num(_g(r, c_bal)) if c_bal is not None else None))
    return out


def load_hyundai(rows):
    h, cells = find_header(rows, ["이용일", "가맹점명"])
    c_dt, c_card, c_m = col(cells, "이용일"), col(cells, "카드번호"), col(cells, "가맹점명")
    c_use, c_appr, c_st = col(cells, "이용금액"), col(cells, "승인금액"), col(cells, "상태")
    c_inst = col(cells, "할부")
    c_biz = col(cells, *BIZ_COLS)
    if c_use is None and c_appr is None:
        raise NotBankFile("금액 칸을 찾지 못했습니다")
    out = []
    for r in rows[h + 1:]:
        dt = parse_dt(_g(r, c_dt))
        if not dt:
            continue
        amt = num(_g(r, c_use) if c_use is not None else _g(r, c_appr))
        st = clean(_g(r, c_st))
        if "취소" in st and amt > 0:
            amt = -amt
        card = clean(_g(r, c_card))
        memo = (f"카드 {card[-4:]}" if card else "") + (f" / 할부 {clean(_g(r, c_inst))}" if clean(_g(r, c_inst)) else "")
        out.append(txn("현대카드", dt, _g(r, c_m), amt if amt > 0 else 0, -amt if amt < 0 else 0, st,
                       clean(_g(r, c_biz)), memo.strip(" /")))
    return out


DATE_COLS = ("거래일시", "거래일자", "거래일", "이용일시", "이용일자", "이용일", "승인일시", "승인일자", "일자", "날짜", "일시")
TIME_COLS = ("거래시간", "이용시간", "승인시간", "시간")
OUT_COLS = ("출금액", "출금금액", "출금", "찾으신금액", "지급액", "지급금액", "지급", "인출금액", "보낸금액")
IN_COLS = ("입금액", "입금금액", "입금", "맡기신금액", "받은금액")
AMT_COLS = ("거래금액", "이용금액", "승인금액", "결제금액", "금액")
DESC_COLS = ("기재내용", "거래내용", "가맹점명", "가맹점", "이용하신곳", "이용처", "보낸분/받는분", "받는분", "보낸분", "거래처",
             "상호", "내용", "적요")
KIND_COLS = ("거래구분", "구분", "거래종류", "적요", "상태", "승인구분")
BAL_COLS = ("거래후잔액", "잔액", "거래후잔고", "잔고")
MEMO_COLS = ("메모", "비고", "받는분통장표시", "통장표시")
BIZ_COLS = ("가맹점업종", "업종명", "업종")  # 카드 파일의 가맹점 업종 → '기관' 칸에 넣음(추천에 씀)


def load_generic(rows, src="기타"):
    """머리글을 보고 날짜·금액·내용 칸을 찾는다 (국민·신한·하나·농협·토스·기업 등)."""
    best = None
    for i, r in enumerate(rows[:40]):
        cells = _norm_cells(r)
        has_dt = col(cells, *DATE_COLS) is not None
        has_amt = col(cells, *OUT_COLS) is not None or col(cells, *IN_COLS) is not None or col(cells, *AMT_COLS) is not None
        if has_dt and has_amt:
            best = (i, cells)
            break
    if not best:
        raise NotBankFile("날짜·금액 칸이 있는 머리글을 찾지 못했습니다")
    h, cells = best
    c_dt, c_tm = col(cells, *DATE_COLS), col(cells, *TIME_COLS)
    c_out, c_in = col(cells, *OUT_COLS), col(cells, *IN_COLS)
    c_amt = col(cells, *AMT_COLS) if (c_out is None or c_in is None) else None
    c_desc = col(cells, *DESC_COLS)
    c_kind = next((j for j in [col(cells, k) for k in KIND_COLS] if j is not None and j != c_desc), None)
    c_bal, c_memo = col(cells, *BAL_COLS), col(cells, *MEMO_COLS)
    c_biz = col(cells, *BIZ_COLS)
    if c_memo == c_desc:
        c_memo = None
    is_card = any("가맹점" in c or "이용일" in c or "승인" in c for c in cells) and c_bal is None
    out = []
    for r in rows[h + 1:]:
        dt = parse_dt(_g(r, c_dt), _g(r, c_tm))
        if not dt:
            continue
        kind = clean(_g(r, c_kind))
        if c_out is not None or c_in is not None:
            o, i_ = abs(num(_g(r, c_out))), abs(num(_g(r, c_in)))
            if c_amt is not None and not o and not i_:
                a = num(_g(r, c_amt))
                o, i_ = (a, 0) if a > 0 else (0, -a)
        else:
            a = num(_g(r, c_amt))
            if is_card:  # 카드: 양수=사용, 음수/취소=환불
                if "취소" in kind and a > 0:
                    a = -a
                o, i_ = (a, 0) if a > 0 else (0, -a)
            else:  # 통장: 음수=출금
                if "출금" in kind or "지급" in kind:
                    o, i_ = abs(a), 0
                elif "입금" in kind:
                    o, i_ = 0, abs(a)
                else:
                    o, i_ = (-a, 0) if a < 0 else (0, a)
        if not o and not i_:
            continue
        out.append(txn(src, dt, _g(r, c_desc), o, i_, kind, clean(_g(r, c_biz)) if c_biz is not None else "", _g(r, c_memo),
                       num(_g(r, c_bal)) if c_bal is not None else None))
    return out


LOADERS = [("우리", "우리은행", load_woori), ("woori", "우리은행", load_woori),
           ("카카오", "카카오뱅크", load_kakao), ("kakao", "카카오뱅크", load_kakao),
           ("현대카드", "현대카드", load_hyundai), ("hyundai", "현대카드", load_hyundai)]
SOURCES = ["자동", "우리은행", "카카오뱅크", "현대카드", "기타"]


def guess_source_name(filename):
    n = filename.lower()
    for key, name in (("우리", "우리은행"), ("woori", "우리은행"), ("카카오", "카카오뱅크"), ("kakao", "카카오뱅크"),
                      ("현대카드", "현대카드"), ("hyundaicard", "현대카드"), ("국민", "국민은행"), ("kb", "국민은행"), ("신한", "신한은행"), ("하나", "하나은행"), ("농협", "농협"),
                      ("nh", "농협"), ("기업", "기업은행"), ("ibk", "기업은행"), ("토스", "토스뱅크"), ("toss", "토스뱅크"),
                      ("케이뱅크", "케이뱅크"), ("삼성카드", "삼성카드"), ("신한카드", "신한카드"), ("롯데카드", "롯데카드"),
                      ("bc", "BC카드"), ("새마을", "새마을금고"), ("우체국", "우체국")):
        if key in n:
            return name
    return "기타"


def parse_file(content, filename, password=None, source="자동"):
    """파일 1개 → (출처 이름, 거래 목록). 형식을 모르면 NotBankFile, 비밀번호 필요하면 NeedPassword."""
    rows = read_rows(content, password, filename)
    rows = [list(r) for r in rows if r is not None]
    if not rows:
        raise NotBankFile("내용이 없는 파일입니다")
    fixed = {"우리은행": load_woori, "카카오뱅크": load_kakao, "현대카드": load_hyundai}
    tries = []
    if source in fixed:
        tries.append(fixed[source])
    else:
        n = filename.lower()
        tries += [ld for key, _, ld in LOADERS if key in n]
        tries += [load_woori, load_kakao, load_hyundai]
    seen, err = set(), None
    for ld in tries:
        if ld in seen:
            continue
        seen.add(ld)
        try:
            t = ld(rows)
            if t:
                return t[0]["출처"], t
        except NotBankFile as e:
            err = e
    name = source if source not in ("자동", "기타", "", None) else guess_source_name(filename)
    try:
        t = load_generic(rows, name)
        if t:
            return name, t
    except NotBankFile as e:
        err = e
    raise NotBankFile(f"은행·카드 거래내역 형식이 아닙니다 ({err})" if err else "거래가 한 건도 없습니다")


# ───────────────────────── 페이 사용내역 붙여넣기 ─────────────────────────
_AMT_RE = re.compile(r"([-−]?\d{1,3}(?:,\d{3})+|[-−]?\d+)\s*원|([-−]?\d{1,3}(?:,\d{3})+)(?!\d)")
_DATE_RES = [
    (re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?"), "ymd"),
    (re.compile(r"(?<![\d,])(\d{2})\.(\d{1,2})\.(\d{1,2})(?![\d,])"), "yymd"),
    (re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일"), "md"),
    (re.compile(r"(?<![\d,.])(\d{1,2})[./](\d{1,2})(?![\d,])\.?"), "md"),
]
_NOISE = re.compile(r"결제\s*완료|결제\s*취소|구매\s*확정|배송\s*완료|주문\s*상세|상세\s*보기|결제\s*내역|결제수단|머니\s*결제|\([월화수목금토일](요일)?\)|[월화수목금토일]요일|주문\s*번호\s*[\d\-]+|\d{1,2}:\d{2}(:\d{2})?")


def parse_paste(text, year=None, today=None):
    """페이 앱·웹에서 복사한 사용내역 글을 거래 목록으로.
    한 줄에 '날짜 내용 금액'이 다 있거나, 날짜 줄 → 가게 이름 줄 → 금액 줄처럼 나뉘어 있어도 읽는다.
    '충전' 줄은 통장 쪽에 이미 있으므로 건너뛰고, '취소·환불'은 음수로."""
    today = today or datetime.now()
    year = year or today.year
    rows, skipped = [], []
    cur, pend = None, []
    for raw in (text or "").splitlines():
        line = clean(raw)
        if not line:
            continue
        work = line
        d = None
        am = None
        for m in _AMT_RE.finditer(work):
            am = m
        amount = None
        if am:
            amount = int((am.group(1) or am.group(2)).replace(",", "").replace("−", "-"))
            work = work[:am.start()] + " " + work[am.end():]
        work = _NOISE.sub(" ", work)
        for rx, kind in _DATE_RES:
            m = rx.search(work)
            if not m:
                continue
            try:
                if kind == "ymd":
                    d = datetime(int(m[1]), int(m[2]), int(m[3]))
                elif kind == "yymd":
                    d = datetime(2000 + int(m[1]), int(m[2]), int(m[3]))
                else:
                    d = datetime(year, int(m[1]), int(m[2]))
                    if d > today + timedelta(days=1):
                        d = datetime(year - 1, int(m[1]), int(m[2]))
            except ValueError:
                d = None
                continue
            work = work[:m.start()] + " " + work[m.end():]
            break
        if d:
            cur = d
        desc = re.sub(r"\s+", " ", work).strip(" -·|/:,")
        if amount is None:
            if desc and not re.fullmatch(r"[\d\s\-#]+", desc):
                pend = (pend + [desc])[-2:]
            continue
        name = desc or " ".join(pend)
        pend = []
        if not cur:
            skipped.append(dict(줄=line, 이유="날짜를 찾지 못함"))
            continue
        if amount == 0 or not name:
            skipped.append(dict(줄=line, 이유="금액 또는 내용이 없음"))
            continue
        if re.search(r"충전|입금|송금받", name) and not re.search(r"충전소|주유", name):
            skipped.append(dict(줄=line, 이유="충전·입금 줄 (통장 쪽에 이미 있음)"))
            continue
        if re.search(r"취소|환불", line):
            amount = -abs(amount)
        rows.append(dict(일시=cur, 내용=name[:60], 금액=amount))
    return rows, skipped
