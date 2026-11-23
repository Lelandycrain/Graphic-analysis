"""板块综合强度分（sec_strength_score / sec_counter_score）测试（**不联网**）。

用法: py tests/test_sector_scores.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.sector_strength import (  # noqa: E402
    counter_scores,
    rank_sectors,
    strength_scores,
)


def _cross():
    return pd.DataFrame({
        "name": ["A", "B", "C", "D"],
        "rs_5d": [0.06, 0.02, -0.01, 0.04],
        "pct_chg_5d": [0.08, 0.03, -0.02, 0.05],
        "volume_change_5d": [0.30, 0.10, -0.10, 0.20],
        "max_drawdown_20d": [-0.02, -0.05, -0.12, -0.03],
    })


def test_strength_scores_bounds_and_order():
    out = strength_scores(_cross())
    assert "sec_strength_score" in out.columns
    s = out["sec_strength_score"]
    assert s.between(0, 1).all()
    # A 四项全优 -> 应排第一；C 四项全差 -> 应排最后
    assert out.loc[s.idxmax(), "name"] == "A"
    assert out.loc[s.idxmin(), "name"] == "C"


def test_missing_column_renormalized():
    df = _cross().drop(columns=["volume_change_5d"])
    out = strength_scores(df)
    assert out["sec_strength_score"].notna().all()
    assert out.loc[out["sec_strength_score"].idxmax(), "name"] == "A"


def test_no_columns_gives_nan():
    out = strength_scores(pd.DataFrame({"name": ["A", "B"]}))
    assert out["sec_strength_score"].isna().all()


def test_counter_score_only_when_bench_down():
    down = counter_scores(_cross(), bench_ret_5d=-0.03)
    assert down["sec_counter_score"].notna().all()
    assert down["sec_counter_score"].between(0, 1).all()
    up = counter_scores(_cross(), bench_ret_5d=0.02)
    assert up["sec_counter_score"].isna().all()      # 基准没跌 → 不定义"逆势"
    assert counter_scores(_cross(), bench_ret_5d=None)["sec_counter_score"].isna().all()


def test_rank_sectors_with_scores():
    idx = pd.bdate_range("2024-01-02", periods=40)
    index = pd.DataFrame({"date": idx, "close": np.linspace(3000, 3100, 40),
                          "high": np.linspace(3010, 3110, 40),
                          "low": np.linspace(2990, 3090, 40),
                          "open": np.linspace(3000, 3100, 40),
                          "volume": np.full(40, 1e9)})
    hists = {}
    for i, name in enumerate(("强", "中", "弱")):
        close = np.linspace(1000, 1000 * (1.20 - 0.08 * i), 40)
        hists[name] = pd.DataFrame({"date": idx, "close": close,
                                    "high": close * 1.01, "low": close * 0.99,
                                    "open": close, "volume": np.full(40, 1e8)})
    df = rank_sectors(hists, index, with_scores=True)
    assert "sec_strength_score" in df.columns
    assert df["name"].iloc[0] == "强"
    # 旧行为（默认参数）不变：仍按 rs_5d 排序且没有分数列
    old = rank_sectors(hists, index)
    assert "sec_strength_score" not in old.columns
    assert list(old["name"]) == list(df["name"])


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
