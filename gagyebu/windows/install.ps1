# 개인 가계부 설치 / 덮어쓰기 설치 (데이터·설정은 그대로 둠)
$ErrorActionPreference = 'Stop'
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$dst = Join-Path $env:LOCALAPPDATA 'Gagyebu'
$port = 8785
function Say($m) { Write-Host $m }

if (-not (Test-Path (Join-Path $src 'program\app\server.py'))) {
  Say '압축 파일 안에서 바로 실행하면 설치할 수 없습니다. 압축을 먼저 풀고(마우스 오른쪽 → 압축 풀기) 그 폴더의 설치.bat 를 실행하세요.'
  exit 1
}
$ver = (Get-Content (Join-Path $src 'program\VERSION') -Raw).Trim()
Say "개인 가계부 $ver 설치를 시작합니다."
Say "설치 위치: $dst"

# 1) 켜져 있는 가계부 끄기
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -and $_.CommandLine -like "*$dst*" } |
  ForEach-Object { Say '  켜져 있는 가계부를 끕니다...'; Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1

# 2) 프로그램 복사 (data 폴더 = 비밀번호·OTP·설정은 건드리지 않음)
New-Item -ItemType Directory -Force $dst | Out-Null
foreach ($d in 'app', 'python') {
  $t = Join-Path $dst $d
  if (Test-Path $t) { Remove-Item $t -Recurse -Force }
  Copy-Item (Join-Path $src "program\$d") $t -Recurse
}
Copy-Item (Join-Path $src 'program\VERSION') $dst -Force
Get-ChildItem (Join-Path $src 'program') -Filter *.bat | Copy-Item -Destination $dst -Force
Get-ChildItem (Join-Path $src 'program') -Filter *.ps1 | Copy-Item -Destination $dst -Force
New-Item -ItemType Directory -Force (Join-Path $dst 'data') | Out-Null
Get-ChildItem $dst -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue
Say '  프로그램 파일을 복사했습니다.'

# 2-1) 복사된 파이썬이 원본과 같은지, 실제로 실행되는지 확인
function Check-Files {
  $man = Join-Path $dst 'python\_files.sha256'
  if (-not (Test-Path $man)) { return 0 }
  $bad = 0
  foreach ($line in Get-Content $man) {
    if (-not $line.Trim()) { continue }
    $h, $rel = $line -split '  ', 2
    $f = Join-Path $dst "python\$rel"
    try {
      if (-not (Test-Path $f) -or (Get-FileHash $f -Algorithm SHA256).Hash -ne $h.ToUpper()) { $bad++ }
    } catch { $bad++ }
  }
  return $bad
}
function Test-Python($exe) {
  $o = [IO.Path]::GetTempFileName(); $e = [IO.Path]::GetTempFileName()
  try {
    $p = Start-Process $exe -ArgumentList '-c "import sys,openpyxl,xlrd,segno,msoffcrypto;print(''OK'',sys.version)"' `
         -NoNewWindow -Wait -PassThru -RedirectStandardOutput $o -RedirectStandardError $e
    $out = ((Get-Content $o -Raw) + (Get-Content $e -Raw))
    return ($p.ExitCode -eq 0 -and "$out" -match 'OK')
  } catch { return $false } finally { Remove-Item $o, $e -ErrorAction SilentlyContinue }
}
$bad = Check-Files
if ($bad -gt 0) {
  Say "  파이썬 파일 $bad 개가 원본과 달라 한 번 더 복사합니다..."
  Start-Sleep -Seconds 3
  $t = Join-Path $dst 'python'
  Remove-Item $t -Recurse -Force -ErrorAction SilentlyContinue
  Copy-Item (Join-Path $src 'program\python') $t -Recurse -Force
  Get-ChildItem $t -Recurse -File | Unblock-File -ErrorAction SilentlyContinue
  $bad = Check-Files
}
$startupLink = Join-Path ([Environment]::GetFolderPath('Startup')) '개인 가계부 (자동 실행).lnk'
if ($bad -gt 0 -or -not (Test-Python (Join-Path $dst 'python\python.exe'))) {
  Remove-Item $startupLink -ErrorAction SilentlyContinue   # 켤 때마다 오류 창이 뜨지 않게
  Say ''
  Say '!! 설치한 프로그램이 이 PC에서 실행되지 않습니다. 원인을 찾는 진단을 합니다.'
  Say '   (오류 창이 뜨면 [확인]을 누르세요)'
  Say ''
  & (Join-Path $dst 'diagnose.ps1') -Src $src
  exit 1
}
Say '  실행 확인: 정상'

# 3) 바로가기: 바탕화면 + 윈도우 시작할 때 자동 실행
$pyw = Join-Path $dst 'python\pythonw.exe'
$server = Join-Path $dst 'app\server.py'
$icon = Join-Path $dst 'app\web\icon.ico'
$ws = New-Object -ComObject WScript.Shell
function MakeLink($path, $arguments, $desc) {
  $l = $ws.CreateShortcut($path)
  $l.TargetPath = $pyw
  $l.Arguments = $arguments
  $l.WorkingDirectory = (Join-Path $dst 'app')
  if (Test-Path $icon) { $l.IconLocation = $icon }
  $l.Description = $desc
  $l.Save()
}
$desktop = [Environment]::GetFolderPath('Desktop')
$startup = [Environment]::GetFolderPath('Startup')
MakeLink (Join-Path $desktop '개인 가계부.lnk') "`"$server`"" '개인 가계부 열기'
MakeLink (Join-Path $startup '개인 가계부 (자동 실행).lnk') "`"$server`" --no-browser" '윈도우가 켜질 때 개인 가계부를 뒤에서 실행'
$l = $ws.CreateShortcut((Join-Path $desktop '가계부 비밀번호 초기화.lnk'))
$l.TargetPath = (Join-Path $dst '비밀번호초기화.bat'); $l.WorkingDirectory = $dst; $l.Save()
Say '  바탕화면 바로가기와 자동 실행을 만들었습니다.'

# 4) 방화벽: 같은 사내망(로컬 서브넷)에서만 8785 포트 허용 — 관리자 확인 창이 뜹니다
$cmd = "netsh advfirewall firewall delete rule name=`"Gagyebu $port`" >nul 2>&1 & " +
       "netsh advfirewall firewall add rule name=`"Gagyebu $port`" dir=in action=allow protocol=TCP localport=$port remoteip=localsubnet profile=any"
try {
  Start-Process cmd.exe -ArgumentList "/c $cmd" -Verb RunAs -WindowStyle Hidden -Wait
  Say '  방화벽: 같은 사내망에서만 접속 허용으로 설정했습니다.'
} catch {
  Say '  방화벽 설정을 건너뛰었습니다 (관리자 확인을 취소함). 휴대폰 접속이 안 되면 설치.bat 를 다시 실행해 [예]를 누르세요.'
}

# 5) 실행
Start-Process $pyw -ArgumentList "`"$server`"" -WorkingDirectory (Join-Path $dst 'app')
Say ''
Say "설치 완료 ($ver). 잠시 후 브라우저에 가계부 화면이 열립니다."
Say '처음이면: 비밀번호를 정하고, 휴대폰 OTP 앱(Google Authenticator 등)으로 QR을 찍고, 일계표 폴더를 고르세요.'
