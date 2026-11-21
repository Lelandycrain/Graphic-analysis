"""I2 产业趋势阶段：渗透率 S 曲线（0→1 / 1→10 / 10→N）。

[这层的数据现实（必须先说清）]
    真正的"渗透率"只有极少数行业有公开数据：
        · 新能源汽车：乘联会 car_market_fuel_cpca("新能源") -> NEV 占比（%）**但只有 12 个月滚动窗口**
        · 光伏/储能/半导体国产化：**无免费稳定接口**
    因此本模块分两部分，严格区分：
        A) **真渗透率**（`fetch_nev_penetration`）：只能判"当前阶段"，**不可回测**
        B) **拥挤度代理**（`attention_ratio`）：成交额 / 250 日均值，可回测，衡量"资金关注度阶段"

[为什么不能用一个指标糊弄过去]
    "渗透率"是产业变量（有多少比例的用户已采用），"拥挤度"是交易变量（多少资金正在关注）。
    前者决定"行业还能长多久"，后者决定"这波还能追多高"。
    混用会得出"新能源渗透率 67% 所以不能买"这种错误结论——67% 之后仍有 10→N 的慢牛，
    但**拥挤度 3 倍以上时短线必死**。

[五阶段定义（纯函数，见 penetration_stage）]
    N0 导入期  : 渗透率 < 5%            -> 只有叙事，无业绩（对应 concept_science 区）
    S1 加速期  : 5% ~ 20% 且斜率 > 0    -> 斜率最陡，业绩爆发（**1→10 的黄金段**）
    S2 渗透中  : 20% ~ 50% 且斜率 > 0   -> 仍在上行，但增速开始被基数拖累
    S3 成熟期  : > 50%                  -> 10→N，看份额与利润率，不看渗透
    D  退坡期  : 斜率 < 0 且已 > 20%    -> 渗透率回落（替代品出现），谨慎
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG, PROJECT_ROOT

logger = logging.getLogger(__name__)

STAGES = ("N0", "S1", "S2", "S3", "D", "unknown")

STAGE_TEXT: Dict[str, str] = {
    "N0": "导入期（渗透<5%）：只有叙事、无业绩，只做题材（≤3 日、禁隔夜）",
    "S1": "加速期（5%~20% 且上行）：**1→10 黄金段**，业绩爆发，可持股过夜、可做龙头",
    "S2": "渗透中（20%~50% 且上行）：仍上行但基数拖累，做波段、不追高",
    "S3": "成熟期（>50%）：看份额与利润率，渗透率不再是买点",
    "D": "退坡期（渗透率回落）：替代品出现，只做短线脉冲",
    "unknown": "数据不足：按题材类型与情绪执行",
}

# 阶段 -> 交易约束（**不改总仓位**，只改持有期/过夜/是否可做龙头）
STAGE_PLAYBOOK: Dict[str, Dict[str, Any]] = {
    "N0": {"model": "concept_science（题材）", "max_hold_days": 3, "overnight": False,
           "actions": ["只做叙事脉冲", "禁隔夜", "不押业绩"]},
    "S1": {"model": "趋势 + 龙头", "max_hold_days": 20, "overnight": True,
           "actions": ["回调敢买", "可做龙头", "可持股过夜"]},
    "S2": {"model": "波段", "max_hold_days": 10, "overnight": True,
           "actions": ["做波段", "不追高", "看订单兑现"]},
    "S3": {"model": "份额与利润率", "max_hold_days": 10, "overnight": True,
           "actions": ["看份额/毛利", "渗透率不再是买点"]},
    "D": {"model": "题材脉冲", "max_hold_days": 3, "overnight": False,
          "actions": ["只做脉冲", "别当成长股"]},
    "unknown": {"model": "情绪 + 板块阶段", "max_hold_days": 3, "overnight": False,
                "actions": ["数据不足，保守处理"]},
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("trend") or {}))


def _cache_dir(config: Optional[Mapping[str, Any]] = None) -> Path:
    c = _cfg(config)
    p = Path(c.get("cache_dir", "data/cache"))
    return p if p.is_absolute() else PROJECT_ROOT / p


def penetration_stage(level: Optional[float], slope: Optional[float] = None,
                      accel: Optional[float] = None,
                      config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """渗透率 → 五阶段。纯函数，无 IO。

    level : 当前渗透率（0~1 或 0~100，自动归一）
    slope : 近 12 期渗透率变化（百分点/年 或 比例/期），>0 为上行
    accel : 斜率的变化（二阶导），>0 为加速
    """
    c = _cfg(config)
    b1 = float(c.get("threshold_s1", 0.05))     # 5%
    b2 = float(c.get("threshold_s2", 0.20))     # 20%
    b3 = float(c.get("threshold_s3", 0.50))     # 50%

    if level is None or (isinstance(level, float) and np.isnan(level)):
        return {"stage": "unknown", "level": None, "slope": slope, "accel": accel,
                "reasons": ["缺渗透率数据"], **STAGE_PLAYBOOK["unknown"],
                "cap_mult": 1.0}
    lv = float(level)
    if lv > 1.0:                      # 传入的是百分数
        lv = lv / 100.0
    lv = max(0.0, min(1.0, lv))

    reasons: List[str] = [f"渗透率 {lv:.1%}"]
    if slope is not None and not (isinstance(slope, float) and np.isnan(slope)):
        reasons.append(f"斜率 {slope:+.1%}/期"
                       + ("（加速）" if accel is not None and accel > 0 else ""))
    if lv < b1:
        st = "N0"
    elif lv > b3:
        st = "D" if (slope is not None and slope < 0) else "S3"
    elif b1 <= lv <= b2:
        st = "D" if (slope is not None and slope < 0) else "S1"
    else:
        st = "D" if (slope is not None and slope < 0) else "S2"

    plan = dict(STAGE_PLAYBOOK[st])
    return {"stage": st, "level": lv, "slope": slope, "accel": accel,
            "reasons": reasons, "text": STAGE_TEXT[st], "cap_mult": 1.0, **plan}


def fetch_nev_penetration(refresh: bool = False,
                          config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """新能源汽车渗透率（乘联会）。**只有 12 个月滚动窗口，不可回测**。

    返回列：month(Period) / nev(%) / ice(%)
    """
    p = _cache_dir(config) / "nev_penetration.pkl"
    df = None
    if not refresh and p.exists():
        try:
            df = pd.read_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.debug("渗透率缓存读取失败: %s", e)
            df = None
    if df is None or (isinstance(df, pd.DataFrame) and df.empty):
        import akshare as ak

        try:
            raw = ak.car_market_fuel_cpca(symbol="新能源")
        except Exception as e:  # noqa: BLE001
            logger.warning("渗透率获取失败: %s", e)
            return pd.DataFrame()
        if raw is None or raw.empty:
            return pd.DataFrame()
        d = pd.DataFrame({
            "month": pd.to_datetime(raw["月份"].astype(str).str.replace("月", ""),
                                    format="%Y-%m", errors="coerce"),
            "nev": pd.to_numeric(raw["NEV"], errors="coerce"),
            "ice": pd.to_numeric(raw["ICE"], errors="coerce"),
        }).dropna(subset=["month", "nev"]).sort_values("month")
        df = d.reset_index(drop=True)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            df.to_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.debug("渗透率缓存写入失败: %s", e)
    return df


def nev_stage(config: Optional[Mapping[str, Any]] = None,
              refresh: bool = False) -> Dict[str, Any]:
    """新能源车当前阶段（用 12 个月真渗透率算水平 + 斜率 + 加速度）。"""
    df = fetch_nev_penetration(refresh=refresh, config=config)
    if df is None or df.empty:
        return {**penetration_stage(None, config=config), "name": "新能源车",
                "as_of": None}
    lv = float(df["nev"].iloc[-1])
    slope = None
    accel = None
    if len(df) >= 2:
        slope = float(df["nev"].iloc[-1] - df["nev"].shift(1).iloc[-1]) / 100.0
    if len(df) >= 3:
        d1 = df["nev"].diff().iloc[-1]
        d0 = df["nev"].diff().iloc[-2]
        accel = float(d1 - d0) / 100.0
    out = penetration_stage(lv, slope, accel, config=config)
    out.update({"name": "新能源车", "as_of": str(df["month"].iloc[-1])[:7]})
    return out


def attention_ratio(index_df: Optional[pd.DataFrame] = None,
                    close: Optional[pd.Series] = None,
                    amount: Optional[pd.Series] = None,
                    window: int = 250) -> pd.Series:
    """**拥挤度代理**：成交额 / 过去 window 日均值（可回测）。

    这是"资金关注度阶段"，不是产业渗透率——用来判断"这波还能追多高"。
    > 2.0 视为拥挤（短线风险高）；< 0.5 视为无人问津。
    """
    amt = None
    if amount is not None:
        amt = pd.to_numeric(amount, errors="coerce")
    elif index_df is not None and "amount" in getattr(index_df, "columns", []):
        amt = pd.to_numeric(index_df["amount"], errors="coerce")
    if amt is None:
        return pd.Series(dtype=float)
    base = amt.rolling(window, min_periods=20).mean()
    return (amt / base.replace(0, np.nan)).rename("attention")


def attention_level(ratio: Optional[float],
                    config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """拥挤度阈值分档（只做提示，不改仓位）。"""
    c = _cfg(config)
    hot = float(c.get("attention_hot", 2.0))
    cold = float(c.get("attention_cold", 0.5))
    if ratio is None or (isinstance(ratio, float) and np.isnan(ratio)):
        return {"attention": None, "level": "unknown", "hint": "缺成交额数据"}
    r = float(ratio)
    if r >= hot:
        return {"attention": r, "level": "hot", "hint": f"拥挤（{r:.1f}×）：短线风险高，见顶概率升"}
    if r <= cold:
        return {"attention": r, "level": "cold", "hint": f"无人问津（{r:.1f}×）：可能有潜伏机会"}
    return {"attention": r, "level": "normal", "hint": f"正常（{r:.1f}×）"}


def format_trend_line(result: Mapping[str, Any]) -> str:
    if not result:
        return "I2: 数据缺失"
    st = result.get("stage")
    lv = result.get("level")
    lv_txt = "n/a" if lv is None else f"{lv:.1%}"
    return (f"I2: {result.get('name', '')} {st}（渗透 {lv_txt}）| "
            f"最多持 {result.get('max_hold_days')} 日 | "
            f"隔夜 {'允许' if result.get('overnight') else '禁止'}")

