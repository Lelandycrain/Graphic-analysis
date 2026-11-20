"""F2 买点四型 / 盈亏比 / 入场闸门测试。

用法: py tests/test_entry_rules.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.entry_rules import (  # noqa: E402
    classify_buy_point,
    entry_gate,
    node_check,
    rr_gate,
)


def _mk(closes, opens=None, highs=None, lows=None, vols=None):
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    opens = closes.copy() if opens is None else np.asarray(opens, dtype=float)
    highs = np.maximum(opens, closes) * 1.005 if highs is None else np.asarray(highs, dtype=float)
    lows = np.minimum(opens, closes) * 0.995 if lows is None else np.asarray(lows, dtype=float)
    vols = np.full(n, 1e6) if vols is None else np.asarray(vols, dtype=float)
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": opens, "high": highs, "low": lows, "close": closes,
        "volume": vols, "amount": closes * vols,
        "pct_chg": pd.Series(closes).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.05),
    })


def test_classify_daban_is_not_tradable():
    closes = [10.0] * 29 + [11.0]
    opens = [10.0] * 29 + [10.5]
    highs = [10.05] * 29 + [11.0]
    lows = [9.95] * 29 + [10.3]
    r = classify_buy_point(_mk(closes, opens, highs, lows), "600000")
    assert r["type"] == "打板" and r["tradable"] is False


def test_classify_weak_to_strong():
    closes = [10.0] * 29 + [10.4]
    opens = [10.0] * 29 + [10.2]
    highs = [10.05] * 29 + [10.45]
    lows = [9.95] * 29 + [10.1]
    r = classify_buy_point(_mk(closes, opens, highs, lows), "600000")
    assert r["type"] == "弱转强" and r["tradable"] is True


def test_classify_none():
    r = classify_buy_point(_mk([10.0] * 30), "600000")
    assert r["type"] is None and r["tradable"] is False


def test_rr_gate():
    ok = rr_gate(10.0, 9.5, 11.0)         # rr = 2.0
    assert ok["allow"] is True and abs(ok["rr"] - 2.0) < 1e-9
    bad = rr_gate(10.0, 9.5, 10.8)        # rr = 1.6
    assert bad["allow"] is False
    invalid = rr_gate(10.0, 10.0, 11.0)
    assert invalid["allow"] is False


def test_entry_gate_matrix():
    assert entry_gate("弱转强", "冷")["allow"] is False
    hot = entry_gate("弱转强", "热")
    assert hot["allow"] is True and hot["size_factor"] == 1.0
    half = entry_gate("半路", "热")
    assert half["allow"] is True and half["size_factor"] == 0.5
    dip = entry_gate("低吸", "中")
    assert dip["allow"] is True and dip["size_factor"] == 0.5
    assert entry_gate("低吸", "冷")["allow"] is False
    assert entry_gate("弱转强", "热", node_ok=False)["allow"] is False
    assert entry_gate("弱转强", "热", rr_ok=False)["allow"] is False
    assert entry_gate("打板", "热", tradable=False)["allow"] is False
    assert entry_gate(None, "热")["allow"] is False


def test_node_check():
    assert node_check(market_ret5=0.01, sector_rs5=0.02, stock_pos20=0.05)["allow"] is True
    assert node_check(market_ret5=-0.05)["allow"] is False
    # 低吸在高位不通过
    assert node_check(stock_pos20=0.30, buy_type="低吸")["allow"] is False


def test_scan_entries_leader_veto():
    import pandas as _pd

    from src.strategy.entry_scan import scan_entries

    dates = _pd.bdate_range("2024-01-01", periods=45)

    def frame(closes, opens, highs, lows, vols=2e7):
        return _pd.DataFrame({
            "date": dates, "open": opens, "high": highs, "low": lows, "close": closes,
            "volume": [vols] * len(closes),
            "amount": [c * vols for c in closes],
            "pct_chg": _pd.Series(closes).pct_change().fillna(0).values * 100.0,
            "turnover": 0.05,
        })

    # 低位：横盘后高开 3% 收涨 5% → 弱转强（位置分位 0.5）
    flat = frame([10.0] * 44 + [10.5], [10.0] * 44 + [10.3],
                 [10.05] * 44 + [10.55], [9.95] * 44 + [10.25])
    # 高位：连续上涨后同样形态 → 弱转强，但 20 日涨幅最高（位置分位 1.0）
    up = [10.0 * (1.01 ** i) for i in range(44)]
    high = frame([round(c, 2) for c in up] + [round(up[-1] * 1.05, 2)],
                 [round(c, 2) for c in up] + [round(up[-1] * 1.03, 2)],
                 [round(c * 1.005, 2) for c in up] + [round(up[-1] * 1.055, 2)],
                 [round(c * 0.995, 2) for c in up] + [round(up[-1] * 1.025, 2)])
    data = {"600000": flat, "000001": high}

    base = scan_entries(data, top_k=2, market_filter=False, state_gate=False)
    veto = scan_entries(data, top_k=2, market_filter=False, state_gate=False,
                        leader_veto=True)
    assert set(base["code"]) == {"600000", "000001"}
    assert set(veto["code"]) == {"600000"}   # 高位（>80% 分位）被 F5 否决


def test_scan_entries_state_gate():
    import pandas as _pd

    from src.strategy.entry_scan import scan_entries

    dates = _pd.bdate_range("2024-01-01", periods=45)
    closes = [10.0] * 44 + [10.4]
    opens = [10.0] * 44 + [10.2]
    highs = [10.05] * 44 + [10.45]
    lows = [9.95] * 44 + [10.1]
    vols = [2e7] * 45
    weak = _pd.DataFrame({
        "date": dates, "open": opens, "high": highs, "low": lows, "close": closes,
        "volume": vols, "amount": [c * v for c, v in zip(closes, vols)],
        "pct_chg": _pd.Series(closes).pct_change().fillna(0).values * 100.0,
        "turnover": 0.05,
    })
    flat = _pd.DataFrame({
        "date": dates, "open": 10.0, "high": 10.05, "low": 9.95, "close": 10.0,
        "volume": 2e7, "amount": 2e8, "pct_chg": 0.0, "turnover": 0.05,
    })
    data = {"600000": weak, "000001": flat}
    last = dates[-1]

    hot = _pd.Series(["热"], index=_pd.DatetimeIndex([last]))
    res = scan_entries(data, state_by_date=hot, top_k=2, market_filter=False)
    assert len(res) == 1 and res.iloc[0]["type"] == "弱转强"

    cold = _pd.Series(["冷"], index=_pd.DatetimeIndex([last]))
    assert scan_entries(data, state_by_date=cold, top_k=2, market_filter=False).empty


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
