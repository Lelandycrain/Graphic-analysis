"""M3 交易制度硬约束测试：ST 幅度、新股无限制、权限、整手、T+1、ST 限额。

用法: py tests/test_trading_rules.py   （也兼容 pytest）
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.trading_rules import (  # noqa: E402
    board_rules,
    is_fund_or_bond,
    is_tradable,
    price_limits,
    rule_summary,
    validate_order,
)
from src.utils import get_limit_pct  # noqa: E402


def test_limit_pct_by_board_and_st():
    assert get_limit_pct("600000") == 0.10
    assert get_limit_pct("300750") == 0.20
    assert get_limit_pct("688981") == 0.20
    assert get_limit_pct("830799") == 0.30
    # ST：2026 修订取消 5% → 与主板其他股票一致 10%（创业板/科创板仍 20%）
    assert get_limit_pct("600000", is_st=True) == 0.10
    assert get_limit_pct("000001", is_st=True) == 0.10
    assert get_limit_pct("300750", is_st=True) == 0.20
    assert get_limit_pct("600000", name="*ST某某") == 0.10
    # 新股前 5 个交易日无涨跌幅限制
    assert math.isnan(get_limit_pct("600000", listed_days=2))
    assert math.isnan(get_limit_pct("300750", listed_days=4))
    assert get_limit_pct("300750", listed_days=6) == 0.20
    # 北交所首日无限制，次日起 30%
    assert math.isnan(get_limit_pct("830799", listed_days=0))
    assert get_limit_pct("830799", listed_days=1) == 0.30


def test_kind_detection():
    assert is_fund_or_bond("600000") == "stock"
    assert is_fund_or_bond("510300") == "etf"
    assert is_fund_or_bond("159915") == "etf"
    assert is_fund_or_bond("113050") == "cb"
    assert is_fund_or_bond("128001") == "cb"


def test_board_rules_snapshot():
    r = board_rules("300750", name="宁德时代")
    assert r["board"] == "chinext" and r["kind"] == "stock"
    assert r["limit_pct"] == 0.20 and r["t_plus"] == 1
    assert r["lot_size"] == 100 and "创业板权限" in r["permission"]
    assert r["stamp_duty"] == 0.0005
    # ETF T+0、无涨跌幅
    e = board_rules("510300", name="沪深300ETF")
    assert e["kind"] == "etf" and e["t_plus"] == 0 and e["limit_pct"] is None
    # ST：涨跌幅与主板一致 10%，但保留单日买入 50 万股上限
    s = board_rules("600000", name="*ST某某")
    assert s["is_st"] and s["limit_pct"] == 0.10 and s["st_buy_daily_limit"] == 500000


def test_price_limits():
    lim = price_limits(10.0, "600000")
    assert lim["up"] == 11.0 and lim["down"] == 9.0
    lim2 = price_limits(10.0, "600000", name="*ST某某")
    assert lim2["up"] == 11.0 and lim2["down"] == 9.0      # ST 与主板一致 ±10%
    assert price_limits(10.0, "300750")["up"] == 12.0
    # 新股无限制 -> None
    assert price_limits(10.0, "600000", listed_days=1)["up"] is None


def test_is_tradable_permissions():
    ok, why = is_tradable("600000")
    assert ok and why == []
    ok2, why2 = is_tradable("300750")                      # 未开通创业板
    assert not ok2 and any("权限" in w for w in why2)
    ok3, why3 = is_tradable("300750", permissions={"chinext"})
    assert ok3 and why3 == []
    ok4, why4 = is_tradable("999999")                      # 无法识别的代码
    assert not ok4 and any("无法识别" in w for w in why4)


def test_validate_order():
    # 整手
    ok, why = validate_order("600000", "buy", 150, 10.0, 10.0)
    assert not ok and any("整数倍" in w for w in why)
    ok2, _ = validate_order("600000", "buy", 200, 10.0, 10.0)
    assert ok2
    # 超过涨停价
    ok3, why3 = validate_order("600000", "buy", 100, 11.01, 10.0)
    assert not ok3 and any("涨停价" in w for w in why3)
    # T+1：卖出超过持仓
    ok4, why4 = validate_order("600000", "sell", 300, 10.0, 10.0, held_shares=200)
    assert not ok4 and any("T+1" in w for w in why4)
    # ST 单日买入上限（2026 修订后 ST 涨跌幅与主板一致，但买入上限仍在）
    ok5, why5 = validate_order("600000", "buy", 600000, 10.0, 10.0, name="*ST某某")
    assert not ok5 and any("风险警示" in w for w in why5)
    # ETF 不受 100 股整手限制？A 股 ETF 也是 100 份起 -> 仍要求整手
    ok6, _ = validate_order("510300", "buy", 100, 4.0, 4.0)
    assert ok6


def test_rule_summary_text():
    s = rule_summary("300750", name="宁德时代")
    assert "创业板" in s["text"] and "±20%" in s["text"] and "T+1" in s["text"]
    st = rule_summary("600000", name="*ST某某")
    assert "ST" in st["text"] and "±10%" in st["text"]     # 2026 修订：ST 与主板一致 10%
    new = rule_summary("600000", listed_days=1)
    assert "无涨跌幅限制" in new["text"]


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
