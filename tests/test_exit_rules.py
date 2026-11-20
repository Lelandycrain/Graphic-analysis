"""F3 出场规则测试：ATR 止损边界、R 倍数止盈、引擎接入。

用法: py tests/test_exit_rules.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.backtest.engine import BacktestEngine  # noqa: E402
from src.strategy.exit_rules import (  # noqa: E402
    adaptive_stop_pct,
    atr,
    atr_stop_and_target,
    take_profit_for,
)


def _daily(close, high=None, low=None):
    close = np.asarray(close, dtype=float)
    n = len(close)
    if high is None:
        high = close * 1.005
    if low is None:
        low = close * 0.995
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": close, "high": high, "low": low, "close": close,
        "volume": np.full(n, 1e6), "amount": close * 1e6,
        "pct_chg": pd.Series(close).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.1),
    })


def test_atr_stop_bounds_by_board():
    # 低波动：ATR/close≈1% -> 2×ATR=2%，被下限夹住（主板 5%，创业板 10%）
    flat = _daily(np.full(40, 10.0), high=np.full(40, 10.05), low=np.full(40, 9.95))
    s_main = adaptive_stop_pct(flat, "600000", k=2.0)
    s_cyb = adaptive_stop_pct(flat, "300750", k=2.0)
    assert 0.05 <= s_main <= 0.09
    assert 0.10 <= s_cyb <= 0.18
    assert s_cyb > s_main

    # 高波动：ATR/close≈16% -> 2×ATR=32%，被上限夹住（主板 9%）
    wild = _daily(np.full(40, 10.0), high=np.full(40, 10.8), low=np.full(40, 9.2))
    assert abs(adaptive_stop_pct(wild, "600000", k=2.0) - 0.09) < 1e-9
    assert abs(adaptive_stop_pct(wild, "300750", k=2.0) - 0.18) < 1e-9


def test_take_profit_r_multiple():
    assert abs(take_profit_for(0.05, 2.0) - 0.10) < 1e-12
    assert abs(take_profit_for(0.09, 3.0) - 0.27) < 1e-12
    stop, tp = atr_stop_and_target(_daily(np.full(40, 10.0)), "600000", k=2.0, r_multiple=2.0)
    assert 0.05 <= stop <= 0.09
    assert abs(tp - stop * 2.0) < 1e-9


def test_atr_stop_is_wider_than_fixed_on_chinext():
    """创业板低波动 -> ATR 止损被夹到 10%；同一笔 -7% 波动不被止损，而固定 5% 会止损。"""
    n = 32
    close = np.full(n, 10.0)
    close[25:] = 9.3   # 买入后第 5 个交易日下跌 7%
    df = _daily(close)
    sig = pd.DataFrame([{"date": df["date"].iloc[20], "code": "300750", "action": "buy"}])

    fixed = BacktestEngine().run(
        {"300750": df.copy()}, sig.copy(), max_hold_days=10, stop_loss_pct=0.05,
        take_profit_pct=0.10, block_limit_up_buy=True,
    )
    atr_run = BacktestEngine().run(
        {"300750": df.copy()}, sig.copy(), max_hold_days=10, stop_loss_pct=0.05,
        take_profit_pct=0.10, stop_mode="atr", atr_k=2.0, tp_r=3.0, block_limit_up_buy=True,
    )

    fixed_sells = fixed.trades[fixed.trades["action"] == "sell"]
    atr_sells = atr_run.trades[atr_run.trades["action"] == "sell"]
    assert len(fixed_sells) == 1 and len(atr_sells) == 1
    assert pd.Timestamp(fixed_sells.iloc[0]["date"]) == pd.Timestamp(df["date"].iloc[25])
    assert pd.Timestamp(atr_sells.iloc[0]["date"]) > pd.Timestamp(df["date"].iloc[25])


def test_time_stop_exits_losing_position():
    """持有满 N 天仍亏损 -> 时间止损（优先于到期）。"""
    n = 20
    close = np.full(n, 10.0)
    close[10:] = 9.7      # -3%，未触发 5% 止损
    df = _daily(close)
    sig = pd.DataFrame([{"date": df["date"].iloc[9], "code": "600000", "action": "buy"}])
    res = BacktestEngine().run(
        {"600000": df.copy()}, sig.copy(), max_hold_days=10, stop_loss_pct=0.05,
        take_profit_pct=0.10, time_stop_days=2, block_limit_up_buy=True,
    )
    sells = res.trades[res.trades["action"] == "sell"]
    assert len(sells) == 1
    assert sells.iloc[0]["reason"] == "时间止损"
    assert pd.Timestamp(sells.iloc[0]["date"]) == pd.Timestamp(df["date"].iloc[11])


def test_engine_allocates_by_total_cap():
    """总仓位 cap 应按 max_positions 分配，不能被子票上限压成 30%（回归测试）。"""
    import pandas as _pd

    dates = _pd.bdate_range("2024-01-01", periods=4)

    def flat():
        return _pd.DataFrame({
            "date": dates, "open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0,
            "volume": 1e6, "amount": 1e7, "pct_chg": 0.0, "turnover": 0.05,
        })

    data = {c: flat() for c in ["600000", "000001", "600010", "000002"]}
    sig = _pd.DataFrame([{"date": dates[1], "code": c, "action": "buy"} for c in data])
    res = BacktestEngine().run(
        data, sig, daily_cycle=None, max_hold_days=2,
        stop_loss_pct=0.99, take_profit_pct=0.99,
        block_limit_up_buy=True, initial_capital=1_000_000,
    )
    buys = res.trades[res.trades["action"] == "buy"]
    assert len(buys) == 4
    # fermentation cap=0.7, max_positions=4, max_single=0.3 → 每票 17.5% ≈ 175k
    assert buys["amount"].between(170_000, 182_000).all()


def test_engine_cap_series_overrides_cycle():
    """外部 cap_series 应覆盖 cycle_cap（取 min）。"""
    import pandas as _pd

    dates = _pd.bdate_range("2024-01-01", periods=4)

    def flat():
        return _pd.DataFrame({
            "date": dates, "open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0,
            "volume": 1e6, "amount": 1e7, "pct_chg": 0.0, "turnover": 0.05,
        })

    data = {c: flat() for c in ["600000", "000001"]}
    sig = _pd.DataFrame([{"date": dates[1], "code": c, "action": "buy"} for c in data])
    cap_series = _pd.DataFrame({"date": [dates[1]], "cap": [0.2]})
    res = BacktestEngine().run(
        data, sig, daily_cycle=None, max_hold_days=2,
        stop_loss_pct=0.99, take_profit_pct=0.99,
        block_limit_up_buy=True, initial_capital=1_000_000,
        cap_series=cap_series,
    )
    buys = res.trades[res.trades["action"] == "buy"]
    assert len(buys) == 2
    # cycle 0.7 与外部 0.2 取 min → 0.2；每票 0.2/4 = 5% ≈ 50k
    assert buys["amount"].between(48_000, 52_000).all()


def test_forward_mfe_mae_and_simulate_exit():
    from src.strategy.exit_rules import forward_mfe_mae, simulate_exit

    # 收盘 10；未来 3 日 high 峰值在 +2 日（12.6），low 最低在 +1 日（9.0）
    closes = [10, 9.6, 12.0, 11.0, 10.5]
    highs = [10.1, 9.7, 12.6, 11.2, 10.6]
    lows = [9.9, 9.0, 11.0, 10.0, 10.0]
    df = _daily(closes, high=highs, low=lows)
    fm = forward_mfe_mae(df, horizon=3)
    assert abs(fm["mfe"].iloc[0] - (12.6 / 10 - 1)) < 1e-9
    assert abs(fm["mae"].iloc[0] - (9.0 / 10 - 1)) < 1e-9
    assert fm["t_peak"].iloc[0] == 2.0

    # 止损 5%：第 2 日收盘 12.0 已止盈？先触止损：-5% 在 +1 日（9.6/10-1=-4%）未触发
    r = simulate_exit(df, 0, stop_pct=0.05, take_profit_pct=0.10, max_hold=3, cost=0.0)
    assert r["reason"] == "tp" and abs(r["ret"] - 0.20) < 1e-9

    down = _daily([10, 9.4, 9.2, 9.0])
    r2 = simulate_exit(down, 0, stop_pct=0.05, take_profit_pct=0.99, max_hold=3, cost=0.0)
    assert r2["reason"] == "stop" and abs(r2["ret"] + 0.06) < 1e-9


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
