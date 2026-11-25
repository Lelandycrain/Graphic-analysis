# -*- coding: utf-8 -*-
"""涨停池温度 / 60 日位置（纯函数）。"""
import pandas as pd

from src.data.sina_quotes import position_60
from src.factors.pool_temp import format_temp_line, parse_pool_stats, temperature


def _mk(date, zt, zb, dt, max_board, lianban):
    tot = zt + zb
    return {"date": date, "zt": zt, "zb": zb, "dt": dt, "max_board": max_board,
            "lianban": lianban, "seal_rate": zt / tot if tot else 0.0,
            "zhaban_rate": zb / tot if tot else 0.0}


def test_parse_pool_stats_from_ths_payload():
    payload = {"limit_up_count": {"today": {"num": 51, "history_num": 81, "open_num": 30}},
               "limit_down_count": {"today": {"num": 43}}}
    rows = [{"high_days": "5天5板"}, {"high_days": "10天6板"}, {"high_days": "首板"}]
    st = parse_pool_stats(payload, rows)
    assert st["zt"] == 51 and st["zb"] == 30 and st["dt"] == 43
    assert st["max_board"] == 6 and st["lianban"] == 2
    assert abs(st["seal_rate"] - 51 / 81) < 1e-9


def test_temperature_extremes():
    hist = [_mk("202611%02d" % (i + 1), 20 + i, 10, 30 - i, 2, 3) for i in range(30)]
    hot = hist + [_mk("20261201", 200, 5, 1, 6, 40)]
    cold = hist + [_mk("20261201", 3, 60, 90, 1, 0)]
    th = temperature(hot, "20261201")
    tc = temperature(cold, "20261201")
    assert th["temperature"] > 80 and tc["temperature"] < 20
    assert th["temperature_delta"] is not None
    assert "T=" in format_temp_line(th)


def test_temperature_needs_history():
    assert temperature([_mk("20261125", 51, 30, 43, 5, 14)], "20261125").get("error")
    assert temperature([], "20261125").get("error")
    hist = [_mk("2026110%d" % i, 30, 10, 5, 3, 5) for i in range(1, 8)]
    assert temperature(hist, "20260901").get("error")


def test_position_60_range():
    bars = [{"day": "2026-%02d-01" % (i % 12 + 1), "open": 10, "high": 10 + i * 0.1,
             "low": 10, "close": 10 + i * 0.1, "volume": 1} for i in range(60)]
    p = position_60(bars, 60)
    assert p["pos60"] == 100.0                      # 收盘=区间最高
    assert p["drawdown_from_high"] == 0.0
    assert position_60(bars[:3]) is None
    bars2 = bars[:-1] + [{"day": "2026-12-01", "open": 10, "high": 10, "low": 10,
                          "close": 10, "volume": 1}]
    assert 0 <= position_60(bars2, 60)["pos60"] <= 100
