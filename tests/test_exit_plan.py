"""X3 退出参数测试（**不联网**）。

用法: py tests/test_exit_plan.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.exit_plan import (  # noqa: E402
    DEFAULTS,
    MEASURED,
    format_exit_line,
    recommend_exit,
)


def test_board_is_tightest_and_shortest():
    b = recommend_exit("打板")
    assert b["stop_pct"] == 0.03                 # 实测最优：3% 止损
    assert b["max_hold_days"] == 3               # 3 日期望 +2.49%（T+5 +2.53% 接近）
    assert b["take_profit"] is None              # 不设固定止盈
    assert b["cap_mult"] == 1.0


def test_no_take_profit_anywhere():
    """实测：加 2R 止盈会把期望从 +2.41% 降到 +2.00%，所以一律不设固定止盈。"""
    for k in MEASURED:
        assert recommend_exit(k)["take_profit"] is None


def test_half_way_demoted():
    h = recommend_exit("半路")
    assert h["expectancy"] < 0                   # 负期望
    assert "不做" in h["text"]


def test_unknown_falls_back():
    d = recommend_exit("乱写")
    assert d["kind"] is None
    assert d["stop_pct"] == DEFAULTS["stop_pct"]
    assert d["max_hold_days"] == DEFAULTS["max_hold_days"]


def test_stop_monotonicity_documented():
    """越紧的止损期望越高（3% > 5% > 7% > 10%）——这是实测结论，写入文档与常量。"""
    b = recommend_exit("打板")
    assert b["stop_pct"] <= recommend_exit("低吸")["stop_pct"]


def test_format_line():
    line = format_exit_line("打板")
    assert "X3" in line and "3%" in line and "不设" in line
    assert "默认" in format_exit_line(None)


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
