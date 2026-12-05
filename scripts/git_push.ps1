<#
.SYNOPSIS
  推送当前分支到远程；自动判断本地代理是否在监听：
    - 代理端口在监听（Clash 开着）→ 用代理推（能访问 github）
    - 代理端口未监听（Clash 关着）→ 直连推
  这样「只在推送时用代理」，平时不用管系统代理。

.NOTES
  git 不读取 Windows 系统代理，只认 http_proxy 或 -c http.proxy；
  本脚本按需给 git 传代理参数，不改系统代理、不改全局 git 配置。

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\git_push.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\git_push.ps1 -Message "feat: xxx"
#>
param(
  [string]$Remote = 'origin',
  [string]$Branch = 'main',
  [string]$ProxyHost = '127.0.0.1',
  [int]$ProxyPort = 7897,
  [string]$Message = ''
)

$ErrorActionPreference = 'Continue'

if ($Message) {
  Write-Host "[git] commit: $Message"
  & git add -A
  & git commit -m $Message
}

$listening = (Get-NetTCPConnection -LocalPort $ProxyPort -State Listen -ErrorAction SilentlyContinue | Measure-Object).Count
$px = "http://${ProxyHost}:${ProxyPort}"

# 先直连（通常更快更稳）；失败且代理在监听时再走代理
Write-Host "[push] 尝试直连推送 $Remote/$Branch ..."
$env:GIT_TERMINAL_PROMPT = '0'
& git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=20 push $Remote $Branch
if ($LASTEXITCODE -ne 0) {
  if ($listening -gt 0) {
    Write-Host "[push] 直连失败，改用本地代理 $px 重试 ..."
    & git -c "http.proxy=$px" -c "https.proxy=$px" push $Remote $Branch
    if ($LASTEXITCODE -ne 0) { Write-Host "[push] 代理推送仍失败（请检查 Clash 是否可用/网络）" }
  } else {
    Write-Host "[push] 直连失败；本机 $ProxyPort 端口无监听（Clash 未运行）→ 请打开 Clash 后重试"
  }
} else {
  Write-Host "[push] 直连推送成功"
}

& git status -sb
