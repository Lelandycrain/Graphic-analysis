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
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from typing import List, Optional, Tuple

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
   5. 结束   - 结束占用 8000 的后端（重启前卡住时用）
   0. 退出

   提示：外网模式同时也能被内网访问，只需跑这一个。
------------------------------------------------------------"""

# 隧道相关：从 cloudflared 输出里抓真实 URL / 判定失败（纯函数，便于单测）
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
FAIL_HINTS = ("429", "provisioning failed", "tunnelstore request failed",
              "no more connections active")


def find_tunnel_url(text: str) -> Optional[str]:
    """从一行/一段 cloudflared 输出里抓 quick tunnel 的 https 地址。"""
    m = URL_RE.search(text or "")
    return m.group(0) if m else None


def looks_failed(text: str) -> Optional[str]:
    """判定是否失败；返回命中的原因片段（便于打印），否则 None。"""
    low = (text or "").lower()
    for h in FAIL_HINTS:
        if h in low:
            return h
    return None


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


def _pids_on_port(port: int = PORT) -> List[int]:
    """谁在占 port（Windows：netstat -ano 解析 LISTENING 的 PID）。"""
    pids = set()
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True,
                             errors="replace").stdout
        for line in out.splitlines():
            if (":%d" % port) in line and "LISTENING" in line.upper():
                tail = line.split()[-1]
                if tail.isdigit():
                    pids.add(int(tail))
    except Exception:  # noqa: BLE001
        pass
    return sorted(pids)


def _proc_name(pid: int) -> str:
    try:
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, errors="replace").stdout
        return out.split(",")[0].strip('"') if out else ""
    except Exception:  # noqa: BLE001
        return ""


def _explain_busy() -> None:
    """端口被占时：说清是谁、怎么收（用户反馈"找不到结束的地方"）。"""
    pids = _pids_on_port(PORT)
    print("[x] %d 端口已被占用，占用的进程是：" % PORT)
    for p in pids:
        print("      PID=%-7d %s" % (p, _proc_name(p) or "?"))
    print("    处理（任选其一）：")
    print("      ① 回到之前那个命令行窗口，按 Ctrl+C（或直接关窗口）")
    print("      ② 菜单选「5. 结束占用端口的后端」，或运行：run_server.bat kill")
    print("      ③ 换端口：run_server.bat lan --port 8100")


def cmd_kill(extra: List[str]) -> int:
    """结束占用 8000 的进程（重启隧道前最常见的卡点）。"""
    pids = _pids_on_port(PORT)
    if not pids:
        print("端口 %d 空闲，无需处理。" % PORT)
        return 0
    print("将要结束：")
    for p in pids:
        print("   PID=%-7d %s" % (p, _proc_name(p) or "?"))
    if not _ask_yes_no("确认结束这些进程？[y/N] ", default=False):
        print("已取消。")
        return 1
    for p in pids:
        subprocess.run(["taskkill", "/PID", str(p), "/F"], capture_output=True)
    time.sleep(1)
    print("端口 %d 现在：%s" % (PORT, "仍被占用" if _port_busy() else "空闲"))
    return 0


def _pause() -> None:
    try:
        input("\n按回车关闭窗口 ...")
    except (EOFError, KeyboardInterrupt):
        pass


def _ask_yes_no(prompt: str, default: bool = False) -> bool:
    """交互式确认；非 tty 一律返回默认值（避免管道/重定向下卡住）。"""
    try:
        if sys.stdin is None or not sys.stdin.isatty():
            return default
        ans = input(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
    if not ans:
        return default
    return ans in ("y", "yes", "是")


def start_tunnel(cf: str, port: int, wait: float = 45.0, retries: int = 1,
                 delay: float = 30.0) -> Tuple[Optional[subprocess.Popen], Optional[str], str]:
    """启动 quick tunnel 并**等到真实 URL 出现**。

    为什么要等：cloudflared 建隧道是异步的，之前固定 `sleep(4)` 会在 429 限流时
    仍然打印一句「把 https://xxx 填进去」，让人以为隧道好了。

    返回 (进程, url, 失败原因)。成功时进程需由调用方负责终止。
    """
    reason = ""
    for attempt in range(retries + 1):
        proc = subprocess.Popen(
            [cf, "tunnel", "--url", "http://localhost:%d" % port],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1)
        q: "queue.Queue[str]" = queue.Queue()

        def _pump(p: subprocess.Popen = proc, qq: "queue.Queue[str]" = q) -> None:
            try:
                for line in p.stdout:      # 持续消费，避免管道写满把子进程卡死
                    qq.put(line)
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=_pump, daemon=True).start()

        url: Optional[str] = None
        deadline = time.time() + max(5.0, wait)
        while time.time() < deadline:
            try:
                line = q.get(timeout=1.0)
            except queue.Empty:
                if proc.poll() is not None:
                    reason = reason or "cloudflared 已退出（无地址）"
                    break
                continue
            hit = find_tunnel_url(line)
            if hit:
                url = hit
                break
            bad = looks_failed(line)
            if bad:
                reason = bad
                # 失败后 cloudflared 会自行退出；再给它 3 秒收尾
                for _ in range(3):
                    if proc.poll() is not None:
                        break
                    time.sleep(1)
                break
        if url:
            return proc, url, ""
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        if attempt < retries:
            print("\n[!] 隧道未建成（%s），%d 秒后重试（%d/%d）…"
                  % (reason or "超时", int(delay), attempt + 1, retries))
            sys.stdout.flush()
            time.sleep(delay)
            reason = ""
    return None, None, reason or "超时"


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
    busy = _port_busy()
    pids = _pids_on_port() if busy else []
    rows.append(("port %d" % PORT,
                 ("已被占用 · PID " + ",".join(str(p) for p in pids)) if busy else "空闲"))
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
    if _port_busy():
        print()
        _explain_busy()
        return 1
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


def cmd_wan(extra: List[str], retries: int = 1, wait: float = 45.0) -> int:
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
    if _port_busy():
        print()
        _explain_busy()
        return 1

    token = os.environ.get("APP_TOKEN", "").strip()
    if not token:
        token = _ask_token()
    if not token:
        print("[x] 口令为空，已取消（这是安全限制，不是 bug）。")
        return 1
    os.environ["APP_TOKEN"] = token

    print("\n[1/2] 建立 Cloudflare 隧道（最多等 %d 秒，失败重试 %d 次）…"
          % (int(wait), retries))
    sys.stdout.flush()
    proc, url, reason = start_tunnel(cf, PORT, wait=wait, retries=retries)

    if not url:
        print("\n" + "=" * 60)
        print("[x] 隧道未建成：%s" % reason)
        if "429" in reason or "tunnelstore" in reason:
            print("    这是 Cloudflare 对**免账号 quick tunnel 的限流**（按 IP/频率），")
            print("    不是配置错误。可选：")
            print("      ① 等 3~5 分钟再试；")
            print("      ② 换网络出口（手机热点/VPN）再试；")
            print("      ③ 手机与电脑同一 Wi-Fi 时，直接用内网地址：")
            print("         http://%s:%d/" % (_lan_ip(), PORT))
            print("      ④ 长期用：改用命名隧道（需 Cloudflare 账号+域名）或 Tailscale")
        print("=" * 60)
        if _ask_yes_no("仍要启动后端吗？（只有内网能访问，且需要口令）[y/N] "):
            return subprocess.call([sys.executable, APP, "--public"] + extra, cwd=ROOT)
        return 1

    print("\n" + "=" * 68)
    print("  隧道已就绪，把这个地址填到 App / 网页的「服务器地址」：")
    print("      %s" % url)
    print("  口令填刚才输入的 APP_TOKEN（内网访问也要填同一个）")
    print("=" * 68)
    print("  提示：quick tunnel 的域名每次重启都会变；本窗口关闭 = 隧道断开。")
    print("        内网仍可用：http://%s:%d/" % (_lan_ip(), PORT))
    print("[2/2] 启动后端（公网模式）…")
    sys.stdout.flush()
    try:
        return subprocess.call([sys.executable, APP, "--public"] + extra, cwd=ROOT)
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            print("已关闭 cloudflared 隧道。")


def menu() -> str:
    print(MENU)
    try:
        sel = input("请输入序号后回车（默认 1 内网）：").strip()
    except (EOFError, KeyboardInterrupt):
        return "quit"
    return {"1": "lan", "2": "wan", "3": "check", "4": "open",
            "5": "kill", "0": "quit"}.get(sel or "1", "lan")


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    no_pause = "--no-pause" in args
    args = [a for a in args if a != "--no-pause"]

    retries, wait = 1, 45.0
    if "--no-retry" in args:
        retries = 0
        args = [a for a in args if a != "--no-retry"]
    if "--wait" in args:
        i = args.index("--wait")
        try:
            wait = float(args[i + 1])
        except (IndexError, ValueError):
            wait = 45.0
        del args[i:i + 2]

    mode, extra = "", []
    for a in args:
        if a.lower() in ("lan", "wan", "check", "open", "kill"):
            mode = a.lower()
        else:
            extra.append(a)
    interactive = not mode
    if interactive:
        mode = menu()
    if mode == "quit":
        return 0

    fn = {"lan": cmd_lan, "wan": cmd_wan, "check": cmd_check, "open": cmd_open,
          "kill": cmd_kill}.get(mode)
    if fn is None:
        print("[x] 未知模式：%s（可选 lan / wan / check / open / kill）" % mode)
        return 2
    if mode == "wan":
        code = cmd_wan(extra, retries=retries, wait=wait)
    else:
        code = fn(extra)
    if interactive and not no_pause:
        _pause()
    return code


if __name__ == "__main__":
    sys.exit(main())

