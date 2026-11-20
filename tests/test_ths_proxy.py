"""F1 同花顺代理面板测试（883992/883987/883986/883404）。

用法: py tests/test_ths_proxy.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.ths_proxy import ths_gate, ths_stage  # noqa: E402


def test_stage_thresholds():
    assert ths_stage(-3.0) == "ice"
    assert ths_stage(-0.3) == "weak"
    assert ths_stage(0.8) == "neutral"
    assert ths_stage(2.0) == "strong"
    assert ths_stage(4.0) == "climax"


def test_gate_normal():
    g = ths_gate(0.83, -0.53, zt=1.77)
    assert g["stage"] == "neutral"
    assert abs(g["board_odds"] - 1.36) < 1e-9
    assert abs(g["yizi_premium"] - 0.94) < 1e-9
    assert g["cap"] == 0.5
    assert g["allow_daban"] is True
    assert g["size_factor"] == 1.0


def test_gate_negative_odds_forbids_daban():
    g = ths_gate(0.5, 1.2)          # 封板不如炸板
    assert g["board_odds"] < 0
    assert g["allow_daban"] is False
    assert any("禁打板" in n for n in g["notes"])


def test_gate_ice_and_climax():
    ice = ths_gate(-3.0, -5.0)
    assert ice["stage"] == "ice" and ice["cap"] == 0.2 and ice["allow_daban"] is False

    climax = ths_gate(4.5, 1.0)
    assert climax["stage"] == "climax" and climax["allow_daban"] is False
    assert climax["cap"] == 0.8


def test_gate_yizi_penalty_and_extreme_filter():
    g = ths_gate(2.0, -0.5, zt=5.0, extreme=-2.5)
    assert g["yizi_premium"] == 3.0
    assert abs(g["cap"] - 0.7 * 0.7 * 0.8) < 1e-9   # strong(0.7) × 一字(0.7) × 404(0.8)
    assert g["size_factor"] == 0.5
    assert any("一字" in n for n in g["notes"])
    assert any("404" in n for n in g["notes"])


def test_gate_404_as_dividing_line():
    up = ths_gate(0.8, -0.5, extreme=1.2)
    down = ths_gate(0.8, -0.5, extreme=-0.5)
    assert up["cap"] > down["cap"]          # 分界线上方给更高仓位
    assert any("净流入" in n for n in up["notes"])
    assert any("净流出" in n for n in down["notes"])


def test_regime_flags():
    from src.factors.ths_proxy import regime_flags

    dates = pd.bdate_range("2024-01-01", periods=40)
    hot = pd.DataFrame({"date": dates, "883992": [1.0] * 40, "883404": [1.0] * 40})
    rf = regime_flags(hot, window=10, min_periods=5)
    assert bool(rf["g1"].iloc[-1]) and bool(rf["g2"].iloc[-1]) and bool(rf["g3"].iloc[-1])

    cold = pd.DataFrame({"date": dates, "883992": [-1.0] * 40, "883404": [-1.0] * 40})
    rf2 = regime_flags(cold, window=10, min_periods=5)
    assert not bool(rf2["g1"].iloc[-1]) and not bool(rf2["g3"].iloc[-1])


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
