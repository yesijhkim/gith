$dst = Join-Path $env:LOCALAPPDATA 'Gagyebu'
$n = 0
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -and $_.CommandLine -like "*$dst*server.py*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }
if ($n) { Write-Host '가계부를 껐습니다.' } else { Write-Host '켜져 있는 가계부가 없습니다.' }
