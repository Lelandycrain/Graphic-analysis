# -*- coding: utf-8 -*-
"""src/data/review_bars.py：区间涨跌幅 / 偏离值 / 涨停次数（纯函数部分）。"""
import pandas as pd

from src.data.review_bars import (dev_n, limit_up_count, pct_from_close,
                                  trading_calendar, window_return)


def _bars(closes, start="2026-11-01"):
    dates = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"date": dates, "close": closes,
                         "open": closes, "high": closes, "low": closes,
                         "pct_chg": [None] * len(closes)})


def test_window_return_simple():
    closes = {"2026-11-10": 10.0, "2026-11-24": 11.0}
    cal = ["2026-11-10", "2026-11-24"]
    assert abs(window_return(closes, cal, "2026-11-24", 1) - 10.0) < 1e-9


def test_window_return_uses_calendar_not_own_days():
    # 个股缺 11-20（停牌），窗口以交易日历为准，基期仍取 11-10
    cal = ["2026-11-10", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-24"]
    closes = {"2026-11-10": 10.0, "2026-11-24": 12.0}
    assert abs(window_return(closes, cal, "2026-11-24", 3) - 20.0) < 1e-9


def test_window_return_missing_end():
    assert window_return({"2026-11-10": 10.0}, ["2026-11-10"], "2026-11-24", 1) is None


def test_dev_n_subtracts_index():
    bars = _bars([10.0] * 9 + [12.0] + [12.0] * 2)          # 第 10 天 +20%
    cal = [str(d)[:10] for d in bars["date"]]
    end = cal[-1]
    idx = {d: (100.0 if i < len(cal) - 2 else 105.0) for i, d in enumerate(cal)}
    # 个股 12/12… 窗口内不动 → 0；指数从 100 到 105 → +5%；dev = -5
    v = dev_n(bars, idx, end, 2, cal)
    assert v is not None and abs(v + 5.0) < 1e-6


def test_pct_from_close_ignores_corrupt_pct_chg():
    # 旧 pkl 的 pct_chg 是换手率，必须用收盘价现算
    b = pd.DataFrame({"close": [10.0, 11.0], "pct_chg": [3.3, 22.2]})
    p = pct_from_close(b)
    assert abs(p.iloc[1] - 10.0) < 1e-9


def test_limit_up_count_counts_threshold():
    b = _bars([10.0, 11.0, 12.1, 12.2, 13.42])              # 10% / 10% / 0.8% / 10%
    n = limit_up_count(b, "2030-01-01", 20, 10.0)
    assert n == 3


def test_trading_calendar_picks_longest_and_truncates():
    m = {"a": {"2026-11-24": 1.0, "2026-11-25": 1.0, "2026-11-26": 1.0},
         "b": {"2026-11-24": 1.0, "2026-11-25": 1.0}}
    cal = trading_calendar(m, "2026-11-25")
    assert cal == ["2026-11-24", "2026-11-25"]
