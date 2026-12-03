# -*- coding: utf-8 -*-
"""复盘后端启动器（内网 / 外网 / 自检 / 打开页面）。

为什么用 Python 而不是继续写在 .bat 里：
    cmd 读 .bat 是按 **固定字节块** 切分的，UTF-8 汉字一旦跨块（512 字节边界）
    就会被切成两半，后半截被当成命令执行 —— 表现就是「菜单打印到一半突然报
    'xxx' is not recognized」。行数、字数一变，出错的行就换一批，无法靠调字符串避开。
    所以：**bat 只保留几行纯 ASCII 的壳**，所有中文与逻辑都在这里。

用法：
    py scripts/run_server.py               # 菜单
    py scripts/run_server.py lan           # 内网（额外参数透传给 app_server.py）
    py scripts/run_server.py wan           # 外网（Cloudflare 隧道，强制 APP_TOKEN）
    py scripts/run_server.py check         # 环境自检
    py scripts/run_server.py open          # 打开 http://127.0.0.1:8000/
    py scripts/run_server.py lan --port 8100 --no-pause
"""
from __future__ import annotations

import getpass
import os
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from typing import List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app_server.py")
PORT = 8000

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

MENU = """
============================================================
  复盘后端 · 启动方式
============================================================
   1. 内网   - 只起后端，同 Wi-Fi 的手机/平板可访问（最常用）
   2. 外网   - Cloudflare 隧道 + 后端（必须设 APP_TOKEN）
   3. 自检   - 只检查 Python / cloudflared / 8000 端口，不启动
   4. 打开   - 用本机浏览器打开已运行的服务
   0. 退出

   提示：外网模式同时也能被内网访问，只需跑这一个。
------------------------------------------------------------"""


def _lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "127.0.0.1"


def _port_busy(port: int = PORT) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.6)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def _cloudflared() -> Optional[str]:
    p = shutil.which("cloudflared")
    if p:
        return p
    local = os.path.join(ROOT, "cloudflared.exe")
    return local if os.path.isfile(local) else None


def _pause() -> None:
    try:
        input("\n按回车关闭窗口 ...")
    except (EOFError, KeyboardInterrupt):
        pass


def cmd_check(extra: List[str]) -> int:
    print("\n[自检] 不启动服务，只检查依赖与端口")
    rows = [("Python", "%s（%s）" % (sys.version.split()[0], sys.executable))]
    for mod in ("requests", "pandas"):
        try:
            __import__(mod)
            rows.append((mod, "OK"))
        except Exception:  # noqa: BLE001
            rows.append((mod, "缺失（pip install -r requirements.txt）"))
    rows.append(("cloudflared", _cloudflared() or "未找到（仅外网模式需要）"))
    rows.append(("port %d" % PORT,
                 "已被占用（可能已在运行）" if _port_busy() else "空闲"))
    rows.append(("APP_TOKEN", "已设置" if os.environ.get("APP_TOKEN")
                 else "未设置（外网模式会强制要求）"))
    rows.append(("git", shutil.which("git") or "未找到"))
    rows.append(("local", "http://127.0.0.1:%d/" % PORT))
    rows.append(("phone", "http://%s:%d/" % (_lan_ip(), PORT)))
    for k, v in rows:
        print("    %-12s: %s" % (k, v))
    return 0


def cmd_open(extra: List[str]) -> int:
    if not _port_busy():
        print("[x] %d 端口没有服务在跑，请先选 1（内网）或 2（外网）启动。" % PORT)
        return 1
    url = "http://127.0.0.1:%d/" % PORT
    print("正在打开 %s ..." % url)
    webbrowser.open(url)
    return 0


def cmd_lan(extra: List[str]) -> int:
    print("\n[内网模式] 启动 app_server.py（手机需与电脑同一个 Wi-Fi）")
    print("             本机 http://127.0.0.1:%d/   手机 http://%s:%d/"
          % (PORT, _lan_ip(), PORT))
    sys.stdout.flush()
    return subprocess.call([sys.executable, APP] + extra, cwd=ROOT)


def _ask_token() -> str:
    """读口令：有终端才用 getpass（不回显）；重定向/管道下退回 readline，EOF 视为取消。

    坑：Windows 上 getpass 在 stdin 不是 tty 时仍会走「读控制台按键」分支，
    在 `> out.txt` / `echo x|` 场景会**永久挂住**，所以必须先判断 isatty。
    """
    prompt = "公网模式需要口令（APP_TOKEN，输入时不显示）："
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            return getpass.getpass(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        return ""
    print("公网模式需要口令（APP_TOKEN）：")
    try:
        return (sys.stdin.readline() or "").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def cmd_wan(extra: List[str]) -> int:
    print("\n[外网模式] Cloudflare 隧道 + 后端（--public）")
    cf = _cloudflared()
    if not cf:
        print("[x] 没找到 cloudflared.exe（外网模式需要）")
        print("    下载到仓库根目录（约 50MB）：")
        print("      curl.exe -L -o cloudflared.exe "
              "https://github.com/cloudflare/cloudflared/releases/latest/download/"
              "cloudflared-windows-amd64.exe")
        print("    或：winget install Cloudflare.cloudflared")
        return 1
    if subprocess.run([cf, "--version"], capture_output=True).returncode != 0:
        print("[x] cloudflared 无法运行（下载不完整或被拦截），"
              "请重新下载 windows-amd64 版本。")
        return 1
    token = os.environ.get("APP_TOKEN", "").strip()
    if not token:
        token = _ask_token()
    if not token:
        print("[x] 口令为空，已取消（这是安全限制，不是 bug）。")
        return 1
    os.environ["APP_TOKEN"] = token

    print("\n[1/2] 启动 cloudflared 隧道（注意本窗口上方打印的 https 地址）...")
    sys.stdout.flush()
    tunnel = subprocess.Popen([cf, "tunnel", "--url", "http://localhost:%d" % PORT],
                              cwd=ROOT)
    time.sleep(4)
    print("[2/2] 启动后端（公网模式；口令已设置，内网访问也要填同一口令）...")
    sys.stdout.flush()
    try:
        return subprocess.call([sys.executable, APP, "--public"] + extra, cwd=ROOT)
    finally:
        if tunnel.poll() is None:
            tunnel.terminate()
            print("已关闭 cloudflared 隧道。")


def menu() -> str:
    print(MENU)
    try:
        sel = input("请输入序号后回车（默认 1 内网）：").strip()
    except (EOFError, KeyboardInterrupt):
        return "quit"
    return {"1": "lan", "2": "wan", "3": "check", "4": "open",
            "0": "quit"}.get(sel or "1", "lan")


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    no_pause = "--no-pause" in args
    args = [a for a in args if a != "--no-pause"]

    mode, extra = "", []
    for a in args:
        if a.lower() in ("lan", "wan", "check", "open"):
            mode = a.lower()
        else:
            extra.append(a)
    interactive = not mode
    if interactive:
        mode = menu()
    if mode == "quit":
        return 0

    fn = {"lan": cmd_lan, "wan": cmd_wan, "check": cmd_check, "open": cmd_open}.get(mode)
    if fn is None:
        print("[x] 未知模式：%s（可选 lan / wan / check / open）" % mode)
        return 2
    code = fn(extra)
    if interactive and not no_pause:
        _pause()
    return code


if __name__ == "__main__":
    sys.exit(main())

