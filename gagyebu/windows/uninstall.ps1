# 개인 가계부 제거 (엑셀 '개인 월간표' 폴더의 데이터는 지우지 않음)
$dst = Join-Path $env:LOCALAPPDATA 'Gagyebu'
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -and $_.CommandLine -like "*$dst*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
$desktop = [Environment]::GetFolderPath('Desktop'); $startup = [Environment]::GetFolderPath('Startup')
Remove-Item (Join-Path $desktop '개인 가계부.lnk'), (Join-Path $desktop '가계부 비밀번호 초기화.lnk'), (Join-Path $startup '개인 가계부 (자동 실행).lnk') -ErrorAction SilentlyContinue
try { Start-Process cmd.exe -ArgumentList '/c netsh advfirewall firewall delete rule name="Gagyebu 8785"' -Verb RunAs -WindowStyle Hidden -Wait } catch {}
foreach ($d in 'app', 'python') { Remove-Item (Join-Path $dst $d) -Recurse -Force -ErrorAction SilentlyContinue }
Write-Host "가계부 프로그램을 지웠습니다. 엑셀(개인 월간표 폴더)과 설정($dst\data)은 남겨 두었습니다."
