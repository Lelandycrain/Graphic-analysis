"""F9 排雷/尾部风险测试。

用法: py tests/test_tail_risk.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.tail_risk import (  # noqa: E402
    compute_flags,
    loss_concentration,
    should_veto,
    tail_stats,
    veto_reasons,
)


def _frame(closes, dates=None):
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    dates = pd.bdate_range("2024-01-01", periods=n) if dates is None else dates
    return pd.DataFrame({
        "date": dates, "open": closes, "high": closes * 1.01,
        "low": closes * 0.99, "close": closes,
        "volume": np.full(n, 1e7), "amount": closes * 1e7,
        "pct_chg": pd.Series(closes).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.05),
    })


def test_new_listing_and_veto():
    df = _frame([10.0] * 30)
    f = compute_flags(df, 29, "600000")
    assert f["new_listing"] is True
    assert should_veto(f) is True
    assert any("次新" in r for r in veto_reasons(f))

    f2 = compute_flags(_frame([10.0] * 80), 79, "600000")
    assert f2["new_listing"] is False
    assert should_veto(f2) is False


def test_limit_down_and_break():
    closes = [10.0] * 79 + [9.0]          # 最后一天 −10%
    df = _frame(closes)
    f = compute_flags(df, 79, "600000")
    assert f["limit_down_recent"] is True
    assert should_veto(f) is True

    # 破位：收盘远低于 MA20（MA20 尚未跟上）
    closes2 = [10.0] * 79 + [7.0]
    f2 = compute_flags(_frame(closes2), 79, "600000")
    assert f2["ma_break"] is True
    assert should_veto(f2) is True


def test_deviation_and_suspension():
    closes = [10.0] * 70 + [10.0 * (1.09 ** k) for k in range(1, 11)]   # 10 日 +137%
    df = _frame(closes)
    f = compute_flags(df, 79, "600000", market_ret10=0.0)
    assert f["dev10"] > 1.0
    assert f["dev_severe"] is True
    assert should_veto(f) is True

    # 停牌复牌：最近 5 根内出现 30 天断档
    d1 = list(pd.bdate_range("2024-01-01", periods=79))
    d1.append(pd.Timestamp(d1[-1]) + pd.Timedelta(days=30))
    df2 = _frame([10.0] * 80, dates=d1)
    f2 = compute_flags(df2, 79, "600000")
    assert f2["suspended"] is True

    # 长假（9 天）不应误判为停牌
    d3 = list(pd.bdate_range("2024-01-02", periods=30)) + \
         list(pd.bdate_range("2024-02-21", periods=50))
    df3 = _frame([10.0] * 80, dates=d3)
    assert compute_flags(df3, 79, "600000")["suspended"] is False


def test_tail_and_concentration():
    r = np.array([0.05, 0.02, -0.01, -0.02, -0.10, -0.30])
    t = tail_stats(r)
    assert t["n"] == 6 and t["worst"] == -0.30
    assert t["p5"] <= t["median"]

    pnl = np.array([-100.0] * 18 + [-1000.0] * 2 + [500.0] * 20)
    c = loss_concentration(pnl, top_frac=0.10)
    assert c["n_loss"] == 20
    assert abs(c["share_top"] - 2000.0 / 3800.0) < 1e-9
    assert 0.2 < c["share_top1"] < 0.3       # 单笔最大 ≈ 1000/3800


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
