"""周期模型诊断测试（ACF / 频谱 / 正弦上限 / 状态停留 / AR）。

用法: py tests/test_cycle_model.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.cycle_model import (  # noqa: E402
    acf,
    ar_fit,
    forecast_next,
    markov,
    sine_fit_r2,
    spectrum,
    walkforward_ar,
)


def _sine(n=400, period=20.0, noise=0.05, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    return np.sin(2 * np.pi * t / period) + rng.normal(0, noise, n)


def test_sine_is_detected():
    x = _sine()
    fit = sine_fit_r2(x)
    assert abs(fit["period_days"] - 20.0) < 1.0
    assert fit["r2"] > 0.9
    top = spectrum(x, top=1).iloc[0]
    assert abs(top["period_days"] - 20.0) < 1.0
    assert top["power_share"] > 0.9


def test_acf_peaks_at_period():
    x = _sine(noise=0.01)
    a = acf(x, nlags=25)
    assert a.idxmax() == 20 and a.loc[20] > 0.9


def test_markov_dwell():
    alt = [0, 1] * 100
    mk = markov(alt)
    assert mk["dwell"][0] < 1.05 and mk["dwell"][1] < 1.05
    const = [0] * 50
    mk2 = markov(const)
    assert mk2["matrix"][0, 0] == 1.0


def test_ar_recovers_coefficient():
    rng = np.random.default_rng(1)
    x = np.zeros(500)
    for i in range(1, len(x)):
        x[i] = 0.8 * x[i - 1] + rng.normal(0, 0.3)
    coef = ar_fit(x, 1)
    assert 0.7 < coef[1] < 0.9
    wf = walkforward_ar(x, p=1, min_train=60)
    assert wf["r2_ar"] > wf["r2_mean"]
    assert wf["r2_ar"] > 0.5


def test_forecast_band():
    fc = forecast_next(_sine(noise=0.05), p=1)
    assert fc["low"] < fc["next"] < fc["high"]
    assert fc["sigma"] > 0


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
