"""区间统计（区间涨跌幅 / 区间成交额）测试：口径、聚合、排序、切片。

用法: py tests/test_range_stats.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.range_stats import (  # noqa: E402
    _slice_index, aggregate, coverage, rank, stock_stats,
)

D = pd.DatetimeIndex(pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07",
                                    "2026-01-08", "2026-01-09"]))


def _panel(close_map, amount_map=None, index=None):
    idx = D if index is None else index
    close = pd.DataFrame(close_map, index=idx)
    amount = pd.DataFrame(amount_map, index=idx) if amount_map else None
    return close, amount


def test_slice_index_clamps():
    assert _slice_index(D, "2026-01-05", "2026-01-09") == (0, 4)
    assert _slice_index(D, "2026-01-06", "2026-01-08") == (1, 3)
    # start 晚于末日 / end 早于首日 → 夹到边界
    assert _slice_index(D, "2027-01-01", "2027-02-01") == (4, 4)
    assert _slice_index(D, "2020-01-01", "2020-02-01") == (0, 0)
    # 反向区间自动交换
    assert _slice_index(D, "2026-01-08", "2026-01-06") == (1, 3)


def test_pct_uses_prev_close_as_base():
    """区间涨跌幅 = 区间末收盘 / **区间前一交易日**收盘 − 1。"""
    close, amount = _panel({"A": [10.0, 11.0, 12.0, 13.0, 14.0]},
                           {"A": [1e8] * 5})
    st = stock_stats(close, amount, D, "2026-01-07", "2026-01-09")
    # 基准 = 01-06 收盘 11.0；末 = 01-09 收盘 14.0 → +27.27%
    assert abs(float(st.loc["A", "pct"]) - (14.0 / 11.0 - 1)) < 1e-9
    # 区间内只有 3 天 → 成交额 = 3 亿
    assert abs(float(st.loc["A", "amount"]) - 3e8) < 1.0
    assert int(st.loc["A", "n_days"]) == 3


def test_first_day_has_no_base():
    close, amount = _panel({"A": [10.0, 11.0]}, {"A": [1e8, 1e8]}, index=D[:2])
    st = stock_stats(close, amount, D[:2], "2026-01-05", "2026-01-06")
    assert np.isnan(float(st.loc["A", "pct"]))     # 无前收 → NaN，不是 0


def test_suspended_stock_not_counted():
    """区间内停牌（NaN）不参与求和，但仍可用末值算涨跌幅。"""
    close, amount = _panel(
        {"A": [10.0, np.nan, np.nan, 12.0, 12.0]},
        {"A": [1e8, np.nan, np.nan, 2e8, 3e8]})
    st = stock_stats(close, amount, D, "2026-01-07", "2026-01-09")
    assert abs(float(st.loc["A", "amount"]) - 5e8) < 1.0     # 只加有量的两天
    assert int(st.loc["A", "n_days"]) == 2


def test_aggregate_equal_weight_and_sum():
    close, amount = _panel(
        {"A": [10.0, 11.0, 12.0, 12.0, 12.0],
         "B": [20.0, 20.0, 22.0, 22.0, 22.0]},
        {"A": [1e8] * 5, "B": [2e8] * 5})
    st = stock_stats(close, amount, D, "2026-01-06", "2026-01-09")
    rows = aggregate(st, {"组1": {"A", "B"}})
    r = rows[0]
    pa = float(st.loc["A", "pct"])          # 12/11-1
    pb = float(st.loc["B", "pct"])          # 22/20-1
    assert abs(r["pct"] - (pa + pb) / 2) < 1e-9      # 等权平均
    assert abs(r["amount"] - (4e8 + 8e8)) < 1.0      # 求和
    assert r["n"] == 2


def test_aggregate_skips_insufficient_members():
    close, amount = _panel({"A": [10.0] * 5}, None)
    st = stock_stats(close, amount, D, "2026-01-06", "2026-01-09")
    assert aggregate(st, {"空组": {"ZZZ"}}, min_members=1) == []


def test_rank_desc_and_missing_last():
    items = [{"name": "a", "pct": 0.05, "amount": None},
             {"name": "b", "pct": None, "amount": 3.0},
             {"name": "c", "pct": -0.02, "amount": 1.0}]
    r = rank(items, by="pct")
    assert [x["name"] for x in r] == ["a", "c", "b"]        # 空值置底
    r2 = rank(items, by="amount", top=2)
    assert [x["name"] for x in r2] == ["b", "c"]            # 按成交额降序、截断


def test_coverage():
    close, amount = _panel({"A": [1.0] * 5, "B": [np.nan] * 5}, None)
    st = stock_stats(close, amount, D, "2026-01-06", "2026-01-09")
    cov = coverage(st, dim_total=10)
    assert cov["with_pct"] == 1 and cov["total_codes"] == 2 and cov["ratio"] == 0.5


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
            ok += 1
        except AssertionError as e:  # noqa: PERF203
            print(f"[FAIL] {fn.__name__}: {e}")
    print(f"\n{ok}/{len(fns)} tests passed")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
