"""X5 成本预算测试（**不联网**）。

用法: py tests/test_cost_budget.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.cost_budget import (  # noqa: E402
    SLIPPAGE_BOARD,
    SLIPPAGE_MILD,
    assess,
    breakeven_slippage,
    format_cost_line,
    friction_table,
    min_gross_for_share,
    nominal_cost,
    total_cost,
)

_CFG = {"cost_budget": {"max_cost_share": 0.30}}


def test_nominal_cost_breakdown():
    n = nominal_cost()
    # 2×0.025% + 0.05% + 2×0.001% = 0.102%
    assert abs(n["commission"] - 0.0005) < 1e-9
    assert abs(n["stamp"] - 0.0005) < 1e-9
    assert abs(n["transfer"] - 0.00002) < 1e-9
    assert abs(n["total"] - 0.00102) < 1e-9


def test_total_cost_with_slippage():
    assert abs(total_cost(0.0) - 0.00102) < 1e-6      # 无滑点 = 名义
    assert abs(total_cost(SLIPPAGE_MILD) - 0.00302) < 1e-6
    assert abs(total_cost(SLIPPAGE_BOARD) - 0.01702) < 1e-6


def test_breakeven_slippage():
    # 打板毛 1.88%：(1.88% − 0.102%) / 2 = 0.889%
    be = breakeven_slippage(0.0188)
    assert abs(be - 0.00889) < 1e-4
    # 低吸毛 0.03%：(0.03% − 0.102%) < 0 -> 0（负期望无可承受滑点）
    assert breakeven_slippage(0.0003) == 0.0
    assert breakeven_slippage(-0.0023) == 0.0


def test_min_gross_for_share():
    # 温和往返 0.302% / 30% = 1.007%
    assert abs(min_gross_for_share(0.30, SLIPPAGE_MILD) - 0.01007) < 1e-4
    # 打板往返 1.702% / 30% = 5.673%
    assert abs(min_gross_for_share(0.30, SLIPPAGE_BOARD) - 0.05673) < 1e-4


def test_assess_board_vs_dip():
    b = assess(0.0188, SLIPPAGE_MILD, config=_CFG)
    assert abs(b["net"] - 0.01578) < 1e-4
    assert b["alive"] is True and b["passes_share_rule"] is True
    # 低吸 +0.03% 在温和滑点下被成本推成负
    d = assess(0.0003, SLIPPAGE_MILD, config=_CFG)
    assert d["net"] < 0 and d["alive"] is False
    assert d["verdict"] == "成本吃掉全部收益"
    # 打板在打板滑点下仍然为正，但成本占比 91% -> 不过 30% 规则
    bb = assess(0.0188, SLIPPAGE_BOARD, config=_CFG)
    assert bb["net"] > 0 and bb["passes_share_rule"] is False


def test_friction_and_format():
    f = friction_table(1.0, 0.30, SLIPPAGE_MILD)
    assert f["trades_per_year"] == 250
    assert abs(f["annual_friction"] - 250 * 0.30 * 0.00302) < 1e-6
    assert "X5" in format_cost_line(assess(0.0188))
    assert format_cost_line({}) == "X5: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
