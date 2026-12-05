<#
.SYNOPSIS
  切换 Windows「系统代理」开关（默认 Clash: 127.0.0.1:7897）。

  用途：Clash 退出后，Windows 注册表里的 ProxyEnable 往往仍是 1，
  导致所有走系统代理的程序（浏览器 / VS Code / AI 客户端 / 部分 CLI）
  都去连一个已关闭的端口 → 表现为「网络没连上」。用 -Off 即可立即恢复直连。

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\net_proxy.ps1 -Status
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\net_proxy.ps1 -Off
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\net_proxy.ps1 -On
#>
param(
  [ValidateSet('On', 'Off', 'Status')][string]$Mode = 'Status',
  [string]$Proxy = '127.0.0.1:7897'
)

$ErrorActionPreference = 'SilentlyContinue'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
$port = ($Proxy -split ':')[-1]

function _refresh {
  # 通知 WinINET 设置已变更（让新连接立即生效）
  $sig = '[DllImport("wininet.dll", SetLastError=true)] public static extern bool InternetSetOption(IntPtr h, int o, IntPtr b, int l);'
  try {
    $t = Add-Type -MemberDefinition $sig -Name WinINetRefresh -Namespace Native -PassThru -ErrorAction Stop
    if ($t) {
      [Native.WinINetRefresh]::InternetSetOption([IntPtr]::Zero, 39, [IntPtr]::Zero, 0) | Out-Null
      [Native.WinINetRefresh]::InternetSetOption([IntPtr]::Zero, 37, [IntPtr]::Zero, 0) | Out-Null
    }
  } catch { }
}

switch ($Mode) {
  'On' {
    Set-ItemProperty -Path $key -Name ProxyEnable -Value 1
    Set-ItemProperty -Path $key -Name ProxyServer -Value $Proxy
    _refresh
    Write-Host "[ON ] 系统代理已开启 -> $Proxy"
  }
  'Off' {
    Set-ItemProperty -Path $key -Name ProxyEnable -Value 0
    Set-ItemProperty -Path $key -Name ProxyServer -Value ''
    _refresh
    Write-Host "[OFF] 系统代理已关闭（恢复直连）"
    Write-Host "      提示：若浏览器/VS Code/AI 仍报 127.0.0.1:7897，请在 VS Code 里 Ctrl+Shift+P -> Reload Window 重载窗口（客户端会缓存旧代理）。"
  }
  'Status' {
    $p = Get-ItemProperty -Path $key
    $n = (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Measure-Object).Count
    Write-Host ("ProxyEnable={0}  ProxyServer={1}  端口{2}监听={3}" -f $p.ProxyEnable, $p.ProxyServer, $port, $n)
    if ($p.ProxyEnable -eq 1 -and $n -eq 0) {
      Write-Host "[警告] 系统代理开启但代理端口无监听（Clash 已退出）→ 建议执行 -Off，否则会断网" -ForegroundColor Yellow
    }
  }
}
