"""纸面撮合（paper broker）测试：一字板 / 开板回封 / T+1 / 费用 / 跌停。

用法: py tests/test_paper_broker.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.paper.position_book import PositionBook  # noqa: E402
from src.paper.paper_broker import PaperBroker  # noqa: E402

D1 = pd.Timestamp("2026-11-24")
D2 = pd.Timestamp("2026-11-25")
PREV = 10.00        # 600000（沪主板 10%）→ 涨停 11.00 / 跌停 9.00


def _bar(close, high=None, low=None, open_=None):
    return {"open": close if open_ is None else open_,
            "high": close if high is None else high,
            "low": close if low is None else low, "close": close}


def _broker(min_fee=5.0, allow_open_board=True):
    return PaperBroker(book=PositionBook(cash=1_000_000.0), min_fee=min_fee,
                       allow_open_board_rebuy=allow_open_board)


def test_yizi_limit_up_cannot_buy():
    b = _broker()
    r = b.buy("600000", D1, _bar(11.0, 11.0, 11.0), PREV, shares=1000)
    assert r["ok"] is False and "一字涨停" in r["reason"]


def test_open_board_rebuy_fills_at_limit_price():
    b = _broker()
    r = b.buy("600000", D1, _bar(11.0, 11.0, 10.40), PREV, shares=1000)
    assert r["ok"] is True, r
    assert r["fill"] == "open_board"
    assert abs(r["price"] - 11.00) < 1e-9, r["price"]      # 滑点被涨停价封顶
    assert b.book.shares("600000") == 1000


def test_open_board_disabled_blocks():
    b = _broker(allow_open_board=False)
    r = b.buy("600000", D1, _bar(11.0, 11.0, 10.40), PREV, shares=1000)
    assert r["ok"] is False and "收盘封涨停" in r["reason"]


def test_normal_buy_price_and_min_fee():
    b = _broker(min_fee=5.0)
    r = b.buy("600000", D1, _bar(10.0, 10.2, 9.9), PREV, shares=1000)
    assert r["ok"] is True, r
    assert abs(r["price"] - round(10.0 * 1.001, 3)) < 1e-9      # 10.010
    assert abs(r["fee"] - 5.0) < 1e-9                            # 触发最低佣金
    r2 = b.buy("000001", D1, _bar(10.0, 10.2, 9.9), PREV, shares=50_000)
    assert r2["ok"] is True, r2
    assert r2["fee"] > 5.0                                       # 大单按费率


def test_t_plus_1_sell_blocked_same_day():
    b = _broker()
    assert b.buy("600000", D1, _bar(10.0, 10.2, 9.9), PREV, shares=1000)["ok"]
    r = b.sell("600000", D1, _bar(10.5, 10.6, 10.3), PREV)
    assert r["ok"] is False and "T+1" in r["reason"]
    r2 = b.sell("600000", D2, _bar(10.5, 10.6, 10.3), PREV)
    assert r2["ok"] is True, r2
    assert b.book.shares("600000") == 0


def test_yizi_limit_down_cannot_sell():
    b = _broker()
    assert b.buy("600000", D1, _bar(10.0, 10.2, 9.9), PREV, shares=1000)["ok"]
    r = b.sell("600000", D2, _bar(9.0, 9.0, 9.0), PREV)          # 一字跌停
    assert r["ok"] is False and "一字跌停" in r["reason"]


def test_sell_fee_includes_stamp_duty():
    b = _broker(min_fee=0.0)
    assert b.buy("600000", D1, _bar(10.0, 11.0, 9.9), PREV, shares=1000)["ok"]
    r = b.sell("600000", D2, _bar(10.5, 10.6, 10.3), PREV)
    assert r["ok"] is True, r
    px = r["price"]
    expect = px * 1000 * (b.commission + b.stamp)
    assert abs(r["fee"] - expect) < 1e-6, (r["fee"], expect)
    assert r["pnl"] < (px - 10.010) * 1000                    # 扣费后更少


def test_mark_snapshot():
    b = _broker()
    b.buy("600000", D1, _bar(10.0, 10.2, 9.9), PREV, shares=1000)
    m = b.mark(D1, {"600000": 10.2})
    assert m["n_positions"] == 1
    assert abs(m["equity"] - (b.book.cash + 10200.0)) < 1e-6


def test_no_price_limit_new_stock_allows_buy():
    b = _broker()
    # 上市第 1 日、涨幅 +60% → 无涨跌幅限制（创业板/科创板前 5 日）
    bar = _bar(16.0, 18.0, 10.0)
    ok, why, base = b.can_buy("300750", bar, PREV, listed_days=1)
    assert ok is True and "无涨跌幅限制" in why and abs(base - 16.0) < 1e-9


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
