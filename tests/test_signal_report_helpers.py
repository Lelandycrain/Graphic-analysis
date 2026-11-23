"""日报新增两行（13.2 评分 / 7.7 拐点）的**离线**测试。

用法: py tests/test_signal_report_helpers.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.output.signal_report import DailySignalGenerator  # noqa: E402


def test_last_dates_trade_date_column():
    df = pd.DataFrame({"trade_date": ["20260102", "20260105", "20260106",
                                      "20260107", "20260108"]})
    got = DailySignalGenerator._last_dates(df, "20260107", 3)
    assert got == ["20260105", "20260106", "20260107"]


def test_last_dates_chinese_and_datetime():
    df = pd.DataFrame({"日期": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"])})
    assert DailySignalGenerator._last_dates(df, "20260107", 2) == ["20260106", "20260107"]


def test_last_dates_empty_and_unknown():
    assert DailySignalGenerator._last_dates(None, "20260107", 3) == []
    assert DailySignalGenerator._last_dates(pd.DataFrame(), "20260107", 3) == []
    assert DailySignalGenerator._last_dates(pd.DataFrame({"foo": [1]}), "20260107", 3) == []


def test_format_report_includes_new_lines():
    rep = {
        "date": "20260105",
        "sentiment": {"zt_count": 30, "dt_count": 2, "zhaban_rate": 0.25,
                      "max_board": 4, "prev_zt_premium": 0.01},
        "cycle": "fermentation",
        "cycle_label": "发酵",
        "advice": "加仓主线核心",
        "market_pattern": {},
        "strong_line": "13.2: 66.7 分（A·强势）｜计入 9/11｜缺 A9,A10｜600000",
        "turn_line": "7.7: 见底 False ｜ 见顶 False",
    }
    txt = DailySignalGenerator.format_report(rep)
    assert "13.2: 66.7 分" in txt
    assert "7.7: 见底 False" in txt
    assert "短线信号报告" in txt


def test_format_report_without_new_lines():
    rep = {"date": "20260105", "sentiment": {}, "cycle": "ice"}
    txt = DailySignalGenerator.format_report(rep)
    assert "13.2:" not in txt and "7.7:" not in txt


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
