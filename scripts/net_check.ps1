<#
.SYNOPSIS
  网络代理「一键自检」：把可能指向代理的 5 个来源全部列出来并给结论。
  用于排查 Clash 退出后「系统代理已关/已退，但仍报 ECONNREFUSED 127.0.0.1:7897」的情况。

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\net_check.ps1
#>
$ErrorActionPreference = 'SilentlyContinue'

$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
$p = Get-ItemProperty -Path $key
$port = 7897
if ([string]$p.ProxyServer -match '(\d{2,5})\s*$') { $port = [int]$Matches[1] }
$alive = (Get-NetTCPConnection -LocalPort $port -State Listen | Measure-Object).Count
$clash = (Get-Process -Name '*clash*', '*verge*', '*mihomo*' | Measure-Object).Count

Write-Host "===== 网络代理自检 ====="
Write-Host ("{0,-24}{1}" -f '系统代理 ProxyEnable', $p.ProxyEnable)
Write-Host ("{0,-24}{1}" -f 'ProxyServer(残留值)', $p.ProxyServer)
Write-Host ("{0,-24}{1}" -f ("端口 $port 监听"), $alive)
Write-Host ("{0,-24}{1}" -f 'Clash 相关进程数', $clash)
$hub = (Get-NetTCPConnection -LocalPort 18080 -State Listen -ErrorAction SilentlyContinue | Measure-Object).Count
Write-Host ("{0,-24}{1}" -f 'hub 18080 监听', $hub)
Write-Host ("{0,-24}{1}" -f 'HTTP_PROXY(User)', [Environment]::GetEnvironmentVariable('HTTP_PROXY', 'User'))
Write-Host ("{0,-24}{1}" -f 'HTTPS_PROXY(User)', [Environment]::GetEnvironmentVariable('HTTPS_PROXY', 'User'))
Write-Host ("{0,-24}{1}" -f 'HTTP_PROXY(进程)', $env:HTTP_PROXY)
Write-Host ("{0,-24}{1}" -f 'HTTPS_PROXY(进程)', $env:HTTPS_PROXY)
$vs = Join-Path $env:APPDATA 'Code\User\settings.json'
if (Test-Path $vs) {
  $n = (Select-String -Path $vs -Pattern 'proxy' | Measure-Object).Count
  Write-Host ("{0,-24}{1}" -f 'VS Code settings(proxy)', "$n 处")
}
Write-Host ''

if ($hub -gt 0 -and [int]$p.ProxyEnable -eq 1 -and [string]$p.ProxyServer -eq '127.0.0.1:18080') {
  Write-Host '[最佳] 系统代理指向本地 hub(18080)：Clash 开/关都能上网，不会再 ECONNREFUSED' -ForegroundColor Green
} elseif ($hub -gt 0) {
  Write-Host '[建议] hub(18080) 在运行，但系统代理未指向它 -> 执行 scripts\proxy_watchdog.ps1（或重启看门狗）' -ForegroundColor Yellow
} elseif ([int]$p.ProxyEnable -eq 1 -and $alive -eq 0) {
  Write-Host '[问题] 系统代理开着但代理端口无监听 -> 会整体断网' -ForegroundColor Red
  Write-Host '       修复：scripts\net_proxy.ps1 -Off（或双击 proxy_off.bat）' -ForegroundColor Red
} elseif ([int]$p.ProxyEnable -eq 0 -and $alive -eq 0) {
  Write-Host '[正常] 系统代理关闭、无代理运行 -> 全部直连' -ForegroundColor Green
} elseif ([int]$p.ProxyEnable -eq 1 -and $alive -gt 0) {
  Write-Host '[正常] 系统代理开启且代理在运行 -> 走代理' -ForegroundColor Green
} else {
  Write-Host '[注意] 系统代理关闭，但代理程序仍在运行（无害）' -ForegroundColor Yellow
}

Write-Host ''
Write-Host '[提示] 若上面显示"正常"，但浏览器 / VS Code / AI 仍报 127.0.0.1:7897：'
Write-Host '       说明该客户端在启动时缓存了旧代理 -> 需要重载/重启它。'
Write-Host '       VS Code：Ctrl+Shift+P -> 输入 Reload Window 回车（或直接重启 VS Code）。'
