"""M3 政策面测试：分级、衰减、日历窗口、板块偏向。

用法: py tests/test_policy.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.policy import (  # noqa: E402
    load_policy_events,
    policy_pressure,
    policy_snapshot,
    sector_policy_bias,
)


def _events_csv(d: Path) -> Path:
    p = d / "policy.csv"
    p.write_text(
        "date,grade,target,direction,note\n"
        "2026-01-05,L1,全市场,support,降准\n"
        "2026-01-10,L3,地产,support,地方补贴\n"
        "2026-01-20,L2,全市场,restrict,减持新规\n",
        encoding="utf-8",
    )
    return p


def test_load_and_scores():
    with tempfile.TemporaryDirectory() as tmp:
        ev = load_policy_events(_events_csv(Path(tmp)))
        assert len(ev) == 3
        # L1 support = +3；L3 support = +1；L2 restrict = -2
        assert list(ev["score"]) == [3, 1, -2]
        assert load_policy_events(Path(tmp) / "missing.csv").empty


def test_pressure_decay():
    with tempfile.TemporaryDirectory() as tmp:
        ev = load_policy_events(_events_csv(Path(tmp)))
        dates = pd.DatetimeIndex(["2026-01-05", "2026-01-25", "2026-02-24"])
        pr = policy_pressure(dates, ev, half_life_days=20)
        # 1/5 当天：+3；1/10 的 L3 还没发生 -> 不叠加
        assert abs(pr.iloc[0] - 3.0) < 1e-9
        # 1/25：+3×0.5^(20/20)=1.5；+1×0.5^(15/20)≈0.5946；-2×0.5^(5/20)≈-1.6818
        expected = 3 * 0.5 + 1 * 0.5 ** 0.75 - 2 * 0.5 ** 0.25
        assert abs(pr.iloc[1] - expected) < 1e-6
        # 更晚：衰减到接近 0
        assert abs(pr.iloc[2]) < 0.5


def test_snapshot_and_targets():
    with tempfile.TemporaryDirectory() as tmp:
        ev = load_policy_events(_events_csv(Path(tmp)))
        snap = policy_snapshot("2026-01-12", events=ev, lookback_days=30)
        assert snap["regime"] in ("support", "neutral", "restrict")
        assert "地产" in snap["targets"] and "全市场" in snap["targets"]
        assert snap["cap_mult"] == 1.0                 # 不提供仓位乘数
        assert "压力" in snap["text"]
        # 板块偏向：命中返回压力，未命中返回 0
        assert sector_policy_bias("地产", snap) != 0.0
        assert sector_policy_bias("银行", snap) == 0.0


def test_snapshot_empty():
    empty = pd.DataFrame(columns=["date", "grade", "target", "direction", "note", "score"])
    snap = policy_snapshot("2026-01-12", events=empty)
    assert snap["regime"] == "unknown" and snap["cap_mult"] == 1.0


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
