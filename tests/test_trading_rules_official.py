# -*- coding: utf-8 -*-
"""交易规则官方口径回归测试（条号见 docs/官方依据/README.md）。

覆盖：申报数量（科创板 200 股起/北交所 100 股起、1 股递增）、单笔上限、
风险警示买入上限（北交所 20 万股）、价格笼子（102%/98%、北交所 105%/95%）、
最小变动、四舍五入、退市整理期与重新上市首日无涨跌幅。
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.trading_rules import (  # noqa: E402
    board_rules,
    price_cage,
    price_limits,
    round_price,
    validate_order,
)
from src.utils import get_limit_pct, is_delisting, is_st  # noqa: E402


def test_is_st_no_longer_treats_delisting_as_st():
    assert is_st("*ST海投") is True and is_st("海投退") is False
    assert is_delisting("海投退") is True and is_delisting("*ST海投") is False
    # 退市整理期不适用 5%：主板按 10%
    assert get_limit_pct("600000", name="某某退") == pytest.approx(0.10)
    assert get_limit_pct("600000", name="*ST某某") == pytest.approx(0.05)


def test_no_limit_cases_from_official_article():
    # 上交所 3.3.13：退市整理期首日、退市后重新上市首日无涨跌幅
    assert math.isnan(get_limit_pct("600000", is_delisting_first_day=True))
    assert math.isnan(get_limit_pct("600000", is_relisting_first_day=True))
    # 新股：主板前 5 个交易日、北交所首日
    assert math.isnan(get_limit_pct("600000", listed_days=0))
    assert math.isnan(get_limit_pct("600000", listed_days=4))
    assert get_limit_pct("600000", listed_days=5) == pytest.approx(0.10)
    assert math.isnan(get_limit_pct("830799", listed_days=0))
    assert get_limit_pct("830799", listed_days=1) == pytest.approx(0.30)


def test_quantity_rules_star_and_bse():
    # 科创板：不小于 200 股，1 股递增（上交所 6.7）
    ok, r = validate_order("688001", "buy", 201, 10.0, 10.0, check_cage=False)
    assert ok, r
    ok, r = validate_order("688001", "buy", 100, 10.0, 10.0, check_cage=False)
    assert not ok and any("200" in x for x in r)
    # 北交所：不低于 100 股，1 股递增（北交所 3.3.8）
    ok, r = validate_order("830799", "buy", 101, 10.0, 10.0, check_cage=False)
    assert ok, r
    ok, r = validate_order("830799", "buy", 99, 10.0, 10.0, check_cage=False)
    assert not ok and any("100" in x for x in r)
    # 主板：必须 100 股整数倍
    ok, r = validate_order("600000", "buy", 150, 10.0, 10.0, check_cage=False)
    assert not ok and any("整数倍" in x for x in r)


def test_max_order_qty():
    # 创业板限价 30 万股（深交所 3.3.9）
    ok, r = validate_order("300750", "buy", 300_100, 10.0, 10.0, check_cage=False)
    assert not ok and any("300,000" in x for x in r)
    # 科创板限价 10 万股
    ok, r = validate_order("688001", "buy", 100_100, 10.0, 10.0, check_cage=False)
    assert not ok and any("100,000" in x for x in r)


def test_st_buy_limit_by_board():
    assert board_rules("600000", name="*ST某某")["st_buy_daily_limit"] == 500_000
    assert board_rules("830799", name="*ST某某")["st_buy_daily_limit"] == 200_000
    ok, r = validate_order("830799", "buy", 250_000, 10.0, 10.0,
                           name="*ST某某", check_cage=False)
    assert not ok and any("200,000" in x for x in r)


def test_price_cage_ratio_by_board():
    # 沪深：买入上限 = max(基准×102%, 基准+0.10)
    cg = price_cage("600000", 10.25, last_price=10.0, side="buy")
    assert cg["ok"] is False and cg["bound"] == pytest.approx(10.20)
    assert price_cage("600000", 10.15, last_price=10.0, side="buy")["ok"] is True
    # 北交所：105%
    assert price_cage("830799", 10.60, last_price=10.0, side="buy")["ok"] is False
    assert price_cage("830799", 10.40, last_price=10.0, side="buy")["ok"] is True
    # 卖出下限：沪 min(98%, −0.10)；北交所 min(95%, −0.10)
    assert price_cage("600000", 9.70, last_price=10.0, side="sell")["ok"] is False
    assert price_cage("830799", 9.40, last_price=10.0, side="sell")["ok"] is False
    assert price_cage("830799", 9.60, last_price=10.0, side="sell")["ok"] is True


def test_rounding_half_up_and_tick():
    # 11.055 四舍五入 = 11.06（Python round 会得 11.05）
    assert round_price(11.055) == pytest.approx(11.06)
    assert round_price(10.005) == pytest.approx(10.01)
    lim = price_limits(11.05, "600000")          # 涨停价 12.155 → 12.16
    assert lim["up"] == pytest.approx(12.16)
    # 最小变动：10.005 不是 0.01 的整数倍
    ok, r = validate_order("600000", "buy", 100, 10.005, 10.0, check_cage=False)
    assert not ok and any("最小变动" in x for x in r)
