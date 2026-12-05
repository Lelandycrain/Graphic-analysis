<#
.SYNOPSIS
  系统代理看门狗：自动修复「Clash 已退出但系统代理仍开着」导致的全局断网。

  背景：Clash 退出时不会清掉 Windows 系统代理（ProxyEnable=1 + 127.0.0.1:7897）。
  此时所有走系统代理的程序（浏览器 / VS Code / AI 客户端 / Electron 应用）都会
  ECONNREFUSED 127.0.0.1:7897 → 表现为「整体断网，连 AI 对话都失败」。
  本脚本检测到「ProxyEnable=1 且代理端口无监听」时，自动把 ProxyEnable 置 0。

.PARAMETER DryRun
  只检测并打印将要执行的动作，不实际修改（用于测试）。

.PARAMETER ProxyPort
  代理端口；0 = 自动从注册表 ProxyServer 解析（默认）。

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\proxy_watchdog.ps1 -DryRun
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\proxy_watchdog.ps1
#>
param(
  [int]$ProxyPort = 0,
  [int]$HubPort = 18080,
  [switch]$NoPreferHub,
  [switch]$DryRun,
  [string]$LogFile = "$env:LOCALAPPDATA\GraphicAnalysis\proxy_watchdog.log"
)

$ErrorActionPreference = 'SilentlyContinue'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
$p = Get-ItemProperty -Path $key
if ($null -eq $p) { exit 0 }

# 策略 A（优先）：本地 hub(18080) 存活 → 强制系统代理指向 hub。
# 这样即使 Clash 的「系统代理」自动开关把它改成 7897，30 秒内也会被纠回；
# 而 hub 永不掉线（Clash 开→走 Clash，Clash 关→直连），因此不会再出现 ECONNREFUSED。
$hubAlive = (Get-NetTCPConnection -LocalPort $HubPort -State Listen -ErrorAction SilentlyContinue |
             Measure-Object).Count -gt 0
if ($hubAlive -and -not $NoPreferHub) {
  $want = "127.0.0.1:$HubPort"
  if ([int]$p.ProxyEnable -ne 1 -or [string]$p.ProxyServer -ne $want) {
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    $msg = "[$stamp] hub(18080) 存活 → 系统代理修正为 $want（原 ProxyEnable=$($p.ProxyEnable) ProxyServer=$($p.ProxyServer)）"
    if ($DryRun) { Write-Host "[DRYRUN] $msg"; exit 0 }
    Set-ItemProperty -Path $key -Name ProxyEnable -Value 1
    Set-ItemProperty -Path $key -Name ProxyServer -Value $want
    try {
      $sig = '[DllImport("wininet.dll", SetLastError=true)] public static extern bool InternetSetOption(IntPtr h, int o, IntPtr b, int l);'
      $t = Add-Type -MemberDefinition $sig -Name WinINetHub -Namespace Native -PassThru -ErrorAction Stop
      if ($t) {
        [Native.WinINetHub]::InternetSetOption([IntPtr]::Zero, 39, [IntPtr]::Zero, 0) | Out-Null
        [Native.WinINetHub]::InternetSetOption([IntPtr]::Zero, 37, [IntPtr]::Zero, 0) | Out-Null
      }
    } catch { }
    try {
      $dir = Split-Path -Parent $LogFile
      if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
      Add-Content -Path $LogFile -Value $msg -Encoding UTF8
    } catch { }
    Write-Host $msg
  }
  exit 0
}

# 系统代理未开启 → 无需处理
if ([int]$p.ProxyEnable -ne 1) { exit 0 }

# 解析代理端口
if ($ProxyPort -le 0) {
  $server = [string]$p.ProxyServer
  $m = [regex]::Match($server, '(\d{2,5})\s*$')
  if ($m.Success) { $ProxyPort = [int]$m.Groups[1].Value } else { $ProxyPort = 7897 }
}

$alive = (Get-NetTCPConnection -LocalPort $ProxyPort -State Listen -ErrorAction SilentlyContinue |
          Measure-Object).Count -gt 0
if ($alive) { exit 0 }   # 代理健康，什么都不做

$stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
$msg = "[$stamp] ProxyEnable=1 但 127.0.0.1:$ProxyPort 无监听（代理已退出）→ 自动关闭系统代理（恢复直连）"

if ($DryRun) {
  Write-Host "[DRYRUN] $msg"
  exit 0
}

Set-ItemProperty -Path $key -Name ProxyEnable -Value 0
try {
  $sig = '[DllImport("wininet.dll", SetLastError=true)] public static extern bool InternetSetOption(IntPtr h, int o, IntPtr b, int l);'
  $t = Add-Type -MemberDefinition $sig -Name WinINetWD -Namespace Native -PassThru -ErrorAction Stop
  if ($t) {
    [Native.WinINetWD]::InternetSetOption([IntPtr]::Zero, 39, [IntPtr]::Zero, 0) | Out-Null
    [Native.WinINetWD]::InternetSetOption([IntPtr]::Zero, 37, [IntPtr]::Zero, 0) | Out-Null
  }
} catch { }

try {
  $dir = Split-Path -Parent $LogFile
  if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
  Add-Content -Path $LogFile -Value $msg -Encoding UTF8
} catch { }

Write-Host $msg
exit 0
