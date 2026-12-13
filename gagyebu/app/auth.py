# -*- coding: utf-8 -*-
"""보안: 접속 주소 제한(IP) → 비밀번호 → 휴대폰 OTP 6자리(2차 인증).

 - 접속 주소: 설정 allowed_ips. 'auto' = 이 PC와 같은 망(앞 세 자리)의 100~199번 주소.
   예) 이 PC가 192.168.0.23 이면 192.168.0.100 ~ 192.168.0.199 허용. 127.0.0.1(이 PC 자신)은 항상 허용.
 - 비밀번호: PBKDF2 해시만 저장 (원문 저장 안 함)
 - OTP: 구글 OTP·마이크로소프트 Authenticator 등 휴대폰 OTP 앱 (RFC 6238, 30초, 6자리)
 - 5번 틀리면 그 주소는 10분 잠금, 전체 20번 틀리면 15분 잠금
 - 처음 설정(비밀번호·OTP 등록)은 이 PC에서만 할 수 있다 (같은 망의 다른 사람이 먼저 설정하는 것 방지)
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import struct
import threading
import time

import config

COOKIE = "gagyebu_s"
_sessions = {}          # sha256(token) -> 만료시각  (data/sessions.json 에도 보관 → 다시 설치·재부팅해도 로그인 유지)
_sessions_loaded = [None]   # 어느 data 폴더에서 읽었는지
_fails = {}             # ip -> [횟수, 처음 틀린 시각]
_global = [0, 0.0]
_used_codes = {}        # 같은 OTP 재사용 방지: code -> 만료
_lock = threading.Lock()
_pending_secret = {}    # 설정 중인 OTP 비밀키


# ───────────────────────── 접속 주소 ─────────────────────────
def local_ipv4s():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # 실제로 보내지 않음 — 기본 네트워크 주소 확인용
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def expand_rules(rules):
    """설정 문자열 → (설명, 검사함수) 목록"""
    out = []
    for r in rules or []:
        r = str(r).strip()
        if not r:
            continue
        if r == "auto":
            for ip in local_ipv4s():
                a, b, c, _ = ip.split(".")
                lo, hi = f"{a}.{b}.{c}.100", f"{a}.{b}.{c}.199"
                out.append((f"{lo} ~ {hi} (자동: 이 PC {ip}와 같은 망)", _range(lo, hi)))
                out.append((f"{ip} (이 PC)", _range(ip, ip)))
            continue
        try:
            if "-" in r:
                lo, hi = [x.strip() for x in r.split("-", 1)]
                if "." not in hi:  # 192.168.0.100-199
                    hi = lo.rsplit(".", 1)[0] + "." + hi
                out.append((f"{lo} ~ {hi}", _range(lo, hi)))
            elif "/" in r:
                net = ipaddress.ip_network(r, strict=False)
                out.append((str(net), lambda ip, net=net: ip in net))
            else:
                out.append((r, _range(r, r)))
        except ValueError:
            continue
    return out


def _range(lo, hi):
    a, b = ipaddress.ip_address(lo), ipaddress.ip_address(hi)
    return lambda ip: a <= ip <= b if ip.version == a.version else False


def ip_allowed(ip_str, settings=None):
    settings = settings or config.load()
    try:
        ip = ipaddress.ip_address(ip_str.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return True
    if not settings.get("login_enabled"):
        return False   # 시험 기간(로그인 꺼짐): 비밀번호 없이 열리므로 이 PC에서만
    return any(f(ip) for _, f in expand_rules(settings.get("allowed_ips")))


def is_local(ip_str):
    try:
        ip = ipaddress.ip_address(ip_str.split("%")[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return ip.is_loopback
    except ValueError:
        return False


# ───────────────────────── OTP (RFC 6238) ─────────────────────────
def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp(secret, t=None, step=30, digits=6):
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    counter = int((time.time() if t is None else t) // step)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    code = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return f"{code:0{digits}d}"


def verify_totp(secret, code, window=1, now=None):
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != 6 or not secret:
        return False
    now = time.time() if now is None else now
    return any(hmac.compare_digest(totp(secret, now + i * 30), code) for i in range(-window, window + 1))


def otp_uri(secret, label="개인가계부"):
    from urllib.parse import quote
    return f"otpauth://totp/{quote('개인가계부')}:{quote(label)}?secret={secret}&issuer={quote('개인가계부')}&digits=6&period=30"


def qr_svg(text):
    try:
        import io
        import segno
        buf = io.BytesIO()
        segno.make(text, error="m").save(buf, kind="svg", scale=5, border=2, dark="#111", light="#fff")
        return buf.getvalue().decode()
    except Exception:
        return ""


# ───────────────────────── 비밀번호 ─────────────────────────
def _hash(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 300_000).hex()


def is_setup():
    a = config.load().get("auth") or {}
    return bool(a.get("hash") and a.get("totp"))


def setup_begin():
    sec = new_secret()
    _pending_secret["s"] = (sec, time.time() + 3600)
    return dict(secret=sec, uri=otp_uri(sec), qr=qr_svg(otp_uri(sec)))


def setup_finish(password, password2, code):
    if is_setup():
        raise PermissionError("이미 설정되어 있습니다. 바꾸려면 [설정]에서 하거나 이 PC에서 '비밀번호 초기화'를 실행하세요.")
    if len(password or "") < 8:
        raise ValueError("비밀번호는 8자 이상으로 해 주세요.")
    if password != password2:
        raise ValueError("비밀번호 확인이 다릅니다.")
    sec, exp = _pending_secret.get("s", (None, 0))
    if not sec or exp < time.time():
        raise ValueError("OTP 등록 시간이 지났습니다. 화면을 새로 고쳐 다시 등록해 주세요.")
    if not verify_totp(sec, code, window=2):
        raise ValueError("OTP 6자리가 맞지 않습니다. 휴대폰 OTP 앱에 지금 보이는 숫자를 넣고 바로 [설정 마치기]를 누르세요. "
                         "(숫자는 30초마다 바뀝니다. 화면을 새로 고쳤다면 QR이 바뀌었으니 앱에서 다시 찍어야 합니다)")
    salt = secrets.token_hex(16)
    s = config.load()
    s["auth"] = dict(salt=salt, hash=_hash(password, salt), totp=sec, created=time.strftime("%Y-%m-%d %H:%M"))
    config.save(s)
    _pending_secret.pop("s", None)


def start_session(code=""):
    """방금 비밀번호와 OTP를 확인한 경우(처음 설정 직후) 바로 로그인 상태로"""
    now = time.time()
    with _lock:
        digits = "".join(ch for ch in str(code or "") if ch.isdigit())
        if digits:
            _used_codes[digits] = now + 90
        tok = secrets.token_urlsafe(32)
        _put_session(tok, now + float(config.load().get("session_hours") or 12) * 3600)
        return tok


def change_password(old, new, new2, code):
    a = config.load().get("auth") or {}
    if not hmac.compare_digest(a.get("hash", ""), _hash(old or "", a.get("salt", "00"))):
        raise PermissionError("지금 비밀번호가 맞지 않습니다.")
    if not verify_totp(a.get("totp"), code):
        raise PermissionError("OTP가 맞지 않습니다.")
    if len(new or "") < 8 or new != new2:
        raise ValueError("새 비밀번호는 8자 이상, 확인과 같아야 합니다.")
    salt = secrets.token_hex(16)
    s = config.load()
    s["auth"].update(salt=salt, hash=_hash(new, salt))
    config.save(s)
    logout_all()


def reset_auth():
    s = config.load()
    s["auth"] = {}
    config.save(s)
    logout_all()


def login(password, code, ip):
    now = time.time()
    with _lock:
        n, first = _fails.get(ip, [0, now])
        if now - first > 600:
            n, first = 0, now
        if n >= 5:
            raise PermissionError(f"여러 번 틀려서 {int((600 - (now - first)) / 60) + 1}분 동안 로그인할 수 없습니다.")
        if _global[0] >= 20 and now - _global[1] < 900:
            raise PermissionError("로그인 실패가 너무 많아 15분 동안 잠겼습니다.")
        if now - _global[1] >= 900:
            _global[0], _global[1] = 0, now
    a = config.load().get("auth") or {}
    ok_pw = bool(a.get("hash")) and hmac.compare_digest(a["hash"], _hash(password or "", a.get("salt", "00")))
    code_digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    ok_otp = ok_pw and verify_totp(a.get("totp"), code_digits)
    with _lock:
        if ok_otp and _used_codes.get(code_digits, 0) > now:
            ok_otp = False  # 같은 숫자 다시 쓰기 막기
        if not ok_otp:
            _fails[ip] = [n + 1, first]
            _global[0] += 1
            left = 5 - (n + 1)
            raise PermissionError("비밀번호 또는 OTP가 맞지 않습니다." +
                                  (f" ({left}번 더 틀리면 10분 잠금)" if left > 0 else " 10분 동안 잠깁니다."))
        _fails.pop(ip, None)
        _used_codes[code_digits] = now + 90
        for c, e in list(_used_codes.items()):
            if e < now:
                _used_codes.pop(c, None)
        tok = secrets.token_urlsafe(32)
        hours = float(config.load().get("session_hours") or 12)
        _put_session(tok, now + hours * 3600)
        return tok


def logout(tok):
    _ensure_sessions()
    _sessions.pop(_skey(tok), None)
    _save_sessions()


def logout_all():
    _ensure_sessions()
    _sessions.clear()
    _save_sessions()


def _skey(tok):
    return hashlib.sha256(str(tok or "").encode()).hexdigest()


def _spath():
    return os.path.join(config.data_dir(), "sessions.json")


def _ensure_sessions():
    """처음 한 번 파일에서 읽기 (토큰 자체가 아니라 해시만 저장)"""
    if _sessions_loaded[0] == config.data_dir():
        return
    _sessions.clear()
    try:
        with open(_spath(), encoding="utf-8") as f:
            now = time.time()
            _sessions.update({k: v for k, v in json.load(f).items() if v > now})
    except (OSError, ValueError):
        pass
    _sessions_loaded[0] = config.data_dir()


def _save_sessions():
    try:
        now = time.time()
        tmp = _spath() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in _sessions.items() if v > now}, f)
        os.replace(tmp, _spath())
    except OSError:
        pass


def _put_session(tok, exp):
    _ensure_sessions()
    _sessions[_skey(tok)] = exp
    _save_sessions()


def login_enabled():
    """로그인(비밀번호+OTP)을 쓰는지. 시험 기간에는 꺼 둠 → 설정 화면에서 켬"""
    return bool(config.load().get("login_enabled"))


def session_token(cookie_header):
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return None


def check(cookie_header):
    tok = session_token(cookie_header)
    if not tok:
        return None
    _ensure_sessions()
    exp = _sessions.get(_skey(tok))
    if not exp or exp < time.time():
        if exp:
            _sessions.pop(_skey(tok), None)
            _save_sessions()
        return None
    return tok


def cookie(tok, max_age=None):
    hours = float(config.load().get("session_hours") or 12)
    age = int(hours * 3600) if max_age is None else max_age
    return f"{COOKIE}={tok}; HttpOnly; SameSite=Strict; Path=/; Max-Age={age}"
