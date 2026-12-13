# -*- coding: utf-8 -*-
"""윈도우 설치 파일(zip) 만들기 — 파이썬을 통째로 넣어서 회사 PC에 따로 설치할 것이 없게 한다.

사용: python tools/build_windows.py <출력폴더> [--py 3.14.11]
결과: <출력폴더>/개인가계부_설치_v<버전>.zip
  ├ 설치.bat / install.ps1 / 설치안내.txt
  └ program/  (app, python, VERSION, 비밀번호초기화.bat, 가계부끄기.bat, 제거.bat ...)
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PKGS = ["openpyxl", "xlrd", "msoffcrypto-tool", "segno"]

BATS = {
    "설치.bat": "@echo off\r\npowershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0install.ps1\"\r\npause\r\n",
    "program/비밀번호초기화.bat": "@echo off\r\nchcp 65001 >nul\r\n\"%~dp0python\\python.exe\" \"%~dp0app\\server.py\" --reset-auth\r\n"
                                  "powershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0stop.ps1\"\r\n"
                                  "start \"\" \"%~dp0python\\pythonw.exe\" \"%~dp0app\\server.py\"\r\npause\r\n",
    "program/가계부끄기.bat": "@echo off\r\npowershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0stop.ps1\"\r\npause\r\n",
    "program/가계부켜기.bat": "@echo off\r\nstart \"\" \"%~dp0python\\pythonw.exe\" \"%~dp0app\\server.py\"\r\n",
    "program/진단.bat": "@echo off\r\npowershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0diagnose.ps1\"\r\npause\r\n",
    "program/저장원인찾기.bat": "@echo off\r\nchcp 65001 >nul\r\n\"%~dp0python\\python.exe\" \"%~dp0app\\server.py\" --save-cause\r\npause\r\n",
    "저장원인찾기.bat": "@echo off\r\nchcp 65001 >nul\r\n\"%LOCALAPPDATA%\\Gagyebu\\python\\python.exe\" \"%LOCALAPPDATA%\\Gagyebu\\app\\server.py\" --save-cause\r\npause\r\n",
    "program/제거.bat": "@echo off\r\npowershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0uninstall.ps1\"\r\npause\r\n",
}

GUIDE = """개인 가계부 설치 안내 (버전 {ver})
=====================================

[처음 설치]
1. 이 zip 파일을 마우스 오른쪽 → [압축 풀기] 합니다.
2. 풀린 폴더의 '설치.bat' 를 두 번 누릅니다.
   - "Windows의 PC 보호" 창이 뜨면 [추가 정보] → [실행].
   - 관리자 확인 창(방화벽)이 뜨면 [예] — 같은 사내망에서만 휴대폰 접속을 허용하는 설정입니다.
3. 브라우저가 열리면 처음 설정을 합니다.
   - 비밀번호(8자 이상)
   - 휴대폰 OTP 앱(Google Authenticator, Microsoft Authenticator 등)으로 QR 찍기 → 6자리 숫자 넣기
   - 일계표가 저장되는 폴더 고르기 → 그 안에 '개인 월간표' 폴더가 생기고 엑셀이 저장됩니다.
   - 본인 이름, 급여 입금에 찍히는 회사 이름
   (처음 설정은 보안상 이 PC에서만 됩니다.)

[매일 쓰기]
- 바탕화면 '개인 가계부'를 누르면 화면이 열립니다. 윈도우가 켜질 때 자동으로 뒤에서 실행됩니다.
- 휴대폰: 같은 회사 와이파이에서 http://(이 PC 주소):8785  — 주소는 [설정] 화면에 나옵니다.
- 은행 앱/인터넷뱅킹에서 받은 거래내역 엑셀을 [내역 넣기]에 끌어다 놓으면 됩니다.
  카카오뱅크처럼 비밀번호가 걸린 파일은 비밀번호를 물어봅니다(저장하지 않음).

[고쳐진 새 버전 받았을 때]
- 새 zip을 풀고 '설치.bat'를 다시 실행하면 덮어씁니다. 비밀번호·OTP·설정·엑셀 데이터는 그대로입니다.

[문제가 생겼을 때]
- 비밀번호/OTP를 잊음 또는 휴대폰 바꿈: 바탕화면 '가계부 비밀번호 초기화' → 다시 처음 설정 (데이터는 그대로)
- 화면이 안 열림: 설치 폴더(%LOCALAPPDATA%\\Gagyebu)의 '가계부켜기.bat'
- 끄기: '가계부끄기.bat' / 지우기: '제거.bat' (엑셀 데이터는 남음)
- 엑셀 저장이 막힘(오류 13 등): '저장원인찾기.bat' → 원인과 해결 방법이 나오고 바탕화면에 '가계부_저장원인.txt'가 생깁니다. 이 파일을 보내 주세요
- 실행 오류 창이 뜸: 설치 폴더의 '진단.bat' → 바탕화면 '가계부_진단.txt' 를 보내 주세요
- 기록: %LOCALAPPDATA%\\Gagyebu\\data\\server.log
"""


def fetch(url, dest):
    if not os.path.exists(dest):
        print("받는 중:", url)
        with urllib.request.urlopen(url) as r, open(dest + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(dest + ".part", dest)
    return dest


def make_icon(path):
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, 248, 248), 48, fill=(37, 125, 224, 255))
    for i, h in enumerate((70, 120, 170)):
        x = 52 + i * 56
        d.rounded_rectangle((x, 208 - h, x + 40, 208), 8, fill=(255, 255, 255, 255))
    img.save(path, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])


def build(out, py):
    cache = os.path.join(out, "_cache")
    os.makedirs(cache, exist_ok=True)
    ver = open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
    stage = os.path.join(out, f"개인가계부_설치_v{ver}")
    if os.path.exists(stage):
        shutil.rmtree(stage)
    prog = os.path.join(stage, "program")
    os.makedirs(prog)

    # 1) 파이썬 (NuGet 'python' 패키지의 tools 폴더 = 설치 없이 쓰는 윈도우용 파이썬)
    nupkg = fetch(f"https://api.nuget.org/v3-flatcontainer/python/{py}/python.{py}.nupkg", os.path.join(cache, f"python.{py}.nupkg"))
    pydir = os.path.join(prog, "python")
    with zipfile.ZipFile(nupkg) as z:
        for n in z.namelist():
            if n.startswith("tools/") and not n.endswith("/"):
                rel = n[len("tools/"):]
                if rel.startswith(("Lib/test/", "Lib/idlelib/", "Lib/tkinter/", "Lib/turtledemo/", "tcl/")):
                    continue
                p = os.path.join(pydir, *rel.split("/"))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with z.open(n) as s, open(p, "wb") as f:
                    shutil.copyfileobj(s, f)
    for exe in ("python.exe", "pythonw.exe"):
        assert os.path.exists(os.path.join(pydir, exe)), exe + " 없음"

    # 2) 필요한 라이브러리 (윈도우용 wheel을 site-packages에 풀기)
    pv = ".".join(py.split(".")[:2])
    wdir = os.path.join(cache, f"wheels-{pv}")
    subprocess.check_call([sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:", "--platform", "win_amd64",
                           "--python-version", pv, "--implementation", "cp", "-d", wdir] + PKGS)
    site = os.path.join(pydir, "Lib", "site-packages")
    os.makedirs(site, exist_ok=True)
    wheels = sorted(f for f in os.listdir(wdir) if f.endswith(".whl"))
    for w in wheels:
        with zipfile.ZipFile(os.path.join(wdir, w)) as z:
            z.extractall(site)
    print("라이브러리:", ", ".join(w.split("-")[0] for w in wheels))

    # 설치 후 검사용: 실행 파일·DLL 목록과 SHA256 (보안 프로그램이 지우거나 바꿨는지 확인)
    import hashlib
    lines = []
    for base, _, files in os.walk(pydir):
        for fn in sorted(files):
            if fn.lower().endswith((".exe", ".dll", ".pyd")) and "pip" not in base and "venv" not in base:
                full = os.path.join(base, fn)
                rel = os.path.relpath(full, pydir).replace("/", "\\")
                lines.append(hashlib.sha256(open(full, "rb").read()).hexdigest().upper() + "  " + rel)
    with open(os.path.join(pydir, "_files.sha256"), "w", encoding="ascii", newline="\r\n") as f:
        f.write("\n".join(sorted(lines, key=lambda x: x.split("  ", 1)[1])) + "\n")

    # 3) 가계부 프로그램
    shutil.copytree(os.path.join(ROOT, "app"), os.path.join(prog, "app"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy(os.path.join(ROOT, "VERSION"), prog)
    make_icon(os.path.join(prog, "app", "web", "icon.ico"))
    for name, body in BATS.items():
        with open(os.path.join(stage, *name.split("/")), "w", encoding="ascii", newline="") as f:
            f.write(body)
    win = os.path.join(ROOT, "windows")
    for name, dest in (("install.ps1", stage), ("uninstall.ps1", prog), ("stop.ps1", prog), ("diagnose.ps1", prog)):
        text = open(os.path.join(win, name), encoding="utf-8").read().replace("\r\n", "\n").replace("\n", "\r\n")
        with open(os.path.join(dest, name), "w", encoding="utf-8-sig", newline="") as f:  # BOM: 윈도우 PowerShell 5 한글
            f.write(text)
    with open(os.path.join(stage, "설치안내.txt"), "w", encoding="utf-8-sig", newline="") as f:
        f.write(GUIDE.format(ver=ver).replace("\n", "\r\n"))

    # 4) zip
    zpath = stage + ".zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for base, _, files in os.walk(stage):
            for fn in files:
                p = os.path.join(base, fn)
                z.write(p, os.path.relpath(p, os.path.dirname(stage)))
    print("완성:", zpath, f"{os.path.getsize(zpath) / 1e6:.1f}MB")
    return zpath, stage


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--py", default="3.13.17")
    a = ap.parse_args()
    build(os.path.abspath(a.out), a.py)
