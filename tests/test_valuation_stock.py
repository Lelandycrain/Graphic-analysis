"""C3 个股估值与安全边际测试（**不联网**）。

用法: py tests/test_valuation_stock.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.stock_valuation import (  # noqa: E402
    LEVELS,
    PLAYBOOK,
    format_stock_valuation_line,
    safety_level,
    valuation_percentile,
)

_CFG = {"stock_valuation": {"window": 750, "very_cheap": 0.10, "cheap": 0.30,
                            "high": 0.70, "very_high": 0.90}}


def _val(n=900, start=10.0, step=0.01):
    idx = pd.bdate_range("2020-01-02", periods=n)
    pe = np.linspace(start, start + step * n, n)
    return pd.DataFrame({"pe_ttm": pe, "pb": pe / 5, "peg": 1.2,
                         "mv": 1e10, "close": 100.0}, index=idx)


def test_percentile_no_lookahead_and_positive_only():
    df = _val()
    out = valuation_percentile(df, window=250)
    assert "pe_ttm_pct" in out.columns and "pb_pct" in out.columns
    # 单调上升 -> 当前值就是窗口内最高 -> 分位 1.0
    assert abs(float(out["pe_ttm_pct"].iloc[-1]) - 1.0) < 1e-9
    # 截断后同位置分位不变（无未来函数）
    cut = valuation_percentile(df.iloc[:800], window=250)
    assert abs(float(out["pe_ttm_pct"].iloc[799]) - float(cut["pe_ttm_pct"].iloc[799])) < 1e-12
    # PE<=0 的分位必须为空（亏损时估值分位无意义）
    df2 = df.copy()
    df2.loc[df2.index[-5:], "pe_ttm"] = -3.0
    out2 = valuation_percentile(df2, window=250)
    assert np.isnan(float(out2["pe_ttm_pct"].iloc[-1]))


def test_safety_levels():
    assert safety_level(0.05, config=_CFG)["level"] == "very_cheap"
    assert safety_level(0.20, config=_CFG)["level"] == "cheap"
    assert safety_level(0.50, config=_CFG)["level"] == "mid"
    assert safety_level(0.80, config=_CFG)["level"] == "expensive"
    hi = safety_level(0.95, config=_CFG)
    assert hi["level"] == "very_expensive"
    # 极高估值必须禁追高 + 禁隔夜（核心结论）
    assert hi["chase"] is False and hi["overnight"] is False
    assert hi["max_hold_days"] == 2
    # 极低估值可放宽
    lo = safety_level(0.05, config=_CFG)
    assert lo["max_hold_days"] == 10 and lo["overnight"] is True
    assert safety_level(None, config=_CFG)["level"] == "unknown"


def test_cap_mult_always_one():
    for pct in (0.02, 0.2, 0.5, 0.8, 0.98, None):
        assert safety_level(pct, config=_CFG)["cap_mult"] == 1.0
    for lv in LEVELS:
        assert PLAYBOOK[lv].get("cap_mult", 1.0) == 1.0


def test_pb_divergence_and_peg_hints():
    r = safety_level(0.20, pb_pct=0.85, peg=0.8, config=_CFG)
    assert any("背离" in x for x in r["hints"])
    assert any("PEG" in x for x in r["hints"])
    r2 = safety_level(0.20, pb_pct=0.25, peg=-3.0, config=_CFG)
    assert any("PEG 为负" in x for x in r2["hints"])


def test_format_line():
    r = safety_level(0.05, pb_pct=0.08, peg=0.9, config=_CFG)
    line = format_stock_valuation_line({"symbol": "600519", "pe_ttm": 20.5,
                                        "pb": 6.1, **r})
    assert line.startswith("C3[600519]") and "分位" in line
    assert "unknown" in format_stock_valuation_line({"symbol": "000001",
                                                     **safety_level(None, config=_CFG)})
    assert format_stock_valuation_line({}) == "C3: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
