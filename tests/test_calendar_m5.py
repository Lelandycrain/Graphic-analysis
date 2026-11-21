"""M5 时间日历测试：长假自动推导、交易日位移、交割日、调仓、财报窗口、档位合成。

用法: py tests/test_calendar_m5.py   （也兼容 pytest）
全部使用**构造的交易日历**，不联网。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.calendar_m5 import (  # noqa: E402
    calendar_flags,
    calendar_playbook,
    disclosure_flags,
    expiry_flags,
    find_long_holidays,
    format_calendar_line,
    holiday_context,
    is_trading_day,
    nth_weekday,
    rebalance_flags,
    shift_trade_day,
    upcoming_events,
)

# 构造交易日历：2026-09-25 ~ 2026-10-20，国庆 10/1~10/7 休市（工作日缺口 5 天）
_CAL = pd.DatetimeIndex([
    "2026-09-25", "2026-09-28", "2026-09-29", "2026-09-30",
    "2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13",
    "2026-10-14", "2026-10-15", "2026-10-16", "2026-10-19", "2026-10-20",
])
_CFG = {"calendar": {"pre_holiday_days": 2, "post_holiday_days": 1,
                     "disclosure_warn_days": 5, "rebalance_months": [6, 12]}}


def test_trade_day_shift():
    assert is_trading_day("2026-09-30", dates=_CAL, config=_CFG)
    assert not is_trading_day("2026-10-01", dates=_CAL, config=_CFG)
    # 9/30 的下一个交易日是 10/8（跨国庆）
    assert shift_trade_day("2026-09-30", 1, dates=_CAL, config=_CFG) == pd.Timestamp("2026-10-08")
    assert shift_trade_day("2026-10-08", -1, dates=_CAL, config=_CFG) == pd.Timestamp("2026-09-30")
    # 当天为交易日时，再往后 2 个交易日
    assert shift_trade_day("2026-10-08", 2, dates=_CAL, config=_CFG) == pd.Timestamp("2026-10-12")


def test_long_holiday_detected():
    hol = find_long_holidays(dates=_CAL, min_gap=2, config=_CFG)
    assert len(hol) == 1
    row = hol.iloc[0]
    assert pd.Timestamp(row["start"]) == pd.Timestamp("2026-10-01")
    assert pd.Timestamp(row["end"]) == pd.Timestamp("2026-10-07")
    assert int(row["n_missing"]) == 5           # 10/1,2,5,6,7 五个工作日
    assert row["name"] == "国庆" and row["size"] == "long"


def test_holiday_context():
    hol = find_long_holidays(dates=_CAL, config=_CFG)
    # 9/30 是节前最后 1 个交易日
    ctx = holiday_context("2026-09-30", holidays=hol, config=_CFG)
    assert ctx["position"] == "pre_holiday" and ctx["days_to"] == 1 and ctx["size"] == "long"
    # 9/29 是节前第 2 个交易日
    assert holiday_context("2026-09-29", holidays=hol, config=_CFG)["days_to"] == 2
    # 节后首个交易日
    ctx2 = holiday_context("2026-10-08", holidays=hol, config=_CFG)
    assert ctx2["position"] == "post_holiday" and ctx2["days_to"] == 0
    # 平常日
    assert holiday_context("2026-10-15", holidays=hol, config=_CFG)["position"] == "normal"


def test_expiry_and_rebalance():
    # 2026-10 第三个周五 = 10/16；第四个周三 = 10/28
    assert nth_weekday(2026, 10, 4, 3) == pd.Timestamp("2026-10-16")
    assert nth_weekday(2026, 10, 2, 4) == pd.Timestamp("2026-10-28")
    f = expiry_flags("2026-10-16", config=_CFG)
    assert f["futures_expiry"] and not f["option_expiry"]
    assert expiry_flags("2026-10-28", config=_CFG)["option_expiry"]
    # 2026-12 第二个周五 = 12/11，生效日 12/14（周一）
    assert nth_weekday(2026, 12, 4, 2) == pd.Timestamp("2026-12-11")
    assert rebalance_flags("2026-12-11", config=_CFG)["rebalance_announce"]
    assert rebalance_flags("2026-12-14", config=_CFG)["rebalance_effective"]
    assert rebalance_flags("2026-03-16", config=_CFG)["days_to"] is None


def test_disclosure_window():
    # 10 月是三季报窗口（10/1~10/31），截止 10/31
    cal10 = pd.bdate_range("2026-10-08", "2026-10-31")     # 国庆后到 10 月底
    d = disclosure_flags("2026-10-20", dates=pd.DatetimeIndex(cal10), config=_CFG)
    assert d["in_window"] and d["window"] == "2026三季报"
    assert d["days_left"] == 9                  # 10/20~10/30 共 9 个交易日
    # 4/30 前 4 个交易日 -> 扎堆期
    cal4 = pd.bdate_range("2026-04-20", "2026-04-30")
    d2 = disclosure_flags("2026-04-27", dates=pd.DatetimeIndex(cal4), config=_CFG)
    assert d2["in_window"] and d2["peak"]        # 4/27~4/30 只剩 4 个交易日


def test_levels_and_playbook():
    hol = find_long_holidays(dates=_CAL, config=_CFG)
    # 长假前最后 1 个交易日 -> blackout（限仓+禁打板，不是禁止开仓）
    f = calendar_flags("2026-09-30", dates=_CAL, holidays=hol, config=_CFG)
    assert f["level"] == "blackout"
    plan = calendar_playbook(f)
    assert plan["overnight"].startswith("允许但") and plan["cap_mult"] == 1.0
    assert any("禁止打板" in a for a in plan["actions"])
    # 长假前第 2 个交易日 -> notice
    assert calendar_flags("2026-09-29", dates=_CAL, holidays=hol, config=_CFG)["level"] == "notice"
    # 平常日 -> none（9/28 距国庆还有 3 个交易日、不在财报扎堆期）
    assert calendar_flags("2026-09-28", dates=_CAL, holidays=hol, config=_CFG)["level"] == "none"
    # 10/15 处三季报窗口且剩 4 个交易日 -> notice（不是 none）
    assert calendar_flags("2026-10-15", dates=_CAL, holidays=hol, config=_CFG)["level"] == "notice"
    line = format_calendar_line(f)
    assert "M5: blackout" in line and "国庆" in line


def test_upcoming_events():
    hol = find_long_holidays(dates=_CAL, config=_CFG)
    rows = upcoming_events("2026-09-25", n=6, holidays=hol, dates=_CAL, config=_CFG)
    assert rows, "应至少有节前提示"
    assert all({"date", "level", "reasons"} <= set(r) for r in rows)
    assert rows[0]["date"] >= pd.Timestamp("2026-09-25")


def test_report_wiring():
    """回归：日报 format_report 必须能渲染 M5 行。"""
    from src.output.signal_report import DailySignalGenerator

    hol = find_long_holidays(dates=_CAL, config=_CFG)
    flags = calendar_flags("2026-09-30", dates=_CAL, holidays=hol, config=_CFG)
    flags["plan"] = calendar_playbook(flags)
    txt = DailySignalGenerator.format_report({
        "date": "2026-09-30",
        "sentiment": {"zt_count": 40, "dt_count": 3, "zhaban_rate": 0.25,
                      "max_board": 4, "prev_zt_premium": 0.012},
        "cycle": "fenzhi", "cycle_label": "分歧", "advice": "低吸", "modes": {},
        "calendar": flags,
    })
    assert "M5: blackout" in txt and "隔夜" in txt


def test_holiday_bias():
    """长假效应的实测差异：春节/元旦偏强，国庆中性（见 docs §10 A）。"""
    from src.factors.calendar_m5 import holiday_bias

    assert holiday_bias("春节")["bias"] == "strong"
    assert holiday_bias("国庆")["bias"] == "neutral"
    assert holiday_bias("不存在的节日")["bias"] == "unknown"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
