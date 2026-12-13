# -*- coding: utf-8 -*-
"""저장 원인 찾기 — 일계표 폴더에 엑셀을 못 쓰는 '진짜 이유'를 증거와 함께 찾는다 (윈도우 전용, 다른 OS에서는 건너뜀).

왜 필요한가: 파이썬 open()은 윈도우의 진짜 오류 번호를 버리고 '오류 13(접근 거부)'만 남긴다.
그래서 직접 윈도우 함수(CreateFileW)로 파일을 만들어 진짜 번호를 받고, 다른 프로그램과 비교한다.

차례
 1) 진짜 오류 번호: 저장 폴더 / 그 위 폴더 / TEMP / 문서 / 바탕화면 에 이 프로그램이 파일 만들기
 2) 다른 프로그램 비교: 같은 저장 폴더에 cmd.exe, PowerShell 로 파일 만들기
    - 다른 프로그램도 못 씀 → 폴더(또는 NAS 공유) 권한 문제
    - 다른 프로그램은 씀    → 이 프로그램만 막힘 = 보안 프로그램(랜섬웨어 방지·문서보안·백신)
 3) 윈도우 '제어된 폴더 액세스(랜섬웨어 방지)' 켜짐 여부와 차단 기록(이벤트 1123)
 4) 설치된 보안·문서보안 프로그램 (마이크로소프트가 아닌 서비스·드라이버·백신)
 5) 폴더 정보: 네트워크 드라이브(NAS)인지, 파일 시스템, 권한(icacls), 사용자 그룹
"""
import base64
import ctypes
import json
import os
import re
import subprocess
import sys
from datetime import datetime

IS_WIN = os.name == "nt"
TEST_NAME = "가계부_원인시험_{}.txt"

WIN_ERR = {
    0: "성공",
    2: "파일을 찾을 수 없음",
    3: "경로를 찾을 수 없음(폴더가 없거나 네트워크 드라이브 연결 끊김)",
    5: "액세스 거부 — 폴더 권한이 없거나, 보안 프로그램(랜섬웨어 방지·문서보안·백신)이 막음",
    19: "쓰기 보호된 장치(읽기 전용 드라이브)",
    32: "다른 프로그램이 파일을 사용 중",
    33: "다른 프로그램이 파일 일부를 잠금",
    53: "네트워크 경로를 찾을 수 없음",
    64: "네트워크 이름을 더 이상 사용할 수 없음(연결 끊김)",
    65: "네트워크 액세스 거부 — NAS·공유 폴더 권한이 읽기 전용",
    80: "같은 이름의 파일이 이미 있음",
    82: "파일을 만들 수 없음",
    112: "디스크 공간 부족",
    225: "바이러스·위험 파일로 판단해 차단(백신)",
    226: "바이러스로 판단해 지움(백신)",
    1260: "그룹 정책(회사 정책)으로 차단",
    1314: "필요한 권한이 없음",
    1920: "파일에 접근할 수 없음(보안 프로그램이 막았을 수 있음)",
    4390: "재분석 지점 오류(OneDrive·클라우드 파일)",
}
NT_STATUS = {
    0xC0000022: "STATUS_ACCESS_DENIED(접근 거부)",
    0xC00000A2: "STATUS_MEDIA_WRITE_PROTECTED(쓰기 보호)",
    0xC0000043: "STATUS_SHARING_VIOLATION(사용 중)",
    0xC00000CA: "STATUS_NETWORK_ACCESS_DENIED(네트워크 접근 거부)",
    0xC0000906: "STATUS_VIRUS_INFECTED(백신 차단)",
    0xC0000361: "STATUS_ACCESS_DISABLED_BY_POLICY_DEFAULT(정책 차단)",
}

# 회사 이름·프로그램 이름으로 종류 나누기
KNOWN = [
    ("문서보안(DRM)", r"fasoo|파수|softcamp|소프트캠프|markany|마크애니|docudrm|document ?secur|drm|seclore|digital ?guardian|nsecure|innzone|"
                     r"documentsafer|secudrm|e-?safer"),
    ("정보유출방지(DLP)", r"somansa|소만사|privacy-?i|forcepoint|websense|jiran|지란|officekeeper|오피스키퍼|dlp|safepc|safe-pc|netone"),
    ("백신·EDR", r"ahnlab|안랩|v3 |v3lite|estsecurity|estsoft|alyac|알약|hauri|하우리|virobot|symantec|broadcom|norton|trend ?micro|mcafee|"
                r"trellix|crowdstrike|sentinel|sophos|kaspersky|bitdefender|eset|cybereason|palo alto|cortex|carbon ?black|vmware ?carbon|"
                r"cylance|malwarebytes|avast|avg |genians|지니언스"),
    ("PC보안·매체제어", r"inca|nprotect|tanium|seculetter|nac|ivanti|ahnlab policy|pc ?keeper|tobesoft|안티랜섬|ransom|checkmal|화이트리스트|appcheck"),
]

SECURITY_HINTS = {
    "문서보안(DRM)": "문서보안(DRM) 프로그램은 회사가 허락한 프로그램(엑셀 등)만 문서 폴더에 쓰게 합니다.",
    "정보유출방지(DLP)": "정보유출방지(DLP) 프로그램은 허락되지 않은 프로그램의 파일 쓰기를 막을 수 있습니다.",
    "백신·EDR": "백신·EDR 의 '랜섬웨어 차단'·'행위 차단'이 처음 보는 프로그램의 문서 쓰기를 막을 수 있습니다.",
    "PC보안·매체제어": "PC보안·매체제어 프로그램이 허락되지 않은 프로그램의 쓰기를 막을 수 있습니다.",
}


def err_name(code):
    return WIN_ERR.get(code, "알 수 없는 오류")


# ───────── 윈도우 함수 ─────────
def _k32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def create_probe(folder, tag="py"):
    """이 프로그램(파이썬)으로 folder 에 새 파일 만들기. dict(ok, code, nt, msg, path)"""
    path = os.path.join(folder, TEST_NAME.format(tag))
    if not os.path.isdir(folder):
        return dict(ok=False, code=3, nt=0, msg="폴더가 없음", path=path)
    if not IS_WIN:
        try:
            with open(path, "wb") as f:
                f.write(b"test")
            os.remove(path)
            return dict(ok=True, code=0, nt=0, msg="성공", path=path)
        except OSError as e:
            return dict(ok=False, code=e.errno, nt=0, msg=str(e), path=path)
    from ctypes import wintypes
    k32 = _k32()
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_char_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.DeleteFileW.argtypes = [wintypes.LPCWSTR]
    ntdll = ctypes.WinDLL("ntdll")
    ntdll.RtlGetLastNtStatus.restype = ctypes.c_ulong
    try:
        os.remove(path)
    except OSError:
        pass
    h = k32.CreateFileW(path, 0x40000000, 0, None, 1, 0x80, None)   # GENERIC_WRITE, CREATE_NEW
    code = ctypes.get_last_error()
    nt = ntdll.RtlGetLastNtStatus() & 0xFFFFFFFF
    if h is None or h == ctypes.c_void_p(-1).value:
        return dict(ok=False, code=code, nt=nt, msg=err_name(code), path=path)
    n = wintypes.DWORD(0)
    ok_w = k32.WriteFile(h, b"test", 4, ctypes.byref(n), None)
    wcode = ctypes.get_last_error()
    k32.CloseHandle(h)
    k32.DeleteFileW(path)
    if not ok_w:
        return dict(ok=False, code=wcode, nt=0, msg="만들기는 됐지만 쓰기 실패: " + err_name(wcode), path=path)
    return dict(ok=True, code=0, nt=0, msg="성공", path=path)


def known_folder(csidl):
    """윈도우 특수 폴더 (5=문서, 0x10=바탕화면) — OneDrive 로 옮겨진 경우도 정확히"""
    if not IS_WIN:
        return ""
    buf = ctypes.create_unicode_buffer(520)
    if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0:
        return buf.value
    return ""


def desktop_dir():
    return known_folder(0x10) or os.path.join(os.path.expanduser("~"), "Desktop")


def drive_info(folder):
    """dict(드라이브, 종류, 네트워크경로, 파일시스템)"""
    full = os.path.abspath(folder)
    drv = os.path.splitdrive(full)[0]
    out = dict(드라이브=drv, 종류="", 네트워크경로="", 파일시스템="")
    if not IS_WIN or not drv:
        return out
    root = drv + "\\"
    kinds = {2: "이동식(USB)", 3: "이 PC 디스크", 4: "네트워크 드라이브(NAS·공유 폴더)", 5: "CD", 6: "램디스크"}
    out["종류"] = kinds.get(ctypes.windll.kernel32.GetDriveTypeW(root), "알 수 없음")
    if drv.startswith("\\\\"):
        out["네트워크경로"] = drv
    elif out["종류"].startswith("네트워크"):
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.c_ulong(1024)
        try:
            if ctypes.WinDLL("mpr").WNetGetConnectionW(drv, buf, ctypes.byref(n)) == 0:
                out["네트워크경로"] = buf.value
        except OSError:
            pass
    fs = ctypes.create_unicode_buffer(64)
    if ctypes.windll.kernel32.GetVolumeInformationW(root, None, 0, None, None, None, fs, 64):
        out["파일시스템"] = fs.value
    return out


def is_admin():
    if not IS_WIN:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


# ───────── 다른 프로그램 실행 ─────────
def _dec(b):
    for enc in ("utf-8", "cp949"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("cp949", "replace")


def run(args, timeout=30):
    """(반환코드 또는 None, 출력)"""
    flags = 0x08000000 if IS_WIN else 0   # 창 안 띄움
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"실행하지 못함: {e}"
    return p.returncode, (_dec(p.stdout) + ("\n" + _dec(p.stderr) if p.stderr else "")).strip()


def powershell(script, timeout=60):
    pre = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; "
    enc = base64.b64encode((pre + script).encode("utf-16-le")).decode()
    exe = "powershell.exe" if IS_WIN else "pwsh"
    return run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc], timeout)


def ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def cmd_probe(folder):
    """cmd.exe(마이크로소프트 프로그램)로 같은 폴더에 파일 만들기"""
    path = os.path.join(folder, TEST_NAME.format("cmd"))
    if not IS_WIN:
        return dict(ok=None, msg="윈도우가 아님", path=path)
    # /s /c "..." : 바깥 따옴표만 벗기고 나머지를 그대로 실행 → 한글·띄어쓰기 경로도 안전
    line = f'cmd.exe /d /s /c "type nul > "{path}""'
    flags = 0x08000000
    try:
        p = subprocess.run(line, capture_output=True, timeout=20, creationflags=flags)
        out = (_dec(p.stdout) + _dec(p.stderr)).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return dict(ok=None, msg=f"cmd 실행 못함: {e}", path=path)
    ok = os.path.exists(path)
    try:
        os.remove(path)
    except OSError:
        pass
    return dict(ok=ok, msg="성공" if ok else (out or "실패"), path=path)


PS_WRITE = r"""
$p = __PATH__
try { [IO.File]::WriteAllText($p, 'test'); Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue; 'OK' }
catch { $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }; 'FAIL ' + ('0x{0:X8}' -f $e.HResult) + ' ' + $e.Message }
"""


def ps_probe(folder):
    path = os.path.join(folder, TEST_NAME.format("ps"))
    rc, out = powershell(PS_WRITE.replace("__PATH__", ps_quote(path)), 40)
    if rc is None:
        return dict(ok=None, msg=out, path=path)
    last = out.strip().splitlines()[-1] if out.strip() else ""
    if last == "OK":
        return dict(ok=True, msg="성공", path=path)
    if last.startswith("FAIL"):
        return dict(ok=False, msg=last[5:], path=path)
    return dict(ok=None, msg="PowerShell 이 실행되지 않음(회사에서 막았을 수 있음): " + out[-200:], path=path)


# 랜섬웨어 방지(제어된 폴더 액세스) + 차단 기록 + 백신 목록 + 마이크로소프트가 아닌 서비스·드라이버
PS_SECURITY = r"""
$o = [ordered]@{}
try {
  $m = Get-MpPreference -ErrorAction Stop
  $o.cfa = [int]$m.EnableControlledFolderAccess
  $o.cfa_folders = @($m.ControlledFolderAccessProtectedFolders | Where-Object { $_ })
  $o.cfa_allowed = @($m.ControlledFolderAccessAllowedApplications | Where-Object { $_ })
} catch { $o.cfa_err = $_.Exception.Message }
try {
  $ev = Get-WinEvent -FilterHashtable @{ LogName = 'Microsoft-Windows-Windows Defender/Operational'; Id = 1123, 1124, 1127, 1128; StartTime = (Get-Date).AddDays(-60) } -MaxEvents 200 -ErrorAction Stop
  $o.events = @($ev | ForEach-Object { [ordered]@{ t = $_.TimeCreated.ToString('yyyy-MM-dd HH:mm'); id = $_.Id; msg = ($_.Message -replace '\s+', ' ') } })
} catch {
  if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { $o.events = @() } else { $o.events_err = $_.Exception.Message }
}
try { $o.av = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop | ForEach-Object { $_.displayName }) } catch { $o.av_err = $_.Exception.Message }
function Get-Co([string]$p) {
  if (-not $p) { return $null }
  $p = $p.Trim()
  if ($p.StartsWith('"')) { $p = $p.Substring(1, $p.IndexOf('"', 1) - 1) }
  elseif ($p -match '^(.+?\.(exe|sys|dll))(\s|$)') { $p = $Matches[1] }
  $p = $p -replace '^\\\?\?\\', ''
  $p = $p -replace '^\\SystemRoot', $env:SystemRoot
  if ($p -match '^(?i)system32\\') { $p = Join-Path $env:SystemRoot $p }
  try { return (Get-Item -LiteralPath $p -ErrorAction Stop).VersionInfo.CompanyName } catch { return $null }
}
$list = New-Object System.Collections.ArrayList
try {
  Get-CimInstance Win32_Service -Filter "State='Running'" -ErrorAction Stop | ForEach-Object {
    $c = Get-Co $_.PathName
    if ($c -and $c -notmatch 'Microsoft') { [void]$list.Add("서비스|$c|$($_.Name)|$($_.DisplayName)") }
  }
} catch { $o.svc_err = $_.Exception.Message }
try {
  Get-CimInstance Win32_SystemDriver -Filter "State='Running'" -ErrorAction Stop | ForEach-Object {
    $c = Get-Co $_.PathName
    if ($c -and $c -notmatch 'Microsoft') { [void]$list.Add("드라이버|$c|$($_.Name)|$($_.DisplayName)") }
  }
} catch { $o.drv_err = $_.Exception.Message }
$o.software = @($list)
$o | ConvertTo-Json -Depth 4 -Compress
"""


def security_info():
    rc, out = powershell(PS_SECURITY, 120)
    if rc is None:
        return dict(err=out)
    m = re.search(r"\{.*\}\s*$", out, re.S)
    if not m:
        return dict(err="PowerShell 결과를 읽지 못함: " + out[-300:])
    try:
        return json.loads(m.group(0))
    except ValueError:
        return dict(err="PowerShell 결과를 읽지 못함: " + out[-300:])


def classify_software(lines):
    """['서비스|회사|이름|표시이름'] → {종류: [이름]}"""
    found = {}
    for ln in lines or []:
        parts = (ln.split("|") + ["", "", "", ""])[:4]
        text = " ".join(parts[1:]).lower() + " "
        for kind, pat in KNOWN:
            if re.search(pat, text, re.I):
                label = f"{parts[1]} — {parts[3] or parts[2]}"
                if label not in found.setdefault(kind, []):
                    found[kind].append(label)
                break
    return found


def _norm(p):
    return os.path.normcase(os.path.abspath(p)).rstrip("\\/") if p else ""


def under(path, folders):
    """path 가 folders(제어된 폴더 목록) 중 하나 안에 있는가"""
    np = _norm(path)
    for f in folders or []:
        nf = _norm(os.path.expandvars(f))
        if nf and (np == nf or np.startswith(nf + os.sep)):
            return f
    return ""


# ───────── 판정 ─────────
def verdict(r):
    """모은 증거로 원인 하나를 정한다. 반환 (제목, 설명, 해결 방법 목록, 확실함 정도)"""
    tgt, cmd, ps = r["probe"]["저장 폴더"], r["cmd"], r["ps"]
    sec = r.get("security") or {}
    prog = sys.executable.replace("python.exe", "pythonw.exe") if IS_WIN else sys.executable
    if IS_WIN:
        prog += " (같은 폴더의 python.exe 도 함께)"
    events = [e for e in sec.get("events") or [] if re.search(r"python", e.get("msg", ""), re.I)]
    sw = classify_software(sec.get("software"))
    if tgt["ok"]:
        return ("지금은 막히지 않습니다",
                "방금 시험에서는 저장 폴더에 파일을 만들 수 있었습니다. 막히는 때가 따로 있다면 그때 백신이 파일을 검사하며 잡고 있었거나, "
                "네트워크 드라이브 연결이 잠깐 끊겼던 것입니다.",
                ["막힐 때 바로 이 '원인 찾기'를 다시 눌러 주세요."], "보통")
    code = tgt.get("code")
    if events:
        e = events[0]
        return ("윈도우 '랜섬웨어 방지(제어된 폴더 액세스)'가 이 프로그램을 막았습니다",
                f"윈도우 보안 차단 기록에 이 프로그램(python)이 남아 있습니다 — {e['t']} 이벤트 {e['id']}: {e['msg'][:300]}",
                ["윈도우 [설정] → [개인 정보 및 보안] → [Windows 보안] → [바이러스 및 위협 방지] → [랜섬웨어 방지 관리] → "
                 "[제어된 폴더 액세스를 통해 앱 허용] → [허용되는 앱 추가] → [최근에 차단된 앱]에서 pythonw.exe 를 허용 (관리자 권한 필요할 수 있음)",
                 f"관리자 권한이 없으면 IT 담당자에게 이 파일의 허용을 요청: {prog}"], "확실")
    if code in (225, 226):
        return ("백신이 이 프로그램이 만드는 파일을 위험하다고 막았습니다", f"윈도우 오류 {code}: {err_name(code)}",
                [f"백신 예외(허용)에 이 프로그램 폴더를 넣어 달라고 IT 담당자에게 요청: {os.path.dirname(prog)}"], "확실")
    if code == 1260:
        return ("회사 그룹 정책이 이 프로그램을 막았습니다", f"윈도우 오류 1260: {err_name(1260)}",
                [f"IT 담당자에게 이 프로그램 허용 요청: {prog}"], "확실")
    if code == 19:
        return ("저장 드라이브가 쓰기 금지(읽기 전용)입니다", f"윈도우 오류 19: {err_name(19)}", ["저장 위치를 쓰기가 되는 곳으로 바꾸세요."], "확실")
    others_ok = cmd.get("ok") is True or ps.get("ok") is True
    others_fail = cmd.get("ok") is False and ps.get("ok") in (False, None) or ps.get("ok") is False and cmd.get("ok") in (False, None)
    root = r["probe"].get("그 위 폴더(일계표)") or {}
    if others_ok:
        who = [n for n, x in (("cmd", cmd), ("PowerShell", ps)) if x.get("ok")]
        steps, detail = [], [f"같은 폴더에 다른 프로그램({', '.join(who)})은 파일을 만들 수 있는데, 이 프로그램만 막힙니다 "
                              f"(윈도우 오류 {code}: {err_name(code)}). → 폴더 권한 문제가 아니라 '이 프로그램만' 막는 보안 장치입니다."]
        cfa = sec.get("cfa")
        prot = under(r["folder"], sec.get("cfa_folders"))
        if cfa == 1 and (prot or not r["drive"].get("종류", "").startswith("네트워크")):
            title = "윈도우 '랜섬웨어 방지(제어된 폴더 액세스)'가 이 프로그램을 막는 것으로 보입니다"
            detail.append("제어된 폴더 액세스가 켜져 있습니다" + (f" (보호 폴더: {prot})" if prot else "") + ". 차단 기록은 읽지 못했습니다.")
            steps.append("윈도우 보안 → 랜섬웨어 방지 관리 → 제어된 폴더 액세스를 통해 앱 허용 → pythonw.exe 허용")
            sure = "높음"
        elif sw:
            kinds = list(sw)
            title = f"회사 보안 프로그램({kinds[0]})이 이 프로그램의 파일 쓰기를 막는 것으로 보입니다"
            for k in kinds:
                detail.append(f"{k}: " + ", ".join(sw[k][:4]) + " — " + SECURITY_HINTS.get(k, ""))
            sure = "높음"
        else:
            title = "보안 프로그램이 이 프로그램만 막고 있습니다(어떤 프로그램인지는 못 찾음)"
            sure = "보통"
        steps.append(f"IT(보안) 담당자에게 이 결과 파일을 보여 주고, 이 프로그램을 예외(허용)로 등록해 달라고 요청: {prog}")
        steps.append("또는 [설정 → 저장 위치]를 이 프로그램이 쓸 수 있는 폴더로 바꾸기 (아래 'TEMP/문서/바탕화면' 시험 결과 참고)")
        return title, " ".join(detail), steps, sure
    if others_fail:
        drv = r["drive"]
        net = drv.get("종류", "").startswith("네트워크") or (drv.get("드라이브", "").startswith("\\\\"))
        where = f"네트워크 폴더 {drv.get('네트워크경로') or drv.get('드라이브')}" if net else "이 폴더"
        title = f"{where}에 쓰기 권한이 없습니다 (이 프로그램만이 아니라 cmd·PowerShell 도 못 씀)"
        detail = f"윈도우 오류 {code}: {err_name(code)}."
        if root.get("ok"):
            detail += " 그런데 바로 위 '일계표' 폴더에는 쓸 수 있습니다 → '개인 월간표' 폴더만 권한이 다릅니다."
        steps = ["탐색기에서 그 폴더에 새 텍스트 문서를 만들어 보세요. 안 되면 권한 문제가 확실합니다."]
        if net:
            steps.append("NAS(시놀로지 등) 관리 화면 → 공유 폴더 → 권한에서 이 PC 로그인 계정에 '읽기/쓰기'를 주세요 (지금은 읽기 전용으로 보임)")
        else:
            steps.append("폴더 오른쪽 클릭 → 속성 → 보안 → 내 계정에 '수정' 권한 주기 (회사 PC면 IT 담당자)")
        if root.get("ok"):
            steps.append("'개인 월간표' 폴더를 지우고(안의 엑셀은 다른 곳에 옮긴 뒤) 다시 저장하면 위 폴더 권한을 물려받습니다")
        return title, detail, steps, "확실" if code in (5, 65) else "높음"
    return ("이 프로그램이 저장 폴더에 파일을 만들지 못합니다(비교 시험을 못 함)",
            f"윈도우 오류 {code}: {err_name(code)}. cmd·PowerShell 비교 시험이 실행되지 않아 권한 문제인지 보안 프로그램인지 가르지 못했습니다.",
            ["탐색기에서 그 폴더에 새 텍스트 문서를 만들어 보세요. 되면 보안 프로그램, 안 되면 폴더 권한 문제입니다."], "낮음")


# ───────── 전체 실행 ─────────
def diagnose(folder, log_lines=None, with_security=True):
    """원인 찾기 전체. 반환 dict(제목, 설명, 해결, 확실함, 보고서(글), 파일)"""
    folder = os.path.abspath(folder)
    parent = os.path.dirname(folder)
    r = dict(folder=folder, drive=drive_info(folder), probe={})
    places = [("저장 폴더", folder), ("그 위 폴더(일계표)", parent), ("TEMP", os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp"),
              ("문서", known_folder(5)), ("바탕화면", known_folder(0x10))]
    for name, p in places:
        if p:
            r["probe"][name] = dict(create_probe(p), 폴더=p)
    r["cmd"] = cmd_probe(folder)
    r["ps"] = ps_probe(folder)
    r["security"] = security_info() if (with_security and IS_WIN) else {}
    r["icacls"] = run(["icacls", folder], 20)[1] if IS_WIN else ""
    r["icacls_parent"] = run(["icacls", parent], 20)[1] if IS_WIN else ""
    r["whoami"] = run(["whoami", "/groups", "/fo", "list"], 20)[1] if IS_WIN else ""
    r["user"] = os.environ.get("USERDOMAIN", "") + "\\" + os.environ.get("USERNAME", "")
    title, why, steps, sure = verdict(r)
    rep = report_text(r, title, why, steps, sure, log_lines)
    path = save_report(rep)
    return dict(제목=title, 설명=why, 해결=steps, 확실함=sure, 보고서=rep, 파일=path, 증거=r)


def _ok(x):
    return "✓ 됨" if x.get("ok") else ("? 시험 못 함" if x.get("ok") is None else "✗ 막힘")


def report_text(r, title, why, steps, sure, log_lines=None):
    L = [f"개인 가계부 — 저장 원인 찾기  ({datetime.now():%Y-%m-%d %H:%M})", "=" * 60,
         f"【원인】 {title}", f"  (확실함: {sure})", f"【근거】 {why}", "【해결 방법】"]
    L += [f"  {i}. {s}" for i, s in enumerate(steps, 1)]
    L += ["", "─" * 60, "1) 이 프로그램이 파일 만들기 (윈도우 진짜 오류 번호)"]
    for name, x in r["probe"].items():
        nt = f", NT {x['nt']:#010x} {NT_STATUS.get(x['nt'], '')}" if x.get("nt") else ""
        L.append(f"  {_ok(x)}  {name}: {x['폴더']}" + ("" if x.get("ok") else f"  → 윈도우 오류 {x.get('code')} {x.get('msg')}{nt}"))
    L += ["2) 다른 프로그램으로 같은 저장 폴더에 파일 만들기",
          f"  {_ok(r['cmd'])}  cmd.exe: {'' if r['cmd'].get('ok') else r['cmd'].get('msg')}",
          f"  {_ok(r['ps'])}  PowerShell: {'' if r['ps'].get('ok') else r['ps'].get('msg')}"]
    d = r["drive"]
    L += ["3) 폴더 정보", f"  저장 폴더: {r['folder']}",
          f"  드라이브: {d.get('드라이브')} · {d.get('종류')} · {d.get('네트워크경로') or '-'} · 파일 시스템 {d.get('파일시스템') or '-'}",
          f"  실행 계정: {r.get('user')} · 관리자 권한으로 실행: {'예' if is_admin() else '아니오'} · 프로그램: {sys.executable}"]
    sec = r.get("security") or {}
    L.append("4) 윈도우 랜섬웨어 방지(제어된 폴더 액세스)")
    if "cfa" in sec:
        L.append(f"  상태: {({0: '꺼짐', 1: '켜짐(차단)', 2: '감사만(기록만)'}).get(sec['cfa'], sec['cfa'])}")
        if sec.get("cfa_folders"):
            L.append("  보호 폴더: " + "; ".join(sec["cfa_folders"]))
        if sec.get("cfa_allowed"):
            L.append("  허용된 앱: " + "; ".join(sec["cfa_allowed"]))
    else:
        L.append("  확인 못 함: " + str(sec.get("cfa_err") or sec.get("err") or "윈도우가 아님"))
    evs = sec.get("events")
    if evs is None:
        L.append("  차단 기록: 읽지 못함 " + str(sec.get("events_err") or ""))
    elif not evs:
        L.append("  차단 기록(최근 60일): 없음")
    else:
        L.append(f"  차단 기록(최근 60일) {len(evs)}건 — 최근 5건:")
        L += [f"   · {e['t']} [{e['id']}] {e['msg'][:240]}" for e in evs[:5]]
    L.append("5) 보안 프로그램")
    if sec.get("av"):
        L.append("  백신(윈도우 보안 센터): " + ", ".join(sec["av"]))
    sw = classify_software(sec.get("software"))
    for k, v in sw.items():
        L.append(f"  {k}: " + "; ".join(v))
    other = [s for s in sec.get("software") or []]
    if other:
        L.append(f"  마이크로소프트가 아닌 실행 중 서비스·드라이버 {len(other)}개:")
        L += ["   · " + s.replace("|", " | ") for s in other[:80]]
    for k in ("svc_err", "drv_err", "av_err", "err"):
        if sec.get(k):
            L.append(f"  ({k}: {sec[k]})")
    L += ["6) 폴더 권한 (icacls)", "  [저장 폴더]"] + ["   " + x for x in (r.get("icacls") or "-").splitlines()]
    L += ["  [그 위 폴더]"] + ["   " + x for x in (r.get("icacls_parent") or "-").splitlines()]
    if r.get("whoami"):
        g = [x.split(":", 1)[1].strip() for x in r["whoami"].splitlines() if re.match(r"\s*(그룹 이름|Group Name)", x)]
        L.append("7) 내 계정 그룹: " + "; ".join(g[:40]))
    if log_lines:
        L += ["8) 최근 저장 실패 기록 (가계부 로그)"] + ["   " + x for x in log_lines[-15:]]
    return "\n".join(L) + "\n"


def save_report(text):
    """바탕화면에 '가계부_저장원인.txt' (안 되면 TEMP)"""
    for d in (desktop_dir(), os.environ.get("TEMP") or os.environ.get("TMP") or ""):
        if not d:
            continue
        p = os.path.join(d, "가계부_저장원인.txt")
        try:
            with open(p, "w", encoding="utf-8-sig") as f:
                f.write(text)
            return p
        except OSError:
            continue
    return ""
