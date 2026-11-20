"""P1~P8 量价形态识别测试。

用法: py tests/test_pattern.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.pattern import (  # noqa: E402
    PATTERN_NAMES,
    classify_pattern,
    classify_row,
    compute_features,
    confirm_pattern,
    pattern_series,
    tag_patterns,
)


def _mk(closes, vols=None, highs=None, lows=None):
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    opens = np.concatenate([[closes[0]], closes[:-1]])  # 开盘 = 上一日收盘
    if vols is None:
        vols = np.full(n, 1e6)
    vols = np.asarray(vols, dtype=float)
    if highs is None:
        highs = np.maximum(opens, closes) * 1.005
    if lows is None:
        lows = np.minimum(opens, closes) * 0.995
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": opens, "high": np.asarray(highs, float), "low": np.asarray(lows, float),
        "close": closes, "volume": vols, "amount": closes * vols,
        "pct_chg": pd.Series(closes).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.05),
    })


def _day(df):
    """取最新一日的单日形态判定。"""
    feat = compute_features(df)
    return classify_row(feat.iloc[-1])


def _falling_then_rise():
    """60 天 12 元 → 15 天回落到 10 元 → 最后一日 +2% 放量。"""
    closes = np.concatenate([np.full(60, 12.0), np.linspace(12.0, 10.0, 15), [10.2]])
    vols = np.concatenate([np.full(len(closes) - 1, 1e6), [2e6]])
    return _mk(closes, vols)


def test_p1_volume_up_at_low_position():
    r = _day(_falling_then_rise())
    assert r["pattern"] == "P1"
    assert r["name"] == "放量上涨"
    assert r["action"] == "进攻"
    assert (r["features"]["pos_20"] or 1) < 0.70
    assert (r["features"]["vol_ratio"] or 0) > 1.2


def test_p5_stall_with_upper_shadow():
    closes = np.concatenate([np.full(60, 11.0), np.full(10, 10.0), [10.01]])
    vols = np.concatenate([np.full(len(closes) - 1, 1e6), [2e6]])
    opens = np.concatenate([[closes[0]], closes[:-1]])
    highs = np.maximum(opens, closes) * 1.005
    highs[-1] = 10.40  # 长上影 ≈ 3.9%
    r = classify_row(compute_features(_mk(closes, vols, highs=highs)).iloc[-1])
    assert r["pattern"] == "P5"
    assert r["action"] == "减仓"
    # 位置低 + 巨量，不能误判成 P8（天量天价要求位置高）
    assert "P8" not in r["matched"]


def test_p8_beats_p1_at_high_position():
    closes = np.linspace(8.0, 12.0, 70)
    closes[-1] = closes[-2] * 1.02
    vols = np.concatenate([np.full(len(closes) - 1, 1e6), [3e6]])
    r = classify_row(compute_features(_mk(closes, vols)).iloc[-1])
    assert r["pattern"] == "P8"
    assert r["action"] == "清仓"
    assert (r["features"]["pos_60"] or 0) > 0.8


def test_p7_dry_volume_at_low_position():
    closes = np.linspace(12.0, 8.0, 70)
    closes[-1] = closes[-2] * 0.988
    vols = np.concatenate([np.full(len(closes) - 1, 1e6), [1e4]])
    r = classify_row(compute_features(_mk(closes, vols)).iloc[-1])
    assert r["pattern"] == "P7"
    assert r["action"] == "潜伏"
    # 同一天也满足 P4（缩量下跌），但 P7 优先级更高
    assert "P4" in r["matched"]


def test_p3_p2_p4_p6():
    base = np.concatenate([np.full(60, 11.0), np.full(10, 10.0)])
    n = len(base) + 1

    def _vols(last: float) -> np.ndarray:
        """历史 1e6；中段 10 天 0.6e6（抬高地量分位，避免误触 P7）；最后一天 = last。"""
        v = np.full(n, 1e6)
        v[5:15] = 0.6e6
        v[-1] = last
        return v

    # P3：放量下跌
    down = np.concatenate([base, [9.8]])
    assert _day(_mk(down, _vols(2e6)))["pattern"] == "P3"

    # P1：上面的 60 天 11 元给了位置空间，放量上涨在低位 -> P1（不是 P3）
    up = np.concatenate([base, [10.3]])
    assert _day(_mk(up, _vols(2e6)))["pattern"] == "P1"

    # P2：缩量上涨
    assert _day(_mk(up, _vols(0.7e6)))["pattern"] == "P2"
    # P4：缩量下跌（P7 因地量分位不够高而不触发）
    assert _day(_mk(down, _vols(0.7e6)))["pattern"] == "P4"
    # P6：缩量横盘
    flat = np.concatenate([np.full(len(base), 10.0), [10.0]])
    assert _day(_mk(flat, _vols(0.7e6)))["pattern"] == "P6"


def test_confirm_pattern_rules():
    assert confirm_pattern(["P1", "P1", "P1"]) == "P1"
    assert confirm_pattern(["P1", "P1", "P3"]) == "P0"
    assert confirm_pattern(["P1", "P1", "P3"], strict=False) == "P1"
    assert confirm_pattern([]) == "P0"


def test_classify_pattern_and_series():
    df = _falling_then_rise()
    res = classify_pattern(df)
    assert res["raw_pattern"] == "P1"
    assert res["pattern"] in PATTERN_NAMES
    if not res["confirmed"]:
        assert res["pattern"] == "P0"
    assert len(res["series"]) == 3
    assert len(pattern_series(df)) == len(df)
    assert "mkt_pattern" in tag_patterns(df).columns


def test_no_data_returns_p0():
    empty = pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume",
                                  "amount", "pct_chg", "turnover"])
    res = classify_pattern(empty)
    assert res["pattern"] == "P0" and res["confirmed"] is False


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
