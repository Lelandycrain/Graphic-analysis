"""C5 筹码结构测试（**不联网**）：精确套牢盘 + 三个向量化特征。

用法: py tests/test_chips.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.chips import (  # noqa: E402
    avg_cost_gap,
    range_position_series,
    trapped_ratio,
    turnover_ratio_series,
    vwap_gap_series,
)


def _bars(closes, vols=None, highs=None, lows=None):
    n = len(closes)
    idx = pd.bdate_range("2024-01-02", periods=n)
    return pd.DataFrame({
        "date": idx,
        "close": closes,
        "high": highs if highs is not None else np.asarray(closes) * 1.01,
        "low": lows if lows is not None else np.asarray(closes) * 0.99,
        "volume": vols if vols is not None else np.full(n, 1000.0),
    })


def test_trapped_ratio_basic():
    """一路下跌 -> 上方套牢盘接近 1；一路上涨 -> 接近 0。"""
    down = _bars(np.linspace(20, 10, 80))
    up = _bars(np.linspace(10, 20, 80))
    t_down = trapped_ratio(down, window=60)
    t_up = trapped_ratio(up, window=60)
    assert t_down is not None and t_up is not None
    assert t_down > 0.9          # 几乎全部筹码在上方
    assert t_up < 0.1            # 几乎无套牢
    assert 0 <= t_up <= 1 and 0 <= t_down <= 1


def test_range_position_monotone():
    up = _bars(np.linspace(10, 20, 100))
    pos = range_position_series(up, window=60)
    assert len(pos) == 100
    assert float(pos.iloc[-1]) > 0.95      # 区间最高
    down = _bars(np.linspace(20, 10, 100))
    pos2 = range_position_series(down, window=60)
    assert float(pos2.iloc[-1]) < 0.05     # 区间最低
    # 与套牢盘方向相反（pos 低 ⇔ 套牢重）
    t = trapped_ratio(down, window=60)
    assert t > 0.9 and float(pos2.iloc[-1]) < 0.1


def test_vwap_gap_sign():
    up = _bars(np.linspace(10, 20, 100))
    g = vwap_gap_series(up, window=60)
    assert float(g.iloc[-1]) > 0           # 现价高于平均成本
    down = _bars(np.linspace(20, 10, 100))
    g2 = vwap_gap_series(down, window=60)
    assert float(g2.iloc[-1]) < 0
    # avg_cost_gap 与 vwap_gap 同号
    assert np.sign(avg_cost_gap(up, window=60)) == np.sign(float(g.iloc[-1]))


def test_turnover_ratio():
    vols = np.full(100, 1000.0)
    vols[-5:] = 3000.0                     # 最近 5 天放量 3 倍
    b = _bars(np.linspace(10, 12, 100), vols=vols)
    r = turnover_ratio_series(b, short=5, long=60)
    assert float(r.iloc[-1]) > 2.0         # 放量 -> 量比 > 2
    flat = turnover_ratio_series(_bars(np.linspace(10, 12, 100)), short=5, long=60)
    assert abs(float(flat.iloc[-1]) - 1.0) < 0.05


def test_no_lookahead_and_empty():
    """截断后同一位置的值不变（rolling 只用过去）。"""
    b = _bars(np.linspace(10, 20, 120))
    full = range_position_series(b, window=60)
    cut = range_position_series(b.iloc[:100], window=60)
    assert abs(float(full.iloc[99]) - float(cut.iloc[99])) < 1e-12
    empty = pd.DataFrame()
    assert range_position_series(empty).empty
    assert vwap_gap_series(empty).empty
    assert turnover_ratio_series(empty).empty
    assert trapped_ratio(empty) is None


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
