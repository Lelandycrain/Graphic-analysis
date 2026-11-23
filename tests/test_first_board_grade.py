"""C6 首板质量分档测试（**不联网**）。

用法: py tests/test_first_board_grade.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.status import (  # noqa: E402
    FIRST_BOARD_LABELS,
    first_board_features,
    first_board_grade,
    format_first_board_line,
)


def test_connban_takes_precedence():
    r = first_board_grade(2, pos60=0.3, pct20=0.0, limit_up_20d=1, hist_max_board=2)
    assert r["label"] == "连板" and r["overnight"] is True and r["max_hold_days"] == 3


def test_high_position_is_reverse_pack():
    r = first_board_grade(1, pos60=0.90)
    assert r["label"] == "高位首板/反包"
    assert r["overnight"] is False and r["max_hold_days"] == 1
    assert any("位置" in x for x in r["reasons"])


def test_high_by_pct20_or_lu20_or_hist():
    assert first_board_grade(1, pos60=0.30, pct20=0.60)["label"] == "高位首板/反包"
    assert first_board_grade(1, pos60=0.30, limit_up_20d=5)["label"] == "高位首板/反包"
    assert first_board_grade(1, pos60=0.30, hist_max_board=3)["label"] == "高位首板/反包"


def test_low_and_mid():
    lo = first_board_grade(1, pos60=0.30, pct20=0.05, limit_up_20d=0, hist_max_board=1)
    assert lo["label"] == "低位首板" and lo["overnight"] is True and lo["max_hold_days"] == 3
    mid = first_board_grade(1, pos60=0.60, pct20=0.10, limit_up_20d=1, hist_max_board=1)
    assert mid["label"] == "中位首板" and mid["overnight"] is True and mid["max_hold_days"] == 2


def test_missing_position_is_conservative():
    r = first_board_grade(1, pos60=None)
    assert r["label"] == "首板(无数据)" and r["overnight"] is False
    assert r["label"] in FIRST_BOARD_LABELS


def test_deviation_red_line_drives_high_label():
    """10/30 日累计偏离达阈值 80% → 高位 + 禁隔夜；达 100% → 禁开仓。"""
    hot = first_board_grade(1, pos60=0.30, pct20=0.05, dev10=0.85)
    assert hot["label"] == "高位首板/反包"
    assert hot["dev_hot"] is True and hot["overnight"] is False
    assert hot["block_open"] is False
    assert any("累计偏离" in x for x in hot["reasons"])

    red = first_board_grade(1, pos60=0.30, dev10=1.05)
    assert red["block_open"] is True and red["max_hold_days"] == 0
    assert any("严重异动" in x for x in red["reasons"])

    calm = first_board_grade(1, pos60=0.30, pct20=0.05, dev10=0.30, dev30=0.40)
    assert calm["label"] == "低位首板" and calm["dev_hot"] is False


def test_deviation_without_bars_still_judged():
    """没有日线（pos60=None）但有偏离红线 → 仍判高位（不能因缺日线放过）。"""
    r = first_board_grade(1, pos60=None, dev30=1.70)
    assert r["label"] == "高位首板/反包" and r["overnight"] is False


def test_format_line_dev():
    txt = format_first_board_line(first_board_grade(1, pos60=0.3, dev10=0.85))
    assert "偏离" in txt and "ORANGE" in txt


def test_config_override():
    cfg = {"status": {"first_board": {"pos_high": 0.50}}}
    r = first_board_grade(1, pos60=0.60, config=cfg)
    assert r["label"] == "高位首板/反包"


def _bars(n=80, base=10.0, drift=0.004):
    idx = pd.bdate_range("2024-01-02", periods=n)
    close = base * (1 + drift) ** np.arange(n)
    return pd.DataFrame({"date": idx, "open": close, "high": close * 1.01,
                         "low": close * 0.99, "close": close,
                         "volume": np.full(n, 1000.0),
                         "pct_chg": pd.Series(close).pct_change().fillna(0).to_numpy() * 100})


def test_features_from_daily():
    f = first_board_features(_bars(), "600000")
    for k in ("pos60", "pct20", "lu20", "hist_max_board"):
        assert k in f
    assert 0.0 <= f["pos60"] <= 1.0
    assert f["pct20"] > 0
    assert f["lu20"] == 0            # 单边小涨不构成涨停
    assert first_board_features(pd.DataFrame(), "600000") == {}


def test_format_line():
    txt = format_first_board_line(first_board_grade(1, pos60=0.9))
    assert "高位首板/反包" in txt and "隔夜 False" in txt
    assert format_first_board_line({}) == "C6 首板: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
