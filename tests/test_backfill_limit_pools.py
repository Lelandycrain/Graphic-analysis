"""`scripts/run_pool_backfill.py` 的纯函数测试（不触网、不需要 API Key）。"""
from __future__ import annotations

import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location(
    "run_pool_backfill",
    os.path.join(ROOT, "scripts", "run_pool_backfill.py"))
bf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bf)


def test_board_cnt_prefers_continue_day_cnt():
    assert bf.board_cnt({"continue_day_cnt": 5, "continue_day_text": "7天5板"}) == 5


def test_board_cnt_falls_back_to_text():
    assert bf.board_cnt({"continue_day_text": "4天3板"}) == 3
    assert bf.board_cnt({"continue_day_text": "首板"}) == 1
    assert bf.board_cnt({}) == 1


def test_daily_row_aggregates():
    rec = {"date": "20261201",
           "zt": {"total": 3, "item": [
               {"ticker": "000001", "continue_day_cnt": 1},
               {"ticker": "600000", "continue_day_cnt": 3},
               {"ticker": "300001", "continue_day_cnt": 2}]},
           "dt": {"total": 1, "item": [{"ticker": "000002"}]},
           "zb": {"total": 1, "item": [{"ticker": "000003", "open_times": 2}]}}
    row = bf.daily_row(rec)
    assert row["zt_count"] == 3
    assert row["dt_count"] == 1
    assert row["zhaban_count"] == 1
    assert row["max_board"] == 3
    assert row["lianban_count"] == 2
    assert row["zhaban_rate"] == round(1 / 4, 6)
    assert row["incomplete"] is False
    assert row["zt_codes"] == "000001,600000,300001"


def test_daily_row_marks_incomplete_when_zb_and_dt_missing():
    """涨停有数据、炸板与跌停同时为 0 -> 视为未就绪，炸板率记缺失（不能当 0）。"""
    rec = {"date": "20261202",
           "zt": {"total": 1, "item": [{"ticker": "000001"}]},
           "dt": {"total": 0, "item": []},
           "zb": {"total": 0, "item": []}}
    row = bf.daily_row(rec)
    assert row["incomplete"] is True
    assert row["zhaban_rate"] is None


def test_thscode_mapping():
    assert bf._thscode("600519") == "600519.SH"
    assert bf._thscode("000001") == "000001.SZ"
    assert bf._thscode("300750") == "300750.SZ"
    assert bf._thscode("830799") == "830799.BJ"


def test_to_ms_is_shanghai_midnight():
    ms = bf.to_ms("20261201")
    import datetime as dt
    got = dt.datetime.fromtimestamp(ms / 1000, bf.TZ)
    assert (got.year, got.month, got.day, got.hour, got.minute) == (2026, 12, 1, 0, 0)


def test_load_key_reads_credentials_file(tmp_path, monkeypatch):
    cred = tmp_path / "hithink-finance"
    cred.mkdir()
    (cred / "credentials.env").write_text("HITHINK_FINANCE_API_KEY=abc123\n", encoding="utf-8")
    monkeypatch.delenv("HITHINK_FINANCE_API_KEY", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert bf.load_key() == "abc123"


def test_load_key_prefers_env(monkeypatch):
    monkeypatch.setenv("HITHINK_FINANCE_API_KEY", "env-key")
    assert bf.load_key() == "env-key"


def test_load_key_raises_when_absent(tmp_path, monkeypatch):
    monkeypatch.delenv("HITHINK_FINANCE_API_KEY", raising=False)
    monkeypatch.delenv("FUYAO_TOKEN", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    with pytest.raises(SystemExit):
        bf.load_key()
