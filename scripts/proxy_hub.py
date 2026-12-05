# -*- coding: utf-8 -*-
"""proxy_hub：固定端口的本地代理，自动选择上游。

背景：Clash 退出后 Windows 系统代理仍指向 127.0.0.1:7897 → 端口消失 →
所有走系统代理的程序（浏览器 / VS Code / AI 客户端）报 ECONNREFUSED。

思路：让系统代理永远指向本进程（默认 127.0.0.1:18080）。进程存活期间：
    - Clash 在运行（7897 可连）→ 转发到 Clash（可科学上网）
    - Clash 已退出              → 直接连目标（直连，上网正常）
所以 Clash 开/关，浏览器与 AI 都不会再出现「端口拒绝连接」。

用法：
    pythonw scripts/proxy_hub.py
    pythonw scripts/proxy_hub.py --listen 18080 --upstream 7897
"""
from __future__ import annotations

import argparse
import os
import select
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

_LOG_PATH = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                         "GraphicAnalysis", "proxy_hub.log")
_lock = threading.Lock()


def _log(msg: str) -> None:
    line = "%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    with _lock:
        try:
            os.makedirs(os.path.dirname(_LOG_PATH), exist_ok=True)
            if os.path.exists(_LOG_PATH) and os.path.getsize(_LOG_PATH) > 2 * 1024 * 1024:
                os.replace(_LOG_PATH, _LOG_PATH + ".1")
            with open(_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass


def _alive(host: str, port: int, timeout: float = 0.25) -> bool:
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


def _pipe(a, b) -> None:
    peers = [a, b]
    try:
        while True:
            r, _, x = select.select(peers, [], peers, 120)
            if x:
                break
            if not r:
                continue
            for s in r:
                other = b if s is a else a
                data = s.recv(65536)
                if not data:
                    return
                other.sendall(data)
    except OSError:
        pass
    finally:
        for s in peers:
            try:
                s.close()
            except OSError:
                pass


def _send_err(client, code: int, text: str) -> None:
    try:
        client.sendall(("HTTP/1.1 %d %s\r\nContent-Length: 0\r\n\r\n"
                        % (code, text)).encode("latin-1"))
    except OSError:
        pass



def _connect_via_proxy(up_host: str, up_port: int, head: bytes, timeout: float = 8.0):
    """向上游 HTTP 代理发送 CONNECT 请求并确认 200，返回已建立的 socket；失败返回 None。"""
    try:
        s = socket.create_connection((up_host, up_port), timeout=timeout)
    except OSError:
        return None
    try:
        s.sendall(head)
        s.settimeout(timeout)
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = s.recv(4096)
            if not chunk:
                s.close()
                return None
            resp += chunk
            if len(resp) > 16 * 1024:
                s.close()
                return None
        first = resp.split(b"\r\n", 1)[0]
        if b" 200" not in first:
            s.close()
            return None
        return s
    except OSError:
        try:
            s.close()
        except OSError:
            pass
        return None


def _handle(client, up_host: str, up_port: int) -> None:
    try:
        client.settimeout(20)
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = client.recv(65536)
            if not chunk:
                return
            buf += chunk
            if len(buf) > 128 * 1024:
                _send_err(client, 400, "Bad Request")
                return
        idx = buf.index(b"\r\n\r\n") + 4
        head, rest = buf[:idx], buf[idx:]
        first = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        parts = first.split()
        if len(parts) < 3:
            _send_err(client, 400, "Bad Request")
            return
        method, target, ver = parts[0], parts[1], parts[2]
        use_up = _alive(up_host, up_port)

        # HTTPS：CONNECT 隧道
        if method.upper() == "CONNECT":
            host, _, port_s = target.rpartition(":")
            try:
                port = int(port_s)
            except ValueError:
                _send_err(client, 400, "Bad Request")
                return
            upstream = None
            if use_up:
                upstream = _connect_via_proxy(up_host, up_port, head)
            if upstream is None:
                try:
                    upstream = socket.create_connection((host, port), timeout=10)
                except OSError:
                    _send_err(client, 502, "Bad Gateway")
                    return
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            if rest:
                upstream.sendall(rest)
            _pipe(client, upstream)
            return

        # 明文 HTTP
        if use_up:
            try:
                upstream = socket.create_connection((up_host, up_port), timeout=8)
            except OSError:
                upstream = None
            if upstream is not None:
                upstream.sendall(head + rest)
                _pipe(client, upstream)
                return

        u = urlsplit(target)
        if u.scheme != "http" or not u.hostname:
            _send_err(client, 400, "Bad Request")
            return
        try:
            origin = socket.create_connection((u.hostname, u.port or 80), timeout=10)
        except OSError:
            _send_err(client, 502, "Bad Gateway")
            return
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        lines = head.split(b"\r\n")
        lines[0] = ("%s %s %s" % (method, path, ver)).encode("latin-1")
        keep = [ln for ln in lines if not ln.lower().startswith(b"proxy-connection:")]
        origin.sendall(b"\r\n".join(keep) + rest)
        _pipe(client, origin)
    except OSError:
        pass
    finally:
        try:
            client.close()
        except OSError:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description="固定端口本地代理（自动 Clash/直连）")
    ap.add_argument("--listen", default="127.0.0.1:18080",
                    help="监听地址，默认 127.0.0.1:18080")
    ap.add_argument("--upstream", default="127.0.0.1:7897",
                    help="Clash 代理地址，默认 127.0.0.1:7897")
    a = ap.parse_args()
    lh, _, lp = a.listen.rpartition(":")
    uh, _, up = a.upstream.rpartition(":")
    lp, up = int(lp or 18080), int(up or 7897)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind((lh or "127.0.0.1", lp))
    except OSError as e:
        _log("bind %s:%d 失败（可能已在运行）：%s" % (lh, lp, e))
        return 0
    srv.listen(128)
    _log("proxy_hub 启动：listen=%s:%d upstream=%s:%d" % (lh, lp, uh, up))
    while True:
        try:
            client, _addr = srv.accept()
        except OSError:
            break
        threading.Thread(target=_handle, args=(client, uh, up), daemon=True).start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
