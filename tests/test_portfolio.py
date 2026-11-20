"""F6 仓位/风险预算测试。

用法: py tests/test_portfolio.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.portfolio import (  # noqa: E402
    combine_caps,
    count_sectors,
    drawdown_scale,
    kelly_fraction,
    risk_based_fraction,
    sector_room,
    vol_target_fraction,
)


def test_kelly_monotonic_and_capped():
    # p=0.5,b=1 → f=0；p=0.6,b=1.5 → 0.6−0.4/1.5=0.333 → 受 cap 0.25 限制
    assert abs(kelly_fraction(0.5, 1.0)) < 1e-12
    assert abs(kelly_fraction(0.6, 1.5, cap=0.25) - 0.25) < 1e-12
    assert abs(kelly_fraction(0.6, 1.5, cap=0.9) - (0.6 - 0.4 / 1.5)) < 1e-12
    assert kelly_fraction(0.3, 1.0) == 0.0      # 负期望
    assert kelly_fraction(0.6, 0.0) == 0.0      # b 非法


def test_risk_based_fraction():
    assert abs(risk_based_fraction(0.02, 0.08) - 0.25) < 1e-12
    assert abs(risk_based_fraction(0.02, 0.04) - 0.5) < 1e-12
    assert risk_based_fraction(0.02, 0.0) == 0.0


def test_vol_target_and_drawdown():
    assert abs(vol_target_fraction(0.20, 0.40) - 0.5) < 1e-12
    assert vol_target_fraction(0.60, 0.20, cap=1.0) == 1.0
    assert drawdown_scale(-0.05) == 1.0
    assert drawdown_scale(-0.16) == 0.5
    assert drawdown_scale(-0.30) == 0.0


def test_sector_room_and_combine():
    counts = count_sectors(["600000", "000001", "600002"], {"600000": "A", "000001": "A"})
    assert counts == {"A": 2, "未知": 1}
    assert sector_room(counts, "A", 2) is False
    assert sector_room(counts, "A", 3) is True
    assert sector_room(counts, "B", None) is True
    assert abs(combine_caps(0.7, 0.25, None) - 0.25) < 1e-12
    assert combine_caps(None, None) == 1.0


def test_engine_risk_sizing():
    import copy

    import pandas as _pd

    from src.backtest.engine import BacktestEngine
    from src.config import CONFIG

    n = 60
    dates = _pd.bdate_range("2024-01-01", periods=n)
    px = 10.0
    df = _pd.DataFrame({
        "date": dates, "open": px, "high": px * 1.005, "low": px * 0.995, "close": px,
        "volume": 1e7, "amount": 1e8, "pct_chg": 0.0, "turnover": 0.05,
    })
    sig = _pd.DataFrame([{"date": dates[40], "code": "600000", "action": "buy",
                          "weight": None}])
    cap = _pd.DataFrame({"date": dates, "cap": 1.0})
    cfg = copy.deepcopy(CONFIG)
    cfg["position"]["max_positions"] = 2
    res = BacktestEngine(cfg).run(
        {"600000": df}, sig, initial_capital=1_000_000, max_hold_days=5,
        stop_loss_pct=0.10, take_profit_pct=0.50, block_limit_up_buy=False,
        cap_series=cap, risk_per_trade=0.02,
    )
    buy = res.trades[res.trades["action"] == "buy"].iloc[0]
    frac = float(buy["amount"]) / 1_000_000
    # 风险 2% / 止损 10% → 目标仓位 20%（受 cap 与单票上限取 min）
    assert 0.19 <= frac <= 0.21, frac


def test_engine_dd_halt_blocks_new_buys():
    import copy

    import pandas as _pd

    from src.backtest.engine import BacktestEngine
    from src.config import CONFIG

    n = 80
    dates = _pd.bdate_range("2024-01-01", periods=n)
    closes = [10.0] * n
    for i in range(41, n):            # 第 41 天起连续下跌，制造回撤
        closes[i] = round(closes[i - 1] * 0.94, 2)
    df = _pd.DataFrame({
        "date": dates, "open": closes, "high": [c * 1.005 for c in closes],
        "low": [c * 0.995 for c in closes], "close": closes,
        "volume": 1e7, "amount": [c * 1e7 for c in closes],
        "pct_chg": _pd.Series(closes).pct_change().fillna(0).values * 100.0,
        "turnover": 0.05,
    })
    sig = _pd.DataFrame([
        {"date": dates[40], "code": "600000", "action": "buy", "weight": None},
        {"date": dates[60], "code": "600000", "action": "buy", "weight": None},
    ])
    cap = _pd.DataFrame({"date": dates, "cap": 1.0})
    cfg = copy.deepcopy(CONFIG)
    cfg["position"]["max_positions"] = 2
    res = BacktestEngine(cfg).run(
        {"600000": df}, sig, initial_capital=1_000_000, max_hold_days=60,
        stop_loss_pct=0.50, take_profit_pct=9.0, block_limit_up_buy=False,
        cap_series=cap, dd_halve=0.05, dd_halt=0.10,
    )
    buys = res.trades[res.trades["action"] == "buy"]
    assert len(buys) == 1, len(buys)   # 回撤超 10% 后停止开新仓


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
