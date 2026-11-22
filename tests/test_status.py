"""C6 地位与辨识度测试（**不联网**）：连板、横截面地位、动作映射。

用法: py tests/test_status.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.status import (  # noqa: E402
    LEVELS,
    PLAYBOOK,
    board_count_series,
    format_status_line,
    status_playbook,
    status_rank,
)


def _bars(pcts, code="600000"):
    n = len(pcts)
    idx = pd.bdate_range("2024-01-02", periods=n)
    close = 10 * (1 + np.asarray(pcts) / 100).cumprod()
    return pd.DataFrame({"date": idx, "close": close, "pct_chg": pcts})


def test_board_count():
    # 主板涨停阈值 9.5%；连续 3 天涨停 -> 1,2,3；断板归零
    p = [0.0, 10.0, 10.0, 10.0, -5.0, 10.0]
    b = board_count_series(_bars(p), "600000")
    assert list(b.to_numpy()) == [0, 1, 2, 3, 0, 1]
    # 创业板 20% 阈值：10% 不算涨停
    b2 = board_count_series(_bars([10.0, 10.0]), "300750")
    assert list(b2.to_numpy()) == [0, 0]
    assert board_count_series(pd.DataFrame(), "600000").empty


def test_status_rank_cross_section():
    day = pd.DataFrame({
        "code": ["a", "b", "c", "d"],
        "board": [3.0, 2.0, 1.0, 0.0],
        "amount": [5e8, 3e8, 1e8, 2e8],
    })
    r = status_rank(day).set_index("code")
    assert r.loc["a", "status"] == "leader"      # 连板最高
    assert r.loc["b", "status"] == "mid"         # 2 板
    assert r.loc["c", "status"] == "follow"      # 首板
    assert r.loc["d", "status"] == "none"        # 未涨停


def test_overheated_flag():
    """首板里成交额前 20% 应被标 overheated（实测更差），且不升为中军。"""
    day = pd.DataFrame({
        "code": [f"s{i}" for i in range(10)],
        "board": [4.0] + [1.0] * 9,
        "amount": [9e8] + [float(i) * 1e8 for i in range(1, 10)],
    })
    r = status_rank(day).set_index("code")
    hot = r[r["overheated"]]
    assert len(hot) >= 2                        # 成交额最大的几只是 overheated
    assert (hot["status"] == "follow").all()    # 不因成交额大而升为中军
    assert r.loc["s0", "status"] == "leader"


def test_playbook_and_mult():
    for lv in LEVELS:
        assert PLAYBOOK[lv].get("max_hold_days") is not None
    lead = status_playbook("leader")
    assert lead["overnight"] is True and lead["relay"] is True
    fol = status_playbook("follow")
    assert fol["overnight"] is False and fol["max_hold_days"] == 1
    # 永远不改总仓位
    for lv in LEVELS:
        assert status_playbook(lv)["cap_mult"] == 1.0
    assert status_playbook("unknown-x")["status"] == "none"


def test_format_line():
    assert "leader" in format_status_line("leader")
    assert "follow" in format_status_line("follow")
    assert format_status_line("") == "C6: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
