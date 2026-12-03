# -*- coding: utf-8 -*-
"""启动器：隧道 URL 抓取 / 失败判定 / 等 URL 的进程编排。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import run_server as RS  # noqa: E402

# 真实 cloudflared 输出片段（2026-12-03 抓的）
OK_LINE = ("2026-12-03T05:25:02Z INF |  "
           "https://amongst-ambient-destinations-mental.trycloudflare.com   |")
BAD_LINE = ("quick tunnel provisioning failed with status 429: "
            "[10000] Tunnelstore request failed")
PLAIN = "2026-12-03T05:25:02Z INF Registered tunnel connection connIndex=0"


def test_find_tunnel_url():
    assert RS.find_tunnel_url(OK_LINE) == \
        "https://amongst-ambient-destinations-mental.trycloudflare.com"
    assert RS.find_tunnel_url(PLAIN) is None
    assert RS.find_tunnel_url("") is None
    # 只认 trycloudflare（命名隧道的域名不该被当成 quick tunnel）
    assert RS.find_tunnel_url("https://app.example.com") is None


def test_looks_failed():
    assert RS.looks_failed(BAD_LINE) == "429"
    assert RS.looks_failed("Tunnelstore request failed") == "tunnelstore request failed"
    assert RS.looks_failed(OK_LINE) is None
    assert RS.looks_failed(PLAIN) is None


def _fake(tmp_path: Path, body: str) -> str:
    p = tmp_path / "fake_cf.py"
    p.write_text(body, encoding="utf-8")
    return str(p)


def test_start_tunnel_returns_url(tmp_path, monkeypatch):
    """假 cloudflared 打印地址后挂住 → 必须返回 (proc, url) 且不阻塞。"""
    script = _fake(tmp_path, (
        "import sys, time\n"
        "print('INF Requesting new quick Tunnel on trycloudflare.com...', flush=True)\n"
        "print('INF |  https://fake-tunnel-abc.trycloudflare.com  |', flush=True)\n"
        "time.sleep(30)\n"
    ))
    monkeypatch.setattr(RS.subprocess, "Popen", _wrap_popen(script))
    proc, url, reason = RS.start_tunnel("x", 8000, wait=8, retries=0)
    assert url == "https://fake-tunnel-abc.trycloudflare.com"
    assert reason == ""
    proc.terminate()


def test_start_tunnel_reports_429(tmp_path, monkeypatch):
    """假 cloudflared 打 429 后退出 → 返回 None 且 reason 含 429。"""
    script = _fake(tmp_path, (
        "import sys\n"
        "print('INF Requesting new quick Tunnel on trycloudflare.com...', flush=True)\n"
        "print('quick tunnel provisioning failed with status 429: [10000] "
        "Tunnelstore request failed', flush=True)\n"
        "sys.exit(1)\n"
    ))
    monkeypatch.setattr(RS.subprocess, "Popen", _wrap_popen(script))
    proc, url, reason = RS.start_tunnel("x", 8000, wait=8, retries=0)
    assert proc is None and url is None
    assert "429" in reason


def _wrap_popen(script: str):
    """把 [cf, 'tunnel', '--url', ...] 换成 [python, script, ...]（脚本忽略多余参数）。"""
    real = RS.subprocess.Popen

    def _popen(cmd, **kw):
        return real([sys.executable, "-u", script], **kw)

    return _popen
