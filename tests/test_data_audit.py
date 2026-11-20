"""F10 数据审计与研究过程测试。

用法: py tests/test_data_audit.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.data_audit import (  # noqa: E402
    aggregate_audit,
    audit_frame,
    bonferroni,
    effect_vs_noise,
    lookahead_scan,
    sample_dispersion,
)


def _frame(closes, pct=None, volume=None, dates=None):
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    dates = pd.bdate_range("2024-01-01", periods=n) if dates is None else dates
    return pd.DataFrame({
        "date": dates, "open": closes, "high": closes * 1.01, "low": closes * 0.99,
        "close": closes,
        "volume": np.full(n, 1e7) if volume is None else volume,
        "amount": closes * 1e7,
        "pct_chg": (pd.Series(closes).pct_change().fillna(0).values * 100.0)
        if pct is None else pct,
        "turnover": 0.05,
    })


def test_audit_detects_bad_pct_and_zero_volume():
    closes = [10.0, 10.5, 11.0, 10.8]
    bad = _frame(closes, pct=np.array([0.0, 99.0, 4.8, -1.8]))
    bad.loc[2, "volume"] = 0.0
    a = audit_frame(bad)
    assert a["pct_mismatch_rate"] > 0.2
    assert abs(a["zero_volume_rate"] - 0.25) < 1e-9
    assert a["dup_dates"] == 0.0

    good = _frame(closes)
    assert audit_frame(good)["pct_mismatch_rate"] < 1e-9


def test_audit_missing_days():
    cal = pd.bdate_range("2024-01-01", periods=10)
    df = _frame([10.0] * 6, dates=list(cal[:5]) + [cal[9]])
    a = audit_frame(df, calendar=cal)
    assert a["missing_days"] == 4.0
    agg = aggregate_audit([a, a])
    assert agg["stocks"] == 2.0 and agg["missing_days_mean"] == 4.0


def test_lookahead_scan_flags_patterns():
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "bad.py"
        p.write_text("x = df['close'].shift(-1)\ny = df['close'].max()\n"
                     "z = df['close'].iloc[-1]\n", encoding="utf-8")
        hits = lookahead_scan([str(p)])
        labels = {h["label"] for h in hits}
        assert "负 shift（取未来数据）" in labels
        assert len(hits) >= 3

        q = Path(tmp) / "ok.py"
        q.write_text("v = df['close'].shift(1)\n", encoding="utf-8")
        assert lookahead_scan([str(q)]) == []


def test_dispersion_and_significance():
    d = sample_dispersion([0.5, -0.3, 0.8, -0.6, 0.2])
    assert d["n"] == 5 and d["range"] > 1.0
    assert d["sign_flips"] >= 2
    assert abs(bonferroni(100) - 0.0005) < 1e-12
    assert abs(effect_vs_noise(0.05, 0.10) - 0.5) < 1e-9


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
