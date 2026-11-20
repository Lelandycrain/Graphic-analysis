"""情绪周期模型：诊断"有没有周期"与"次日能不能预测"。

设计原则（来自实测结论）：
- 不做"正弦拟合求周期"——实测最佳单正弦只解释 2%~3% 方差；
- 只做三件事：自相关/频谱诊断、状态转移与停留时间、AR 样本外预测；
- 输出是"次日预期 + 区间 + 仓位映射"，不是一个"周期长度"。

用法（CLI：main.py emotion-cycle）。
"""
from __future__ import annotations

from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd


def zscore(s: pd.Series, window: int = 60, min_periods: int = 20) -> pd.Series:
    m = s.rolling(window, min_periods=min_periods).mean()
    sd = s.rolling(window, min_periods=min_periods).std()
    return ((s - m) / sd).clip(-3, 3)


def build_composite(
    df: pd.DataFrame,
    parts: Optional[Dict[str, float]] = None,
) -> pd.Series:
    """把多个口径合成为一个情绪分（带方向，逐行重归一化）。"""
    parts = parts or {
        "S992_non_yizi": +1.0,   # 可交易打板溢价
        "S987_zhaban": -1.0,     # 炸板（反向）
        "S404_extreme5": +1.0,   # 分界线
        "S988_lianban": +1.0,    # 连板
    }
    score = pd.Series(0.0, index=df.index)
    wsum = pd.Series(0.0, index=df.index)
    for col, sign in parts.items():
        if col not in df.columns:
            continue
        z = zscore(pd.to_numeric(df[col], errors="coerce").clip(-10, 10)) * sign
        score = score.add(z.fillna(0.0))
        wsum = wsum.add(z.notna().astype(float))
    return (score / wsum.replace(0, np.nan)).dropna()


def acf(x: Sequence[float], nlags: int = 20) -> pd.Series:
    a = np.asarray(x, dtype=float)
    a = (a - a.mean()) / a.std()
    n = len(a)
    vals = {k: float(np.corrcoef(a[:-k], a[k:])[0, 1]) for k in range(1, nlags + 1)}
    return pd.Series(vals, name="acf")


def spectrum(x: Sequence[float], top: int = 5) -> pd.DataFrame:
    """FFT 主周期与功率占比（占比越高越像"钟表"）。"""
    a = np.asarray(x, dtype=float)
    a = a - a.mean()
    n = len(a)
    f = np.fft.rfft(a)
    power = np.abs(f) ** 2
    power[0] = 0.0
    k = np.arange(len(power))
    period = np.divide(n, k, out=np.full(len(k), np.nan), where=k > 0)
    total = power.sum()
    order = np.argsort(power)[::-1][:top]
    rows = [{"period_days": round(float(period[i]), 1),
             "power_share": round(float(power[i] / total), 4)}
            for i in order if np.isfinite(period[i])]
    return pd.DataFrame(rows)


def sine_fit_r2(x: Sequence[float]) -> Dict[str, float]:
    """用频谱最强周期拟合单正弦，返回解释方差（钟表假设的上限）。"""
    y = np.asarray(x, dtype=float)
    y = y - y.mean()
    n = len(y)
    f = np.fft.rfft(y)
    power = np.abs(f) ** 2
    power[0] = 0.0
    best = int(np.argmax(power))
    period = n / best if best > 0 else float("nan")
    t = np.arange(n)
    X = np.column_stack([np.ones(n),
                         np.sin(2 * np.pi * t / period),
                         np.cos(2 * np.pi * t / period)])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    r2 = 1 - ((y - X @ coef) ** 2).sum() / (y ** 2).sum()
    return {"period_days": round(float(period), 1), "r2": round(float(r2), 4)}


def markov(states: Sequence[int], n_states: Optional[int] = None) -> Dict[str, object]:
    """一阶状态转移 + 期望停留时间。对角线越接近 1，状态越"持久"。"""
    s = np.asarray(states, dtype=int)
    k = int(n_states or (s.max() + 1))
    trans = np.zeros((k, k))
    for a, b in zip(s[:-1], s[1:]):
        trans[a, b] += 1
    row = trans.sum(axis=1, keepdims=True)
    p = np.divide(trans, row, out=np.zeros_like(trans), where=row > 0)
    dwell = [1 / (1 - p[i, i]) if p[i, i] < 1 else float("inf") for i in range(k)]
    return {"matrix": p.round(3), "dwell": [round(d, 2) for d in dwell]}


def ar_fit(x: Sequence[float], p: int = 1) -> np.ndarray:
    """最小二乘 AR(p)：y_t = c + Σ φ_i·y_{t-i}。"""
    a = np.asarray(x, dtype=float)
    X = np.column_stack([np.ones(len(a) - p)]
                        + [a[p - i - 1:len(a) - i - 1] for i in range(p)])
    yv = a[p:]
    coef, *_ = np.linalg.lstsq(X, yv, rcond=None)
    return coef


def ar_predict(seq: Sequence[float], coef: np.ndarray, p: int) -> float:
    a = np.asarray(seq, dtype=float)
    xrow = np.array([1.0] + [a[-i - 1] for i in range(p)])
    return float(xrow @ coef)


def walkforward_ar(x: Sequence[float], p: int = 1, min_train: int = 120) -> Dict[str, float]:
    """滚动样本外：AR(p) vs 训练均值。R2 以测试段方差为分母。"""
    a = np.asarray(x, dtype=float)
    ys, preds, means = [], [], []
    for t in range(min_train, len(a)):
        train = a[:t]
        coef = ar_fit(train, p)
        ys.append(a[t])
        preds.append(ar_predict(train, coef, p))
        means.append(float(train.mean()))
    ys, preds, means = map(np.asarray, (ys, preds, means))
    sst = ((ys - ys.mean()) ** 2).sum()
    r2 = lambda v: 1 - ((ys - v) ** 2).sum() / sst  # noqa: E731
    return {
        "n_test": int(len(ys)),
        "r2_ar": round(float(r2(preds)), 4),
        "r2_mean": round(float(r2(means)), 4),
        "mae_ar": round(float(np.abs(ys - preds).mean()), 3),
        "mae_mean": round(float(np.abs(ys - means).mean()), 3),
        "phi": [round(float(c), 3) for c in ar_fit(a, p)],
    }


def forecast_next(x: Sequence[float], p: int = 1) -> Dict[str, float]:
    """次日点预测 + ±1σ 区间（σ 用残差标准差）。"""
    a = np.asarray(x, dtype=float)
    coef = ar_fit(a, p)
    yhat = ar_predict(a, coef, p)
    resid = []
    for t in range(p, len(a)):
        resid.append(a[t] - ar_predict(a[:t], ar_fit(a[:t], p), p))
    sigma = float(np.std(resid))
    return {"next": round(yhat, 3), "sigma": round(sigma, 3),
            "low": round(yhat - sigma, 3), "high": round(yhat + sigma, 3)}


def cycle_report(
    series: pd.Series,
    p: int = 1,
    nlags: int = 20,
) -> Dict[str, object]:
    """一键诊断：ACF / 频谱 / 正弦上限 / AR 样本外 / 次日区间。"""
    s = pd.Series(series).dropna()
    return {
        "n": int(len(s)),
        "acf": acf(s, nlags=nlags).round(3).to_dict(),
        "spectrum": spectrum(s, top=5).to_dict("records"),
        "sine": sine_fit_r2(s),
        "ar": walkforward_ar(s, p=p),
        "forecast": forecast_next(s, p=p),
    }

