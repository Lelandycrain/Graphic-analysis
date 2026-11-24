# -*- coding: utf-8 -*-
"""严重异动第 3 条触发线：连续 10 个交易日内 3 次同向异常波动（**不联网**）。

背景（2026-11-24 用户指正）：北纬科技 10 日累计偏离仅 +77.6%（< +100%），
但近 10 个交易日出现 6 次 3 日偏离 ≥ +20% → 已构成严重异常波动、进入重点监控。
旧实现只判累计偏离 → 漏判。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.risk_filter import (  # noqa: E402
    abnormal_counts,
    check_severe_deviation,
)
from src.factors.status import first_board_grade  # noqa: E402


def _bars(code: str, daily_pcts, start="2026-10-20", base=10.0):
    """按日涨幅构造个股日线（close 连乘）。"""
    dates = pd.bdate_range(start, periods=len(daily_pcts) + 1)
    closes = [base]
    for p in daily_pcts:
        closes.append(round(closes[-1] * (1 + p), 4))
    return pd.DataFrame({"date": dates, "close": closes})


def _flat_index(n, start="2026-10-20", base=3500.0):
    dates = pd.bdate_range(start, periods=n)
    return pd.DataFrame({"date": dates, "close": [base] * n})


def test_three_same_direction_abnormals_without_100pct():
    """+8% × 6 日：10 日累计约 +60%（< 100%），但 3 日偏离 ≈ +26% 出现多次 → 严重异动。"""
    stock = _bars("002148", [0.0] * 6 + [0.08] * 6)
    idx = _flat_index(len(stock))
    abn = abnormal_counts(stock, idx, threshold=0.20, board="sz_main")
    assert abn is not None
    assert abn["times"] == 4                       # 深主板：10 日内 4 次
    assert abn["up_count"] >= 3 and abn["severe_up"] is True

    res = check_severe_deviation("002148", stock, idx, stock_name="北纬科技")
    assert res["dev10"] is not None and res["dev10"] < 1.0     # 未到 100%
    assert res["abn_up_count_10d"] >= 3
    assert res["triggered"] is True and res["level"] == "severe"
    assert res["block_open"] is True
    assert any("同向异常波动" in x for x in res["reasons"])


def test_board_specific_times_main_vs_chinext():
    """主板需 4 次、创业板/科创板 3 次（上交所 5.4.3(一)/6.11(一)、深交所 5.4.4(一)）。"""
    d = _bars("600000", [0.0] * 6 + [0.08] * 5)      # 恰好 3 个 3 日窗口 ≥ 20%
    idx = _flat_index(len(d))
    a_main = abnormal_counts(d, idx, threshold=0.20, board="sh_main")
    a_cyb = abnormal_counts(d, idx, threshold=0.20, board="chinext")
    assert a_main["up_count"] == 3 and a_main["times"] == 4
    assert a_main["severe_up"] is False               # 主板 3 次不够
    assert a_cyb["times"] == 3 and a_cyb["severe_up"] is True
    a_star = abnormal_counts(d, idx, threshold=0.30, board="star")
    assert a_star["times"] == 3


def test_bse_thresholds_come_from_official_rule():
    """北交所《交易规则》5.4.3(二)(三)：10 日 +150%（-60%）、30 日 +300%（-75%）。"""
    from src.factors.risk_filter import severe_thresholds

    bse = severe_thresholds("bse")
    assert bse["up_10d"] == 1.50 and bse["up_30d"] == 3.00
    assert bse["down_10d"] == -0.60 and bse["down_30d"] == -0.75
    main = severe_thresholds("sh_main")
    assert main["up_10d"] == 1.00 and main["up_30d"] == 2.00
    # 同一只 +159% 的组合：主板触发（≥100%），北交所不触发（需 ≥150%…159% 仍触发）
    # 因此这里验证阈值本身，而不是用 159% 做对比
    idx = _flat_index(16)
    stock = _bars("600000", [0.0] * 6 + [0.10] * 10)   # 10 日区间约 +159%
    res_main = check_severe_deviation("600000", stock, idx)
    assert res_main["dev10"] > 1.0 and res_main["triggered"] is True
    res_bse = check_severe_deviation("830799", stock, idx)
    assert res_bse["thresholds"]["up_10d"] == 1.50
    assert res_bse["dev10"] > 1.0


def test_mild_rise_is_not_severe():
    """+4% × 6 日：3 日偏离 ≈ +12.5% < 20% → 不触发。"""
    stock = _bars("600000", [0.04] * 6)
    idx = _flat_index(len(stock))
    abn = abnormal_counts(stock, idx, threshold=0.20)
    assert abn is not None and abn["up_count"] == 0 and abn["severe_up"] is False
    res = check_severe_deviation("600000", stock, idx, stock_name="浦发银行")
    assert res["triggered"] is False and res["block_open"] is False


def test_turnover_of_direction_not_counted_as_same():
    """涨 3 日 → 跌 3 日：同向次数不足 3，不能算严重异动。"""
    stock = _bars("300001", [0.09, 0.09, 0.09, -0.09, -0.09, -0.09])
    idx = _flat_index(len(stock))
    abn = abnormal_counts(stock, idx, threshold=0.20)
    assert abn is not None
    assert abn["up_count"] < 3 and abn["down_count"] < 3
    assert abn["severe_up"] is False and abn["severe_down"] is False


def test_board_grade_blocks_open_on_severe_abnormal():
    r = first_board_grade(1, pos60=0.30, pct20=0.05, abn_up_10d=6, abn_severe=True)
    assert r["block_open"] is True and r["max_hold_days"] == 0
    assert r["overnight"] is False and r["dev_hot"] is True
    assert any("同向异常波动" in x for x in r["reasons"])


def test_board_grade_warns_at_two_times():
    r = first_board_grade(1, pos60=0.30, pct20=0.05, abn_up_10d=2, abn_severe=False)
    assert r["block_open"] is False
    assert any("2 次同向异常波动" in x for x in r["reasons"])


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
