"""F5 地位闸门测试（日线代理 + 打分 + 否决）。

用法: py tests/test_leader_gate.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.leader_gate import (  # noqa: E402
    add_leader_features,
    leader_gate,
    leader_score_v2,
)


def _pool():
    return pd.DataFrame({
        "代码": ["600001", "600002", "000001", "000002"],
        "连板数": [3, 1, 2, 1],
    })


def test_features_sector_rank_and_gap():
    sector_map = {"600001": "A", "600002": "A", "000001": "B", "000002": "B"}
    df = add_leader_features(_pool(), sector_map=sector_map)
    assert df["max_board"].iloc[0] == 3
    a = df[df["sector"] == "A"].set_index("代码")
    assert a.loc["600001", "sec_rank"] == 1
    assert a.loc["600002", "sec_rank"] == 2
    assert a.loc["600001", "gap_to_top"] == 0
    assert a.loc["600002", "gap_to_top"] == 2
    assert a.loc["600001", "sector_lu_count"] == 2


def test_score_preferred_is_full_and_allowed():
    sector_map = {"600001": "A", "600002": "A", "000001": "B", "000002": "B"}
    df = add_leader_features(_pool(), sector_map=sector_map).set_index("代码")
    # 板块第1、首板、身位差2、位置低 → 40+20+20+20 = 100
    row = df.loc["600002"].copy()
    row["sec_rank"] = 1
    res = leader_score_v2(row, pos_pct=0.40)
    assert res["score"] == 100.0 and res["veto"] is False
    gate = leader_gate(row, pos_pct=0.40)
    assert gate["allow"] is True and gate["size_factor"] == 1.0


def test_veto_follower_mid_board():
    sector_map = {"600001": "A", "600002": "A", "000001": "B", "000002": "B"}
    df = add_leader_features(_pool(), sector_map=sector_map).set_index("代码")
    row = df.loc["000001"]  # 板块B第1（2板），不是跟风
    assert leader_gate(row, pos_pct=0.40)["allow"] is True

    row2 = row.copy()
    row2["sec_rank"] = 2   # 同板块第2 + 2板 → 跟风中位板
    assert leader_gate(row2, pos_pct=0.40)["allow"] is False


def test_veto_gap_position_deviation_retreat():
    sector_map = {"600001": "A", "600002": "A", "000001": "B", "000002": "B"}
    df = add_leader_features(_pool(), sector_map=sector_map).set_index("代码")
    row = df.loc["600002"].copy()
    row["sec_rank"] = 1

    row_gap = row.copy()
    row_gap["gap_to_top"] = 4
    assert leader_gate(row_gap, pos_pct=0.40)["allow"] is False

    assert leader_gate(row, pos_pct=0.85)["allow"] is False
    assert leader_gate(row, pos_pct=0.40, deviation_level="severe")["allow"] is False
    assert leader_gate(row, pos_pct=0.40, retreat=True)["allow"] is False


def test_scan_leaders_emits_next_day_and_vetoes():
    from src.strategy.entry_scan import scan_leaders

    n = 60
    dates = pd.bdate_range("2024-01-01", periods=n)

    def build(limit_days):
        close = [10.0] * n
        for k in limit_days:
            close[k] = round(close[k - 1] * 1.10, 2)
        last = close[max(limit_days)]
        for i in range(max(limit_days) + 1, n):
            close[i] = last
        highs = [c if i in limit_days else c * 1.005 for i, c in enumerate(close)]
        lows = [c * 0.97 for c in close]
        return pd.DataFrame({
            "date": dates, "open": close, "high": highs, "low": lows, "close": close,
            "volume": [1e8] * n, "amount": [1e9] * n,
            "pct_chg": pd.Series(close).pct_change().fillna(0).values * 100.0,
            "turnover": 0.05,
        })

    # 600001: 3板（板块A第1，但位置最高→否决）
    # 600002: 2板（板块A第2 → 跟风中位板否决）
    # 000001: 1板（板块B第1 → 允许）
    data = {
        "600001": build([55, 56, 57]),
        "600002": build([56, 57]),
        "000001": build([57]),
    }
    res = scan_leaders(data, sector_map={"600001": "A", "600002": "A", "000001": "B"},
                       top_k=3, min_amount=0)
    # 600002 在 57 日已升为 2 板（跟风中位板）→ 当日被否决；
    # 它在 56 日只是首板，允许，买入日=57
    last = res[res["date"] == dates[58]]
    assert set(last["code"]) == {"000001"}
    assert "600001" not in set(res["code"])          # 位置 >80% 分位
    assert ("600002" in set(res["code"]))             # 56 日首板允许（买入 57）
    assert pd.Timestamp(res["date"].min()) == dates[57]


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
