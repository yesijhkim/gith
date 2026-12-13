# -*- coding: utf-8 -*-
"""엑셀 = 데이터베이스.

<일계표 폴더>/개인 월간표/개인월간표_YYYY.xlsx 의 '거래원장'·'계정사전'·'가져온파일' 시트가 데이터이고,
나머지 시트(연간요약·월계표·확인필요·정기결제)는 저장할 때마다 새로 만든다.

안전장치
 - 저장 전 기존 파일을 '백업' 폴더에 복사(연도별 최근 30개 유지), 임시 파일로 저장 → 다시 열어 검사 → 바꿔치기
 - 엑셀에서 파일을 열어 둔 상태(잠김)거나 폴더에 연결할 수 없으면 이 PC의 data\\대기중.json 에 보관하고,
   다음 작업 때 자동으로 다시 저장한다 (데이터를 잃지 않음)
 - 파일이 깨져서 못 열면 오류와 함께 백업 목록을 보여 주고 복구할 수 있게 한다
 - 엑셀에서 직접 고친 내용(지정계정, 확인상태, 계정사전 줄 추가·삭제, 수기 거래 줄 추가)은 다음 읽을 때 반영
"""
import errno
import glob
import hashlib
import io
import json
import logging
import os
import re
import shutil
import threading
import time
from collections import defaultdict
from datetime import datetime

import openpyxl

import analysis as A
import classify as C
import winprobe as WP
import config
import match as MT
import parsers as P
import report as R

FILE_RE = re.compile(r"^개인월간표_(\d{4})\.xlsx$")
RAW_FIELDS = ("ID", "일시", "출처", "거래구분", "내용", "기관", "메모", "출금", "입금", "잔액",
              "지정구분", "지정계정", "확인상태", "내메모", "원본파일", "가져온시각")
KEEP_BACKUPS = 30
log = logging.getLogger("gagyebu")
BUSY_WINERR = (5, 32, 33)   # 접근 거부 · 다른 프로그램이 사용 중 · 일부 잠김


class SaveBlocked(Exception):
    """파일을 다른 프로그램이 잡고 있어 저장 못함. excel=True 면 엑셀에서 열어 둔 것"""
    def __init__(self, step, err=None, excel=False):
        super().__init__(step)
        self.step, self.err, self.excel = step, err, excel

    def code(self):
        e = self.err
        if e is None:
            return ""
        w = getattr(e, "winerror", None)
        return f"오류 {w}" if w else (f"오류 {e.errno}" if getattr(e, "errno", None) else e.__class__.__name__)


def _busy(e):
    return isinstance(e, PermissionError) or getattr(e, "winerror", None) in BUSY_WINERR or \
        getattr(e, "errno", None) in (errno.EACCES, errno.EBUSY, errno.EPERM)


QUICK = threading.local()  # 폴더가 방금도 막혀 있었으면 화면 작업 때는 다시 시도 없이 바로 넘어감(1분마다 자동 재시도는 따로)


def retry(fn, step, tries=6):
    """백신 검사·동기화 프로그램이 방금 쓴 파일을 잠깐 잡는 경우가 많아 몇 초 동안 다시 시도"""
    if getattr(QUICK, "on", False):
        tries = 1
    delay, last = 0.2, None
    for i in range(tries):
        try:
            return fn()
        except OSError as e:
            if not _busy(e):
                raise
            last = e
        if i < tries - 1:
            time.sleep(delay)
            delay = min(delay * 1.6, 1.5)
    raise SaveBlocked(step, last)


def excel_open(path):
    """엑셀이 파일을 열면 같은 폴더에 ~$파일이름 (이름이 길면 앞 2글자 대신 ~$) 잠금 파일을 만든다"""
    d, n = os.path.dirname(path), os.path.basename(path)
    return any(os.path.exists(os.path.join(d, x)) for x in ("~$" + n, "~$" + n[2:]))


def _err_text(e):
    if e is None:
        return ""
    w = getattr(e, "winerror", None)
    return f"오류 {w}" if w else (f"오류 {e.errno}" if getattr(e, "errno", None) else e.__class__.__name__)


def write_file_safely(path, data):
    """data(바이트)를 path 에 쓴다. 차례로 시도:
       ① 임시 파일(점·.tmp 없는 이름)에 쓰고 바꿔 넣기  ② 그 자리에 직접 쓰기(있으면 덮어쓰기)
       둘 다 막히면 SaveBlocked (어느 단계에서 어떤 오류였는지 담아서)"""
    d, base = os.path.dirname(path), os.path.splitext(os.path.basename(path))[0]
    if excel_open(path):
        raise SaveBlocked("엑셀에서 열려 있음", excel=True)
    tmp = os.path.join(d, f"{base}_저장중{os.getpid()}")
    tried = []

    def w():
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    try:
        retry(w, "임시 파일 쓰기", tries=3)
        retry(lambda: os.replace(tmp, path), "바꿔 넣기", tries=5)
        return "바꿔 넣기"
    except SaveBlocked as e:
        tried.append(e)
    finally:
        if os.path.exists(tmp):
            _remove_quiet(tmp)
    if excel_open(path):
        raise SaveBlocked("엑셀에서 열려 있음", excel=True)

    def over():
        with open(path, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if os.path.getsize(path) != len(data):
            raise OSError(errno.EIO, "크기가 다름")
    try:
        retry(over, "직접 쓰기", tries=4)
        log.info("임시 파일 방식이 막혀(%s %s) 직접 썼습니다: %s", tried[0].step, tried[0].code(), path)
        return "직접 쓰기"
    except SaveBlocked as e:
        tried.append(e)
    raise SaveBlocked(" → ".join(f"{x.step} {x.code()}".strip() for x in tried), tried[-1].err)


FOLDER_TESTS = [
    ("일반 파일 만들기", "가계부_쓰기시험.txt", "txt"),
    ("점(.)으로 시작하는 파일 만들기", ".가계부_쓰기시험.txt", "txt"),
    ("엑셀(.xlsx) 파일 만들기", "가계부_쓰기시험.xlsx", "xlsx"),
    ("이름 바꾸기 (txt → xlsx)", "가계부_쓰기시험2.txt", "rename"),
]


def diagnose_folder(folder):
    """이 폴더에서 어떤 쓰기가 되고 어떤 쓰기가 막히는지 하나씩 시험 (시험 파일은 지움). [(이름, 성공, 오류)]"""
    wb = openpyxl.Workbook()
    wb.active["A1"] = "저장 시험"
    buf = io.BytesIO()
    wb.save(buf)
    out = []
    for name, fn, kind in FOLDER_TESTS:
        p = os.path.join(folder, fn)
        made = [p]
        try:
            with open(p, "wb") as f:
                f.write(buf.getvalue() if kind == "xlsx" else "가계부 쓰기 시험".encode("utf-8"))
            if kind == "rename":
                p2 = os.path.join(folder, "가계부_쓰기시험2.xlsx")
                made.append(p2)
                os.replace(p, p2)
            out.append((name, True, ""))
        except OSError as e:
            out.append((name, False, f"{_err_text(e)} {e.strerror or ''}".strip()))
        for m in made:
            _remove_quiet(m)
    for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if FILE_RE.match(n):
            p = os.path.join(folder, n)
            try:
                with open(p, "ab"):   # 내용은 건드리지 않고 쓰기 권한만 확인
                    pass
                out.append((f"기존 {n} 쓰기 권한", True, ""))
            except OSError as e:
                out.append((f"기존 {n} 쓰기 권한", False, f"{_err_text(e)} {e.strerror or ''}".strip()))
    return out


def folder_verdict(results):
    bad = [n for n, ok, _ in results if not ok]
    if not bad:
        return "이 폴더에 쓰는 데 문제가 없습니다."
    if len(bad) >= len(FOLDER_TESTS):
        return ("이 폴더에는 이 프로그램이 파일을 전혀 만들 수 없습니다 (윈도우가 '접근 거부'). "
                "회사 보안 프로그램(랜섬웨어 차단·문서보안)이 막거나 폴더 권한이 읽기 전용입니다. "
                "보안 프로그램에서 '%LOCALAPPDATA%\\Gagyebu\\python\\pythonw.exe' 를 예외(허용)로 등록하거나, "
                "[저장 위치]를 쓰기가 되는 다른 폴더로 바꿔 주세요. 그동안 엑셀은 이 PC에 보관됩니다.")
    if any("엑셀" in b for b in bad) or any("이름 바꾸기" in b for b in bad):
        return ("일반 파일은 되는데 엑셀 파일 만들기·이름 바꾸기가 막힙니다 — 회사 문서보안(DRM)이 엑셀 파일을 막는 것으로 보입니다. "
                "문서보안 담당자에게 이 프로그램(pythonw.exe) 허용을 요청하거나, 저장 위치를 다른 폴더로 바꿔 주세요.")
    if any("점(.)" in b for b in bad):
        return "점(.)으로 시작하는 파일만 막힙니다 (NAS 설정). 새 버전은 그런 이름을 쓰지 않으므로 저장됩니다."
    if any("기존" in b for b in bad):
        return "기존 엑셀 파일에 쓰기 권한이 없습니다 (읽기 전용이거나 다른 사람이 열어 둠). 파일 속성·권한을 확인해 주세요."
    return "일부 쓰기가 막힙니다: " + ", ".join(bad)


def _remove_quiet(p):
    try:
        os.remove(p)
    except OSError:
        pass


def fix_sources(raw, files):
    """예전에 은행 이름을 못 알아봐 '기타'로 들어간 거래를 파일 이름으로 바로잡음 (예: 우리은행내역.html)"""
    for t in raw:
        if t.get("출처") == "기타":
            g = P.guess_source_name(t.get("원본파일") or "")
            if g != "기타":
                t["출처"] = g
    for f in files:
        if f.get("출처") == "기타":
            g = P.guess_source_name(f.get("파일") or "")
            if g != "기타":
                f["출처"] = g


def probe_folder(folder):
    """이 폴더에 엑셀 파일을 실제로 저장할 수 있는지 시험 (작은 엑셀을 쓰고, 다시 열고, 지운다)"""
    wb = openpyxl.Workbook()
    wb.active["A1"] = "저장 시험"
    buf = io.BytesIO()
    wb.save(buf)
    path = os.path.join(folder, "가계부_저장시험.xlsx")
    try:
        how = write_file_safely(path, buf.getvalue())
        chk = openpyxl.load_workbook(path, read_only=True)
        ok = chk.active["A1"].value == "저장 시험"
        chk.close()
        if not ok:
            raise SaveBlocked("다시 열어 보기")
        return how
    finally:
        _remove_quiet(path)


class StoreError(Exception):
    def __init__(self, msg, kind="error", backups=None):
        super().__init__(msg)
        self.kind, self.backups = kind, backups or []


def base_key(t):
    dt = t["일시"].isoformat(timespec="seconds") if isinstance(t["일시"], datetime) else str(t["일시"])
    return "|".join(str(x) for x in (t["출처"], dt, t["내용"], t["출금"], t["입금"], t.get("잔액"), t.get("거래구분", "")))


_NORM = re.compile(r"[\s\W_]+")


def dup_key(t):
    """중복 판단용 (파일 형식이 달라도 같은 거래면 같게): 출처·날짜(일)·금액·내용(띄어쓰기·기호 무시)"""
    d = t["일시"].strftime("%Y-%m-%d") if isinstance(t["일시"], datetime) else str(t["일시"])[:10]
    desc = _NORM.sub("", str(t.get("내용") or "")).upper()
    return "|".join((t["출처"], d, str(t["출금"]), str(t["입금"]), desc))


def make_id(key, n):
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    return h if n <= 1 else f"{h}-{n}"


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        self._sig = None
        self._raw = None          # 원래 거래 (분류 전)
        self._dict = None
        self._files = None
        self._state = None
        self.pending_reason = ""
        self.last_saved = ""
        self._blocked_at = 0.0     # 일계표 폴더가 마지막으로 막힌 시각

    # ───────── 경로 ─────────
    def out_dir(self):
        d = config.output_dir()
        if not d:
            raise StoreError("저장 폴더가 아직 정해지지 않았습니다. [설정]에서 일계표 폴더를 정해 주세요.", "no_folder")
        return d

    def pending_path(self):
        return os.path.join(config.data_dir(), "대기중.json")

    def year_files(self):
        d = self.out_dir()
        if not os.path.isdir(d):
            root = os.path.dirname(d)
            if not os.path.isdir(root):
                raise StoreError(f"일계표 폴더에 연결할 수 없습니다: {root}\n(공유 폴더·NAS 연결을 확인하세요)", "disconnected")
            return []
        out = []
        for fn in os.listdir(d):
            m = FILE_RE.match(fn)
            if m:
                out.append((int(m[1]), os.path.join(d, fn)))
        return sorted(out)

    def backups(self):
        try:
            d = os.path.join(self.out_dir(), "백업")
        except StoreError:
            return []
        if not os.path.isdir(d):
            return []
        fs = sorted(glob.glob(os.path.join(d, "개인월간표_*.xlsx")), key=os.path.getmtime, reverse=True)
        return [dict(이름=os.path.basename(f), 시각=datetime.fromtimestamp(os.path.getmtime(f)).strftime("%Y-%m-%d %H:%M:%S"),
                     크기=os.path.getsize(f)) for f in fs]

    def _signature(self):
        try:
            fs = self.year_files()
        except StoreError:
            fs = []
        sig = [(p, os.path.getmtime(p), os.path.getsize(p)) for _, p in fs if os.path.exists(p)]
        pp = self.pending_path()
        sig.append(("pending", os.path.getmtime(pp) if os.path.exists(pp) else 0))
        sp = config.settings_path()
        sig.append(("settings", os.path.getmtime(sp) if os.path.exists(sp) else 0))
        return tuple(sig)

    # ───────── 읽기 ─────────
    def _read_all(self):
        pp = self.pending_path()
        if os.path.exists(pp):
            with open(pp, encoding="utf-8") as f:
                p = json.load(f)
            raw = [self._from_json(t) for t in p["txns"]]
            self.pending_reason = p.get("reason", "저장 대기 중")
            return raw, p["dictionary"], p["files"]
        files_ = self.year_files()
        raw, files, dict_src = [], {}, None
        for year, path in files_:
            try:
                wb = openpyxl.load_workbook(path, data_only=True)
            except Exception as e:
                raise StoreError(f"엑셀 파일을 열 수 없습니다(손상 가능): {os.path.basename(path)} ({e.__class__.__name__})",
                                 "corrupt", self.backups())
            try:
                if R.LEDGER not in wb.sheetnames:
                    raise StoreError(f"{os.path.basename(path)}에 '거래원장' 시트가 없습니다. 백업에서 복구하세요.", "corrupt", self.backups())
                raw += self._read_ledger(wb[R.LEDGER], path)
                if R.FILES in wb.sheetnames:
                    for f in self._read_table(wb[R.FILES]):
                        if f.get("서명"):
                            files[f["서명"]] = f
                if R.DICT in wb.sheetnames:
                    mt = os.path.getmtime(path)
                    if dict_src is None or mt >= dict_src[0]:
                        dict_src = (mt, self._read_dict(wb[R.DICT]))
            finally:
                wb.close()
        dictionary = dict_src[1] if dict_src else C.default_dictionary()
        # 같은 ID가 두 해 파일에 있으면 하나만
        seen, uniq = set(), []
        for t in raw:
            if t["ID"] in seen:
                continue
            seen.add(t["ID"])
            uniq.append(t)
        self.pending_reason = ""
        return uniq, dictionary, list(files.values())

    @staticmethod
    def _read_table(ws):
        rows = ws.iter_rows(values_only=True)
        try:
            head = [str(h).strip() if h is not None else "" for h in next(rows)]
        except StopIteration:
            return []
        out = []
        for r in rows:
            if r is None or all(v in (None, "") for v in r):
                continue
            out.append({h: (r[i] if i < len(r) else None) for i, h in enumerate(head) if h})
        return out

    def _read_ledger(self, ws, path):
        out = []
        counts = defaultdict(int)
        for r in self._read_table(ws):
            dt = P.parse_dt(r.get("일시"))
            if not dt:
                continue
            t = dict(
                ID=str(r.get("ID") or "").strip(), 일시=dt, 출처=P.clean(r.get("출처")) or "수기",
                거래구분=P.clean(r.get("거래구분")), 내용=P.clean(r.get("내용")), 기관=P.clean(r.get("기관")),
                메모=P.clean(r.get("메모")), 출금=abs(P.num(r.get("출금"))), 입금=abs(P.num(r.get("입금"))),
                잔액=(None if r.get("잔액") in (None, "") else P.num(r.get("잔액"))),
                지정구분=P.clean(r.get("지정구분")), 지정계정=P.clean(r.get("지정계정")), 확인상태=P.clean(r.get("확인상태")),
                내메모=P.clean(r.get("내메모")), 원본파일=P.clean(r.get("원본파일")) or ("엑셀에 직접 입력" if not r.get("ID") else ""),
                가져온시각=P.clean(r.get("가져온시각")))
            if t["지정구분"] and t["지정구분"] not in C.GU_ALL:
                t["지정구분"] = ""
            if not t["출금"] and not t["입금"]:
                continue
            if not t["ID"]:  # 엑셀에 사람이 직접 넣은 줄
                k = "수기|" + base_key(t)
                counts[k] += 1
                t["ID"] = "M" + make_id(k, counts[k])
            out.append(t)
        return out

    def _read_dict(self, ws):
        out = []
        for r in self._read_table(ws):
            gu = P.clean(r.get("구분"))
            kw = str(r.get("키워드") or "").strip()
            if gu not in C.GU_ALL:
                continue
            if not kw and P.clean(r.get("출처")) != "카드":
                continue
            out.append(dict(키워드=kw, 일치=P.clean(r.get("일치")) or "포함", 출처=P.clean(r.get("출처")) or "전체",
                            방향=P.clean(r.get("방향")) or "전체", 구분=gu, 계정=P.clean(r.get("계정")),
                            등록방법=P.clean(r.get("등록방법")) or "직접입력", 등록일=P.clean(r.get("등록일")),
                            사용횟수=P.num(r.get("사용횟수")), 메모=P.clean(r.get("메모"))))
        return out

    @staticmethod
    def _to_json(t):
        return {k: (t[k].isoformat() if k == "일시" else t.get(k)) for k in RAW_FIELDS}

    @staticmethod
    def _from_json(d):
        t = dict(d)
        t["일시"] = datetime.fromisoformat(d["일시"])
        return t

    def _load(self):
        sig = self._signature()
        if self._raw is not None and sig == self._sig:
            return
        raw, dictionary, files = self._read_all()
        fix_sources(raw, files)
        self._raw, self._dict, self._files = raw, dictionary, files
        self._state = None
        self._sig = sig

    def state(self):
        """분류·월 배정·점검까지 끝난 현재 상태"""
        with self.lock:
            self._load()
            if self._state is None:
                self._state = self._compute(self._raw, self._dict, self._files)
                if os.path.exists(self.pending_path()):
                    self._try_flush()
            return self._state

    def _compute(self, raw, dictionary, files):
        s = config.load()
        txns = [dict(t) for t in raw]
        dic = [dict(e) for e in dictionary]
        C.classify(txns, dic, s)
        matches = MT.reconcile(txns)
        starts = C.assign_months(txns, s)
        subs = A.subscriptions(txns)
        items = A.sort_leaks(A.leaks(txns, subs, s) + A.match_leaks(txns, matches) + A.double_leaks(txns, matches))
        return dict(txns=txns, dictionary=dic, files=files, starts=starts, subs=subs, leaks=items, settings=s, matches=matches)

    # ───────── 쓰기 ─────────
    def _commit(self, raw, dictionary, files):
        """새 상태를 엑셀에 쓴다. 잠김·연결 끊김이면 대기중.json에 보관."""
        st = self._compute(raw, dictionary, files)
        self._raw, self._dict, self._files, self._state = raw, dictionary, files, st
        # 일계표 폴더가 2분 안에 '윈도우가 막음'이었으면 화면에서 누를 때마다 몇 초씩 기다리지 않게 빠르게 시도
        QUICK.on = time.time() - self._blocked_at < 120
        try:
            result = self._write(st)
        finally:
            QUICK.on = False
        self._sig = self._signature()
        return result

    def _write(self, st):
        locked, busy, errors = [], [], []
        real = None   # 윈도우 진짜 오류 번호 (파이썬은 '오류 13'만 알려 줌)
        try:
            d = self.out_dir()
            root = os.path.dirname(d)
            if not os.path.isdir(root):
                raise StoreError(f"일계표 폴더에 연결할 수 없습니다: {root}", "disconnected")
            os.makedirs(os.path.join(d, "백업"), exist_ok=True)
            years = {int(t["월"][:4]) for t in st["txns"]} or {datetime.now().year}
            years |= {y for y, _ in self.year_files()}
            for p in glob.glob(os.path.join(d, ".저장중_*")) + glob.glob(os.path.join(d, "*_저장중*")):  # 못 지운 임시 파일 정리
                if time.time() - os.path.getmtime(p) > 600:
                    _remove_quiet(p)
            for y in sorted(years):
                path = os.path.join(d, f"개인월간표_{y}.xlsx")
                try:
                    self._write_year(y, path, st)
                except SaveBlocked as e:
                    log.warning("엑셀 저장 못함 %s: %s (%r)", path, e.step, e.err)
                    if e.excel:
                        locked.append(os.path.basename(path))
                    else:
                        busy.append(f"{os.path.basename(path)}({e.step})")
                        if real is None and WP.IS_WIN:
                            try:
                                real = WP.create_probe(d, "save")
                            except Exception:
                                real = {}
                except StoreError as e:
                    errors.append(str(e))
        except StoreError as e:
            errors.append(str(e))
        except OSError as e:
            errors.append(f"폴더에 쓸 수 없습니다: {e}")
        if locked or busy or errors:
            parts = []
            if locked:
                parts.append("엑셀에서 열려 있어 저장하지 못한 파일: " + ", ".join(locked) + " — 엑셀을 닫으면 자동으로 저장됩니다.")
            if busy:
                code = f" [윈도우 오류 {real['code']}: {real['msg']}]" if real and not real.get("ok") else ""
                parts.append("일계표 폴더에 엑셀을 쓰지 못했습니다(윈도우가 막음): " + ", ".join(busy) + code
                             + " — 원인 찾기를 자동으로 하고 바탕화면에 '가계부_저장원인.txt'를 만듭니다([설정 → 저장 시험]으로 바로 볼 수 있음).")
            parts += errors
            local = self._write_local(st) if (busy or errors) and not locked else ""
            if local:
                parts.append(f"그동안 엑셀은 이 PC에 보관했습니다: {local} ([설정 → 이 PC에서 엑셀 열기]로 볼 수 있음)")
            reason = " ".join(parts)
            if busy and not locked:
                self._blocked_at = time.time()
            self._save_pending(reason)
            return dict(saved=False, reason=reason, locked=locked, busy=busy)
        self._blocked_at = 0.0
        if os.path.exists(self.pending_path()):
            os.remove(self.pending_path())
        shutil.rmtree(self.local_dir(), ignore_errors=True)   # 일계표 폴더에 저장됐으면 이 PC 보관본은 지움
        self.pending_reason = ""
        self.last_saved = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return dict(saved=True, reason="", locked=[])

    def _write_year(self, year, path, st):
        d = os.path.dirname(path)
        if excel_open(path):
            raise SaveBlocked("엑셀에서 열려 있음", excel=True)
        wb = R.build_workbook(year, st["txns"], st["starts"], st["dictionary"], st["files"], st["leaks"], st["subs"], st["settings"],
                              st.get("matches"))
        buf = io.BytesIO()
        wb.save(buf)
        data = buf.getvalue()
        # 만든 엑셀을 (메모리에서) 다시 열어 거래 수 검사 — 깨진 파일로 바꿔치기 방지
        try:
            chk = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
            n = chk[R.LEDGER].max_row - 1
            chk.close()
        except Exception as e:
            raise StoreError(f"저장 검사 실패({e.__class__.__name__}) — 원래 파일은 그대로입니다")
        expect = sum(1 for t in st["txns"] if int(t["월"][:4]) == year)
        if n != expect and not (expect == 0 and n <= 1):
            raise StoreError(f"저장 검사 실패(거래 {n}건, 예상 {expect}건) — 원래 파일은 그대로입니다")
        if os.path.exists(path):
            bdir = os.path.join(d, "백업")
            bk = os.path.join(bdir, f"개인월간표_{year}_{datetime.now():%Y%m%d_%H%M%S_%f}.xlsx")
            retry(lambda: shutil.copyfile(path, bk), "백업 만들기")
            olds = sorted(glob.glob(os.path.join(bdir, f"개인월간표_{year}_*.xlsx")), key=os.path.getmtime)
            for o in olds[:-KEEP_BACKUPS]:
                _remove_quiet(o)
        write_file_safely(path, data)

    @staticmethod
    def local_dir():
        return os.path.join(config.data_dir(), "엑셀_이PC보관")

    def _write_local(self, st):
        """일계표 폴더에 못 쓸 때, 같은 엑셀을 이 PC(data 폴더)에 만들어 둠 — 보기용. 데이터 원본은 대기중.json"""
        try:
            d = self.local_dir()
            os.makedirs(d, exist_ok=True)
            years = {int(t["월"][:4]) for t in st["txns"]} or {datetime.now().year}
            for y in sorted(years):
                wb = R.build_workbook(y, st["txns"], st["starts"], st["dictionary"], st["files"], st["leaks"], st["subs"],
                                      st["settings"], st.get("matches"))
                p = os.path.join(d, f"개인월간표_{y}.xlsx")
                if excel_open(p):
                    continue
                wb.save(p)
            return d
        except Exception as e:  # 보관본은 덤 — 실패해도 데이터는 대기중.json 에 있음
            log.warning("이 PC 보관 엑셀 만들기 실패: %s", e)
            return ""

    def _save_pending(self, reason):
        p = self.pending_path()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(reason=reason, at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                           txns=[self._to_json(t) for t in self._raw], dictionary=self._dict, files=self._files),
                      f, ensure_ascii=False)
        os.replace(tmp, p)
        self.pending_reason = reason

    def _try_flush(self):
        r = self._write(self._state)
        self._sig = self._signature()
        return r

    def flush(self):
        with self.lock:
            self._load()
            if self._state is None:
                self._state = self._compute(self._raw, self._dict, self._files)
            if os.path.exists(self.pending_path()):
                return self._try_flush()
            return dict(saved=True, reason="", locked=[])

    def rebuild(self):
        """설정을 바꿨을 때 등 — 엑셀 전체를 다시 만든다"""
        with self.lock:
            self._load()
            return self._commit(list(self._raw), list(self._dict), list(self._files))

    # ───────── 작업 ─────────
    def import_file(self, name, content, password=None, source="자동"):
        """은행·카드 파일 1개 가져오기. 반환 dict(dup|rows,new,source,period)"""
        with self.lock:
            self._load()
            sig = f"{name}|{len(content)}|{hashlib.sha1(content).hexdigest()[:10]}"
            same_file = any(f.get("서명") == sig for f in self._files)
            if same_file and not self._needs_biz():
                return dict(dup=True)
            src, txns = P.parse_file(content, name, password, source)
            if source.endswith("페이") or source in ("온누리상품권",):
                # 페이 사용내역 파일: 충전 줄은 통장 쪽에 이미 있으므로 빼고, 나머지는 그 페이의 사용 건
                src = source
                txns = [dict(t, 출처=source, 거래구분="페이사용") for t in txns
                        if not (t["입금"] > 0 and re.search(r"충전|입금", t["내용"] + t.get("거래구분", "")))]
                if not txns:
                    raise P.NotBankFile("사용내역 줄을 찾지 못했습니다")
            now = datetime.now().strftime("%Y-%m-%d %H:%M")
            # 같은 거래는 한 번만: 이미 있는 것과 (출처·날짜·금액·내용)이 같으면 건너뜀.
            # 같은 날 같은 곳에서 같은 금액을 두 번 쓴 경우는 '이 파일 안의 개수'와 '이미 있는 개수'를 비교해서 모자란 만큼만 넣음.
            kept, ids = defaultdict(int), defaultdict(int)
            for t in self._raw:
                kept[dup_key(t)] += 1
                ids[base_key(t)] += 1
            in_file = defaultdict(int)
            raw = list(self._raw)
            no_biz = defaultdict(list)  # 업종(기관) 칸이 빈 기존 거래 — 업종이 있는 파일을 다시 넣으면 채움
            for i, t in enumerate(raw):
                if not t.get("기관"):
                    no_biz[dup_key(t)].append(i)
            new = filled = 0
            for t in txns:
                k = dup_key(t)
                in_file[k] += 1
                if in_file[k] <= kept[k] and t.get("기관") and no_biz.get(k):
                    i = no_biz[k].pop(0)
                    raw[i] = dict(raw[i], 기관=t["기관"])
                    filled += 1
                if in_file[k] > kept[k] and not same_file:
                    kept[k] += 1
                    b = base_key(t)
                    ids[b] += 1
                    t.update(ID=make_id(b, ids[b]), 지정구분="", 지정계정="", 확인상태="", 내메모="", 원본파일=name, 가져온시각=now)
                    raw.append(t)
                    new += 1
            if same_file:  # 같은 파일을 다시 넣음 — 새 거래는 없고, 빠진 업종만 채움
                if not filled:
                    return dict(dup=True)
                res = self._commit(raw, list(self._dict), list(self._files))
                return dict(dup=True, filled=filled, **res)
            dates = [t["일시"] for t in txns]
            files = list(self._files) + [dict(서명=sig, 파일=name, 출처=src, 거래=len(txns), 신규=new,
                                              기간=f"{min(dates):%Y.%m.%d} ~ {max(dates):%Y.%m.%d}", 가져온시각=now)]
            res = self._commit(raw, list(self._dict), files)
            return dict(dup=False, rows=len(txns), new=new, filled=filled, source=src, period=files[-1]["기간"], **res)

    def _needs_biz(self):
        """업종 칸이 빈 카드 거래가 있는지 (예전 버전으로 넣은 카드 파일)"""
        return any(not t.get("기관") and C.is_card_txn(t) for t in self._raw)

    def _manual_txn(self, raw, dt, desc, amount, direction, gu="", acct="", memo="", source=""):
        """직접 입력 한 건. source = '' (현금 등) 또는 페이 이름(예: 쿠팡페이 → 그 페이의 사용내역)"""
        pay = bool(source) and source not in ("수기", "현금")
        t = dict(일시=dt, 출처=source if pay else "수기", 거래구분="페이사용" if pay else "직접입력", 내용=P.clean(desc), 기관="",
                 메모="", 출금=amount if direction == "출금" else 0, 입금=amount if direction == "입금" else 0, 잔액=None,
                 지정구분=gu, 지정계정=acct, 확인상태="", 내메모=memo,
                 원본파일=f"{source} 사용내역 입력" if pay else "화면에서 직접 입력",
                 가져온시각=datetime.now().strftime("%Y-%m-%d %H:%M"))
        k = t["출처"] + "|" + base_key(t)
        n = 1 + sum(1 for x in raw if x["ID"].startswith("M" + make_id(k, 1)[:12]))
        t["ID"] = "M" + make_id(k, n)
        return t

    def add_manual(self, dt, desc, amount, direction, gu="", acct="", memo="", source=""):
        """현금 등 직접 입력"""
        with self.lock:
            self._load()
            t = self._manual_txn(self._raw, dt, desc, amount, direction, gu, acct, memo, source)
            return self._commit(self._raw + [t], list(self._dict), list(self._files))

    def add_many(self, rows, source):
        """페이 사용내역 여러 건 (붙여넣기). rows: [{일시, 내용, 금액(취소는 음수), 계정?}]"""
        with self.lock:
            self._load()
            raw = list(self._raw)
            have = {(x["출처"], base_key(x)) for x in raw}
            added = skipped = 0
            for r in rows:
                amt = int(r["금액"])
                t = self._manual_txn(raw, r["일시"], r["내용"], abs(amt), "출금" if amt > 0 else "입금",
                                     "지출" if r.get("계정") else "", r.get("계정") or "", "", source)
                if (t["출처"], base_key(t)) in have:  # 이미 넣은 것 (같은 내용을 두 번 붙여넣음)
                    skipped += 1
                    continue
                raw.append(t)
                added += 1
            res = self._commit(raw, list(self._dict), list(self._files))
            return dict(added=added, skipped=skipped, **res)

    def delete_txns(self, ids):
        with self.lock:
            self._load()
            ids = set(ids)
            raw = [t for t in self._raw if t["ID"] not in ids]
            return self._commit(raw, list(self._dict), list(self._files))

    def set_account(self, ids, gu, acct, scope="all", memo=None):
        """계정 정하기. scope='one' → 그 거래만(거래원장 지정 칸), 'all' → 계정사전에 '정확' 항목 추가(같은 이름 모두)"""
        if gu not in C.GU_ALL:
            raise ValueError("구분이 올바르지 않습니다")
        with self.lock:
            self._load()
            ids = set(ids)
            raw = [dict(t) for t in self._raw]
            dic = [dict(e) for e in self._dict]
            targets = [t for t in raw if t["ID"] in ids]
            if not targets:
                raise ValueError("거래를 찾지 못했습니다")
            today = datetime.now().strftime("%Y-%m-%d %H:%M")
            for t in targets:
                if memo is not None:
                    t["내메모"] = memo
                if scope == "one":
                    t["지정구분"], t["지정계정"] = gu, acct
                else:
                    t["지정구분"], t["지정계정"] = "", ""
            if scope != "one":
                for t in targets:
                    card = C.is_card_txn(t)
                    src = "카드" if card else t["출처"]
                    direction = "출금" if t["출금"] > 0 else "입금"
                    if card:
                        direction = "전체"  # 카드 취소도 같은 계정
                    key = C.norm_name(t["내용"])
                    dic = [e for e in dic if not (e.get("일치") == "정확" and C.norm_name(e.get("키워드")) == key
                                                  and e.get("출처") == src and e.get("방향") in (direction, "전체"))]
                    dic.insert(0, dict(키워드=t["내용"], 일치="정확", 출처=src, 방향=direction, 구분=gu, 계정=acct,
                                       등록방법="화면에서 지정", 등록일=today, 사용횟수=0, 메모=""))
            return self._commit(raw, dic, list(self._files))

    def set_status(self, ids, status):
        with self.lock:
            self._load()
            ids = set(ids)
            raw = [dict(t, 확인상태=status) if t["ID"] in ids else t for t in self._raw]
            return self._commit(raw, list(self._dict), list(self._files))

    def dict_save(self, entries):
        """계정사전 전체 바꾸기 (화면 편집)"""
        clean = []
        for e in entries:
            gu = (e.get("구분") or "").strip()
            if gu not in C.GU_ALL:
                raise ValueError(f"구분이 올바르지 않습니다: {gu}")
            kw = (e.get("키워드") or "").strip()
            if not kw and e.get("출처") != "카드":
                raise ValueError("키워드를 넣어 주세요")
            clean.append(dict(키워드=kw, 일치=e.get("일치") if e.get("일치") in ("포함", "정확") else "포함",
                              출처=(e.get("출처") or "전체").strip(), 방향=e.get("방향") if e.get("방향") in ("전체", "입금", "출금") else "전체",
                              구분=gu, 계정=(e.get("계정") or "").strip(), 등록방법=e.get("등록방법") or "직접입력",
                              등록일=e.get("등록일") or datetime.now().strftime("%Y-%m-%d %H:%M"),
                              사용횟수=int(e.get("사용횟수") or 0), 메모=(e.get("메모") or "").strip()))
        with self.lock:
            self._load()
            return self._commit(list(self._raw), clean, list(self._files))

    def migrate_old(self, store_json=None, rules_csv=None):
        """이전 가계부 프로그램(거래저장소.json, 분류규칙.csv) 가져오기"""
        import csv
        import io
        with self.lock:
            self._load()
            raw, dic, files = list(self._raw), [dict(e) for e in self._dict], list(self._files)
            added = rules = 0
            if rules_csv:
                text = rules_csv.decode("utf-8-sig") if isinstance(rules_csv, bytes) else rules_csv
                rename = {"소비": C.GU_SPEND}
                acct_map = {"고정비-보험료": "보험료", "고정비-통신비": "통신비", "고정비-공과금": "공과금", "고정비-관리비": "관리비"}
                have = {(e.get("키워드"), e.get("출처"), e.get("방향")) for e in dic}
                newrules = []
                for r in csv.DictReader(io.StringIO(text)):
                    gu = rename.get((r.get("구분") or "").strip(), (r.get("구분") or "").strip())
                    if gu not in C.GU_ALL:
                        continue
                    src = (r.get("출처") or "전체").strip()
                    src = "계좌" if src == "전체" else src
                    kw = (r.get("키워드") or "").strip()
                    if not kw:
                        continue  # 이전 '카드 나머지 전부 식비·기타' 규칙은 가져오지 않음 (모르는 가맹점을 드러내기 위해)
                    key = (kw, src, (r.get("방향") or "전체").strip())
                    if key in have:
                        continue
                    acct = (r.get("분류") or "").strip()
                    newrules.append(dict(키워드=kw, 일치="포함", 출처=src, 방향=key[2], 구분=gu, 계정=acct_map.get(acct, acct),
                                         등록방법="이전 프로그램", 등록일=datetime.now().strftime("%Y-%m-%d %H:%M"), 사용횟수=0, 메모=""))
                    have.add(key)
                    rules += 1
                # 이전 규칙은 기본 규칙보다 앞에 (본인 설정이므로)
                first_default = next((i for i, e in enumerate(dic) if e.get("등록방법") == "기본규칙"), len(dic))
                dic = dic[:first_default] + newrules + dic[first_default:]
            if store_json:
                data = json.loads(store_json.decode("utf-8") if isinstance(store_json, bytes) else store_json)
                kept = defaultdict(int)
                for t in raw:
                    kept[base_key(t)] += 1
                in_file = defaultdict(int)
                now = datetime.now().strftime("%Y-%m-%d %H:%M")
                for d in data.get("txns", []):
                    try:
                        t = P.txn(d["출처"], datetime.fromisoformat(d["일시"]), d.get("내용"), P.num(d.get("출금")),
                                  P.num(d.get("입금")), d.get("거래구분"), d.get("기관"), d.get("메모"),
                                  None if d.get("잔액") is None else P.num(d.get("잔액")))
                    except (KeyError, ValueError, TypeError):
                        continue
                    k = base_key(t)
                    in_file[k] += 1
                    if in_file[k] > kept[k]:
                        kept[k] += 1
                        t.update(ID=make_id(k, kept[k]), 지정구분="", 지정계정="", 확인상태="", 내메모="",
                                 원본파일="이전 가계부 프로그램", 가져온시각=now)
                        raw.append(t)
                        added += 1
                for sig, f in (data.get("files") or {}).items():
                    files.append(dict(서명="이전|" + sig, 파일=f.get("파일", ""), 출처=f.get("출처", ""), 거래=f.get("거래", 0),
                                      신규=f.get("신규", 0), 기간=f.get("기간", ""), 가져온시각=f.get("가져온시각", "")))
                seen, uf = set(), []
                for f in files:
                    if f["서명"] not in seen:
                        seen.add(f["서명"])
                        uf.append(f)
                files = uf
            res = self._commit(raw, dic, files)
            return dict(added=added, rules=rules, **res)

    def restore_backup(self, name):
        with self.lock:
            d = self.out_dir()
            src = os.path.join(d, "백업", os.path.basename(name))
            m = re.match(r"^개인월간표_(\d{4})_", os.path.basename(name))
            if not m or not os.path.exists(src):
                raise ValueError("백업 파일을 찾지 못했습니다")
            openpyxl.load_workbook(src, read_only=True).close()  # 열리는지 확인
            dst = os.path.join(d, f"개인월간표_{m[1]}.xlsx")
            if os.path.exists(dst):
                shutil.copy2(dst, os.path.join(d, "백업", f"복구전_{os.path.basename(dst)[:-5]}_{datetime.now():%Y%m%d_%H%M%S}.xlsx"))
            shutil.copy2(src, dst)
            self._raw = None
            return True

    def discard_pending(self):
        with self.lock:
            if os.path.exists(self.pending_path()):
                os.remove(self.pending_path())
            self._raw = None
            self.pending_reason = ""
