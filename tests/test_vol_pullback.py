"""G4 量价配合的"缩量回踩不破"测试（**不联网**）。

用法: py tests/test_vol_pullback.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.entry_signals import is_vol_pullback, vol_pullback_flags  # noqa: E402


def _bars(n=40, base=10.0, vol=1000.0):
    idx = pd.bdate_range("2024-01-02", periods=n)
    close = base * (1.002 ** np.arange(n))
    return pd.DataFrame({
        "date": idx, "open": close * 0.999, "high": close * 1.008,
        "low": close * 0.995, "close": close, "volume": np.full(n, vol),
    })


def _pullback(df):
    """把最后一天改成"缩量 + 回踩 MA5 不破"。"""
    d = df.copy()
    ma5_prev = float(d["close"].iloc[-6:-1].mean())
    close = ma5_prev * 1.010
    d.loc[d.index[-1], "close"] = close
    d.loc[d.index[-1], "open"] = close * 1.002
    d.loc[d.index[-1], "high"] = close * 1.005
    d.loc[d.index[-1], "low"] = ma5_prev * 1.004
    d.loc[d.index[-1], "volume"] = float(d["volume"].iloc[-6:-1].mean()) * 0.5
    return d


def test_columns():
    fl = vol_pullback_flags(_bars())
    assert not fl.empty
    for col in ("ma5", "volume_ratio", "vol_pullback"):
        assert col in fl.columns
    assert fl["vol_pullback"].dtype == bool


def test_pullback_detected():
    d = _pullback(_bars())
    assert is_vol_pullback(d) is True
    fl = vol_pullback_flags(d)
    assert float(fl["volume_ratio"].iloc[-1]) < 0.8


def test_volume_expansion_is_not_pullback():
    d = _pullback(_bars())
    d.loc[d.index[-1], "volume"] = float(d["volume"].iloc[-6:-1].mean()) * 2.0
    assert is_vol_pullback(d) is False


def test_break_ma5_is_not_pullback():
    d = _pullback(_bars())
    ma5_prev = float(d["close"].iloc[-6:-1].mean())
    d.loc[d.index[-1], "close"] = ma5_prev * 0.95     # 收在 MA5 之下 = 破位
    d.loc[d.index[-1], "low"] = ma5_prev * 0.94
    assert is_vol_pullback(d) is False


def test_not_touching_ma5_is_not_pullback():
    d = _pullback(_bars())
    ma5_prev = float(d["close"].iloc[-6:-1].mean())
    d.loc[d.index[-1], "low"] = ma5_prev * 1.05       # 没有回踩到 MA5 附近
    assert is_vol_pullback(d) is False


def test_short_frame_returns_empty():
    assert vol_pullback_flags(_bars(n=6)).empty
    assert is_vol_pullback(_bars(n=6)) is False


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
