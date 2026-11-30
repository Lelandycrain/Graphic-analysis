"""绩效扩展指标（Sortino/Calmar/最大连亏/换手/仓位）与引擎前视自检测试。

用法: py tests/test_metrics_extra.py   （也兼容 pytest）
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.backtest.engine import BacktestEngine, check_lookahead  # noqa: E402
from src.backtest.metrics import compute_metrics  # noqa: E402
from src.config import CONFIG  # noqa: E402


def _eq(vals, pos=None):
    return pd.DataFrame({"date": pd.bdate_range("2026-01-01", periods=len(vals)),
                         "equity": vals,
                         "positions_value": pos if pos is not None else [0.0] * len(vals)})


def test_metrics_extended_fields():
    eq = _eq([1_000_000, 1_050_000, 1_020_000, 1_080_000, 1_060_000])
    tr = pd.DataFrame([
        {"date": "2026-01-02", "code": "600000", "action": "sell", "pnl": 500.0, "amount": 10_000},
        {"date": "2026-01-03", "code": "000001", "action": "sell", "pnl": -200.0, "amount": 8_000},
        {"date": "2026-01-05", "code": "300750", "action": "sell", "pnl": -300.0, "amount": 9_000},
    ])
    m = compute_metrics(eq, tr, 1_000_000)
    for k in ("sortino", "calmar", "max_consec_loss", "payoff", "turnover", "exposure"):
        assert k in m, k
    assert m["max_consec_loss"] == 2
    assert abs(m["turnover"] - (27_000 / eq["equity"].mean())) < 1e-6
    assert m["avg_loss"] == -250.0 and m["avg_win"] == 500.0
    assert abs(m["payoff"] - 2.0) < 1e-9


def test_metrics_empty_inputs():
    m = compute_metrics(pd.DataFrame(), pd.DataFrame(), 1_000_000)
    assert m["sortino"] == 0.0 and m["calmar"] == 0.0 and m["max_consec_loss"] == 0


def test_check_lookahead_detects_future_signal():
    df = pd.DataFrame({"date": pd.bdate_range("2026-01-01", periods=5),
                       "close": 10.0, "open": 10.0, "high": 10.0, "low": 10.0})
    good = pd.DataFrame([{"date": "2026-01-03", "code": "600000", "action": "buy"}])
    assert check_lookahead({"600000": df}, good) == []
    late = pd.DataFrame([{"date": "2026-02-01", "code": "600000", "action": "buy"}])
    assert any("前视偏差" in x for x in check_lookahead({"600000": df}, late))
    missing = pd.DataFrame([{"date": "2026-01-03", "code": "000002", "action": "buy"}])
    assert any("无行情股票" in x for x in check_lookahead({"600000": df}, missing))


def _flat_df(n=40, px=10.0, **kw):
    dates = pd.bdate_range("2026-01-01", periods=n)
    return pd.DataFrame({"date": dates, "open": kw.get("open", px),
                         "high": kw.get("high", px * 1.005),
                         "low": kw.get("low", px * 0.995),
                         "close": kw.get("close", px), "volume": 1e7,
                         "amount": 1e8, "pct_chg": 0.0, "turnover": 0.05})


def test_engine_open_board_rebuy_allows_fill():
    cfg = copy.deepcopy(CONFIG)
    cfg["position"]["max_positions"] = 2
    n, px = 40, 10.0
    up = round(px * 1.1, 2)                     # 11.00
    df = _flat_df(n=n, px=px)
    # 信号日：收盘封涨停 11.00，但盘中最低 10.40（开过板）
    i = 20
    df.loc[i, ["open", "high", "low", "close"]] = [10.6, up, 10.40, up]
    sig = pd.DataFrame([{"date": df.loc[i, "date"], "code": "600000", "action": "buy"}])
    cap = pd.DataFrame({"date": df["date"], "cap": 1.0})
    base = BacktestEngine(cfg).run({"600000": df}, sig, initial_capital=1_000_000,
                                   max_hold_days=2, block_limit_up_buy=True,
                                   cap_series=cap, warn_lookahead=False)
    assert len(base.trades) == 0                # 旧口径：封板买不进
    res = BacktestEngine(cfg).run({"600000": df}, sig, initial_capital=1_000_000,
                                  max_hold_days=2, block_limit_up_buy=True,
                                  cap_series=cap, allow_open_board_rebuy=True,
                                  warn_lookahead=False)
    buys = res.trades[res.trades["action"] == "buy"]
    assert len(buys) == 1
    assert abs(float(buys.iloc[0]["price"]) - up) < 1e-6       # 按涨停价成交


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
