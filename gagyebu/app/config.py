# -*- coding: utf-8 -*-
"""설정 (이 PC에만 저장 — 비밀번호 해시·OTP 비밀키·본인 이름·회사 이름은 저장소에 올라가지 않음)"""
import json
import os
import threading

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(APP_DIR)
VERSION_FILE = os.path.join(ROOT_DIR, "VERSION")
_lock = threading.Lock()

DEFAULTS = {
    "owner_name": "",                 # 본인 이름 (내 계좌끼리 이체·주식 계좌 이체 판별)
    "salary_keywords": [],            # 급여 입금에 찍히는 이름 (예: 회사 이름)
    "stock_keywords": [],             # 주식 계좌 이름 (기본 증권사 이름 외에 더)
    "own_account_keywords": [],       # 내 다른 계좌로 보내는 이체에 찍히는 글자
    "month_basis": "급여",            # 급여 | 달력
    "salary_day": 10,
    "salary_min": 1000000,            # 이보다 적은 회사 입금은 급여로 보지 않고 확인 목록으로
    "ledger_root": "",                # 일계표가 저장되는 폴더 → 그 안에 '개인 월간표' 폴더를 만든다
    "output_folder_name": "개인 월간표",
    "port": 8785,
    "bind": "0.0.0.0",
    "allowed_ips": ["127.0.0.1", "auto"],   # auto = 이 PC와 같은 망의 100~199번 주소
    "monthly_budget": 0,
    "session_hours": 12,
    "login_enabled": False,           # 시험 기간: 로그인(비밀번호+OTP) 끔 — 시험이 끝나면 [설정]에서 켬 (접속 주소 제한은 항상 켜짐)
    "kakao_rest_key": "",             # (선택) 카카오 지도 검색 키 — 모르는 가맹점 업종을 웹에서 찾을 때
    "auth": {},
}


def data_dir():
    d = os.environ.get("GAGYEBU_DATA") or os.path.join(ROOT_DIR, "data")
    os.makedirs(d, exist_ok=True)
    return d


def settings_path():
    return os.path.join(data_dir(), "settings.json")


def load():
    s = json.loads(json.dumps(DEFAULTS))
    p = settings_path()
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                s.update(json.load(f))
        except (ValueError, OSError):
            # 설정 파일이 깨졌으면 백업으로
            bak = p + ".bak"
            if os.path.exists(bak):
                with open(bak, encoding="utf-8") as f:
                    s.update(json.load(f))
    return s


def save(s):
    with _lock:
        p = settings_path()
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    json.load(f)
                import shutil
                shutil.copyfile(p, p + ".bak")
            except (ValueError, OSError):
                pass
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)


def update(**kw):
    s = load()
    s.update(kw)
    save(s)
    return s


def output_dir(s=None):
    s = s or load()
    root = (s.get("ledger_root") or "").strip()
    if not root:
        return ""
    return os.path.join(root, s.get("output_folder_name") or "개인 월간표")


def version():
    try:
        with open(VERSION_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "개발판"


def public_settings(s=None):
    """화면에 보여줄 설정 (비밀 정보 제외)"""
    s = s or load()
    out = {k: v for k, v in s.items() if k not in ("auth", "kakao_rest_key")}
    out["has_kakao_key"] = bool((s.get("kakao_rest_key") or "").strip())
    out["output_dir"] = output_dir(s)
    out["version"] = version()
    return out
