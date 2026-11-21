"""E 层（事件与黑天鹅）测试：日历压力、冲击分级、合成与仓位、事件研究。

用法: py tests/test_events.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.events import (  # noqa: E402
    LEVELS,
    calendar_level,
    combine_levels,
    event_cap_mult,
    event_playbook,
    event_pressure,
    final_cap,
    load_event_calendar,
    shock_performance,
    shock_series,
)


def _panel(n=30, qvix=15.0, qvix_jump_1d=None, qvix_jump_5d=None, cny=7.0, cny_jump=0.0, us10y=4.0, us_jump=0.0):
    dates = pd.bdate_range("2020-01-01", periods=n)
    q = np.full(n, qvix, dtype=float)
    if qvix_jump_5d is not None:
        q[-6] -= qvix_jump_5d
    if qvix_jump_1d is not None:
        q[-1] = q[-2] + qvix_jump_1d
    c = np.full(n, cny, dtype=float)
    c[-1] = c[-2] * (1 + cny_jump) if n > 1 else cny
    u = np.full(n, us10y, dtype=float)
    u[-1] = u[-2] + us_jump / 100.0
    return pd.DataFrame({"qvix_50": q, "cny": c, "us10y": u}, index=dates)


def _idx_ret(panel, r=-0.02):
    s = pd.Series(0.0, index=panel.index)
    s.iloc[-1] = r
    return s


def test_calendar_pressure():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "ev.csv"
        p.write_text("date,type,severity,note\n2020-01-10,WAR,3,test\n2020-01-15,CPI,,auto-severity\n",
                     encoding="utf-8")
        cal = load_event_calendar(p)
        assert len(cal) == 2
        assert int(cal.loc[cal["type"] == "CPI", "severity"].iloc[0]) == 2  # 按类型默认
        dates = pd.bdate_range("2020-01-01", periods=20)
        pr = event_pressure(dates, cal, before_days=1, after_days=0)
        # 2020-01-10 是周五，前一日 01-09 应有压力 3
        assert int(pr.loc[pd.Timestamp("2020-01-09")]) == 3
        assert int(pr.loc[pd.Timestamp("2020-01-08")]) == 0
        lv = calendar_level(pr)
        assert lv.loc[pd.Timestamp("2020-01-09")] == "major"


def test_shock_levels():
    # 波动飙升 + A股下跌 -> major
    p = _panel(qvix_jump_1d=5.0)
    s = shock_series(p, _idx_ret(p, -0.02))
    assert s["level"].iloc[-1] == "major"

    # 波动飙升 + A股上涨 -> euphoria（不降档）
    s2 = shock_series(p, _idx_ret(p, +0.02))
    assert s2["level"].iloc[-1] == "euphoria"

    # 5 日跳升 >= crisis 阈值 + 下跌 -> crisis
    p3 = _panel(qvix_jump_5d=16.0)
    s3 = shock_series(p3, _idx_ret(p3, -0.03))
    assert s3["level"].iloc[-1] == "crisis"

    # 只有避险买债（美债 -20bp），A股微涨 -> minor
    p4 = _panel(us_jump=-20.0)
    s4 = shock_series(p4, _idx_ret(p4, +0.005))
    assert s4["level"].iloc[-1] == "minor"

    # 缺 A 股方向：major -> minor（不假装是 major）
    s5 = shock_series(p, None)
    assert s5["level"].iloc[-1] == "minor"

    # 无异常 -> none
    s6 = shock_series(_panel(), _idx_ret(_panel(), 0.001))
    assert s6["level"].iloc[-1] == "none"


def test_combine_and_caps():
    a = pd.Series(["none", "major", "crisis"], index=pd.bdate_range("2020-01-01", periods=3))
    b = pd.Series(["minor", "euphoria", "none"], index=a.index)
    c = combine_levels(a, b)
    assert list(c) == ["minor", "major", "crisis"]
    for lv in LEVELS:
        assert 0.0 < event_cap_mult(lv) <= 1.0
    # 实测（按天 cluster）不支持 crisis 减仓 -> 全部 1.0
    assert event_cap_mult("crisis") == 1.0
    assert event_cap_mult("major") == 1.0
    # final_cap 取 min（避免双重打折）
    assert abs(final_cap(0.7, macro_mult=0.2, event_level="major") - 0.14) < 1e-9
    assert abs(final_cap(0.7, macro_mult=1.0, event_level="crisis") - 0.7) < 1e-9
    assert abs(final_cap(0.7) - 0.7) < 1e-9


def test_playbook():
    assert event_playbook("major")["cap_mult"] == 1.0      # 实测超跌反弹 -> 不打折
    assert event_playbook("major")["modes"]["打板"] is True
    assert "隔夜" in event_playbook("major")["overnight"]
    # crisis：不缩总仓（cap 1.0），但禁追高 + 单票上限
    assert event_playbook("crisis")["cap_mult"] == 1.0
    assert event_playbook("crisis")["modes"]["打板"] is False
    assert event_playbook("crisis")["modes"]["半路"] is False
    assert event_playbook("crisis")["modes"]["低吸"] is True
    assert "10%" in event_playbook("crisis")["overnight"]
    assert event_playbook("euphoria")["cap_mult"] == 1.0
    assert "T+3" in event_playbook("euphoria")["overnight"]
    assert event_playbook("unknown")["level"] == "none"


def test_shock_performance():
    dates = pd.bdate_range("2020-01-01", periods=30)
    levels = pd.Series(["none"] * 20 + ["major"] * 10, index=dates)
    ev = pd.DataFrame({
        "code": ["600000"] * 30, "date": dates,
        "ret_1d": [0.02] * 20 + [-0.03] * 10,
    })
    perf = shock_performance(ev, levels, horizon=1, n_perm=200)
    t = perf.set_index("level")
    assert t.loc["none", "mean_ret"] == 0.02
    assert t.loc["major", "mean_ret"] == -0.03
    assert t.loc["major", "gap_vs_baseline"] < 0
    assert shock_performance(pd.DataFrame(), levels).empty


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
