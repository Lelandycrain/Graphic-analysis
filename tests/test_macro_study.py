"""M1 分档验证模块测试：point-in-time、滞后对齐、涨停事件、显著性、结论。

用法: py tests/test_macro_study.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.macro_regime_study import (  # noqa: E402
    limit_up_events,
    macro_feature_series,
    market_returns,
    permutation_p,
    regime_performance,
    regime_series,
    run_study,
    verdict,
    welch_t,
)


def _panel(n=80, qvix_flat=12.0, qvix_jump_at=None, qvix_jump_to=40.0):
    dates = pd.bdate_range("2020-01-01", periods=n)
    qvix = np.full(n, qvix_flat)
    if qvix_jump_at is not None:
        qvix[qvix_jump_at:] = qvix_jump_to
    return pd.DataFrame({
        "us10y": np.full(n, 3.0),
        "cny": np.full(n, 7.0),
        "qvix_50": qvix,
    }, index=dates)


def _stock(closes, code="600000"):
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    opens = np.concatenate([[closes[0]], closes[:-1]])
    return pd.DataFrame({
        "date": pd.bdate_range("2020-01-01", periods=n),
        "open": opens, "high": np.maximum(opens, closes) * 1.001,
        "low": np.minimum(opens, closes) * 0.999, "close": closes,
        "volume": np.full(n, 1e6), "amount": closes * 1e6,
        "pct_chg": pd.Series(closes).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.05),
    })


def test_features_are_point_in_time():
    n = 40
    panel = _panel(n=n)
    panel["dxy"] = 100.0
    panel.iloc[30:, panel.columns.get_loc("dxy")] = 110.0   # 第 30 天跳升
    f = macro_feature_series(panel)
    # 第 29 天：窗口内都是 100 -> 0 变化（不能"看到"第 30 天的跳升）
    assert abs(f["dxy_chg_20d"].iloc[29]) < 1e-12
    # 第 30 天：20 日前是 100，当天 110 -> +10%
    assert abs(f["dxy_chg_20d"].iloc[30] - 0.10) < 1e-9


def test_regime_series_shift_prevents_lookahead():
    panel = _panel(n=80, qvix_jump_at=40, qvix_jump_to=40.0)
    r0 = regime_series(panel, shift_bars=0)
    r1 = regime_series(panel, shift_bars=1)
    assert r0.loc[panel.index[40]] == "risk_off"          # 当天就反映
    assert r1.loc[panel.index[40]] == "risk_on"           # T 日只能用 T−1
    assert r1.loc[panel.index[41]] == "risk_off"          # 次日才可用
    assert r0.loc[panel.index[10]] == "risk_on"


def test_limit_up_events_and_forward_returns():
    # 第 10/20 天涨停（+10%），第 30 天再涨停但后面数据不足
    closes = [10.0] * 10 + [11.0, 10.8, 10.9, 11.0] + [10.0] * 6 + [11.0, 10.5, 10.4, 10.3] + [10.0] * 6
    closes += [11.0, 10.0]
    df = _stock(closes)
    ev = limit_up_events({"600000": df}, horizons=(1, 3))
    assert len(ev) == 3
    assert set(ev["code"]) == {"600000"}
    first = ev.iloc[0]
    # 第 10 天收 11.0（涨停），次日收 10.8 -> -1.818%
    assert abs(first["ret_1d"] - (10.8 / 11.0 - 1)) < 1e-9
    # 创业板阈值 19.5%：同样的 +10% 不算涨停
    ev_cyb = limit_up_events({"300750": df}, horizons=(1,))
    assert ev_cyb.empty


def test_market_returns_equal_weight():
    a = _stock([10, 11, 12], code="600000")
    b = _stock([10, 9, 9.5], code="000001")
    s = market_returns({"600000": a, "000001": b})
    assert len(s) == 3
    assert abs(s.iloc[1] - ((0.10 + -0.10) / 2)) < 1e-9


def test_welch_and_permutation():
    rng = np.random.default_rng(0)
    a = rng.normal(0.02, 0.01, 200)
    b = rng.normal(0.02, 0.01, 200)
    assert abs(welch_t(a, b)) < 3.0          # 同分布 -> t 不应显著
    assert permutation_p(a, b, n_perm=500) > 0.05

    c = rng.normal(-0.02, 0.01, 200)
    assert welch_t(c, a) < -5
    assert permutation_p(c, a, n_perm=500) < 0.01


def test_regime_performance_and_verdict():
    dates = pd.bdate_range("2020-01-01", periods=60)
    regimes = pd.Series(["risk_on"] * 30 + ["risk_off"] * 30, index=dates)
    ev = pd.DataFrame({
        "code": ["600000"] * 60,
        "date": dates,
        "ret_1d": [0.01] * 30 + [-0.015] * 30,
    })
    perf = regime_performance(ev, regimes, horizon=1, n_perm=300)
    on = perf.set_index("regime").loc["risk_on"]
    off = perf.set_index("regime").loc["risk_off"]
    assert on["mean_ret"] == 0.01 and off["mean_ret"] == -0.015
    assert off["gap_vs_baseline"] < 0
    text = verdict(perf, 1)
    assert "M1 有效" in text
    assert verdict(pd.DataFrame(), 1) == "样本不足，无法判定"


def test_run_study_end_to_end():
    panel = _panel(n=60)
    stocks = {
        "600000": _stock([10.0] * 10 + [11.0] * 5 + [10.0] * 45),
        "000001": _stock([10.0] * 20 + [9.0] * 5 + [10.0] * 35),
    }
    res = run_study(stocks, panel, horizons=(1, 3), shift_bars=1)
    assert res["event_count"] >= 1
    assert isinstance(res["verdicts"], dict) and 1 in res["verdicts"]
    assert not res["market_stats"].empty
    assert set(res["performance"]).issubset({1, 3})


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
