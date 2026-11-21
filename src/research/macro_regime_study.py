"""M1 分档验证：M1 regime 是否真的解释短线收益（可证伪）。

严格口径（防未来函数）：
    1) 每日 regime 只用**当日及以前**的宏观数据计算；
    2) 宏观收盘（美债/汇率/QVIX）晚于 A 股收盘，因此对齐到 A 股交易日时
       **默认 shift 1 个交易日**（T 日决策用 T−1 的宏观状态）。
    3) 事件收益用 T+1 起的未来收益，标签与因子严格分离。

用法：
    py main.py macro-study --limit 400 --sample --horizon 1
"""
from __future__ import annotations

import logging
from typing import Dict, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.factors.macro import macro_score
from src.utils import get_limit_pct

logger = logging.getLogger(__name__)

REGIMES = ("risk_on", "neutral", "caution", "risk_off")


def _cfg(config: Optional[Mapping] = None) -> Dict:
    return dict(((config or CONFIG).get("macro") or {}))


def macro_feature_series(panel: pd.DataFrame, config: Optional[Mapping] = None) -> pd.DataFrame:
    """逐日特征（每行只用 ≤ 当日的数据）：dxy/cny 的 N 日变化、美债 bp、QVIX 水平与 5 日跳升。"""
    c = _cfg(config)
    lb = int(c.get("lookback", 20))
    cols = {"dxy_chg_20d": None, "us10y_bp_20d": None, "cny_chg_20d": None,
            "qvix_level": None, "qvix_chg_5d": None}
    if panel is None or panel.empty:
        return pd.DataFrame(columns=list(cols))
    df = panel.sort_index()
    out = pd.DataFrame(index=df.index)

    def col(name: str) -> Optional[pd.Series]:
        if name not in df.columns:
            return None
        s = pd.to_numeric(df[name], errors="coerce")
        return s if s.notna().any() else None

    dxy, cny, us10y = col("dxy"), col("cny"), col("us10y")
    qvix = col("qvix_50")
    if qvix is None:
        qvix = col("qvix_300")

    out["dxy_chg_20d"] = dxy.pct_change(lb) if dxy is not None else np.nan
    out["cny_chg_20d"] = cny.pct_change(lb) if cny is not None else np.nan
    out["us10y_bp_20d"] = ((us10y - us10y.shift(lb)) * 100.0) if us10y is not None else np.nan
    out["qvix_level"] = qvix if qvix is not None else np.nan
    out["qvix_chg_5d"] = (qvix - qvix.shift(5)) if qvix is not None else np.nan
    return out


def regime_series(
    panel: pd.DataFrame,
    config: Optional[Mapping] = None,
    shift_bars: int = 1,
) -> pd.Series:
    """逐日 regime（index=date）。shift_bars=1 表示用 T−1 的宏观状态给 T 日打标。"""
    feats = macro_feature_series(panel, config)
    if feats.empty:
        return pd.Series(dtype=object)
    vals = []
    for _, row in feats.iterrows():
        f = {k: (None if pd.isna(v) else float(v)) for k, v in row.items()}
        vals.append(macro_score(f, config).get("regime", "unknown"))
    s = pd.Series(vals, index=feats.index, dtype=object)
    if shift_bars > 0:
        s = s.shift(shift_bars)
    return s.dropna()


def limit_up_events(
    daily_map: Mapping[str, pd.DataFrame],
    horizons: Sequence[int] = (1, 3, 5),
) -> pd.DataFrame:
    """涨停事件表：每行 = 一次涨停（code, date, 未来 h 日收益 close→close）。"""
    rows = []
    for code, raw in daily_map.items():
        d = standardize_daily(raw)
        if d.empty or len(d) < 25:
            continue
        pct = pd.to_numeric(d["pct_chg"], errors="coerce")
        if pct.isna().all():  # 兜底：用收盘价推算（百分数）
            pct = d["close"].pct_change() * 100.0
        thr = get_limit_pct(code) * 100.0 - 0.5      # 各板块涨停阈值（容差 0.5%）
        mask = (pct >= thr).to_numpy()
        if not mask.any():
            continue
        close = d["close"].to_numpy(dtype=float)
        idx = np.flatnonzero(mask)
        for i in idx:
            row = {"code": code, "date": d["date"].iloc[i], "close": close[i]}
            for h in horizons:
                row[f"ret_{h}d"] = (close[i + h] / close[i] - 1.0) if i + h < len(close) else np.nan
            rows.append(row)
    if not rows:
        return pd.DataFrame(columns=["code", "date", "close"] + [f"ret_{h}d" for h in horizons])
    return pd.DataFrame(rows).sort_values(["date", "code"]).reset_index(drop=True)


def market_returns(daily_map: Mapping[str, pd.DataFrame]) -> pd.Series:
    """全样本等权日收益（市场 β 的代理）。"""
    frames = []
    for _, raw in daily_map.items():
        d = standardize_daily(raw)
        if d.empty:
            continue
        pct = pd.to_numeric(d["pct_chg"], errors="coerce")
        frames.append(pd.Series(pct.to_numpy() / 100.0, index=d["date"]))
    if not frames:
        return pd.Series(dtype=float)
    wide = pd.concat(frames, axis=1)
    return wide.mean(axis=1).dropna()


def _align(events: pd.DataFrame, regimes: pd.Series) -> pd.DataFrame:
    if events is None or events.empty or regimes is None or regimes.empty:
        return pd.DataFrame()
    ev = events.copy()
    ev["date"] = pd.to_datetime(ev["date"])
    reg = regimes.copy()
    reg.index = pd.to_datetime(reg.index)
    reg = reg[~reg.index.duplicated(keep="last")]
    ev["regime"] = ev["date"].map(reg)
    return ev.dropna(subset=["regime"])


def welch_t(a: np.ndarray, b: np.ndarray) -> float:
    """Welch t 值（不假设等方差）。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if len(a) < 2 or len(b) < 2:
        return float("nan")
    va, vb = a.var(ddof=1), b.var(ddof=1)
    denom = np.sqrt(va / len(a) + vb / len(b))
    if denom == 0:
        return float("nan")
    return float((a.mean() - b.mean()) / denom)


def permutation_p(a: np.ndarray, b: np.ndarray, n_perm: int = 2000, seed: int = 0) -> float:
    """置换检验（双尾）：两组均值差是否超出随机重排的分布。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if len(a) < 2 or len(b) < 2:
        return float("nan")
    obs = abs(a.mean() - b.mean())
    pool = np.concatenate([a, b])
    na = len(a)
    rng = np.random.default_rng(seed)
    hits = 0
    for _ in range(n_perm):
        rng.shuffle(pool)
        if abs(pool[:na].mean() - pool[na:].mean()) >= obs:
            hits += 1
    return float((hits + 1) / (n_perm + 1))


def regime_performance(
    events: pd.DataFrame,
    regimes: pd.Series,
    horizon: int = 1,
    n_perm: int = 2000,
    labels: Optional[Sequence[str]] = None,
    baseline: str = "risk_on",
) -> pd.DataFrame:
    """按档位统计事件收益，并与 baseline 档做显著性比较。

    labels: 档位名列表（默认 M1 的 risk_on/neutral/caution/risk_off；
            M2 用 ("easy","neutral","tight","credit_crunch")）
    """
    ev = _align(events, regimes)
    col = f"ret_{horizon}d"
    if ev.empty or col not in ev.columns:
        return pd.DataFrame()
    ev = ev.dropna(subset=[col])
    if ev.empty:
        return pd.DataFrame()

    names = list(labels) if labels is not None else list(REGIMES)
    base = ev.loc[ev["regime"] == baseline, col].to_numpy(dtype=float)
    rows = []
    for reg in names + ["unknown"]:
        sub = ev.loc[ev["regime"] == reg, col]
        if sub.empty:
            continue
        arr = sub.to_numpy(dtype=float)
        row = {
            "regime": reg,
            "n_events": int(len(arr)),
            "mean_ret": round(float(arr.mean()), 5),
            "median_ret": round(float(np.median(arr)), 5),
            "win_rate": round(float((arr > 0).mean()), 4),
            "std": round(float(arr.std(ddof=1)), 5) if len(arr) > 1 else None,
        }
        if reg != baseline and len(base) > 1:
            row["gap_vs_baseline"] = round(float(arr.mean() - base.mean()), 5)
            row["t"] = round(welch_t(arr, base), 2)
            row["p"] = round(permutation_p(arr, base, n_perm=n_perm), 4)
        else:
            row["gap_vs_baseline"] = 0.0
            row["t"] = None
            row["p"] = None
        rows.append(row)
    out = pd.DataFrame(rows)
    order = {r: i for i, r in enumerate(names + ["unknown"])}
    out["_o"] = out["regime"].map(order).fillna(9)
    return out.sort_values("_o").drop(columns=["_o"]).reset_index(drop=True)


def verdict(perf: pd.DataFrame, horizon: int = 1) -> str:
    """把统计结果翻成一句可执行结论（含停用条件）。"""
    if perf is None or perf.empty:
        return "样本不足，无法判定"
    t = perf.set_index("regime")
    if "risk_off" not in t.index or "risk_on" not in t.index:
        return "缺少 risk_on / risk_off 任一档的样本，无法比较"
    gap = float(t.loc["risk_off", "gap_vs_baseline"])
    p = t.loc["risk_off", "p"]
    n_off = int(t.loc["risk_off", "n_events"])
    n_on = int(t.loc["risk_on", "n_events"])
    head = (f"T+{horizon} 涨停次日：risk_on 均值 {t.loc['risk_on','mean_ret']:.2%}（n={n_on}） vs "
            f"risk_off {t.loc['risk_off','mean_ret']:.2%}（n={n_off}），差 {gap:+.2%}")
    if p is None or (isinstance(p, float) and np.isnan(p)):
        return head + " → p 值缺失，需扩大样本"
    if p < 0.05 and gap < 0:
        return head + f"，p={p:.3f} → **M1 有效**：risk_off 显著更差，cap 乘数（0.2）成立"
    if p < 0.05 and gap > 0:
        return head + f"，p={p:.3f} → **方向相反**：risk_off 反而更好，需人工复核传导链"
    return head + f"，p={p:.3f} → **无显著差异**：建议把 cap_mult 全部置 1.0（停用 M1 的仓位开关）"


def run_study(
    daily_map: Mapping[str, pd.DataFrame],
    panel: pd.DataFrame,
    horizons: Sequence[int] = (1, 3, 5),
    shift_bars: int = 1,
    config: Optional[Mapping] = None,
    n_perm: int = 2000,
) -> Dict[str, object]:
    """完整流程：特征 → regime → 事件 → 分档统计（事件 + 市场）。"""
    regimes = regime_series(panel, config=config, shift_bars=shift_bars)
    events = limit_up_events(daily_map, horizons=horizons)
    mkt = market_returns(daily_map)

    perfs: Dict[int, pd.DataFrame] = {}
    for h in horizons:
        perfs[h] = regime_performance(events, regimes, horizon=h, n_perm=n_perm)

    from src.factors.macro import regime_stats
    mkt_stats = regime_stats(mkt, regimes) if not mkt.empty else pd.DataFrame()

    return {
        "regimes": regimes,
        "regime_counts": regimes.value_counts().to_dict() if not regimes.empty else {},
        "events": events,
        "event_count": int(len(events)),
        "performance": perfs,
        "market": mkt,
        "market_stats": mkt_stats,
        "verdicts": {h: verdict(perfs[h], h) for h in horizons},
    }

