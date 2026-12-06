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


def test_next_run_slots():
    """定时触发点：15:35 收盘 / 19:30 隔夜 / 周六 09:00 周末（交易时段跳过周末）。"""
    import datetime as dt

    # 周五 10:00 → 当天 15:35 close（比 19:30、周六 09:00 都近）
    nxt, seg = A._next_run(dt.datetime(2026, 12, 4, 10, 0))
    assert (seg, nxt.hour, nxt.minute, nxt.weekday()) == ("close", 15, 35, 4)

    # 周五 16:00 → 当天 19:30 overnight
    nxt, seg = A._next_run(dt.datetime(2026, 12, 4, 16, 0))
    assert (seg, nxt.hour, nxt.minute) == ("overnight", 19, 30)

    # 周五 20:00 → 次日（周六）09:00 weekly 最近
    nxt, seg = A._next_run(dt.datetime(2026, 12, 4, 20, 0))
    assert (seg, nxt.weekday(), nxt.hour) == ("weekly", 5, 9)

    # 周日 12:00 → 下周一 09:26 auction（新增竞价档，早于 15:35）
    nxt, seg = A._next_run(dt.datetime(2026, 12, 6, 12, 0))
    assert (seg, nxt.weekday(), nxt.hour, nxt.minute) == ("auction", 0, 9, 26)

    # 周一 08:00 → 当天 09:26 auction
    nxt, seg = A._next_run(dt.datetime(2026, 12, 7, 8, 0))
    assert (seg, nxt.hour, nxt.minute) == ("auction", 9, 26)

    # 周一 10:00 → 当天 15:35 close
    nxt, seg = A._next_run(dt.datetime(2026, 12, 7, 10, 0))
    assert (seg, nxt.weekday(), nxt.hour) == ("close", 0, 15)


def test_anomaly_is_realtime_not_prefetched():
    """异动接口只提供「当日」数据 → 注册为 realtime（不参与预取）。"""
    from src.data import timeframe as tf

    spec = repo.DATA_ITEMS["anomaly"]
    assert spec.get("realtime") is True
    # realtime 项会被 startup_backfill 跳过（这里只校验标记，不触发取数）
    assert tf.SEGMENTS  # 段定义可用


def test_run_items_backfill(monkeypatch):
    """A：按指定数据项补数 —— 过滤未知项、逐项记录行数、状态复位。"""
    import pandas as pd

    calls = []

    def fake_get(item, date, realtime=False):
        calls.append((item, date))
        return pd.DataFrame([{"x": 1}]), "fetched"

    monkeypatch.setattr(repo, "get_data", fake_get)
    _reset()
    A._run_items_backfill(["limit_up_pool", "no_such_item"], "20261204")
    st = A._BACKFILL_STATE
    assert st["running"] is False
    assert st["mode"] == "items"
    assert st["last"]["date"] == "20261204"
    assert st["last"]["items"]["limit_up_pool"]["rows"] == 1
    assert calls == [("limit_up_pool", "20261204")]      # 未知项被过滤掉


def test_scheduled_job_close_also_sector_constituent(monkeypatch):
    """B：收盘档在按时段补齐后，额外补「板块成分每日快照」；其它档不补。"""
    import datetime as dt

    got = []
    monkeypatch.setattr(A, "_run_backfill", lambda seg, days=1: got.append(("seg", seg)))
    monkeypatch.setattr(A, "_run_items_backfill",
                        lambda items, date=None: got.append(("items", tuple(items), date)))
    monkeypatch.setattr(repo, "_recent_trade_days", lambda n=1: [dt.date(2026, 12, 4)])

    A._scheduled_job("close", 1)
    assert ("seg", "close") in got
    # 收盘档：板块成分 + 两张当日实时快照（板块涨幅 / 个股资金 Top）
    items_call = next(x for x in got if x[0] == "items")
    assert items_call[2] == "20261204"
    assert set(items_call[1]) == {"sector_constituent", "sector_rank", "stock_fund"}

    got.clear()
    A._scheduled_job("overnight", 1)
    assert got == [("seg", "overnight")]

