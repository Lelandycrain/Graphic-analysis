"""13.2 强势股 11 因子评分测试（**不联网**）。

用法: py tests/test_strong_score.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.strong_score import (  # noqa: E402
    DEFAULT_WEIGHTS,
    FACTORS,
    break_key_level_series,
    features_from_daily,
    format_score_line,
    hot_rank_map,
    inflow_5d_from_df,
    score_series,
    seal_ratio_from_row,
    stock_score,
    theme_purity,
)

FULL = {
    "ma_bullish": True, "pct_chg_5d": 0.25, "is_new_high": True,
    "volume_ratio": 1.5, "limit_up_20d": 3, "turnover_5d": 0.10,
}


def test_all_eleven_full_score():
    r = stock_score(FULL, seal_ratio=0.03, theme="industry",
                    main_net_inflow_5d=5e7, popularity_rank=50,
                    break_key_level=True, direction="raw")
    assert len(r["used"]) == 11 and r["missing"] == []
    assert abs(r["score"] - 100.0) < 1e-6
    assert r["raw_score"] == r["score"] and r["direction"] == "raw"
    assert r["grade"] == "S" and r["open_ok"] is True


def test_reverse_direction_and_raw_kept():
    """反向分 = 100 − 原分；raw_score 始终保留原值。"""
    r = stock_score(FULL, direction="reverse")
    assert r["direction"] == "reverse"
    assert abs(r["raw_score"] - 100.0) < 1e-6
    assert abs(r["score"] - 0.0) < 1e-6
    assert r["grade"] == "C" and r["open_ok"] is False


def test_default_direction_follows_config():
    """实测三期 IC 均为负 → 配置默认 reverse。"""
    r = stock_score(FULL)
    assert r["direction"] == "reverse"
    assert abs(r["score"] - (100.0 - r["raw_score"])) < 1e-6


def test_format_line_shows_direction():
    line_rev = format_score_line(stock_score(FULL, direction="reverse"))
    assert "13.2[反向]" in line_rev and "原分" in line_rev
    line_raw = format_score_line(stock_score(FULL, direction="raw"))
    assert "13.2[原分]" in line_raw


def test_missing_factors_are_renormalized_not_zeroed():
    """只给 6 项、但 6 项全满分 → 仍应是 100（而不是 100×0.75=75）。"""
    r = stock_score(FULL, direction="raw")
    assert len(r["used"]) == 6 and len(r["missing"]) == 5
    assert abs(r["weight_sum"] - 0.75) < 1e-9
    assert abs(r["score"] - 100.0) < 1e-6


def test_partial_factor_scores():
    row = dict(FULL)
    row["pct_chg_5d"] = 0.10          # A2 = 0.5
    r = stock_score(row, direction="raw")
    # 0.15*1 + 0.15*0.5 + 0.10*1 + 0.15*1 + 0.10*1 + 0.10*1 = 0.675；/0.75 → 90
    assert abs(r["score"] - 90.0) < 1e-6
    assert r["grade"] == "S"


def test_empty_row_is_zero_and_not_open():
    r = stock_score({}, direction="raw")
    assert r["used"] == [] and r["score"] == 0.0
    assert r["grade"] == "C" and r["open_ok"] is False


def test_theme_purity_mapping():
    assert theme_purity("industry") == 1.0
    assert theme_purity("industry_chain") == 1.0
    assert theme_purity("concept_tech") == 0.8
    assert theme_purity("concept_policy") == 0.6
    assert theme_purity("concept_science") < 0.3
    assert theme_purity("name_meme") == 0.0
    assert theme_purity({"type": "name_meme"}) == 0.0
    assert theme_purity(0.42) == 0.42            # 直接给数值
    assert theme_purity(None) is None            # 没数据 → 不计入
    assert theme_purity("不存在的类型") == 0.5     # 落到 unknown


def test_weights_sum_to_one():
    assert abs(sum(DEFAULT_WEIGHTS.values()) - 1.0) < 1e-9
    assert tuple(DEFAULT_WEIGHTS) == FACTORS


def test_format_line():
    line = format_score_line(stock_score(FULL))
    assert "分" in line and "13.2" in line
    assert format_score_line({}) == "13.2: 数据缺失"


def test_break_key_level_no_lookahead():
    n = 40
    idx = pd.bdate_range("2024-01-02", periods=n)
    close = np.full(n, 10.0)
    close[-1] = 12.0                    # 最后一天突破前 30 日高点
    df = pd.DataFrame({"date": idx, "open": close, "high": close + 0.1,
                       "low": close - 0.1, "close": close,
                       "volume": np.full(n, 1000.0)})
    flags = break_key_level_series(df, window=30)
    assert len(flags) == n
    assert bool(flags.iloc[-1]) is True
    assert flags.iloc[:-1].sum() == 0    # 前 39 日无突破


def _bars(n=80, base=10.0, vol=1000.0, turnover=0.10):
    idx = pd.bdate_range("2024-01-02", periods=n)
    close = base * (1.004 ** np.arange(n))
    return pd.DataFrame({
        "date": idx, "open": close * 0.999, "high": close * 1.01,
        "low": close * 0.99, "close": close,
        "volume": np.full(n, vol), "turnover": np.full(n, turnover),
        "pct_chg": pd.Series(close).pct_change().fillna(0.0).to_numpy() * 100,
    })


def test_features_from_daily():
    feats = features_from_daily(_bars(), "600000")
    for k in ("ma_bullish", "ma_bullish_short", "pct_chg_5d", "is_new_high",
              "volume_ratio", "limit_up_20d", "turnover_5d"):
        assert k in feats
    # v6.13 口径：完整均线多头需 MA10/20/30 + MA60/90/120/250，80 日数据不够 → False
    assert feats["ma_bullish"] is False
    assert feats["ma_bullish_short"] is True          # 核心 3 条（现价>MA10>MA20>MA30）成立
    assert feats["pct_chg_5d"] > 0
    assert abs(feats["turnover_5d"] - 0.10) < 1e-9
    # 320 日数据 → 长均线齐备，完整口径成立
    long_feats = features_from_daily(_bars(n=320), "600000")
    assert long_feats["ma_bullish"] is True
    assert features_from_daily(pd.DataFrame(), "600000") == {}


def test_score_series_matches_stock_score():
    df = _bars()
    ser = score_series(df, "600000", direction="raw")
    assert not ser.empty and 0 <= float(ser.iloc[-1]) <= 100
    single = stock_score(features_from_daily(df, "600000"), direction="raw")
    assert abs(float(ser.iloc[-1]) - float(single["score"])) <= 0.01


def test_score_series_reverse_is_mirror():
    df = _bars()
    raw = float(score_series(df, "600000", direction="raw").iloc[-1])
    rev = float(score_series(df, "600000", direction="reverse").iloc[-1])
    assert abs((100.0 - raw) - rev) <= 0.11


def test_seal_ratio_from_row():
    row = {"封板资金": 3.0e7, "流通市值": 3.0e9}
    assert abs(seal_ratio_from_row(row) - 0.01) < 1e-9
    assert seal_ratio_from_row({"封板资金": 1e7}) is None      # 缺市值
    assert seal_ratio_from_row({"流通市值": 0, "封板资金": 1e7}) is None


def test_inflow_5d_from_df():
    df = pd.DataFrame({
        "日期": ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08",
                 "2026-01-09", "2026-01-12"],
        "主力净流入-净额": [1e7, 2e7, -5e6, 3e7, 1e7, 9e9],
    })
    # 前 5 日合计 = 1+2-0.5+3+1 = 6.5e7；asof=01-09 排除 01-12 的 9e9
    v = inflow_5d_from_df(df, asof="2026-01-09")
    assert abs(v - 6.5e7) < 1e-6
    assert inflow_5d_from_df(pd.DataFrame()) is None
    assert inflow_5d_from_df(pd.DataFrame({"日期": ["2026-01-05"]})) is None


def test_hot_rank_map():
    df = pd.DataFrame({"代码": ["600000", "1", "300750"], "当前排名": [5, 120, "NaN"]})
    m = hot_rank_map(df)
    assert m["600000"] == 5 and m["000001"] == 120
    assert "300750" not in m                    # 非法排名被跳过
    assert hot_rank_map(pd.DataFrame()) == {}


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
