"""F4/F5 因子检验与 walk-forward 辅助函数测试。

用法: py tests/test_research.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.backtest.walkforward import _slice_daily, _slice_signals  # noqa: E402
from src.research.factor_ic import (  # noqa: E402
    add_excess_forward,
    factor_frame,
    ic_summary,
    layer_table,
    rank_ic_series,
)


def _daily(closes):
    close = np.asarray(closes, dtype=float)
    n = len(close)
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
        "volume": np.full(n, 1e6), "amount": close * 1e6,
        "pct_chg": pd.Series(close).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.05),
    })


def _panel(n_days: int = 6, n_stocks: int = 50) -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", periods=n_days)
    rows = []
    for dt in dates:
        for k in range(n_stocks):
            rows.append({"date": dt, "ret_5d": float(k), "fwd_3d": float(k) * 0.001})
    return pd.DataFrame(rows)


def test_factor_frame_values():
    f = factor_frame(_daily([10, 11, 12, 13, 14, 15, 16]))
    assert abs(f["ret_5d"].iloc[5] - (15 / 10 - 1)) < 1e-9
    assert pd.isna(f["ret_20d"].iloc[6])
    assert abs(f["fwd_1d"].iloc[4] - (15 / 14 - 1)) < 1e-9
    assert abs(f["fwd_3d"].iloc[2] - (15 / 12 - 1)) < 1e-9


def test_rank_ic_perfect_and_sign():
    dates = pd.bdate_range("2024-01-01", periods=8)
    rows = []
    for dt in dates:
        for k in range(30):
            rows.append({"date": dt, "f": float(k), "y": float(k) * 0.01})
    panel = pd.DataFrame(rows)

    ic = rank_ic_series(panel, "f", "y", min_n=10)
    assert len(ic) == 8
    assert np.allclose(ic.values, 1.0)

    ic_neg = rank_ic_series(panel.assign(y=-panel["y"]), "f", "y", min_n=10)
    assert np.allclose(ic_neg.values, -1.0)

    # 样本不足时返回空，不崩溃
    assert rank_ic_series(panel.head(5), "f", "y", min_n=10).empty


def test_ic_summary_and_layers():
    clean = _panel()
    layers = layer_table(clean, factors=["ret_5d"], horizon=3)
    row = layers.iloc[0]
    assert row["q1"] < row["q2"] < row["q3"] < row["q4"] < row["q5"]
    assert row["spread"] > 0

    # 加噪后 IC 不应再是常数 1，才能计算 ICIR / t 值
    rng = np.random.default_rng(7)
    noisy = clean.copy()
    noisy["fwd_3d"] = clean["fwd_3d"] + rng.normal(0, 0.05, len(clean))
    summary = ic_summary(noisy, factors=["ret_5d"], horizons=(3,), min_n=10)
    assert len(summary) == 1
    row = summary.iloc[0]
    assert 0.0 < float(row["mean_ic"]) < 1.0
    assert row["t_stat"] is not None
    assert float(row["t_stat"]) > 0


def test_add_excess_forward():
    dates = pd.bdate_range("2024-01-01", periods=2)
    panel = pd.DataFrame([
        {"date": dates[0], "code": "A", "fwd_1d": 0.01},
        {"date": dates[0], "code": "B", "fwd_1d": 0.03},
        {"date": dates[1], "code": "A", "fwd_1d": 0.02},
        {"date": dates[1], "code": "B", "fwd_1d": 0.02},
    ])
    out = add_excess_forward(panel, (1,))
    day0 = out[out["date"] == dates[0]]["fwd_1d"].tolist()
    assert abs(day0[0] + 0.01) < 1e-12 and abs(day0[1] - 0.01) < 1e-12
    day1 = out[out["date"] == dates[1]]["fwd_1d"].tolist()
    assert abs(day1[0]) < 1e-12 and abs(day1[1]) < 1e-12


def test_walkforward_slice_helpers():
    d = _daily(np.linspace(10, 12, 20))
    sub_map = _slice_daily({"600000": d}, d["date"].iloc[0], d["date"].iloc[19])
    assert "600000" in sub_map and len(sub_map["600000"]) == 20
    # 少于 15 行的窗口直接跳过（避免指标无法计算）
    assert _slice_daily({"600000": d}, d["date"].iloc[0], d["date"].iloc[9]) == {}

    sig = pd.DataFrame([{"date": d["date"].iloc[3], "code": "600000", "action": "buy"}])
    assert _slice_signals(sig, d["date"].iloc[0], d["date"].iloc[2]).empty
    assert len(_slice_signals(sig, d["date"].iloc[0], d["date"].iloc[5])) == 1


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
