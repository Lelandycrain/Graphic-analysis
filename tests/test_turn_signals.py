"""7.7 情绪拐点信号（emo_bottom_signal / emo_top_signal）测试（**不联网**）。

用法: py tests/test_turn_signals.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.sentiment import format_turn_line, turn_signal, turn_signals  # noqa: E402


def _panel():
    return pd.DataFrame({
        "date": pd.bdate_range("2026-01-05", periods=6),
        "zt_count": [25, 19, 18, 19, 22, 23],
        "zhaban_rate": [0.30, 0.35, 0.40, 0.30, 0.38, 0.42],
        "max_board": [3, 5, 7, 8, 8, 9],
        "prev_zt_lianban_rate": [0.50, 0.40, 0.30, 0.20, 0.25, 0.20],
    })


def test_signals_columns():
    out = turn_signals(_panel())
    for col in ("emo_bottom_signal", "emo_top_signal"):
        assert col in out.columns
        assert out[col].dtype == bool


def test_bottom_signal_on_ice_reversal():
    out = turn_signals(_panel())
    # 第 4 行（idx=3）：前三日涨停都 <20、今日回升、炸板率回落
    assert bool(out["emo_bottom_signal"].iloc[3]) is True
    assert int(out["emo_bottom_signal"].sum()) == 1


def test_top_signal_on_climax_fade():
    out = turn_signals(_panel())
    # 第 6 行（idx=5）：最高板 9 ≥7、炸板率 0.42 >0.35、晋级率回落
    assert bool(out["emo_top_signal"].iloc[5]) is True
    # idx=4 同样满足（8 板、0.38、晋级率 0.25<0.30）→ 允许连续两日告警
    assert int(out["emo_top_signal"].sum()) == 2


def test_missing_columns_no_false_positive():
    df = pd.DataFrame({"date": pd.bdate_range("2026-01-05", periods=4)})
    out = turn_signals(df)
    assert out["emo_bottom_signal"].sum() == 0
    assert out["emo_top_signal"].sum() == 0


def test_scalar_bottom_needs_three_days():
    today = {"zt_count": 19, "zhaban_rate": 0.30}
    prev = {"zt_count": 18, "zhaban_rate": 0.40}
    prev2 = {"zt_count": 17, "zhaban_rate": 0.45}
    r = turn_signal(today, prev, prev2)
    assert r["emo_bottom_signal"] is True
    # 缺少连续两日证据 → 不给见底
    assert turn_signal(today, prev)["emo_bottom_signal"] is False


def test_scalar_top_signal():
    today = {"max_board": 8, "zhaban_rate": 0.40, "prev_zt_lianban_rate": 0.20}
    prev = {"prev_zt_lianban_rate": 0.30}
    assert turn_signal(today, prev)["emo_top_signal"] is True
    # 晋级率没有回落 → 不给见顶
    assert turn_signal(today, {"prev_zt_lianban_rate": 0.15})["emo_top_signal"] is False


def test_format_line():
    r = turn_signal({}, None, None)
    assert "7.7" in format_turn_line(r)
    assert format_turn_line({}) == "7.7: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
