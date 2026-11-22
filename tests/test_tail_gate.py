"""X7 尾部闸门测试（**不联网**）。

用法: py tests/test_tail_gate.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.tail_gate import (  # noqa: E402
    BOARD_HOT,
    DEV_BLOCK,
    DEV_WATCH,
    POS_HIGH,
    cvar,
    format_tail_line,
    tail_gate,
)

_CFG = {"tail_gate": {"dev_watch": 50.0, "dev_block": 100.0,
                      "pos_high": 0.80, "board_hot": 3.0}}


def test_thresholds_match_measured():
    """阈值必须与实测同步（改了要同时改文档）。"""
    assert (DEV_WATCH, DEV_BLOCK, POS_HIGH, BOARD_HOT) == (50.0, 100.0, 0.80, 3.0)


def test_cvar():
    v = pd.Series(np.linspace(-30, 10, 100))
    c = cvar(v, 0.05)
    assert c is not None and c < v.min() + 2.0    # 最差 5% 的均值接近最小值
    assert cvar([1, 2, 3]) is None                 # 样本不足


def test_clean_case():
    r = tail_gate(dev20=20, pos60=0.4, board=1, config=_CFG)
    assert r["level"] == "clean" and r["block_open"] is False
    assert r["position_mult"] == 1.0 and r["cap_mult"] == 1.0


def test_deviation_blocks():
    # ≥100% 严重异动 -> 禁开仓（CVaR −44.5%）
    hard = tail_gate(dev20=120, config=_CFG)
    assert hard["level"] == "block" and hard["block_open"] is True
    # 50~100% -> 禁隔夜（跌停率 37.3%）
    watch = tail_gate(dev20=60, config=_CFG)
    assert watch["level"] == "watch" and watch["block_overnight"] is True
    # 边界
    assert tail_gate(dev20=100, config=_CFG)["block_open"] is True
    assert tail_gate(dev20=50, config=_CFG)["block_overnight"] is True


def test_position_and_board():
    assert tail_gate(pos60=0.85, config=_CFG)["block_overnight"] is True
    hot = tail_gate(board=4, config=_CFG)
    assert hot["position_mult"] == 0.5 and hot["block_overnight"] is True
    # 永远不改总仓位
    for kw in ({}, {"dev20": 200}, {"pos60": 0.95}, {"board": 9}):
        assert tail_gate(config=_CFG, **kw)["cap_mult"] == 1.0


def test_format_line():
    assert "X7" in format_tail_line(tail_gate(dev20=120, config=_CFG))
    assert "禁开仓" in format_tail_line(tail_gate(dev20=120, config=_CFG))
    assert "clean" in format_tail_line(tail_gate(config=_CFG))
    assert format_tail_line({}) == "X7: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
