"""纸面账户持久化（store）测试：存/读往返、权益追加覆盖、成交追加、closed 读取。

用法: py tests/test_paper_store.py   （也兼容 pytest）
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.paper import store  # noqa: E402
from src.paper.position_book import PositionBook  # noqa: E402

D1 = pd.Timestamp("2026-11-24")
D2 = pd.Timestamp("2026-11-25")


def _tmp():
    return tempfile.mkdtemp(prefix="paper_")


def test_roundtrip_state():
    base = _tmp()
    try:
        b = PositionBook(cash=100_000.0)
        b.buy("600000", 1000, 10.0, 5.0, D1, reason="test")
        b.sell("600000", 400, 11.0, 6.0, D2, reason="止盈")
        p = store.save_book(b, base)
        assert os.path.exists(p)
        b2, created = store.load_book(base)
        assert created is False
        assert abs(b2.cash - b.cash) < 1e-6
        assert b2.shares("600000") == 600
        # FIFO 只减股份、费率部分不按比例摊销（`Lot.cost` 口径）→ 剩余成本 = (10×600+5)/600
        assert abs(b2.avg_cost("600000") - (10.0 * 600 + 5.0) / 600) < 1e-6
        assert len(b2.closed) == 1 and b2.closed[0]["reason"] == "止盈"
        assert b2.lots["600000"][0].date == D1
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_load_missing_creates_new():
    base = _tmp()
    try:
        b, created = store.load_book(base, cash=500_000.0)
        assert created is True and b.cash == 500_000.0 and not b.lots
        assert store.load_closed(base) == []
        assert store.load_equity(base).empty
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_equity_append_and_overwrite_same_date():
    base = _tmp()
    try:
        store.append_equity({"date": "20261124", "cash": 100.0, "market_value": 0.0,
                             "equity": 100.0, "n_positions": 0}, base)
        store.append_equity({"date": "20261125", "cash": 110.0, "market_value": 0.0,
                             "equity": 110.0, "n_positions": 0}, base)
        store.append_equity({"date": "20261125", "cash": 120.0, "market_value": 0.0,
                             "equity": 120.0, "n_positions": 0}, base)   # 覆盖同一天
        eq = store.load_equity(base)
        assert len(eq) == 2
        assert float(eq[eq["date"].astype(str) == "20261125"]["equity"].iloc[0]) == 120.0
        assert float(eq["equity"].iloc[-1]) == 120.0
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_trades_append():
    base = _tmp()
    try:
        assert store.append_trades([], base) is None
        store.append_trades([{"date": "20261124", "code": "600000", "action": "buy",
                              "price": 10.0, "shares": 100, "fee": 5.0, "pnl": 0.0}], base)
        store.append_trades([{"date": "20261125", "code": "600000", "action": "sell",
                              "price": 11.0, "shares": 100, "fee": 6.0, "pnl": 95.0}], base)
        tr = store.load_trades(base)
        assert len(tr) == 2 and set(tr["action"]) == {"buy", "sell"}
    finally:
        shutil.rmtree(base, ignore_errors=True)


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
