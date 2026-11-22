"""X1 市场状态测试（**不联网**）：状态划分、仓位表、二维联合。

用法: py tests/test_market_state.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.market_state import (  # noqa: E402
    STAGES,
    STATES,
    format_state_line,
    joint_cap,
    market_state_series,
    state_cap,
)


def _series(path):
    """按给定的日收益路径造价格序列。"""
    idx = pd.bdate_range("2015-01-05", periods=len(path))
    return pd.Series(100 * (1 + np.asarray(path)).cumprod(), index=idx)


def test_states_detected():
    up = _series(np.full(400, 0.003))          # 稳步上涨
    st = market_state_series(up)
    assert st["state"].iloc[-1] == "up"
    down = _series(np.full(400, -0.003))
    assert market_state_series(down)["state"].iloc[-1] == "down"
    # 横盘（MA20/MA60 缠绕）-> range
    flat = _series(np.tile([0.004, -0.004], 200))
    assert market_state_series(flat)["state"].iloc[-1] == "range"


def test_panic_requires_high_vol_and_drop():
    # 先平稳 380 天，再急跌**且波动放大** -> 触发 panic
    # 注意：必须让跌幅"有变化"，全是 −3% 会让 std=0（波动率反而低）
    crash = np.array([-0.03, -0.05, -0.02, -0.06, -0.01, -0.04, -0.07, -0.02,
                      -0.05, -0.03, -0.08, -0.02, -0.04, -0.06, -0.01, -0.05,
                      -0.03, -0.07, -0.02, -0.04])
    path = np.concatenate([np.tile([0.001, -0.001], 190), crash])
    s = _series(path)
    st = market_state_series(s)
    assert st["state"].iloc[-1] == "panic"


def test_caps():
    caps = {s: state_cap(s)["cap_mult"] for s in STATES}
    assert caps["up"] == 1.0
    assert caps["panic"] == 0.3                 # 最严
    assert caps["range"] < caps["down"]         # 震荡比下跌更差（实测）
    assert state_cap("whatever")["cap_mult"] == 0.5   # 未知保守
    assert all(0 <= v <= 1.0 for v in caps.values())


def test_joint_cap_takes_min():
    """状态 × 阶段取更严的一端（不相乘，避免重复打折）。"""
    r = joint_cap("up", "fermentation")
    assert r["cap_mult"] == 1.0
    r2 = joint_cap("up", "retreat")
    assert r2["cap_mult"] == 0.0               # retreat 全禁
    r3 = joint_cap("panic", "fermentation")
    assert abs(r3["cap_mult"] - 0.3) < 1e-9    # 取 panic 的更严值
    r4 = joint_cap("up", None)                 # 阶段未知 -> 不折减
    assert r4["cap_mult"] == 1.0
    for s in STAGES:
        assert 0 <= joint_cap("range", s)["cap_mult"] <= 1.0


def test_format_line():
    assert format_state_line({}) == "X1: 数据缺失"
    line = format_state_line(joint_cap("down", "repair"))
    assert "X1:" in line and "down" in line and "cap" in line


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
