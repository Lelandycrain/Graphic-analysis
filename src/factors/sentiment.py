"""情绪面因子：涨停/跌停/炸板/连板高度/昨日涨停溢价，及情绪周期划分。

情绪周期（第 7 章）:
    ice(冰点) -> repair(修复) -> fermentation(发酵)
    -> climax(高潮) -> divergence(分歧) -> retreat(退潮) -> ice ...
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import pandas as pd

from src.config import CONFIG
from src.utils import get_limit_pct

logger = logging.getLogger(__name__)

# 反向指标：数值越低越好（分位要翻转）
TEMPERATURE_NEGATIVE = {"zhaban_rate", "damian_ratio"}


def _find_col(df: pd.DataFrame, candidates) -> Optional[str]:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def _max_board(zt_df: pd.DataFrame) -> int:
    if zt_df is None or zt_df.empty:
        return 0
    col = _find_col(zt_df, ["连板数", "几天几板", "涨停统计", "连续涨停天数"])
    if col is None:
        return 1
    try:
        if col == "涨停统计":
            # 形如 "3/2" 表示统计
            vals = zt_df[col].astype(str).str.split("/").str[0]
            return int(pd.to_numeric(vals, errors="coerce").fillna(1).max())
        return int(pd.to_numeric(zt_df[col], errors="coerce").fillna(1).max())
    except Exception:  # noqa: BLE001
        return 1


def _limit_thresholds(df: pd.DataFrame) -> Optional[pd.Series]:
    """按代码返回涨停判定阈值（小数），用于连板率等指标。

    创业板/科创板 ±20%、北交所 ±30%、主板 ±10%；无代码列时返回 None（由调用方退化）。
    """
    code_col = _find_col(df, ["代码", "code"])
    if code_col is None:
        return None
    values = []
    for c in df[code_col].astype(str):
        try:
            values.append(get_limit_pct(c) - 0.005)
        except Exception:  # noqa: BLE001
            values.append(0.095)
    return pd.Series(values, index=df.index)


def compute_sentiment_from_pools(
    zt_df: pd.DataFrame,
    prev_zt_df: pd.DataFrame,
    zhaban_df: pd.DataFrame,
    dt_df: pd.DataFrame,
) -> Dict[str, Any]:
    """由涨停/昨日涨停/炸板/跌停池计算情绪指标。"""
    zt_count = 0 if zt_df is None else len(zt_df)
    dt_count = 0 if dt_df is None else len(dt_df)
    zhaban_count = 0 if zhaban_df is None else len(zhaban_df)
    max_board = _max_board(zt_df)

    total_touch = zt_count + zhaban_count
    zhaban_rate = (zhaban_count / total_touch) if total_touch > 0 else 0.0
    limit_up_down_ratio = zt_count / max(dt_count, 1)

    # 昨日涨停今日表现（溢价）
    premium = float("nan")
    lianban_rate = float("nan")
    if prev_zt_df is not None and not prev_zt_df.empty:
        pct_col = _find_col(prev_zt_df, ["涨跌幅", "今日涨跌幅", "pct_chg"])
        if pct_col:
            pcts = pd.to_numeric(prev_zt_df[pct_col], errors="coerce")
            # akshare 返回百分数(如 5.2)，统一转为小数
            if pcts.abs().max() > 1.5:
                pcts = pcts / 100.0
            premium = float(pcts.mean()) if pcts.notna().any() else float("nan")
            # 连板判定必须按板块涨停幅度（创业板/科创板 20%、北交所 30%），
            # 不能用固定 9.5%，否则 20cm 板的 10% 上涨会被误判为涨停。
            thr = _limit_thresholds(prev_zt_df)
            if thr is None:
                thr = 0.095
            lianban_rate = float((pcts >= thr).mean())

    return {
        "zt_count": zt_count,
        "dt_count": dt_count,
        "zhaban_count": zhaban_count,
        "zhaban_rate": round(zhaban_rate, 4),
        "max_board": max_board,
        "limit_up_down_ratio": round(limit_up_down_ratio, 4),
        "prev_zt_premium": None if pd.isna(premium) else round(premium, 4),
        "prev_zt_lianban_rate": None if pd.isna(lianban_rate) else round(lianban_rate, 4),
    }


def classify_cycle(metrics: Dict[str, Any], config: Optional[Dict] = None) -> str:
    """根据情绪指标划分情绪周期阶段（启发式规则）。"""
    c = (config or CONFIG)["sentiment"]
    ratio = metrics.get("limit_up_down_ratio", 0) or 0
    mb = metrics.get("max_board", 0) or 0
    zr = metrics.get("zhaban_rate", 0) or 0
    prem = metrics.get("prev_zt_premium")
    prem = 0.0 if prem is None else prem
    zt = metrics.get("zt_count", 0) or 0

    # 冰点：高度低、溢价差、涨停少
    if mb <= c["max_board_low"] and prem <= c["premium_weak"] and zt < 40:
        return "ice"
    # 退潮：炸板率高、溢价转负、高度被压制
    if zr >= c["zhaban_rate_high"] and prem < 0 and mb <= 4:
        return "retreat"
    # 高潮：高度高、炸板低、溢价高
    if mb >= c["max_board_high"] and zr <= c["zhaban_rate_low"] and prem >= c["premium_strong"]:
        return "climax"
    # 分歧：高度高但炸板升/溢价走弱
    if mb >= 5 and (zr >= 0.30 or prem < 0.02):
        return "divergence"
    # 发酵：梯队成型、溢价正、涨跌停比健康
    if mb >= 3 and prem > 0 and ratio >= c["limit_up_down_ratio_weak"]:
        return "fermentation"
    # 修复：从冰点回升，溢价转正
    if prem > 0 or ratio > c["limit_up_down_ratio_weak"]:
        return "repair"
    return "ice"


def _percentile_rank(series: pd.Series, window: int, min_periods: int) -> pd.Series:
    """当前值在过去 window 期内的分位（0~100）。

    只用当日及历史数据，不含未来函数（T 日收盘计算，T+1 才执行）。
    """
    s = pd.to_numeric(series, errors="coerce")
    return s.rolling(window, min_periods=max(2, int(min_periods))).rank(pct=True) * 100.0


def attach_temperature(
    sentiment_df: pd.DataFrame,
    config: Optional[Dict] = None,
) -> pd.DataFrame:
    """给情绪面板追加分位数温度 T 与温度变化 ΔT（F1 的核心指标）。

    T  = Σ w_i · 分位(指标_i) / Σ w_i        （反向指标分位翻转）
    ΔT = T(t) − T(t − delta_lookback)

    缺失指标自动剔除并重新归一化权重，不会因某一列缺失而整体失效。
    """
    if sentiment_df is None or sentiment_df.empty:
        return pd.DataFrame() if sentiment_df is None else sentiment_df.copy()

    cfg = ((config or CONFIG)["sentiment"] or {}).get("temperature", {})
    window = int(cfg.get("window", 60))
    min_periods = int(cfg.get("min_periods", 20))
    lookback = int(cfg.get("delta_lookback", 3))
    weights: Dict[str, float] = cfg.get("weights", {}) or {}

    out = sentiment_df.copy()
    score = pd.Series(0.0, index=out.index)
    wsum = pd.Series(0.0, index=out.index)
    used = []
    for col, w in weights.items():
        if col not in out.columns:
            continue
        p = _percentile_rank(out[col], window, min_periods)
        if not p.notna().any():
            continue
        if col in TEMPERATURE_NEGATIVE:
            p = 100.0 - p
        out[f"p_{col}"] = p.round(2)
        valid = p.notna()
        score = score.add(p.fillna(0.0) * float(w))
        wsum = wsum.add(pd.Series(float(w), index=out.index).where(valid, 0.0))
        used.append(col)

    out["temperature"] = (score / wsum.replace(0.0, float("nan"))).round(2)
    out["temperature_delta"] = (out["temperature"] - out["temperature"].shift(lookback)).round(2)
    out.attrs["temperature_components"] = used
    return out


def classify_cycle_temperature(
    metrics: Dict[str, Any],
    config: Optional[Dict] = None,
) -> str:
    """按分位数温度划分情绪阶段；无温度数据时回退到固定阈值规则。"""
    cfg = ((config or CONFIG)["sentiment"] or {}).get("temperature", {})
    t = metrics.get("temperature")
    if t is None or pd.isna(t):
        return classify_cycle(metrics, config)
    t = float(t)
    d = metrics.get("temperature_delta")
    d = 0.0 if d is None or pd.isna(d) else float(d)
    prem = metrics.get("prev_zt_premium")
    prem = 0.0 if prem is None or pd.isna(prem) else float(prem)
    zr = metrics.get("zhaban_rate")
    zr = 0.0 if zr is None or pd.isna(zr) else float(zr)

    ice_max = float(cfg.get("ice_max", 20))
    repair_max = float(cfg.get("repair_max", 45))
    div_min = float(cfg.get("divergence_min", 55))
    ferm_max = float(cfg.get("fermentation_max", 70))
    climax_min = float(cfg.get("climax_min", 80))
    zr_climax = float(cfg.get("zhaban_rate_climax", 0.20))
    zr_ferm = float(cfg.get("zhaban_rate_fermentation", 0.30))
    retreat_max = float(cfg.get("retreat_max", 45))
    retreat_drop = float(cfg.get("retreat_drop", -10))

    if t < retreat_max and d <= retreat_drop and prem < 0:
        return "retreat"
    if t < ice_max and d <= 0:
        return "ice"
    if t >= climax_min and zr < zr_climax:
        return "climax"
    if repair_max <= t < ferm_max and d > 0 and zr < zr_ferm:
        return "fermentation"
    if div_min <= t < climax_min and d < 0:
        return "divergence"
    if ice_max <= t < repair_max and d > 0:
        return "repair"

    # 兜底：按温度区间就近归类，避免出现空阶段
    if t < ice_max:
        return "ice"
    if t < repair_max:
        return "repair" if d > 0 else "ice"
    if t < div_min:
        return "fermentation" if d > 0 else "divergence"
    if t < climax_min:
        return "divergence" if d < 0 else "fermentation"
    return "climax"


STAGE_ORDER = ("ice", "repair", "fermentation", "climax", "divergence", "retreat")
# 框架 KPI #3 的单调链：发酵 > 修复 > 冰点 > 退潮
MONOTONIC_CHAIN = ("fermentation", "repair", "ice", "retreat")


def stage_performance(
    sentiment_df: pd.DataFrame,
    config: Optional[Dict] = None,
) -> pd.DataFrame:
    """F1 验证：各情绪阶段的"次日赚钱效应"（阶段单调性检验）。

    对齐口径：
        cycle(t) 决定 t+1 是否参与 → 用 cycle.shift(1) 解释 t 日的
        「昨日涨停今日溢价」，因此每一行都是"阶段 → 次日实际赚钱效应"。

    返回列：stage, n_days, mean_premium_next, win_rate_next,
            mean_zt_next, mean_dt_next, mean_breadth_next
    attrs：monotonic_chain / monotonic_values / monotonic_ok
    """
    if sentiment_df is None or sentiment_df.empty:
        return pd.DataFrame()

    df = sentiment_df.copy()
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.sort_values("date")
    df = df.reset_index(drop=True)

    if "cycle" not in df.columns:
        if "temperature" not in df.columns:
            df = attach_temperature(df, config)
        df["cycle"] = [classify_cycle_temperature(r, config) for _, r in df.iterrows()]

    df["cycle_prev"] = df["cycle"].shift(1)

    def _num(col: str) -> pd.Series:
        if col not in df.columns:
            return pd.Series(dtype=float)
        return pd.to_numeric(df[col], errors="coerce")

    prem_all, zt_all = _num("prev_zt_premium"), _num("zt_count")
    dt_all, br_all = _num("dt_count"), _num("breadth")

    rows = []
    for stage in STAGE_ORDER:
        mask = df["cycle_prev"] == stage
        n = int(mask.sum())
        if n == 0:
            continue
        prem = prem_all[mask]
        rows.append({
            "stage": stage,
            "n_days": n,
            "mean_premium_next": round(float(prem.mean()), 4) if prem.notna().any() else None,
            "win_rate_next": round(float((prem > 0).mean()), 3) if prem.notna().any() else None,
            "mean_zt_next": round(float(zt_all[mask].mean()), 1) if zt_all[mask].notna().any() else None,
            "mean_dt_next": round(float(dt_all[mask].mean()), 1) if dt_all[mask].notna().any() else None,
            "mean_breadth_next": (round(float(br_all[mask].mean()), 3)
                                  if br_all[mask].notna().any() else None),
        })

    out = pd.DataFrame(rows)
    if out.empty:
        return out

    means = dict(zip(out["stage"], out["mean_premium_next"]))
    chain_vals = [means.get(s) for s in MONOTONIC_CHAIN]
    monotonic_ok = None
    if all(v is not None for v in chain_vals):
        monotonic_ok = all(chain_vals[i] > chain_vals[i + 1] for i in range(len(chain_vals) - 1))
    out.attrs["monotonic_chain"] = list(MONOTONIC_CHAIN)
    out.attrs["monotonic_values"] = chain_vals
    out.attrs["monotonic_ok"] = monotonic_ok

    # 温度（t−1）与次日溢价的秩相关：检验"温度是否真的领先赚钱效应"
    if "temperature" in df.columns and "prev_zt_premium" in df.columns:
        pair = pd.DataFrame({
            "t": pd.to_numeric(df["temperature"], errors="coerce").shift(1),
            "p": pd.to_numeric(df["prev_zt_premium"], errors="coerce"),
        }).dropna()
        if len(pair) >= 30:
            out.attrs["spearman_T_premium"] = round(
                float(pair["t"].corr(pair["p"], method="spearman")), 4
            )
    return out


def get_market_sentiment(fetcher, date_str: str, config: Optional[Dict] = None) -> Dict[str, Any]:
    """抓取各池并计算情绪 + 阶段。date_str: YYYYMMDD。"""
    zt = fetcher.get_limit_up_pool(date_str)
    prev_zt = fetcher.get_previous_limit_up_pool(date_str)
    zhaban = fetcher.get_zhaban_pool(date_str)
    dt = fetcher.get_dt_pool(date_str)
    metrics = compute_sentiment_from_pools(zt, prev_zt, zhaban, dt)
    metrics["date"] = date_str
    metrics["cycle"] = classify_cycle(metrics, config)
    return metrics
