"""事后归因（post_attribution）测试：止损统计 / 回撤归因 / 集中度 / 信号成交 / IC。

用法: py tests/test_post_attribution.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.risk import post_attribution as A  # noqa: E402


def test_stop_loss_stats():
    closed = [
        {"code": "600000", "date": "2026-11-20", "pnl": -1000.0, "cost": 10.0,
         "shares": 1000, "reason": "止损"},
        {"code": "000001", "date": "2026-11-21", "pnl": 2000.0, "cost": 10.0,
         "shares": 1000, "reason": "止盈"},
        {"code": "300750", "date": "2026-11-22", "pnl": -500.0, "cost": 20.0,
         "shares": 500, "reason": "到期"},
    ]
    st = A.stop_loss_stats(closed)
    assert st["n_closed"] == 3 and st["n_stop"] == 1
    assert abs(st["stop_share"] - 1 / 3) < 1e-3
    assert st["worst"] == -1000.0
    assert abs(st["avg_pnl_pct"] - (-1000.0 / 10000.0)) < 1e-6
    assert A.stop_loss_stats(None)["n_closed"] == 0


def test_drawdown_window_and_attribution():
    eq = pd.DataFrame({
        "date": pd.bdate_range("2026-11-02", periods=6),
        "equity": [1_000_000, 1_100_000, 990_000, 950_000, 1_050_000, 1_120_000],
    })
    w = A.drawdown_window(eq)
    assert w["peak_date"] == "2026-11-03"
    assert w["trough_date"] == "2026-11-05"
    assert abs(w["depth"] - (950_000 / 1_100_000 - 1)) < 1e-6
    assert w["recovered"] is True
    trades = pd.DataFrame([
        {"date": "2026-11-04", "code": "600000", "action": "sell", "pnl": -60_000.0},
        {"date": "2026-11-05", "code": "000001", "action": "sell", "pnl": -40_000.0},
        {"date": "2026-11-06", "code": "300750", "action": "sell", "pnl": 90_000.0},
    ])
    att = A.drawdown_attribution(eq, trades)
    assert [x["code"] for x in att["by_code"]] == ["600000", "000001"]
    assert abs(att["total_pnl"] + 100_000.0) < 1e-6


def test_concentration():
    cc = A.concentration([{"code": "a", "market_value": 300_000},
                          {"code": "b", "market_value": 200_000},
                          {"code": "c", "market_value": 100_000}], 1_000_000)
    assert cc["n"] == 3
    assert abs(cc["max_weight"] - 0.30) < 1e-9
    assert abs(cc["top3_weight"] - 0.60) < 1e-9
    assert abs(cc["hhi"] - (0.09 + 0.04 + 0.01)) < 1e-9
    assert A.concentration([], 0)["n"] == 0


def test_signal_fill_rate():
    sig = pd.DataFrame([
        {"date": "2026-11-24", "code": "600000", "action": "buy"},
        {"date": "2026-11-24", "code": "000001", "action": "buy"},
        {"date": "2026-11-24", "code": "300750", "action": "sell"},
    ])
    tr = pd.DataFrame([{"date": "2026-11-24", "code": "600000", "action": "buy"}])
    fr = A.signal_fill_rate(sig, tr)
    assert fr["n_buy_signals"] == 2 and fr["n_filled"] == 1
    assert abs(fr["fill_rate"] - 0.5) < 1e-9
    assert fr["n_sell_signals"] == 1
    # 严格口径：隔日成交不算
    tr2 = pd.DataFrame([{"date": "2026-11-25", "code": "600000", "action": "buy"}])
    assert A.signal_fill_rate(sig, tr2, same_day=True)["n_filled"] == 0
    assert A.signal_fill_rate(sig, tr2, same_day=False)["n_filled"] == 1


def test_ic_series():
    f = pd.Series([1, 2, 3, 4, 5])
    r = pd.Series([2, 4, 6, 8, 10])
    assert abs(A.ic_series(f, r)["ic"] - 1.0) < 1e-6
    assert abs(A.ic_series(f, -r)["ic"] + 1.0) < 1e-6
    assert A.ic_series(pd.Series([1, 2]), pd.Series([1, 2]))["n"] == 2


def test_format_report_lines():
    eq = pd.DataFrame({"date": pd.bdate_range("2026-11-02", periods=3),
                       "equity": [1_000_000, 950_000, 980_000]})
    txt = A.format_report(closed=[{"code": "600000", "pnl": -1000.0, "reason": "止损",
                                   "cost": 10.0, "shares": 1000}],
                          equity_curve=eq,
                          positions=[{"code": "600000", "market_value": 200_000}],
                          equity=980_000)
    assert "止损统计" in txt and "最大回撤" in txt and "集中度" in txt


def test_date_parsing_yyyymmdd():
    """`20261127` 不能被当成纳秒时间戳（否则回撤窗口显示 1970-01-01）。"""
    eq = pd.DataFrame({"date": ["20261125", "20261126", "20261127"],
                       "equity": [1_000_000, 990_000, 1_010_000]})
    w = A.drawdown_window(eq)
    assert w["peak_date"] == "2026-11-25" and w["trough_date"] == "2026-11-26"
    assert w["recovered"] is True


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
