"""四事件排雷因子（解禁/减持/质押/商誉）测试（**不联网**）。

用法: py tests/test_risk_events.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.risk_events import (  # noqa: E402
    format_event_line,
    goodwill_ratio,
    pledge_ratio,
    reduce_plan_ratio,
    risk_event_gate,
    unlock_ratio_30d,
)


def _release():
    return pd.DataFrame({
        "代码": ["600000", "600000", "600000", "000001"],
        "解禁日": ["2026-12-05", "2026-12-20", "2027-06-01", "2026-12-10"],
        "解禁股数": [3.0e7, 2.0e7, 9.0e7, 5.0e7],
    })


def test_unlock_ratio_window_and_code():
    total = 1.0e9
    r = unlock_ratio_30d(_release(), total, code="600000", asof="2026-11-23")
    assert abs(r - 0.05) < 1e-9           # 只有 12-05 与 12-20 落在 30 日内
    # 直接给股数也可
    assert abs(unlock_ratio_30d(5.0e7, total) - 0.05) < 1e-9
    # 30 日内没有解禁 -> 0（不是 None）
    assert unlock_ratio_30d(_release(), total, code="600000", asof="2026-01-01") == 0.0
    # 无法计算 -> None
    assert unlock_ratio_30d(None, total) is None
    assert unlock_ratio_30d(_release(), None) is None


def test_reduce_plan_ratio():
    plan = pd.DataFrame({"代码": ["600000"], "公告日": ["2026-12-01"], "计划减持数量": [2.5e7]})
    r = reduce_plan_ratio(plan, 1.0e9, code="600000", asof="2026-11-23")
    assert abs(r - 0.025) < 1e-9


def test_pledge_and_goodwill():
    assert abs(pledge_ratio(7.2e8, 1.0e9) - 0.72) < 1e-9
    assert abs(goodwill_ratio(3.5e8, 1.0e9) - 0.35) < 1e-9
    assert pledge_ratio(1, 0) is None          # 除零 -> None
    assert goodwill_ratio(None, 1e9) is None   # 缺数据 -> None


def test_gate_blocks_open():
    r = risk_event_gate(unlock=0.12)
    assert r["block_open"] is True and r["block_overnight"] is True
    r = risk_event_gate(goodwill=0.35)
    assert r["block_open"] is True
    r = risk_event_gate(reduce=0.03)
    assert r["block_open"] is True


def test_gate_pledge_warn_only_blocks_overnight():
    r = risk_event_gate(pledge=0.60)
    assert r["block_open"] is False and r["block_overnight"] is True
    assert any("禁隔夜" in x for x in r["reasons"])


def test_gate_clean_and_empty():
    r = risk_event_gate(unlock=0.02, reduce=0.001, pledge=0.10, goodwill=0.05)
    assert r["block_open"] is False and r["block_overnight"] is False
    assert r["text"] == "四事件均未触发"
    assert risk_event_gate()["block_open"] is False     # 全 None 不误报


def test_thresholds_follow_governance():
    cfg = {"governance": {"pledge_block": 0.50, "pledge_watch": 0.40,
                          "reduction_big": 0.01}}
    assert risk_event_gate(pledge=0.55, config=cfg)["block_open"] is True
    assert risk_event_gate(reduce=0.015, config=cfg)["block_open"] is True


def test_format_line():
    assert "12.1" in format_event_line(risk_event_gate(unlock=0.12))
    assert format_event_line({}) == "12.1: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
