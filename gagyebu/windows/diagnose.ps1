# 개인 가계부 진단: 실행이 안 될 때 원인을 찾는 정보를 바탕화면 '가계부_진단.txt'에 씁니다.
# 개인 정보(거래 내역·비밀번호)는 읽지 않습니다.
param([string]$Src = '')
$ErrorActionPreference = 'Continue'
$dst = Join-Path $env:LOCALAPPDATA 'Gagyebu'
$py = Join-Path $dst 'python'
$L = New-Object System.Collections.Generic.List[string]
function W($m) { $L.Add([string]$m) }

function Test-Python($exe) {
  if (-not (Test-Path $exe)) { return @{ ok = $false; code = '파일 없음'; out = '' } }
  $o = [IO.Path]::GetTempFileName(); $e = [IO.Path]::GetTempFileName()
  try {
    $p = Start-Process $exe -ArgumentList '-c "import sys,openpyxl,xlrd,segno,msoffcrypto;print(''OK'',sys.version)"' `
         -NoNewWindow -Wait -PassThru -RedirectStandardOutput $o -RedirectStandardError $e
    $out = ((Get-Content $o -Raw) + (Get-Content $e -Raw))
    return @{ ok = ($p.ExitCode -eq 0 -and "$out" -match 'OK'); code = ('{0:X8}' -f $p.ExitCode); out = "$out".Trim() }
  } catch {
    return @{ ok = $false; code = '실행 못함'; out = $_.Exception.Message }
  } finally { Remove-Item $o, $e -ErrorAction SilentlyContinue }
}

W "개인 가계부 진단  $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
$verFile = Join-Path $dst 'VERSION'
if (Test-Path $verFile) { W "설치된 버전: $((Get-Content $verFile -Raw).Trim())" }
try { $os = Get-CimInstance Win32_OperatingSystem; W "윈도우: $($os.Caption) $($os.Version) $($os.OSArchitecture)" } catch { W "윈도우: 알 수 없음" }
W "CPU 종류: $env:PROCESSOR_ARCHITECTURE $env:PROCESSOR_ARCHITEW6432"
W "PowerShell: $($PSVersionTable.PSVersion)"
W "설치 위치: $dst"
if ($Src) { W "압축 푼 위치: $Src" }
W ''

# 1) 설치된 파이썬 파일이 원본과 같은지 (보안 프로그램이 지우거나 바꿨는지)
$man = Join-Path $py '_files.sha256'
if (Test-Path $man) {
  $bad = 0; $n = 0
  foreach ($line in Get-Content $man) {
    if (-not $line.Trim()) { continue }
    $h, $rel = $line -split '  ', 2
    $n++
    $f = Join-Path $py $rel
    if (-not (Test-Path $f)) { W "  [없음] $rel"; $bad++; continue }
    $got = (Get-FileHash $f -Algorithm SHA256).Hash
    if ($got -ne $h.ToUpper()) { W "  [내용 다름] $rel  크기 $((Get-Item $f).Length)"; $bad++ }
  }
  W "파일 검사: $n 개 중 $bad 개 문제"
} else { W '파일 검사: 목록 파일 없음' }

foreach ($f in Get-ChildItem $py -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -in '.exe', '.dll' }) {
  $sig = try { (Get-AuthenticodeSignature $f.FullName).Status } catch { '?' }
  $zone = ''
  try { if (Get-Item $f.FullName -Stream Zone.Identifier -ErrorAction Stop) { $zone = '인터넷표시 있음' } } catch {}
  W ("  {0,-20} {1,10} 서명:{2} {3}" -f $f.Name, $f.Length, $sig, $zone)
}
W ''

# 2) 다른 곳의 파이썬 DLL / 환경 변수 (섞여 들어오는지)
$others = @()
foreach ($d in (@("$env:WINDIR\System32", "$env:WINDIR\SysWOW64") + ($env:Path -split ';'))) {
  if ($d -and (Test-Path $d)) { $others += Get-ChildItem $d -Filter 'python3*.dll' -File -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName } }
}
W "다른 곳의 파이썬 DLL: $(if ($others) { ($others | Select-Object -Unique) -join ', ' } else { '없음' })"
W "PYTHONHOME=$env:PYTHONHOME  PYTHONPATH=$env:PYTHONPATH"
try {
  $av = Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop | ForEach-Object { $_.displayName }
  W "백신: $($av -join ', ')"
} catch { W '백신: 알 수 없음' }
W ''

# 3) 실제로 실행해 보기
$r = Test-Python (Join-Path $py 'python.exe')
W "설치된 파이썬 실행: $(if ($r.ok) { '정상' } else { '실패' }) (코드 $($r.code))"
if ($r.out) { W "  $($r.out)" }
if ($Src) {
  $r2 = Test-Python (Join-Path $Src 'program\python\python.exe')
  W "압축 푼 폴더의 파이썬 실행: $(if ($r2.ok) { '정상' } else { '실패' }) (코드 $($r2.code))"
  if ($r2.out) { W "  $($r2.out)" }
}
$log = Join-Path $dst 'data\server.log'
if (Test-Path $log) { W ''; W '최근 기록 (server.log 끝 15줄):'; Get-Content $log -Tail 15 | ForEach-Object { W "  $_" } }

$desk = [Environment]::GetFolderPath('Desktop')
$outFile = Join-Path $desk '가계부_진단.txt'
$L | Set-Content -Path $outFile -Encoding UTF8
$L | ForEach-Object { Write-Host $_ }
Write-Host ''
Write-Host "진단 내용을 바탕화면 '가계부_진단.txt' 에 저장했습니다. 이 화면이나 파일을 사진으로 보내 주세요."
