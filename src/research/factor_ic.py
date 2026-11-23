"""因子检验：Rank IC 与分层收益（F4/F5 的验证入口）。

口径：
- 因子在 T 日收盘计算，收益使用 T+1 起的未来 h 日收益（不含未来信息进入因子）；
- 收益先减去当日横截面均值（同日均值超额），剔除市场 beta；
- IC 用 Spearman（秩相关），按日计算后汇总为 mean / ICIR / t 值 / 正比例。

用法（CLI 见 main.py factor-ic）。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily
from src.factors.chips import trapped_ratio_series
from src.utils import get_limit_pct

# 因子定义：只依赖 T 日及之前的数据
FACTORS: Dict[str, str] = {
    "ret_5d": "近 5 日涨幅（动量，A2）",
    "ret_20d": "近 20 日涨幅",
    "dist_high60": "距 60 日最高价的距离",
    "ma_spread": "MA5/MA20 − 1（均线发散度）",
    "ma_bull": "均线多头排列（A1，0/1）",
    "vol_ratio": "当日量 / 过去 5 日均量",
    "turnover_5d": "近 5 日平均换手（A6）",
    "amplitude_20d": "近 20 日平均振幅",
    "amount_log": "成交额对数（流动性）",
    "limit_up_20d": "近 20 日涨停次数（A5 涨停基因）",
    "trapped_60": "60 日套牢盘比例（C5 筹码）",
}


def factor_frame(d: pd.DataFrame, code: str = "") -> pd.DataFrame:
    """单只股票：因子列 + 未来 1/3/5 日收益（标签）。"""
    close = d["close"]
    out = pd.DataFrame({"date": d["date"]})
    out["ret_5d"] = close / close.shift(5) - 1.0
    out["ret_20d"] = close / close.shift(20) - 1.0
    out["dist_high60"] = close / d["high"].rolling(60, min_periods=30).max() - 1.0
    ma10, ma20, ma30 = (close.rolling(p).mean() for p in (10, 20, 30))
    ma60, ma90, ma120, ma250 = (close.rolling(p).mean() for p in (60, 90, 120, 250))
    out["ma_spread"] = ma10 / ma20 - 1.0
    # 均线多头（v6.13 口径，与 technical.ma_bullish 一致）：
    #   close > MA10 > MA20 > MA30，且 close > MA60/90/120/250；**允许在 MA5 之下**
    out["ma_bull"] = (
        (close > ma10) & (ma10 > ma20) & (ma20 > ma30)
        & (close > ma60) & (close > ma90) & (close > ma120) & (close > ma250)
    ).astype(float)
    out["vol_ratio"] = d["volume"] / d["volume"].rolling(5).mean().shift(1)
    out["turnover_5d"] = d["turnover"].rolling(5).mean()
    out["amplitude_20d"] = (d["high"] - d["low"]).rolling(20).mean() / close
    out["amount_log"] = np.log1p(d["amount"])

    # 涨停基因：近 20 日涨停次数（pct_chg 单位为百分数，按板块阈值判定）
    limit_pct = get_limit_pct(code) if code else 0.10
    threshold = limit_pct * 100.0 - 0.5
    hit = (pd.to_numeric(d["pct_chg"], errors="coerce") >= threshold).astype(float)
    out["limit_up_20d"] = hit.rolling(20, min_periods=5).sum()

    # 筹码：60 日套牢盘比例
    tr = trapped_ratio_series(d, window=60)
    out["trapped_60"] = tr.reindex(out.index).to_numpy() if not tr.empty else np.nan

    for h in (1, 3, 5):
        out[f"fwd_{h}d"] = close.shift(-h) / close - 1.0
    return out


def build_factor_panel(daily_map: Dict[str, pd.DataFrame], min_rows: int = 120) -> pd.DataFrame:
    """把全市场日线转成长表（每行 = 股票×交易日）。"""
    frames = []
    for code, raw in daily_map.items():
        d = standardize_daily(raw)
        if d is None or len(d) < min_rows:
            continue
        f = factor_frame(d, code=code)
        f["code"] = code
        frames.append(f)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def add_excess_forward(panel: pd.DataFrame, horizons: Sequence[int] = (1, 3, 5)) -> pd.DataFrame:
    """未来收益减去当日横截面均值 → 同日均值超额（剔除市场 beta）。"""
    out = panel.copy()
    for h in horizons:
        col = f"fwd_{h}d"
        if col not in out.columns:
            continue
        out[col] = out[col] - out.groupby("date")[col].transform("mean")
    return out


def rank_ic_series(
    panel: pd.DataFrame,
    factor: str,
    label: str,
    min_n: int = 20,
) -> pd.Series:
    """按日计算 Rank IC，返回时间序列（index=date）。"""
    cols = ["date", factor, label]
    if any(c not in panel.columns for c in cols):
        return pd.Series(dtype=float)
    sub = panel[cols].dropna()
    if sub.empty:
        return pd.Series(dtype=float)

    ranked = sub.groupby("date")[[factor, label]].rank()
    sub = sub.assign(rf=ranked[factor].to_numpy(), ry=ranked[label].to_numpy())
    g = sub.groupby("date")
    sub["df"] = sub["rf"] - g["rf"].transform("mean")
    sub["dy"] = sub["ry"] - g["ry"].transform("mean")
    sub["prod"] = sub["df"] * sub["dy"]
    sub["df2"] = sub["df"] ** 2
    sub["dy2"] = sub["dy"] ** 2
    agg = sub.groupby("date").agg(
        prod=("prod", "sum"), df2=("df2", "sum"), dy2=("dy2", "sum"), n=("prod", "size")
    )
    agg = agg[agg["n"] >= min_n]
    if agg.empty:
        return pd.Series(dtype=float)
    ic = agg["prod"] / np.sqrt(agg["df2"] * agg["dy2"])
    return ic.replace([np.inf, -np.inf], np.nan).dropna()


def ic_summary(
    panel: pd.DataFrame,
    factors: Optional[Sequence[str]] = None,
    horizons: Sequence[int] = (1, 3, 5),
    min_n: int = 20,
) -> pd.DataFrame:
    """汇总：mean IC / ICIR / t 值 / IC>0 比例 / 平均超额收益。"""
    factors = list(factors or FACTORS.keys())
    rows: List[Dict[str, object]] = []
    for f in factors:
        for h in horizons:
            label = f"fwd_{h}d"
            ic = rank_ic_series(panel, f, label, min_n=min_n)
            if ic.empty:
                continue
            mean = float(ic.mean())
            std = float(ic.std(ddof=1)) if len(ic) > 1 else float("nan")
            icir = mean / std if std and std > 0 else float("nan")
            t_stat = icir * np.sqrt(len(ic)) if icir == icir else float("nan")
            rows.append({
                "factor": f,
                "horizon": h,
                "n_dates": int(len(ic)),
                "mean_ic": round(mean, 4),
                "icir": round(float(icir), 4) if icir == icir else None,
                "t_stat": round(float(t_stat), 2) if t_stat == t_stat else None,
                "pos_ratio": round(float((ic > 0).mean()), 4),
                "mean_fwd": round(float(panel[label].mean()), 5),
            })
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values(["horizon", "mean_ic"], ascending=[True, False])


def layer_returns(
    panel: pd.DataFrame,
    factor: str,
    horizon: int = 3,
    q: int = 5,
    min_n: int = 50,
) -> pd.DataFrame:
    """分层（默认 5 组）平均超额收益：每组在时间上取均值。"""
    label = f"fwd_{horizon}d"
    if factor not in panel.columns or label not in panel.columns:
        return pd.DataFrame()
    sub = panel[["date", factor, label]].dropna()
    if sub.empty:
        return pd.DataFrame()
    sub = sub.assign(
        grp=np.ceil(sub.groupby("date")[factor].rank(pct=True) * q).clip(1, q).astype(int)
    )
    per_date = sub.groupby(["date", "grp"])[label].mean().unstack("grp")
    per_date = per_date.dropna(thresh=q)
    if per_date.empty:
        return pd.DataFrame()
    means = per_date.mean()
    out = pd.DataFrame({"quantile": means.index.astype(int), "mean_excess": means.values})
    out["factor"] = factor
    out["horizon"] = horizon
    return out


def layer_table(
    panel: pd.DataFrame,
    factors: Optional[Sequence[str]] = None,
    horizon: int = 3,
    q: int = 5,
) -> pd.DataFrame:
    """各因子的分层收益宽表（q1..q5 + 多空价差）。"""
    factors = list(factors or FACTORS.keys())
    rows = []
    for f in factors:
        layer = layer_returns(panel, f, horizon=horizon, q=q)
        if layer.empty:
            continue
        row = {"factor": f, "horizon": horizon}
        for _, r in layer.iterrows():
            row[f"q{int(r['quantile'])}"] = round(float(r["mean_excess"]), 5)
        if "q1" in row and f"q{q}" in row:
            row["spread"] = round(row[f"q{q}"] - row["q1"], 5)
        rows.append(row)
    return pd.DataFrame(rows)

