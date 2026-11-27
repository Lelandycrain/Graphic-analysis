# -*- coding: utf-8 -*-
"""src/factors/dev_windows.py：全窗口偏离 / 官方等级 / 明日推演。"""
from src.factors.dev_windows import (dev_windows, format_dev_block,
                                     official_level, rolling_forecast)


def _cal(n=40, start="2026-10-01"):
    import pandas as pd

    return [str(d)[:10] for d in pd.bdate_range(start, periods=n)]


def test_dev_windows_basic():
    cal = _cal()
    end = cal[-1]
    base10 = cal[cal.index(end) - 10]
    st = {end: 120.0, base10: 100.0}
    ix = {end: 100.0, base10: 100.0}
    ws = {w["n"]: w for w in dev_windows(st, ix, cal, end, windows=(10,))}
    assert abs(ws[10]["dev"] - 20.0) < 1e-6
    assert ws[10]["thr"] == 100.0
    assert abs(ws[10]["ratio"] - 0.20) < 1e-6


def test_dev_windows_subtracts_index():
    cal = _cal()
    end = cal[-1]
    b = cal[cal.index(end) - 10]
    st = {end: 120.0, b: 100.0}          # 个股 +20%
    ix = {end: 105.0, b: 100.0}          # 指数 +5%
    w = dev_windows(st, ix, cal, end, windows=(10,))[0]
    assert abs(w["dev"] - 15.0) < 1e-6   # 20 − 5


def test_official_level_thresholds():
    assert official_level(30.0, 50.0)[0] == "NORMAL"
    assert official_level(70.0, 50.0)[0] == "YELLOW"
    assert official_level(85.0, 50.0)[0] == "ORANGE"
    assert official_level(95.0, 50.0)[0] == "RED"
    assert official_level(101.0, 50.0)[0] == "TRIGGERED"
    # 30 日先触发也算
    assert official_level(10.0, 210.0)[0] == "TRIGGERED"
    assert official_level(None, None)[0] == "no_data"


def test_rolling_forecast_base_shifts():
    """明日 10 日窗口基期 = 今天往前 9 日（不是 10 日）→ 平收也会变。"""
    cal = _cal()
    end = cal[-1]
    base9 = cal[cal.index(end) - 9]      # 明日窗口的基期
    st = {end: 120.0, base9: 100.0}
    ix = {end: 100.0, base9: 100.0}
    fc = {f["move"]: f for f in rolling_forecast(st, ix, cal, end, moves=(0.0, 0.05))}
    assert abs(fc[0.0]["dev"] - 20.0) < 1e-6          # 平收 → +20%
    assert abs(fc[0.05]["dev"] - 26.0) < 1e-6         # 涨 5% → +26%


def test_rolling_forecast_missing_data():
    cal = _cal(5)
    assert rolling_forecast({"x": 1.0}, {"x": 1.0}, cal, cal[-1]) == []


def test_red_line_takes_max_over_windows():
    """「内」字口径：dev9>dev10、dev29>dev30 都要被抓到。"""
    from src.factors.dev_windows import red_line

    wins = [{"n": 9, "dev": 105.0}, {"n": 10, "dev": 95.0}]
    r = red_line(wins)
    assert r["level"] == "TRIGGERED" and r["worst_n10"] == 9

    wins2 = [{"n": 28, "dev": 205.0}, {"n": 30, "dev": 190.0}]
    r2 = red_line(wins2)
    assert r2["level"] == "TRIGGERED" and r2["worst_n30"] == 28

    # 都没越线时取最大占比
    r3 = red_line([{"n": 8, "dev": 85.0}, {"n": 20, "dev": 150.0}])
    assert abs(r3["ratio"] - 0.85) < 1e-9 or abs(r3["ratio"] - 0.75) < 1e-9


def test_forecast_red_line_shifts_window():
    """明日窗口后移一天：平收也可能把 max 推高（基期滚出）。"""
    from src.factors.dev_windows import forecast_red_line

    cal = _cal(40)
    end = cal[-1]
    st = {d: 100.0 for d in cal}
    ix = {d: 100.0 for d in cal}
    st[cal[-10]] = 40.0          # 10 天前很低 → 明日窗口基期变成 cal[-9]
    st[cal[-9]] = 45.0
    st[end] = 100.0
    fc = {f["move"]: f for f in forecast_red_line(st, ix, cal, end, moves=(0.0,))}
    assert fc[0.0]["ratio"] > 1.2


def test_format_block_marks_red():
    wins = [{"n": 10, "dev": 91.0, "ratio": 0.91}]
    fc = [{"move": 0.0, "dev": 95.0, "ratio": 0.95},
          {"move": 0.05, "dev": 101.0, "ratio": 1.01}]
    lines = format_dev_block(wins, ("RED", 0.91), fc)
    txt = "\n".join(lines)
    assert "禁开仓" in txt and "越线" in txt
