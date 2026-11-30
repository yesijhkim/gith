"""로그인 (표준 라이브러리만). 마진·원가가 보이는 화면이라 시놀로지에 올릴 때 반드시 필요.
- 계정: 공유폴더 data_dir/users.json (비밀번호는 PBKDF2 해시만 저장, 원문 저장 안 함)
- 첫 접속 때 계정이 하나도 없으면 '관리자 만들기' 화면이 나온다. 이후 관리자가 직원 계정을 추가한다.
- 로그인 유지: 서버 메모리의 세션(12시간). 서버를 다시 켜면 다시 로그인.
- 5번 틀리면 그 주소는 5분간 로그인 막음.
"""
import hashlib, hmac, json, os, secrets, threading, time
import core

SESSION_HOURS = 12
_sessions = {}            # token -> (user, role, 만료시각)
_fails = {}               # ip -> (횟수, 처음 틀린 시각)
_lock = threading.Lock()
COOKIE = "danga_s"


def _path():
    return core.data_path("users.json")


def _load():
    p = _path()
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _save(users):
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(users, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _path())


def _hash(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()


def has_users():
    return bool(_load())


def add_user(name, pw, role="staff"):
    name = (name or "").strip()
    if not name or len(pw or "") < 8:
        raise ValueError("이름을 넣고 비밀번호는 8자 이상으로 하세요.")
    if role not in ("admin", "staff"):
        raise ValueError("권한은 admin 또는 staff")
    with _lock:
        users = _load()
        salt = secrets.token_hex(16)
        users[name] = {"salt": salt, "hash": _hash(pw, salt), "role": role, "created": time.strftime("%Y-%m-%d %H:%M")}
        _save(users)


def list_users():
    return [{"name": k, "role": v["role"], "created": v.get("created", "")} for k, v in _load().items()]


def remove_user(name):
    with _lock:
        users = _load()
        if users.get(name, {}).get("role") == "admin" and sum(v["role"] == "admin" for v in users.values()) <= 1:
            raise ValueError("마지막 관리자는 지울 수 없습니다.")
        users.pop(name, None)
        _save(users)
    for t, s in list(_sessions.items()):
        if s[0] == name:
            _sessions.pop(t, None)


def login(name, pw, ip):
    now = time.time()
    n, first = _fails.get(ip, (0, now))
    if n >= 5 and now - first < 300:
        raise PermissionError("여러 번 틀려서 5분간 로그인할 수 없습니다.")
    u = _load().get((name or "").strip())
    if not u or not hmac.compare_digest(u["hash"], _hash(pw or "", u["salt"])):
        _fails[ip] = (n + 1 if now - first < 300 else 1, first if now - first < 300 else now)
        raise PermissionError("이름 또는 비밀번호가 맞지 않습니다.")
    _fails.pop(ip, None)
    tok = secrets.token_urlsafe(32)
    _sessions[tok] = (name.strip(), u["role"], now + SESSION_HOURS * 3600)
    return tok


def logout(tok):
    _sessions.pop(tok, None)


def who(cookie_header):
    """쿠키에서 로그인한 사람 (이름, 권한). 없으면 None."""
    tok = None
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            tok = v
    s = _sessions.get(tok) if tok else None
    if not s or s[2] < time.time():
        _sessions.pop(tok, None)
        return None
    return s[0], s[1], tok


def cookie(tok, secure=False):
    return f"{COOKIE}={tok}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_HOURS * 3600}" + ("; Secure" if secure else "")


LOGIN_PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>단가 프로그램 로그인</title><style>
:root{--bg:#f5f6f8;--card:#fff;--ink:#1c2230;--mut:#6b7385;--line:#dde1e8;--acc:#2f5bd6;--warn:#c2410c}
@media(prefers-color-scheme:dark){:root{--bg:#14171d;--card:#1d222b;--ink:#e6e9ef;--mut:#98a1b3;--line:#2e3542;--acc:#7a9bff;--warn:#fb923c}}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,"Malgun Gothic",sans-serif;display:grid;place-items:center;min-height:100vh}
form{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:22px;width:min(340px,calc(100vw - 32px));box-sizing:border-box}
h1{font-size:18px;margin:0 0 6px}p{color:var(--mut);font-size:13px;margin:0 0 14px}label{display:block;font-size:12px;color:var(--mut);margin:10px 0 2px}
input,button{font:inherit;width:100%;box-sizing:border-box;padding:9px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:inherit}
button{margin-top:16px;background:var(--acc);color:#fff;border:0;font-weight:600;cursor:pointer}#e{color:var(--warn);min-height:20px;font-size:13px;margin-top:8px}
</style></head><body><form id="f"><h1 id="t">단가 프로그램 로그인</h1><p id="d">이름과 비밀번호를 넣으세요.</p>
<label>이름</label><input id="n" autocomplete="username" required><label>비밀번호</label><input id="p" type="password" autocomplete="current-password" required>
<div id="p2w" hidden><label>비밀번호 확인</label><input id="p2" type="password" autocomplete="new-password"></div>
<button>들어가기</button><div id="e"></div></form><script>
const SETUP=__SETUP__,$=i=>document.getElementById(i);
if(SETUP){$('t').textContent='처음 설정: 관리자 만들기';$('d').textContent='아직 계정이 없습니다. 관리자 이름과 비밀번호(8자 이상)를 정하세요.';$('p2w').hidden=false;$('p').autocomplete='new-password'}
$('f').onsubmit=async ev=>{ev.preventDefault();if(SETUP&&$('p').value!==$('p2').value){$('e').textContent='비밀번호 확인이 다릅니다.';return}
 const r=await fetch(SETUP?'/api/setup':'/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:$('n').value,password:$('p').value})});
 const j=await r.json();if(j.error){$('e').textContent=j.error}else location.href='/'}
</script></body></html>"""


def login_page():
    return LOGIN_PAGE.replace("__SETUP__", "false" if has_users() else "true")
