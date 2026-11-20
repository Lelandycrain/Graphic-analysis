"""同花顺指数下载器：逐年校验与覆盖率测试（不联网）。

用法: py tests/test_ths_index.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.ths_index import coverage_summary, validate_year  # noqa: E402


def _frame(closes):
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": closes, "high": closes, "low": closes, "close": closes,
        "volume": np.full(n, 1e8), "amount": closes * 1e8,
    })


def test_valid_year_passes():
    rng = np.random.default_rng(0)
    close = 1000 * np.cumprod(1 + rng.normal(0.001, 0.02, 240))
    ok, reason = validate_year(_frame(close))
    assert ok is True, reason


def test_nonpositive_close_rejected():
    close = np.full(240, 1000.0)
    close[100] = 0.0
    ok, reason = validate_year(_frame(close))
    assert ok is False and ("非正" in reason or "0" in reason)


def test_near_zero_close_rejected():
    # 883986 早期点位 ≈ −0.015 → 比值法失真
    close = np.linspace(-0.02, 0.04, 240)
    ok, reason = validate_year(_frame(close))
    assert ok is False


def test_constant_series_rejected():
    ok, reason = validate_year(_frame(np.full(240, 1.6)))
    assert ok is False and "常数" in reason


def test_too_few_rows_rejected():
    ok, reason = validate_year(_frame([1000.0] * 10))
    assert ok is False and "行" in reason


def test_abnormal_pct_share_rejected():
    close = np.full(240, 1000.0)
    close[::5] = 2000.0          # 20% 的日子翻倍 → 异常占比 >10%
    ok, reason = validate_year(_frame(close))
    assert ok is False


def test_low_vol_year_rejected():
    # 883987 在 2023-2025 被重置到 1000 附近，日波动 0.006%/0.0001% → 不是真实收益
    close = 1000 * np.cumprod(1 + np.full(240, 0.00001))
    ok, reason = validate_year(_frame(close))
    assert ok is False


def test_coverage_summary():
    dates = pd.bdate_range("2024-01-01", periods=10)
    panel = pd.DataFrame({
        "date": dates,
        "A": [0.1] * 10,
        "B": [0.1] * 5 + [np.nan] * 5,
    })
    cov = coverage_summary(panel).set_index("code")
    assert cov.loc["A", "valid_days"] == 10
    assert cov.loc["B", "valid_days"] == 5
    assert abs(cov.loc["B", "missing_rate"] - 0.5) < 1e-9


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
            ok += 1
        except AssertionError as e:  # noqa: PERF203
            print(f"[FAIL] {fn.__name__}: {e}")
    print(f"\n{ok}/{len(fns)} tests passed")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
