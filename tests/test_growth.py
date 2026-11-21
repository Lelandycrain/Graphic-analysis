"""C2 成长性与加速度测试（**不联网**）。

用法: py tests/test_growth.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.fundamental import (  # noqa: E402
    GROWTH_LEVELS,
    format_growth_line,
    growth_level,
    growth_metrics,
)


def _fin(prof, rev=None, dates=None):
    """prof/rev 按时间**倒序**传入（第 0 个是最近一期），与接口返回一致。"""
    n = len(prof)
    # prof[0] 是"最近一期"，所以日期要**倒序**（最新在前），
    # 否则 parse_financials 按日期降序排序后会把最后一期当成最新。
    dates = dates if dates is not None else pd.date_range(
        end="2026-12-31", periods=n, freq="QE")[::-1]
    d = {
        "日期": dates,
        "净利润增长率(%)": [x * 100 for x in prof],
    }
    if rev is not None:
        d["主营业务收入增长率(%)"] = [x * 100 for x in rev]
    return pd.DataFrame(d)


def test_growth_metrics_basic():
    m = growth_metrics(_fin([0.40, 0.25, 0.10, 0.05]))
    assert m["available"]
    assert abs(m["g_profit_latest"] - 0.40) < 1e-6
    assert abs(m["g_profit_prev"] - 0.25) < 1e-6
    assert abs(m["accel"] - 0.15) < 1e-6          # 40% − 25%
    assert abs(m["g_profit_avg"] - 0.20) < 1e-6   # 4 期均值
    assert abs(m["persist"] - 0.5) < 1e-6         # 4 期中 2 期 >=15%
    assert m["source"] == "profit_yoy"


def test_growth_turnaround():
    """由负转正 = 拐点（C2 对短线唯一有用的那一格）。"""
    r = growth_level(growth_metrics(_fin([0.05, -0.30, -0.20, -0.10])))
    assert r["level"] == "turnaround" and r["turnaround"] is True
    assert r["score"] >= 2.0                       # 排序分最高
    # 一直正 -> 不是拐点
    r2 = growth_level(growth_metrics(_fin([0.10, 0.05, 0.02, 0.01])))
    assert r2["turnaround"] is False


def test_growth_levels():
    hi = growth_level(growth_metrics(_fin([0.45, 0.30, 0.25, 0.20])))
    assert hi["level"] == "high_growth"            # >=30% 且加速
    # 高增速但明显减速 -> 不算 high_growth（避免"高增速陷阱"）
    dec = growth_level(growth_metrics(_fin([0.35, 0.60, 0.80, 0.90])))
    assert dec["level"] != "high_growth"
    assert growth_level(growth_metrics(_fin([0.20, 0.18, 0.16, 0.15])))["level"] == "steady"
    assert growth_level(growth_metrics(_fin([0.05, 0.03, 0.02, 0.01])))["level"] == "slowing"
    assert growth_level(growth_metrics(_fin([-0.30, -0.20, -0.10, -0.05])))["level"] == "declining"
    assert growth_level(growth_metrics(_fin([0.50, -0.10, -0.20, -0.30])))["level"] == "turnaround"


def test_growth_cap_mult_never_changes():
    for prof in ([0.5, 0.4, 0.3, 0.2], [-0.5, -0.4, -0.3, -0.2], [0.01]):
        r = growth_level(growth_metrics(_fin(prof)))
        assert r["cap_mult"] == 1.0
        assert r["level"] in GROWTH_LEVELS


def test_growth_no_lookahead():
    """只用最近 periods 期：把更早的高增速加进去，accel 不应改变。"""
    a = growth_metrics(_fin([0.20, 0.10]), periods=4)
    b = growth_metrics(_fin([0.20, 0.10, 0.90, 0.90]), periods=4)
    assert abs(a["g_profit_latest"] - b["g_profit_latest"]) < 1e-9
    assert abs(a["accel"] - b["accel"]) < 1e-9     # 都只看最近两期


def test_growth_missing_and_line():
    assert growth_level(None)["level"] == "unknown"
    assert growth_level({"available": False})["level"] == "unknown"
    assert growth_level(growth_metrics(pd.DataFrame()))["level"] == "unknown"
    assert format_growth_line({}) == "C2: 数据缺失"
    assert "unknown" in format_growth_line(growth_level(None))
    line = format_growth_line(growth_level(growth_metrics(_fin([0.05, -0.30]))))
    assert "turnaround" in line and "拐点" in line


def test_growth_revenue_fallback():
    """没有净利润增速时退回营收增速，并标注 source。"""
    nan = float("nan")
    m = growth_metrics(_fin([nan, nan], rev=[0.25, 0.20]))
    assert m["available"] and m["source"] == "revenue_yoy"
    assert abs(m["g_profit_latest"] - 0.25) < 1e-6


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
