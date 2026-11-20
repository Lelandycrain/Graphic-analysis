"""情绪分档叠加回测：把"状态 → 仓位"叠在标的日收益上。

口径（避免未来函数）：
- 状态在 t 日收盘确定（992 分位、404 符号），t+1 才生效 → cap 统一 shift(1)；
- 收益 r_t 为标的在 t 日的涨跌幅（小数）；
- 成本只计"仓位变化"的换手成本（bps），不含标的自身换手（指数已内含，需另行说明）。
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

from src.config import CONFIG

# 五档 → 仓位上限（默认值；实际以 config.position.bucket_cap 为准）
DEFAULT_CAP_MAP: Dict[int, float] = {1: 0.2, 2: 0.3, 3: 0.5, 4: 0.7, 5: 0.8}
CAP_MAP = DEFAULT_CAP_MAP  # 向后兼容


def rolling_bucket(
    s: pd.Series,
    window: int = 250,
    min_periods: int = 60,
    q: int = 5,
) -> pd.Series:
    """用滚动分位把当日值映射到 1..q 档（只用当日及以前数据）。"""
    pct = s.rolling(window, min_periods=min_periods).rank(pct=True)
    return np.ceil(pct * q).clip(1, q)


def _bucket_caps(config: Optional[Dict] = None) -> Dict[int, float]:
    """5 档仓位上限，读取 config.position.bucket_cap（与 ths_proxy 同一来源）。"""
    raw = ((config or CONFIG).get("position", {}) or {}).get("bucket_cap", {}) or {}
    caps: Dict[int, float] = {}
    for k, v in raw.items():
        try:
            caps[int(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return caps or dict(DEFAULT_CAP_MAP)


def cap_from_bucket(bucket: pd.Series, cap_map: Optional[Dict[int, float]] = None) -> pd.Series:
    m = cap_map or _bucket_caps()
    return bucket.map(lambda b: m.get(int(b), 0.0) if pd.notna(b) else np.nan)


def smooth_cap(
    x: pd.Series,
    lo: float = 0.5,
    hi: float = 1.0,
    scale: float = 1.5,
    center: float = 0.0,
) -> pd.Series:
    """把连续信号映射到 [lo, hi]：lo + (hi−lo)·sigmoid((x−center)/scale)。

    相比二元开关，它对"临界附近"给中间仓位，避免 0.5/1.0 反复切换。
    """
    z = (pd.Series(x, dtype=float) - float(center)) / float(scale)
    return lo + (hi - lo) / (1.0 + np.exp(-z))


def deadband(target: pd.Series, band: float = 0.1, init: Optional[float] = None) -> pd.Series:
    """死区：目标与当前仓位差小于 band 时不调仓（降低换手）。"""
    out, cur = [], init
    for v in pd.Series(target, dtype=float):
        if pd.isna(v):
            out.append(cur if cur is not None else np.nan)
            continue
        if cur is None or abs(v - cur) >= band:
            cur = float(v)
        out.append(cur)
    return pd.Series(out, index=pd.Series(target).index)



def build_ths_cap(
    panel: pd.DataFrame,
    mode: str = "blend",
    window: int = 250,
    min_periods: int = 60,
    band: float = 0.10,
    scale: float = 1.5,
) -> pd.DataFrame:
    """同花顺面板（date + 883992 [+ 883404]）→ 每日仓位序列 DataFrame[date, cap]。

    mode:
        q       : 992 分位五档
        q_hyst  : 992 分位 + 迟滞
        s404    : 404 连续映射
        blend   : 0.5×q_hyst + 0.5×s404（默认）
    """
    if "883992" not in panel.columns:
        raise ValueError("panel 需要包含 883992 列")
    d = panel.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").set_index("date")

    daban = pd.to_numeric(d["883992"], errors="coerce")
    bucket = rolling_bucket(daban, window=window, min_periods=min_periods, q=5)
    cap_q = cap_from_bucket(bucket)
    cap_hyst = deadband(cap_q, band=band)

    if "883404" in d.columns:
        x404 = pd.to_numeric(d["883404"], errors="coerce").ffill().fillna(0.0)
    else:
        x404 = pd.Series(0.0, index=d.index)
    cap_s = smooth_cap(x404, lo=0.5, hi=1.0, scale=scale)

    if mode == "q":
        cap = cap_q
    elif mode == "q_hyst":
        cap = cap_hyst
    elif mode == "s404":
        cap = cap_s
    else:
        cap = 0.5 * cap_hyst.fillna(0.5) + 0.5 * cap_s
    return cap.rename("cap").reset_index()


def overlay_backtest(
    r: pd.Series,
    cap_signal: pd.Series,
    cost_bps: float = 10.0,
    lag: int = 1,
) -> Tuple[pd.DataFrame, Dict[str, float]]:
    """cap_signal(t) 在 t+1 生效；返回逐日明细与绩效。"""
    ret = pd.Series(r, dtype=float).dropna()
    df = pd.DataFrame({"r": ret})
    cap = pd.Series(cap_signal).reindex(df.index).shift(lag)
    df["cap"] = cap.fillna(0.0).clip(0.0, 1.0)
    df["turnover"] = df["cap"].diff().abs().fillna(df["cap"].abs())
    df["cost"] = df["turnover"] * float(cost_bps) / 10000.0
    df["ret"] = df["cap"] * df["r"] - df["cost"]
    df["equity"] = (1.0 + df["ret"]).cumprod()

    n = max(len(df), 1)
    total = float(df["equity"].iloc[-1] - 1.0)
    annual = float((1.0 + total) ** (252.0 / n) - 1.0) if total > -1 else -1.0
    dd = float((df["equity"] / df["equity"].cummax() - 1.0).min())
    vol = float(df["ret"].std(ddof=1)) if n > 1 else 0.0
    sharpe = float(df["ret"].mean() / vol * np.sqrt(252)) if vol > 0 else 0.0
    metrics = {
        "total_return": round(total, 4),
        "annual_return": round(annual, 4),
        "max_drawdown": round(dd, 4),
        "sharpe": round(sharpe, 3),
        "calmar": round(annual / abs(dd), 2) if dd < 0 else float("inf"),
        "win_rate": round(float((df["ret"] > 0).mean()), 4),
        "avg_cap": round(float(df["cap"].mean()), 3),
        "turnover": round(float(df["turnover"].sum()), 2),
        "n_days": int(n),
    }
    return df, metrics
