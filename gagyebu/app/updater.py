# -*- coding: utf-8 -*-
"""화면에서 업데이트 — zip 을 받아 다시 설치하지 않아도 되게.

 - 새 버전 확인: GitHub 저장소의 VERSION 파일과 지금 버전 비교
 - 업데이트: 저장소 zip 을 받아 'app' 폴더(프로그램 코드)와 VERSION 만 바꿈.
   data 폴더(설정·비밀번호·거래·엑셀 보관본)와 python 폴더는 건드리지 않음.
 - 인터넷이 막힌 PC: 설치 zip(개인가계부_설치_vX.zip)을 화면에 끌어다 놓아도 같은 방식으로 업데이트
 - 바꾸기 전에 지금 app 폴더를 '_업데이트전' 폴더에 보관 → 새 코드에 문법 오류가 있으면 바꾸지 않음
 - 바꾼 뒤 프로그램을 스스로 다시 켬
"""
import io
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile

import config

REPO = "yesijhkim/gith"
BRANCH = "claude/epic-archimedes-rlwmdg"
SUB = "gagyebu"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{SUB}/VERSION"   # 5분 캐시
API_URL = f"https://api.github.com/repos/{REPO}/contents/{SUB}/VERSION?ref={BRANCH}"  # 캐시 없음(시간당 60번)
ZIP_URL = f"https://codeload.github.com/{REPO}/zip/refs/heads/{BRANCH}"
KEEP_BACKUPS = 3


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "0")))


def _get(url, timeout):
    h = {"User-Agent": "gagyebu-updater", "Cache-Control": "no-cache"}
    if url.startswith("https://api.github.com/"):
        h["Accept"] = "application/vnd.github.raw"
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check(fetch=_get):
    cur = config.version()
    try:
        try:
            latest = fetch(API_URL, 8).decode("utf-8").strip()   # 방금 올린 버전도 바로 보임
        except Exception:
            latest = fetch(VERSION_URL, 8).decode("utf-8").strip()
        if not re.fullmatch(r"\d+(\.\d+)*", latest):
            raise ValueError(f"버전 글자가 이상합니다: {latest[:30]}")
    except Exception as e:
        return dict(current=cur, latest="", available=False,
                    error=f"새 버전을 확인하지 못했습니다(인터넷·회사 방화벽): {e} — 설치 zip 파일을 아래에 넣어 업데이트할 수 있습니다")
    return dict(current=cur, latest=latest, available=vtuple(latest) > vtuple(cur), error="")


def _find_prefix(names):
    """zip 안에서 app 폴더 위치 찾기 — 저장소 zip(…/gagyebu/app/) 또는 설치 zip(…/program/app/)"""
    for n in names:
        if n.endswith("/app/server.py") and "/tests/" not in n:
            pre = n[: -len("app/server.py")]
            if pre + "VERSION" in names:
                return pre
    return None


def apply_zip(data, root=None):
    """zip 바이트로 app 폴더 바꾸기. 반환 dict(old, new). 문제가 있으면 ValueError (아무것도 안 바뀜)"""
    root = root or config.ROOT_DIR
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("zip 파일이 아닙니다")
    names = zf.namelist()
    pre = _find_prefix(names)
    if pre is None:
        raise ValueError("가계부 업데이트 파일이 아닙니다 (app/server.py 와 VERSION 을 찾지 못함)")
    new_ver = zf.read(pre + "VERSION").decode("utf-8").strip()
    old_ver = config.version()
    files = {n[len(pre) + 4:]: n for n in names if n.startswith(pre + "app/") and not n.endswith("/") and "__pycache__" not in n}
    # 새 코드 검사: 파이썬 문법 오류가 하나라도 있으면 바꾸지 않음
    for rel, n in files.items():
        if rel.endswith(".py"):
            try:
                compile(zf.read(n).decode("utf-8"), rel, "exec")
            except (SyntaxError, UnicodeDecodeError) as e:
                raise ValueError(f"새 버전 코드에 오류가 있어 업데이트하지 않았습니다: {rel}: {e}")
    for need in ("server.py", "store.py", "web/index.html", "web/app.js"):
        if need not in files:
            raise ValueError(f"업데이트 파일에 {need} 가 없습니다")
    app = os.path.join(root, "app")
    new = os.path.join(root, "_업데이트_새것")
    shutil.rmtree(new, ignore_errors=True)
    for rel, n in files.items():
        dst = os.path.join(new, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(zf.read(n))
    # 지금 것 보관
    bdir = os.path.join(root, "_업데이트전")
    os.makedirs(bdir, exist_ok=True)
    keep = os.path.join(bdir, f"app_{old_ver}")
    shutil.rmtree(keep, ignore_errors=True)
    shutil.copytree(app, keep, ignore=shutil.ignore_patterns("__pycache__"))
    olds = sorted((d for d in os.listdir(bdir) if d.startswith("app_")), key=lambda d: vtuple(d))
    for d in olds[:-KEEP_BACKUPS]:
        shutil.rmtree(os.path.join(bdir, d), ignore_errors=True)
    # 바꾸기: 폴더 이름 바꾸기 → 안 되면(윈도우가 잡고 있음) 파일 덮어쓰기
    try:
        tmp = os.path.join(root, "_업데이트_지울것")
        shutil.rmtree(tmp, ignore_errors=True)
        os.replace(app, tmp)
        os.replace(new, app)
        shutil.rmtree(tmp, ignore_errors=True)
    except OSError:
        if not os.path.isdir(app):
            os.replace(tmp, app)
        shutil.copytree(new, app, dirs_exist_ok=True)
        shutil.rmtree(new, ignore_errors=True)
    with open(os.path.join(root, "VERSION"), "w", encoding="utf-8") as f:
        f.write(new_ver + "\n")
    return dict(old=old_ver, new=new_ver)


def update_from_github(fetch=_get, root=None):
    data = fetch(ZIP_URL, 60)
    return apply_zip(data, root)


def restart_soon(server=None, delay=1.0):
    """새 프로그램을 띄우고(이전 것이 끝나길 기다렸다 시작) 지금 것은 끝냄"""
    script = os.path.join(config.APP_DIR, "server.py")
    args = [sys.executable, script, "--restart", "--no-browser"]
    kw = dict(cwd=config.ROOT_DIR, close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED | NEW_PROCESS_GROUP | NO_WINDOW
    else:
        kw["start_new_session"] = True
    subprocess.Popen(args, **kw)

    def bye():
        try:
            if server is not None:
                server.server_close()
        finally:
            os._exit(0)
    threading.Timer(delay, bye).start()
