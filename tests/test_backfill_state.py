# -*- coding: utf-8 -*-
"""补齐进度状态机（**离线**）：running / last / 时间戳 / 段与天数透传 / 异常记录。"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app_server as A  # noqa: E402
from src.data import repo  # noqa: E402


def _reset():
    A._BACKFILL_STATE.update(running=False, last=None, segment=None, days=1,
                             started_at=None, finished_at=None, error=None)


def test_run_backfill_state(monkeypatch):
    calls = {}

    def fake(days=1, segment=None, max_items=200):
        calls.update(seg=segment, days=days)
        time.sleep(0.2)
        return {"segment": segment or "weekly", "done": 2, "skipped": 0,
                "failed": 0, "items": 2}

    monkeypatch.setattr(repo, "startup_backfill", fake)
    _reset()
    t = threading.Thread(target=A._run_backfill, args=("am", 2))
    t.start()
    time.sleep(0.05)
    assert A._BACKFILL_STATE["running"] is True          # 进行中可被 /api/backfill?status=1 读到
    assert A._BACKFILL_STATE["segment"] == "am"
    t.join()
    assert A._BACKFILL_STATE["running"] is False
    assert A._BACKFILL_STATE["last"]["done"] == 2
    assert calls == {"seg": "am", "days": 2}
    assert A._BACKFILL_STATE["started_at"] and A._BACKFILL_STATE["finished_at"]


def test_run_backfill_records_error(monkeypatch):
    def boom(**k):
        raise RuntimeError("db down")

    monkeypatch.setattr(repo, "startup_backfill", boom)
    _reset()
    A._run_backfill(None, 1)
    assert A._BACKFILL_STATE["running"] is False
    assert "db down" in (A._BACKFILL_STATE["error"] or "")
    assert A._BACKFILL_STATE["finished_at"]
