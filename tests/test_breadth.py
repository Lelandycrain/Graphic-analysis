"""I5 宽度与梯队测试：宽度自算、分档、梯队结构（不联网）。

用法: py tests/test_breadth.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.breadth import (  # noqa: E402
    LEVELS,
    breadth_level,
    daily_breadth,
    format_breadth_line,
    ladder_structure,
    sector_ladder,
)

_CFG = {"breadth": {"narrow": 0.40, "wide": 0.60, "euphoric": 0.75, "zt_euphoric": 80}}


def _df(pcts, start="2026-01-05"):
    idx = pd.bdate_range(start, periods=len(pcts))
    return pd.DataFrame({"date": idx, "pct_chg": pcts,
                         "close": np.linspace(10, 12, len(pcts))})


def test_daily_breadth_basic():
    # 3 只票：主板涨停(+10%)、平盘、下跌
    dm = {
        "600000": _df([10.0, -2.0, 1.0]),     # 第 1 天涨停
        "600001": _df([0.0, 0.0, 0.0]),
        "600002": _df([-5.0, 3.0, -1.0]),
    }
    br = daily_breadth(dm, config=_CFG)
    assert len(br) == 3
    # 第 1 天：1 涨 / 1 平 / 1 跌 -> 上涨占比 1/3
    assert abs(br["advance_ratio"].iloc[0] - 1 / 3) < 1e-9
    # 第 1 天 1 只涨停
    assert br["zt_count"].iloc[0] == 1
    assert br["max_board"].iloc[0] == 1
    # 第 3 天没有涨停
    assert br["zt_count"].iloc[2] == 0
    assert set(["n_stocks", "advance_ratio", "zt_count", "dt_count",
                "max_board", "ladder_2plus"]) <= set(br.columns)


def test_consecutive_boards():
    # 连续两天涨停 -> max_board = 2，ladder_2plus = 1
    dm = {"600000": _df([10.0, 10.0, -3.0])}
    br = daily_breadth(dm, config=_CFG)
    assert br["max_board"].iloc[1] == 2
    assert br["ladder_2plus"].iloc[1] == 1
    assert br["max_board"].iloc[2] == 0           # 断板后归零
    # 创业板 20cm：10% 不算涨停
    dm2 = {"300001": _df([10.0, 20.0])}
    br2 = daily_breadth(dm2, config=_CFG)
    assert br2["zt_count"].iloc[0] == 0
    assert br2["zt_count"].iloc[1] == 1


def test_breadth_level():
    assert breadth_level(0.20, config=_CFG)["level"] == "narrow"
    assert breadth_level(0.50, config=_CFG)["level"] == "normal"
    assert breadth_level(0.65, config=_CFG)["level"] == "wide"
    assert breadth_level(0.80, config=_CFG)["level"] == "euphoric"
    assert breadth_level(0.50, zt_count=90, config=_CFG)["level"] == "euphoric"
    assert breadth_level(None, config=_CFG)["level"] == "unknown"
    for lv in LEVELS:
        assert lv in ("narrow", "normal", "wide", "euphoric", "unknown")
    # 永不改总仓位
    assert breadth_level(0.8, config=_CFG)["cap_mult"] == 1.0


def test_ladder_structure():
    pool = pd.DataFrame({
        "代码": ["600000", "600001", "600002", "600003", "600004"],
        "连板数": [1, 1, 2, 3, 5],
    })
    st = ladder_structure(pool)
    assert st["n_total"] == 5
    assert st["n_1board"] == 2 and st["n_2board"] == 1 and st["n_3plus"] == 2
    assert st["max_board"] == 5
    assert abs(st["ladder_ratio"] - 3 / 5) < 1e-9
    # 空池
    e = ladder_structure(pd.DataFrame())
    assert e["n_total"] == 0 and e["ladder_ratio"] is None
    # "涨停统计" 形如 3/2
    pool2 = pd.DataFrame({"代码": ["600000"], "涨停统计": ["3/2"]})
    assert ladder_structure(pool2)["max_board"] == 3


def test_sector_ladder_and_format():
    pool = pd.DataFrame({
        "代码": ["600000", "600001", "300001"],
        "连板数": [1, 3, 2],
    })
    ind = {"600000": "钢铁", "600001": "钢铁", "300001": "电池"}
    df = sector_ladder(pool, ind)
    assert len(df) == 2
    steel = df[df["industry"] == "钢铁"].iloc[0]
    assert steel["n_total"] == 2 and steel["n_3plus"] == 1
    line = format_breadth_line({"level": "wide", "advance_ratio": 0.62, "zt_count": 50},
                               {"n_1board": 30, "n_2board": 5, "n_3plus": 2, "max_board": 4})
    assert "I5:" in line and "62%" in line and "最高 4 板" in line
    assert format_breadth_line({}) == "I5: 数据缺失"


def test_empty_inputs():
    assert daily_breadth({}, config=_CFG).empty
    assert sector_ladder(pd.DataFrame(), {}).empty


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
