<#
.SYNOPSIS
  安装/卸载「稳定端口本地代理 proxy_hub」（推荐方案，一劳永逸）。

  原理：系统代理固定指向 127.0.0.1:18080（本进程常驻）。proxy_hub 每次请求自动判断：
    - Clash(7897) 在跑 → 转发给 Clash（可科学上网）
    - Clash 已退出     → 直连目标（上网/AI 正常）
  因此 Clash 开/关都不会再出现「127.0.0.1:7897 拒绝连接」。
  ⚠ 安装后请把 Clash 的「系统代理」自动开关关掉（否则 Clash 会把系统代理改回 7897）。

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_proxy_hub.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_proxy_hub.ps1 -Uninstall
#>
param(
  [switch]$Uninstall,
  [int]$ListenPort = 18080,
  [int]$UpstreamPort = 7897,
  [switch]$NoSystemProxy,
  [switch]$NoGitConfig
)

$ErrorActionPreference = 'Continue'
$py = Join-Path $PSScriptRoot 'proxy_hub.py'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
$startup = [Environment]::GetFolderPath('Startup')
$vbs = Join-Path $startup 'GraphicAnalysis-ProxyHub.vbs'

function Stop-Hub {
  Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*proxy_hub.py*' } |
    ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force } catch { } }
}

if ($Uninstall) {
  Stop-Hub
  if (Test-Path $vbs) { Remove-Item $vbs -Force }
  Set-ItemProperty -Path $key -Name ProxyEnable -Value 0
  Set-ItemProperty -Path $key -Name ProxyServer -Value ''
  try { & git config --unset http.proxy } catch { }
  Write-Host "[OK] 已卸载 proxy_hub（已删启动项、停进程、关闭系统代理）"
  exit 0
}

if (-not (Test-Path $py)) { Write-Host "[ERR] 找不到 $py"; exit 1 }
$pythonw = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
if (-not $pythonw) { Write-Host "[ERR] 未找到 pythonw"; exit 1 }

Stop-Hub
Start-Sleep -Milliseconds 500

# 启动文件夹（登录自启）
$content = @"
Set sh = CreateObject("WScript.Shell")
sh.Run """$pythonw"" ""$py"" --listen 127.0.0.1:$ListenPort --upstream 127.0.0.1:$UpstreamPort", 0, False
"@
[IO.File]::WriteAllText($vbs, $content, (New-Object System.Text.ASCIIEncoding))
Write-Host "[OK] 启动项：$vbs"

# 立即启动（注意：路径含空格，必须整体加引号传给 -ArgumentList）
$argLine = '"{0}" --listen 127.0.0.1:{1} --upstream 127.0.0.1:{2}' -f $py, $ListenPort, $UpstreamPort
Start-Process -FilePath $pythonw -ArgumentList $argLine -WindowStyle Hidden
$ok = $false
for ($i = 0; $i -lt 20; $i++) {
  Start-Sleep -Milliseconds 300
  if (Get-NetTCPConnection -LocalPort $ListenPort -State Listen -ErrorAction SilentlyContinue) { $ok = $true; break }
}
if ($ok) { Write-Host ("[OK] proxy_hub 监听 127.0.0.1:{0}" -f $ListenPort) }
else { Write-Host ("[WARN] proxy_hub 未能在 127.0.0.1:{0} 监听，请检查 pythonw 与 proxy_hub.py" -f $ListenPort) }

if (-not $NoSystemProxy) {
  Set-ItemProperty -Path $key -Name ProxyEnable -Value 1
  Set-ItemProperty -Path $key -Name ProxyServer -Value ("127.0.0.1:" + $ListenPort)
  Write-Host ("[OK] 系统代理 -> 127.0.0.1:{0}（Clash 开/关都不影响）" -f $ListenPort)
}

if (-not $NoGitConfig) {
  & git config http.proxy ("http://127.0.0.1:" + $ListenPort)
  Write-Host ("[OK] git http.proxy -> http://127.0.0.1:{0}（推送时 Clash 在则走代理，否则直连）" -f $ListenPort)
}

Write-Host ""
Write-Host "重要：请到 Clash 里【关闭「系统代理」自动开关】，否则 Clash 启动时会把系统代理改回 7897。"
Write-Host "     下次打开 VS Code 或 Ctrl+Shift+P -> Reload Window 一次即可永久生效。"
Write-Host "     自检：powershell -NoProfile -ExecutionPolicy Bypass -File scripts\net_check.ps1"
exit 0
