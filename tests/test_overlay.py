"""分档叠加回测测试（无未来函数 / 成本 / 指标）。

用法: py tests/test_overlay.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.overlay import cap_from_bucket, overlay_backtest, rolling_bucket  # noqa: E402


def test_no_lookahead():
    """cap(t) 只能在 t+1 生效。"""
    dates = pd.bdate_range("2024-01-01", periods=6)
    r = pd.Series([0.10] * 6, index=dates)          # 每天 +10%
    cap = pd.Series([0.0, 1.0, 1.0, 1.0, 1.0, 1.0], index=dates)
    df, m = overlay_backtest(r, cap, cost_bps=0.0, lag=1)
    # 第 1 天 cap=NaN→0；第 2 天用 cap(第1天)=0；第 3 天才用 cap(第2天)=1
    assert df["cap"].iloc[0] == 0.0
    assert abs(df["ret"].iloc[1]) < 1e-12
    assert abs(df["ret"].iloc[2] - 0.10) < 1e-12


def test_cost_on_switch():
    dates = pd.bdate_range("2024-01-01", periods=5)
    r = pd.Series([0.0] * 5, index=dates)
    cap = pd.Series([1.0] * 5, index=dates)
    df, m = overlay_backtest(r, cap, cost_bps=10.0, lag=0)
    # 第一天建仓：turnover=1 → 成本 10bp
    assert abs(df["cost"].iloc[0] - 0.001) < 1e-12
    assert abs(m["turnover"] - 1.0) < 1e-9


def test_bucket_and_cap_mapping():
    s = pd.Series(np.arange(100, 0, -1, dtype=float))  # 递减
    b = rolling_bucket(s, window=20, min_periods=20)
    cap = cap_from_bucket(b)
    assert b.dropna().between(1, 5).all()
    assert cap.dropna().between(0.2, 0.8).all()
    # 最低分位应落到 1 档（0.2）
    assert b.dropna().iloc[-1] == 1


def test_metrics_consistency():
    dates = pd.bdate_range("2024-01-01", periods=252)
    r = pd.Series([0.001] * 252, index=dates)
    cap = pd.Series([1.0] * 252, index=dates)
    _, m = overlay_backtest(r, cap, cost_bps=0.0, lag=0)
    assert abs(m["total_return"] - round((1.001 ** 252) - 1, 4)) < 1e-9
    assert m["max_drawdown"] == 0.0
    assert m["avg_cap"] == 1.0


def test_smooth_cap_bounds_and_monotonic():
    from src.research.overlay import smooth_cap

    x = pd.Series([-5, -1.5, 0, 1.5, 5])
    cap = smooth_cap(x, lo=0.5, hi=1.0, scale=1.5)
    assert cap.between(0.5, 1.0).all()
    assert abs(cap.iloc[2] - 0.75) < 1e-9          # center → 中点
    assert cap.is_monotonic_increasing


def test_deadband_reduces_changes():
    from src.research.overlay import deadband

    t = pd.Series([0.5, 0.52, 0.55, 0.70, 0.68])
    d = deadband(t, band=0.1)
    assert d.iloc[0] == 0.5 and d.iloc[2] == 0.5   # 小变动忽略
    assert d.iloc[3] == 0.70                        # 超过 0.1 才调
    assert d.iloc[4] == 0.70


def test_build_ths_cap_bounds():
    from src.research.overlay import build_ths_cap

    rng = np.random.default_rng(0)
    dates = pd.bdate_range("2024-01-01", periods=420)
    panel = pd.DataFrame({
        "date": dates,
        "883992": rng.normal(0.8, 2.0, 420),
        "883404": rng.normal(0.0, 1.5, 420),
    })
    cap = build_ths_cap(panel, mode="blend")
    assert len(cap) == 420
    v = cap["cap"].dropna()
    assert v.between(0.3, 0.9).all()
    assert v.std() > 0
    q = build_ths_cap(panel, mode="q")["cap"].dropna()
    assert set(np.round(q.unique(), 2)).issubset({0.2, 0.3, 0.5, 0.7, 0.8})


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
