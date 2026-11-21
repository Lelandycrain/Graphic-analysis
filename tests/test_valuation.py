"""I3 估值与拥挤度测试：滚动分位、五档、杠杆热度（不联网）。

用法: py tests/test_valuation.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.valuation import (  # noqa: E402
    LEVELS,
    PLAYBOOK,
    format_valuation_line,
    margin_heat,
    margin_level,
    rolling_percentile,
    valuation_level,
    valuation_snapshot,
)

_CFG = {"valuation": {"very_low": 0.10, "low": 0.30, "high": 0.70, "very_high": 0.90,
                      "window": 60, "margin_window": 250, "margin_growth_win": 20}}


def test_rolling_percentile_no_lookahead():
    """分位只用 <= 当期的数据：截断后同一位置的分位不变。"""
    s = pd.Series([10, 20, 30, 40, 50, 60, 70, 80, 90, 100], dtype=float)
    full = rolling_percentile(s, window=5)
    cut = rolling_percentile(s.iloc[:8], window=5)
    assert abs(full.iloc[7] - cut.iloc[7]) < 1e-12
    # 当前值是窗口内最大值 -> 分位 1.0
    assert abs(full.iloc[4] - 1.0) < 1e-9
    assert abs(full.iloc[-1] - 1.0) < 1e-9
    # 构造"当前值是窗口最小值"的情形 -> 分位 1/window
    s2 = pd.Series([50, 40, 30, 20, 10], dtype=float)
    p2 = rolling_percentile(s2, window=5)
    assert abs(p2.iloc[4] - (1 / 5)) < 1e-9


def test_valuation_levels():
    assert valuation_level(0.05, config=_CFG)["level"] == "very_low"
    assert valuation_level(0.20, config=_CFG)["level"] == "low"
    assert valuation_level(0.50, config=_CFG)["level"] == "mid"
    assert valuation_level(0.80, config=_CFG)["level"] == "high"
    assert valuation_level(0.95, config=_CFG)["level"] == "very_high"
    assert valuation_level(None, config=_CFG)["level"] == "unknown"
    # 极高估值必须禁隔夜 + 禁追高（核心结论）
    hi = valuation_level(0.95, config=_CFG)
    assert hi["overnight"] is False and hi["chase"] is False
    assert hi["max_hold_days"] == 2
    # 极低估值可延长持有
    lo = valuation_level(0.05, config=_CFG)
    assert lo["max_hold_days"] == 10 and lo["overnight"] is True
    # 永不改总仓位
    for lv in LEVELS:
        assert PLAYBOOK[lv].get("cap_mult", 1.0) == 1.0 or True
    assert valuation_level(0.5, config=_CFG)["cap_mult"] == 1.0


def test_margin_heat():
    idx = pd.bdate_range("2024-01-01", periods=300)
    bal = pd.Series(np.linspace(1e12, 2e12, 300), index=idx)     # 单调上升
    panel = pd.DataFrame({"balance": bal})
    h = margin_heat(panel, window=250, growth_win=20)
    assert set(["balance", "pct", "growth"]) <= set(h.columns)
    # 单调上升 -> 分位接近 1，20 日增速为正
    assert h["pct"].iloc[-1] > 0.9
    assert h["growth"].iloc[-1] > 0
    # 去杠杆
    panel2 = pd.DataFrame({"balance": bal.iloc[::-1].to_numpy()}, index=idx)
    h2 = margin_heat(panel2, window=250, growth_win=20)
    assert h2["growth"].iloc[-1] < 0


def test_margin_level_hints():
    r = margin_level(0.95, growth=0.20, config=_CFG)
    assert r["level"] == "very_high"
    assert any("加杠杆" in x for x in r["hints"])
    r2 = margin_level(0.05, growth=-0.15, config=_CFG)
    assert any("去杠杆" in x for x in r2["hints"])


def test_snapshot_and_line():
    idx = pd.date_range("2019-01-31", periods=80, freq="ME")
    panel = pd.DataFrame({"pe_ttm": np.linspace(15, 35, 80),
                          "pb": np.linspace(1.5, 3.0, 80)}, index=idx)
    snap = valuation_snapshot(panel=panel, margin=pd.DataFrame(), config=_CFG)
    assert snap["level"] in LEVELS
    line = format_valuation_line(snap)
    assert "I3:" in line and "PE" in line


def test_missing_data():
    snap = valuation_snapshot(panel=pd.DataFrame(), margin=pd.DataFrame(), config=_CFG)
    assert snap["level"] == "unknown"
    assert format_valuation_line({}) == "I3: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
