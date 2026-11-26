"""板块阶段 S1~S5 判定测试。

用法: py tests/test_sector_stage.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.sector_stage import (  # noqa: E402
    STAGE_NAMES,
    classify_sector_stage,
    confirm_stage,
    stage_from_metrics,
    stage_plan,
)


def test_s5_retreat_first():
    # 龙头断板 + 板块跌 3% + 涨停只剩 1 家 -> S5（即使连板高度很高也先判退潮）
    assert classify_sector_stage(-0.03, 1, 5, leader_pct=-0.05, leader_broken=True) == "PL5"
    assert classify_sector_stage(-0.03, 2, 5, leader_pct=-0.05, leader_broken=True) != "PL5"


def test_s4_rotation():
    # 无连板 + 涨幅 <1% + 涨停 <=2 -> S4
    assert classify_sector_stage(0.005, 2, 1, leader_pct=0.01) == "PL4"
    assert classify_sector_stage(0.005, 2, 2, leader_pct=0.01) != "PL4"


def test_s3_high_oscillation_with_laggards():
    # 龙头滞涨（+1%）但板块仍有 3 家涨停 -> S3
    assert classify_sector_stage(0.01, 3, 2, leader_pct=0.01) == "PL3"
    # 龙头断板同样算滞涨
    assert classify_sector_stage(0.01, 3, 2, leader_pct=0.05, leader_broken=True) == "PL3"


def test_s2_main_rise():
    assert classify_sector_stage(0.03, 5, 3, leader_pct=0.10, breadth=0.70) == "PL2"
    # 涨停 5 家但最高连板不足 3 -> 不是主升
    assert classify_sector_stage(0.03, 5, 2, leader_pct=0.10, breadth=0.70) == "PL0"


def test_s1_start_and_s0_else():
    assert classify_sector_stage(0.01, 2, 2, leader_pct=0.05) == "PL1"
    # 涨停 4 家、连板 2：既不够主升、也不在启动区间 -> S0
    assert classify_sector_stage(0.01, 4, 2, leader_pct=0.05) == "PL0"


def test_plan_and_names():
    for s in STAGE_NAMES:
        plan = stage_plan(s)
        assert plan["stage"] == s and plan["name"] == STAGE_NAMES[s]
        assert 0.0 <= plan["cap"] <= 0.70
    assert stage_plan("PL2")["cap"] == 0.70
    assert stage_plan("PL5")["cap"] == 0.0
    assert stage_plan("unknown")["stage"] == "PL0"


def test_confirm_stage():
    assert confirm_stage(["PL2", "PL2", "PL2"]) == "PL2"
    assert confirm_stage(["PL2", "PL2", "PL1"]) == "PL0"
    assert confirm_stage(["PL1", "PL2", "PL2", "PL2"], min_days=3) == "PL2"
    assert confirm_stage([]) == "PL0"


def test_stage_from_metrics():
    assert stage_from_metrics({"pct_chg_3d": -0.05}, 1, 0, leader_broken=True) == "PL5"
    assert stage_from_metrics({"pct_chg_3d": 0.04}, 6, 4, leader_pct=0.10, breadth=0.8) == "PL2"
    # 缺字段 -> 用 0.0 兜底，不抛异常
    assert stage_from_metrics({}, 0, 0) == "PL4"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
