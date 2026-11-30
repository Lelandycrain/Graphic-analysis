"""持仓账本（T+1 / FIFO / 持仓数上限 / ST 单日额度）测试。

用法: py tests/test_position_book.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.paper.position_book import PositionBook  # noqa: E402

D1 = pd.Timestamp("2026-11-24")
D2 = pd.Timestamp("2026-11-25")


def _book(cash=1_000_000.0, **kw):
    return PositionBook(max_positions=kw.pop("max_positions", 4), cash=cash, **kw)


def test_t_plus_1_blocks_same_day_sell():
    b = _book()
    r = b.buy("600000", 1000, 10.0, 10.0, D1)
    assert r["ok"] and b.shares("600000") == 1000
    assert b.sellable("600000", D1) == 0          # 当日买入不可卖
    assert b.sell("600000", 100, 10.5, 1.0, D1)["ok"] is False
    assert b.sellable("600000", D2) == 1000       # 次日可卖
    assert b.sell("600000", 400, 10.5, 1.0, D2)["ok"] is True
    assert b.shares("600000") == 600


def test_fifo_cost_and_pnl():
    b = _book()
    b.buy("600000", 1000, 10.0, 0.0, D1)
    b.buy("600000", 1000, 12.0, 0.0, D2)
    # 次日卖出 1000 股 → 先卖 D1 的 10 元批次
    r = b.sell("600000", 1000, 13.0, 0.0, pd.Timestamp("2026-11-26"))
    assert r["ok"] is True
    assert abs(r["cost"] - 10.0) < 1e-9, r["cost"]
    assert abs(r["pnl"] - 3000.0) < 1e-6, r["pnl"]
    assert b.shares("600000") == 1000
    assert abs(b.avg_cost("600000") - 12.0) < 1e-9


def test_max_positions_counts_inventory():
    b = _book(max_positions=2)
    assert b.buy("600000", 100, 10.0, 0.0, D1)["ok"]
    assert b.buy("000001", 100, 10.0, 0.0, D1)["ok"]
    r = b.buy("300750", 100, 10.0, 0.0, D1)
    assert r["ok"] is False and "持仓数上限" in r["reason"]
    # count_inventory=False 时，当日买入不算"持仓"（可绕过上限 → 默认不启用）
    b2 = _book(max_positions=2, count_inventory=False)
    b2.buy("600000", 100, 10.0, 0.0, D1)
    b2.buy("000001", 100, 10.0, 0.0, D1)
    assert b2.buy("300750", 100, 10.0, 0.0, D1)["ok"] is True


def test_lot_size_validation():
    b = _book()
    assert b.buy("600000", 150, 10.0, 0.0, D1)["ok"] is False   # 非 100 整数倍
    assert b.buy("600000", 200, 10.0, 0.0, D1)["ok"] is True


def test_st_daily_limit():
    b = _book(cash=50_000_000.0)      # 额度校验需要足够现金，否则先被"现金不足"拦住
    assert b.buy("600000", 300_000, 10.0, 0.0, D1, is_st=True,
                 st_daily_limit=500_000)["ok"] is True
    r = b.buy("600000", 300_000, 10.0, 0.0, D1, is_st=True, st_daily_limit=500_000)
    assert r["ok"] is False and "ST 单日买入额度" in r["reason"]
    # 次日额度重置
    assert b.buy("600000", 100_000, 10.0, 0.0, D2, is_st=True,
                 st_daily_limit=500_000)["ok"] is True


def test_cash_not_enough():
    b = _book(cash=10_000.0)
    r = b.buy("600000", 2000, 10.0, 0.0, D1)      # 需要 2 万
    assert r["ok"] is False and "现金不足" in r["reason"]


def test_snapshot_and_equity():
    b = _book()
    b.buy("600000", 1000, 10.0, 0.0, D1)
    b.buy("600000", 1000, 11.0, 0.0, D2)
    snap = b.snapshot(D2, {"600000": 12.0})
    row = snap.iloc[0]
    assert int(row["shares"]) == 2000
    assert int(row["sellable"]) == 1000            # 只有 D1 的批次可卖
    assert int(row["inventory"]) == 1000
    assert abs(row["avg_cost"] - 10.5) < 1e-9
    assert abs(b.equity({"600000": 12.0}) - (b.cash + 2000 * 12.0)) < 1e-6


def test_reject_log_kept():
    b = _book()
    b.buy("600000", 150, 10.0, 0.0, D1)
    assert len(b.rejected) == 1
    assert b.rejected[0]["code"] == "600000"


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
