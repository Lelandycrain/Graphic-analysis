"""I2 产业趋势阶段测试：五阶段判定、拥挤度、playbook（不联网）。

用法: py tests/test_trend_stage.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.trend_stage import (  # noqa: E402
    STAGES,
    STAGE_PLAYBOOK,
    attention_level,
    attention_ratio,
    format_trend_line,
    penetration_stage,
)

_CFG = {"trend": {"threshold_s1": 0.05, "threshold_s2": 0.20, "threshold_s3": 0.50,
                  "attention_hot": 2.0, "attention_cold": 0.5}}


def test_stage_boundaries():
    # 导入期 <5%
    assert penetration_stage(0.03, slope=0.002, config=_CFG)["stage"] == "N0"
    # 加速期 5%~20%（1->10 黄金段）
    r = penetration_stage(0.12, slope=0.01, config=_CFG)
    assert r["stage"] == "S1" and r["overnight"] is True and r["max_hold_days"] == 20
    # 渗透中 20%~50%
    assert penetration_stage(0.35, slope=0.005, config=_CFG)["stage"] == "S2"
    # 成熟期 >50%
    assert penetration_stage(0.67, slope=0.001, config=_CFG)["stage"] == "S3"
    # 退坡期：已 >20% 且斜率 <0
    assert penetration_stage(0.30, slope=-0.01, config=_CFG)["stage"] == "D"


def test_percent_input_normalized():
    """传 67.4（百分数）与 0.674 应等价。"""
    a = penetration_stage(67.4, config=_CFG)
    b = penetration_stage(0.674, config=_CFG)
    assert a["stage"] == b["stage"] == "S3"
    assert abs(a["level"] - b["level"]) < 1e-9


def test_unknown_when_missing():
    r = penetration_stage(None, config=_CFG)
    assert r["stage"] == "unknown"
    assert r["overnight"] is False          # 未知一律保守
    assert r["cap_mult"] == 1.0


def test_stage_playbook_constraints():
    # N0/D 必须禁隔夜（只有叙事，无业绩）
    assert STAGE_PLAYBOOK["N0"]["overnight"] is False
    assert STAGE_PLAYBOOK["D"]["overnight"] is False
    # S1 是最宽松的（可持股过夜、20 日）
    assert STAGE_PLAYBOOK["S1"]["overnight"] is True
    assert STAGE_PLAYBOOK["S1"]["max_hold_days"] == 20
    for st in STAGES:
        assert st in STAGE_PLAYBOOK
        assert STAGE_PLAYBOOK[st].get("cap_mult", 1.0) == 1.0 or "cap_mult" not in STAGE_PLAYBOOK[st]


def test_attention_ratio():
    idx = pd.bdate_range("2024-01-01", periods=300)
    amt = pd.Series(100.0, index=idx)
    amt.iloc[-1] = 300.0                    # 最后一天 3 倍量
    r = attention_ratio(amount=amt, window=250)
    assert abs(r.iloc[-1] - 3.0) < 0.05
    assert attention_level(r.iloc[-1], config=_CFG)["level"] == "hot"
    assert attention_level(0.3, config=_CFG)["level"] == "cold"
    assert attention_level(1.0, config=_CFG)["level"] == "normal"
    assert attention_level(None, config=_CFG)["level"] == "unknown"


def test_format_line():
    r = penetration_stage(0.12, slope=0.01, config=_CFG)
    r["name"] = "新能源车"
    line = format_trend_line(r)
    assert "I2:" in line and "S1" in line and "隔夜 允许" in line


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
