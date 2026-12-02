# -*- coding: utf-8 -*-
"""v6.23：无涨跌幅限制排除 + 换手率异常 + 指标重置（三所原文）测试。"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.risk_filter import (  # noqa: E402
    check_severe_deviation,
    is_price_limited,
    turnover_abnormal,
)


def _bars(closes, turnover=None, start="2026-01-01"):
    n = len(closes)
    d = {"date": pd.bdate_range(start, periods=n), "close": closes,
         "pct_chg": pd.Series(closes).pct_change().fillna(0).values * 100.0}
    if turnover is not None:
        d["turnover"] = turnover
    return pd.DataFrame(d)


def _flat_index(n=40, level=3000.0):
    return _bars([level] * n)


def test_data_completeness_guard():
    """先补全再计算：个股日线未到 T 日 → ok=False，且不给偏离值。"""
    from src.factors.risk_filter import data_completeness, deviation_steps

    idx = _flat_index(40)                                  # 指数到第 40 天
    short = _bars([10.0] * 35)                             # 个股只到第 35 天
    chk = data_completeness(short, idx, end_date=idx["date"].iloc[-1])
    assert chk["ok"] is False
    assert "未覆盖" in chk["reason"]
    st = deviation_steps(short, idx, 10, end_date=idx["date"].iloc[-1])
    assert st["ok"] is False and st["deviation"] is None

    # 补齐到同一天 → 允许计算，并给出可核对的中间量
    full = _bars([10.0] * 39 + [13.0])
    st2 = deviation_steps(full, idx, 10)
    assert st2["ok"] is True
    assert st2["stock_base"] and st2["stock_end"] and st2["index_base"] and st2["index_end"]
    assert abs(st2["stock_ret"] - (13.0 / 10.0 - 1)) < 1e-9
    assert abs(st2["deviation"] - st2["stock_ret"]) < 1e-9


def test_price_limited_by_listing_days():
    # 沪深主板：IPO 前 5 个交易日无涨跌幅限制（上交所/深交所 3.3.13；v7.32 按原文修正 1 → 5）
    assert is_price_limited("600000", bars_since_list=0) is False
    assert is_price_limited("600000", bars_since_list=4) is False
    assert is_price_limited("600000", bars_since_list=5) is True
    assert is_price_limited("000001", bars_since_list=4) is False
    assert is_price_limited("000001", bars_since_list=5) is True
    # 创业板/科创板：前 5 个交易日无限制
    assert is_price_limited("300750", bars_since_list=4) is False
    assert is_price_limited("300750", bars_since_list=5) is True
    assert is_price_limited("688001", bars_since_list=3) is False
    # 北交所：首日无限制
    assert is_price_limited("830799", bars_since_list=0) is False
    assert is_price_limited("830799", bars_since_list=1) is True


def test_price_limited_by_pct_evidence():
    # 主板当日 +25% 已超出 ±10% 限制 → 说明处于无限制状态
    assert is_price_limited("600000", pct_chg=25.0) is False
    assert is_price_limited("600000", pct_chg=9.8) is True
    # 创业板 +25% 仍可能在 ±20% 之外 → 视为无限制
    assert is_price_limited("300750", pct_chg=25.0) is False
    assert is_price_limited("300750", pct_chg=19.5) is True


def test_excluded_stock_not_counted():
    """无涨跌幅限制的股票 → level=excluded，不计算偏离（原文 5.4.5）。"""
    d = _bars([10.0] * 19 + [12.5])          # 最后一天 +25%
    r = check_severe_deviation("600000", d, _flat_index(40))
    assert r["excluded"] is True and r["level"] == "excluded"
    assert r["triggered"] is False and r["block_open"] is False
    assert r["dev10"] is None
    assert any("5.4.5" in x for x in r["reasons"])


def test_turnover_abnormal_rule():
    # 前 5 日换手 1%，最近 3 日 40/41/42% → 倍数 41 倍、累计 123%
    d = _bars([10.0] * 8, turnover=[0.01] * 5 + [0.40, 0.41, 0.42])
    r = turnover_abnormal(d)
    assert r is not None and r["triggered"] is True
    assert r["ratio"] > 30 and r["cum"] > 0.20
    # 换手温和 → 不触发
    d2 = _bars([10.0] * 8, turnover=[0.01] * 5 + [0.02, 0.02, 0.02])
    assert turnover_abnormal(d2)["triggered"] is False
    # 无 turnover 列 → None（数据缺口，不猜）
    assert turnover_abnormal(_bars([10.0] * 8)) is None


def test_reset_date_truncates_window():
    """异动指标公布后重新计算（三所 5.4.x 同款）：reset_date 之后重新起算。"""
    closes = [10.0] * 10 + [11.0, 12.1, 13.31, 14.64, 16.11, 17.72]   # 连续 +10%
    d = _bars(closes)
    idx = _flat_index(len(closes))
    full = check_severe_deviation("600000", d, idx)
    assert full["dev10"] is not None and full["dev10"] > 0.6
    reset = d.iloc[-1]["date"]
    after = check_severe_deviation("600000", d, idx, reset_date=reset)
    # 重置后只剩 0 个交易日 → 数据不足
    assert after["level"] == "no_data"
    assert after["reset_date"] == str(reset.date())
