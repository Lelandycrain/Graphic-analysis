"""I4 相对强度与趋势测试：RS 比值线、趋势结构、分位（不联网）。

用法: py tests/test_strength.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.sector_strength import (  # noqa: E402
    compute_sector_metrics,
    cross_section_rank,
    is_counter_trend,
    rs_line,
    rs_percentile,
    trend_flags,
)


def _series(vals, start="2024-01-01"):
    return pd.Series(vals, index=pd.bdate_range(start, periods=len(vals)))


def test_rs_line():
    s = _series([100, 110, 120, 130])
    b = _series([100, 100, 100, 100])
    rs = rs_line(s, b)
    assert abs(rs.iloc[0] - 1.0) < 1e-9
    assert abs(rs.iloc[-1] - 1.3) < 1e-9
    # 板块走强 -> RS 上升
    assert rs.iloc[-1] > rs.iloc[0]
    # 基准索引不匹配时用 ffill 对齐
    b2 = _series([100, 100], start="2024-01-01")
    rs2 = rs_line(s, b2)
    assert len(rs2) == len(s)


def test_trend_flags():
    # 持续上涨 80 天 -> 多头排列
    up = _series(list(np.linspace(10, 30, 80)))
    f = trend_flags(up)
    assert f["above_ma20"] is True and f["above_ma60"] is True and f["ma_bull"] is True
    assert f["dist_high"] is not None and abs(f["dist_high"]) < 1e-6   # 就是新高
    assert f["slope_ma20"] > 0
    # 持续下跌 -> 全部 False
    down = _series(list(np.linspace(30, 10, 80)))
    g = trend_flags(down)
    assert g["above_ma20"] is False and g["above_ma60"] is False and g["ma_bull"] is False
    assert g["dist_high"] < 0
    # 数据太短 -> 全 None
    h = trend_flags(_series([1, 2, 3]))
    assert h["ma20"] is None and h["ma_bull"] is None


def test_rs_percentile():
    s = _series(list(np.linspace(1.0, 2.0, 40)))
    p = rs_percentile(s, window=20)
    assert p.iloc[-1] > 0.9                     # 单调上升 -> 分位接近 1
    # 无未来函数：截断后同一位置不变
    p2 = rs_percentile(s.iloc[:35], window=20)
    assert abs(p.iloc[34] - p2.iloc[34]) < 1e-12


def test_cross_section_rank():
    v = pd.Series({"a": 1.0, "b": 2.0, "c": 3.0, "d": 4.0})
    r = cross_section_rank(v)
    assert abs(r["d"] - 1.0) < 1e-9 and abs(r["a"] - 0.25) < 1e-9
    assert cross_section_rank(pd.Series(dtype=float)).empty


def test_existing_metrics_still_work():
    """确保新增函数没破坏原有 compute_sector_metrics / is_counter_trend。"""
    board = pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=30),
        "close": np.linspace(10, 20, 30),
        "volume": np.linspace(1e6, 2e6, 30),
    })
    idx = pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=30),
        "close": np.linspace(3000, 3000, 30),
    })
    m = compute_sector_metrics(board, idx, windows=(5, 20), name="测试")
    assert m["name"] == "测试" and m["rs_20d"] > 0     # 板块涨、指数平 -> RS 为正
    assert is_counter_trend(m, window=20) is True


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
