<#
.SYNOPSIS
  看门狗常驻循环：每 120 秒调用一次 proxy_watchdog.ps1（供「启动」文件夹隐藏启动用）。
  一般不用手动运行；由 install_proxy_watchdog.ps1 写入启动项后自动在后台跑。
#>
$ErrorActionPreference = 'SilentlyContinue'
$check = Join-Path $PSScriptRoot 'proxy_watchdog.ps1'
if (-not (Test-Path $check)) { exit 1 }

while ($true) {
  try {
    & powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $check | Out-Null
  } catch { }
  Start-Sleep -Seconds 120
}
