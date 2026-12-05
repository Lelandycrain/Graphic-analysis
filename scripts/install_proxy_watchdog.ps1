<#
.SYNOPSIS
  安装/卸载「系统代理看门狗」。

  默认安装方式：写入当前用户「启动」文件夹（一个隐藏 .vbs 启动 proxy_watchdog_loop.ps1），
  每 120 秒自检一次：
    - 若「系统代理开着但代理端口无监听」（Clash 已退出）→ 自动关闭系统代理，恢复直连。
  无需管理员权限。可选 -UseScheduledTask 尝试注册计划任务（部分机器会因权限被拒）。

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_proxy_watchdog.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_proxy_watchdog.ps1 -UseScheduledTask
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_proxy_watchdog.ps1 -Uninstall
#>
param(
  [switch]$Uninstall,
  [switch]$UseScheduledTask,
  [string]$TaskName = 'GraphicAnalysis-ProxyWatchdog'
)

$ErrorActionPreference = 'Continue'
$startup = [Environment]::GetFolderPath('Startup')
$vbs = Join-Path $startup 'GraphicAnalysis-ProxyWatchdog.vbs'

if ($Uninstall) {
  if (Test-Path $vbs) { Remove-Item $vbs -Force; Write-Host "[OK] 已移除启动项：$vbs" }
  else { Write-Host "[i] 启动项不存在：$vbs" }
  try {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction Stop
    Write-Host "[OK] 已卸载计划任务 $TaskName"
  } catch { }
  # 结束正在跑的循环进程
  Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*proxy_watchdog_loop.ps1*' } |
    ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force } catch { } }
  Write-Host "[OK] 已停止看门狗循环进程（若有）"
  exit 0
}

$loop = Join-Path $PSScriptRoot 'proxy_watchdog_loop.ps1'
$wd = Join-Path $PSScriptRoot 'proxy_watchdog.ps1'
if (-not (Test-Path $loop) -or -not (Test-Path $wd)) {
  Write-Host "[ERR] 缺少 proxy_watchdog.ps1 / proxy_watchdog_loop.ps1"
  exit 1
}

if ($UseScheduledTask) {
  $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument ('-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}"' -f $wd)
  $logon = New-ScheduledTaskTrigger -AtLogOn
  $repeat = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) `
    -RepetitionInterval (New-TimeSpan -Minutes 2) -RepetitionDuration (New-TimeSpan -Days 30)
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew
  try {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger @($logon, $repeat) `
      -Settings $settings -Description 'Clash 退出后自动关闭卡住的系统代理，避免全局断网' -Force | Out-Null
    Write-Host "[OK] 已注册计划任务 $TaskName（每 2 分钟）"
    exit 0
  } catch {
    Write-Host "[WARN] 计划任务注册失败（$($_.Exception.Message)），改用启动文件夹方案"
  }
}

# 默认：启动文件夹 + 隐藏 VBS 启动循环
$content = @"
Set sh = CreateObject("WScript.Shell")
sh.Run "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""$loop""", 0, False
"@
[IO.File]::WriteAllText($vbs, $content, (New-Object System.Text.ASCIIEncoding))
Write-Host "[OK] 已写入启动项：$vbs"

# 立即启动一次（避免等下次登录）
Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile','-WindowStyle','Hidden','-ExecutionPolicy','Bypass','-File',$loop -WindowStyle Hidden
Write-Host "[OK] 看门狗已在后台启动（每 2 分钟自检）"
Write-Host "     日志：%LOCALAPPDATA%\GraphicAnalysis\proxy_watchdog.log"
Write-Host "     卸载：powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_proxy_watchdog.ps1 -Uninstall"
exit 0
