"""X4 仓位与风险预算测试（**不联网**）。

用法: py tests/test_risk_budget.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.risk_budget import (  # noqa: E402
    budget_sweep,
    format_budget_line,
    kelly_risk,
    position_from_risk,
    recommend_risk,
    simulate,
)

_CFG = {"risk_budget": {"max_single": 0.30, "max_risk_per_trade": 0.01}}


def test_kelly_matches_formula():
    # p=0.5, b=2 -> edge = 0.5*2-0.5 = 0.5, f* = 0.5/2 = 0.25
    k = kelly_risk(0.5, 2.0)
    assert abs(k["full"] - 0.25) < 1e-9
    assert abs(k["half"] - 0.125) < 1e-9
    # 实测打板 T+3：p=0.484, b=1.59 -> f* ≈ 0.1595
    k2 = kelly_risk(0.484, 1.59)
    assert abs(k2["full"] - 0.1595) < 1e-3


def test_kelly_zero_on_negative_expectancy():
    k = kelly_risk(0.414, 1.13)          # 半路：负期望
    assert k["full"] == 0.0
    assert k["edge"] < 0
    assert kelly_risk(0.5, 0.0)["full"] == 0.0    # b<=0 保护


def test_position_from_risk_capped():
    # 16% 风险 / 3% 止损 = 5.3 倍 -> 被 30% 上限截断
    p = position_from_risk(0.16, 0.03, config=_CFG)
    assert p["weight_raw"] > 5
    assert p["weight"] == 0.30
    assert p["capped"] is True
    assert abs(p["risk_after_cap"] - 0.009) < 1e-9     # 30% × 3% = 0.9%
    # 小额风险不被截断
    p2 = position_from_risk(0.005, 0.03, config=_CFG)
    assert p2["capped"] is False
    assert abs(p2["weight"] - 0.005 / 0.03) < 1e-3     # 函数内部四舍五入到 4 位


def test_simulate_monotonic_risk():
    """风险越大，回撤越大（同一随机种子下应单调）。"""
    a = simulate(0.484, 1.59, n_trades=100, risk_frac=0.01, n_sims=300, seed=1)
    b = simulate(0.484, 1.59, n_trades=100, risk_frac=0.05, n_sims=300, seed=1)
    assert abs(b["mdd_median"]) > abs(a["mdd_median"])
    assert b["ruin_prob"] >= a["ruin_prob"]


def test_negative_edge_loses():
    s = simulate(0.414, 1.13, n_trades=200, risk_frac=0.02, n_sims=500, seed=2)
    assert s["final_median"] < 1.0        # 终值中位亏钱
    assert s["ruin_prob"] > 0.05


def test_sweep_and_recommend():
    sw = budget_sweep(0.484, 1.59, risks=[0.005, 0.02], n_trades=100, n_sims=200)
    assert len(sw) == 2
    assert {"risk_frac", "final_median", "mdd_median", "ruin_prob"} <= set(sw[0])
    rec = recommend_risk(0.484, 1.59, max_mdd=0.20, config=_CFG)
    assert 0 < rec["risk_frac"] <= 0.01     # 受 max_risk_per_trade 约束
    assert abs(rec["mdd_median"]) <= 0.20
    assert "X4" in format_budget_line(rec)
    assert format_budget_line({}) == "X4: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
