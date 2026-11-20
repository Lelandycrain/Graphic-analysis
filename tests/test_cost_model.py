"""F7 成本模型测试。

用法: py tests/test_cost_model.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.cost_model import (  # noqa: E402
    annual_friction_rate,
    cost_share,
    effective_commission,
    impact_bp,
    max_yearly_trades,
    net_return,
    roundtrip_cost,
    roundtrip_cost_with_min,
    total_cost,
    turnover_multiple,
)


def test_roundtrip_cost_default_is_30bp():
    assert abs(roundtrip_cost() - 0.003) < 1e-12


def test_min_commission_bites_small_orders():
    assert abs(effective_commission(10_000) - 5.0) < 1e-9      # 最低 5 元
    assert abs(effective_commission(1_000_000) - 250.0) < 1e-9  # 万 2.5
    c_small = roundtrip_cost_with_min(5_000)
    c_big = roundtrip_cost_with_min(1_000_000)
    assert abs(c_small - 0.0045) < 1e-9        # 2*5 + 2.5 + 10 = 22.5 → 0.45%
    assert abs(c_big - 0.003) < 1e-9           # 大单回到 0.30%
    assert c_small > c_big


def test_impact_monotonic_and_total():
    assert impact_bp(250_000, 100_000_000) < impact_bp(1_000_000, 100_000_000)
    assert abs(impact_bp(1_000_000, 100_000_000) - 1.0) < 1e-9   # 1% 占比 → 1bp
    assert total_cost(1_000_000, 0.0) < total_cost(1_000_000, 100_000_000)


def test_share_net_and_friction():
    assert abs(cost_share(0.003, 0.003) - 1.0) < 1e-12
    assert abs(net_return(0.0048, 0.003) - 0.0018) < 1e-12
    assert abs(annual_friction_rate(60, 0.25, 0.003) - 0.045) < 1e-12
    assert abs(turnover_multiple(60_500_000, 1_000_000) - 60.5) < 1e-9
    # 毛 0.5%、成本 0.3%、仓位 25%，预算 30% → 0.3*0.005/0.003 = 0.5 (<1 → 不达标)
    assert max_yearly_trades(0.005, 0.003, 0.25) < 1.0
    assert max_yearly_trades(0.02, 0.003, 0.25) > 1.0


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
            ok += 1
        except AssertionError as e:  # noqa: PERF203
            print(f"[FAIL] {fn.__name__}: {e}")
    print(f"\n{ok}/{len(fns)} tests passed")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
