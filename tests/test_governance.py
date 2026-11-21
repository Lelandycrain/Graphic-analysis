"""C4 治理与股东回报测试（**不联网**）。

用法: py tests/test_governance.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.governance import (  # noqa: E402
    GOV_LEVELS,
    format_governance_line,
    governance_gate,
    pledge_market_level,
)

_CFG = {"governance": {"pledge_watch": 0.50, "pledge_block": 0.70,
                       "reduction_big": 0.02}}


def test_clean_case():
    r = governance_gate(config=_CFG)
    assert r["level"] == "clean"
    assert r["block_open"] is False
    assert r["cap_mult"] == 1.0
    # 回购只是提示，不改变状态
    r2 = governance_gate(buyback_flag=True, config=_CFG)
    assert r2["level"] == "clean"
    assert any("回购" in x for x in r2["reasons"])


def test_big_reduction_blocks():
    r = governance_gate(reduction_flag=True, reduction_ratio=0.03, config=_CFG)
    assert r["level"] == "block" and r["block_open"] is True
    # 小额减持只降级，不否决
    r2 = governance_gate(reduction_flag=True, reduction_ratio=0.005, config=_CFG)
    assert r2["level"] == "watch" and r2["block_open"] is False
    assert r2["block_overnight"] is True and r2["block_relay"] is True
    # 已披露减持比例（无 flag）也算
    r3 = governance_gate(reduction_ratio=0.025, config=_CFG)
    assert r3["block_open"] is True


def test_pledge_thresholds():
    assert governance_gate(pledge_ratio=0.30, config=_CFG)["level"] == "clean"
    assert governance_gate(pledge_ratio=0.55, config=_CFG)["level"] == "watch"
    hard = governance_gate(pledge_ratio=0.80, config=_CFG)
    assert hard["level"] == "block" and hard["block_open"] is True
    # 边界
    assert governance_gate(pledge_ratio=0.70, config=_CFG)["level"] == "block"
    assert governance_gate(pledge_ratio=0.50, config=_CFG)["level"] == "watch"


def test_delisting_and_cap_mult():
    r = governance_gate(delisting_risk=True, config=_CFG)
    assert r["level"] == "block" and r["block_open"] is True
    for kwargs in ({}, {"reduction_ratio": 0.05}, {"pledge_ratio": 0.9},
                   {"delisting_risk": True}):
        assert governance_gate(config=_CFG, **kwargs)["cap_mult"] == 1.0


def test_pledge_market_level():
    idx = pd.bdate_range("2015-01-05", periods=400)
    up = pd.DataFrame({"pledge_ratio": np.linspace(1.0, 6.0, 400)}, index=idx)
    lv = pledge_market_level(up, window=250)
    assert lv["level"] == "high" and lv["pct"] > 0.9
    down = pd.DataFrame({"pledge_ratio": np.linspace(6.0, 1.0, 400)}, index=idx)
    assert pledge_market_level(down, window=250)["level"] == "low"
    assert pledge_market_level(pd.DataFrame(), window=250)["level"] == "unknown"


def test_format_line():
    assert format_governance_line({}) == "C4: 数据缺失"
    line = format_governance_line(governance_gate(pledge_ratio=0.8, config=_CFG))
    assert "block" in line and "否决" in line
    assert "clean" in format_governance_line(governance_gate(config=_CFG))


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
