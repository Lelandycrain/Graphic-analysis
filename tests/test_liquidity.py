"""F8 可成交性与流动性测试。

用法: py tests/test_liquidity.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.liquidity import (  # noqa: E402
    capacity_days,
    fill_feasibility,
    is_limit_down_close,
    is_limit_up_close,
    is_yizi,
    liquidity_bucket,
    max_order_value,
    overnight_gap,
    participation,
)

LIM = lambda code: 0.10  # noqa: E731


def test_yizi_and_limit_boards():
    prev = 10.0
    yizi = pd.Series({"open": 11.0, "high": 11.0, "low": 11.0, "close": 11.0, "pct_chg": 10.0})
    assert is_yizi(yizi, "600000", LIM) is True
    assert is_limit_up_close(yizi, prev, "600000", LIM) is True

    normal = pd.Series({"open": 10.2, "high": 10.9, "low": 10.1, "close": 10.95, "pct_chg": 9.5})
    assert is_yizi(normal, "600000", LIM) is False
    assert is_limit_up_close(normal, prev, "600000", LIM) is False

    down = pd.Series({"open": 9.2, "high": 9.3, "low": 9.0, "close": 9.0, "pct_chg": -10.0})
    assert is_limit_down_close(down, prev, "600000", LIM) is True


def test_gap_and_participation():
    assert abs(overnight_gap(10.3, 10.0) - 0.03) < 1e-12
    assert abs(participation(250_000, 1e8) - 0.0025) < 1e-12
    assert abs(max_order_value(1e8, 0.01) - 1e6) < 1e-9
    assert abs(capacity_days(250_000, 1e7, 0.01) - 2.5) < 1e-12   # 10万上限 → 2.5 天


def test_buckets_and_feasibility():
    assert liquidity_bucket(3e7) == "S<0.5亿"
    assert liquidity_bucket(2e9) == "XXL≥10亿"
    f = fill_feasibility(250_000, 1.7e8, 0.01)
    assert f["feasible"] is True and f["within_slip_budget"] is True
    f2 = fill_feasibility(5e6, 1e7, 0.01)
    assert f2["feasible"] is False and f2["days"] > 1


def test_engine_entry_price_mode():
    import copy

    from src.backtest.engine import BacktestEngine
    from src.config import CONFIG

    n = 60
    dates = pd.bdate_range("2024-01-01", periods=n)
    df = pd.DataFrame({
        "date": dates, "open": 10.0, "high": 10.6, "low": 9.9, "close": 10.5,
        "volume": 1e7, "amount": 1e8, "pct_chg": 5.0, "turnover": 0.05,
    })
    sig = pd.DataFrame([{"date": dates[40], "code": "600000", "action": "buy",
                         "weight": None}])
    cfg = copy.deepcopy(CONFIG)
    cfg["position"]["max_positions"] = 2
    cap = pd.DataFrame({"date": dates, "cap": 1.0})
    cfg["backtest"]["slippage"] = 0.0
    cfg["backtest"]["commission_rate"] = 0.0

    r_close = BacktestEngine(cfg).run({"600000": df}, sig, max_hold_days=5,
                                     stop_loss_pct=0.9, take_profit_pct=9.0,
                                     block_limit_up_buy=False, cap_series=cap)
    r_open = BacktestEngine(cfg).run({"600000": df}, sig, max_hold_days=5,
                                    stop_loss_pct=0.9, take_profit_pct=9.0,
                                    block_limit_up_buy=False, cap_series=cap,
                                    entry_price_mode="open")
    p_close = float(r_close.trades.iloc[0]["price"])
    p_open = float(r_open.trades.iloc[0]["price"])
    assert abs(p_close - 10.5) < 1e-6
    assert abs(p_open - 10.0) < 1e-6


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
