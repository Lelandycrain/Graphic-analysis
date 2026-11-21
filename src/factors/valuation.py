"""I3 估值与拥挤度：市场级估值分位 + 杠杆拥挤度。

[与 I2 的分工（关键，避免重复计权）]
    I2 的"拥挤度" = **成交额 / 250 日均值**（换手热度，8 行业 × 1887 日已实测）
    I3 的"拥挤度" = **融资余额**（杠杆持仓意愿），机制不同：
        成交额热 = 今天很多人买卖
        融资余额高 = 很多人**借钱**持有（隔夜敞口 + 强制平仓风险）
    两者必须做正交性检验（见 docs §10），不可默认叠加。

[数据现实（2026-11-21 实测）]
    ✅ 全 A 估值：stock_a_ttm_lyr / stock_a_all_pb（乐咕，**月频 2005-01~2026-11，263 点**）
       注意：其自带的分位列**全为 NaN**，必须自己算
    ✅ 融资余额：macro_china_market_margin_sh（日频 2010-03~2026-11，4027 行）
    ❌ 行业级估值：stock_industry_pe_ratio_cninfo（巨潮）返回空 -> 接口失效
    ❌ 指数级估值历史：stock_zh_index_value_csindex 只有**最近 20 个交易日**
    -> 行业级估值缺席，本层只做**市场级 + 杠杆**，并在文档中明确标注

[五档定义]
    分位 <10% 极低 / <30% 低 / 30~70% 中 / <90% 高 / ≥90% 极高
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG, PROJECT_ROOT

logger = logging.getLogger(__name__)

LEVELS = ("very_low", "low", "mid", "high", "very_high", "unknown")

LEVEL_TEXT: Dict[str, str] = {
    "very_low": "极低估值（<10% 分位）：下跌空间小，可提高持股周期",
    "low": "低估值（10%~30%）：赔率占优，但不是短线买点",
    "mid": "中性估值（30%~70%）：估值无信息，按情绪与板块执行",
    "high": "高估值（70%~90%）：赔率变差，减少隔夜",
    "very_high": "极高估值（≥90%）：**赔率最差 + 拥挤**，禁止追高、缩短持有期",
    "unknown": "数据不足：按情绪与板块执行",
}

# 各档的动作（**不产生仓位乘数**，只改持有期/隔夜/是否追高）
PLAYBOOK: Dict[str, Dict[str, Any]] = {
    "very_low": {"max_hold_days": 10, "overnight": True, "chase": True,
                 "actions": ["可提高持股周期", "回调敢买"]},
    "low": {"max_hold_days": 5, "overnight": True, "chase": True,
            "actions": ["正常参与"]},
    "mid": {"max_hold_days": 5, "overnight": True, "chase": True,
            "actions": ["估值无信息，按情绪执行"]},
    "high": {"max_hold_days": 3, "overnight": False, "chase": False,
             "actions": ["减少隔夜", "不追高"]},
    "very_high": {"max_hold_days": 2, "overnight": False, "chase": False,
                  "actions": ["禁止追高", "缩短持有期", "优先了结"]},
    "unknown": {"max_hold_days": 3, "overnight": False, "chase": False,
                "actions": ["保守处理"]},
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("valuation") or {}))


def _cache_dir(config: Optional[Mapping[str, Any]] = None) -> Path:
    c = _cfg(config)
    p = Path(c.get("cache_dir", "data/cache"))
    return p if p.is_absolute() else PROJECT_ROOT / p


def _read(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        d = pd.read_pickle(path)
        return d if isinstance(d, pd.DataFrame) and not d.empty else None
    except Exception as e:  # noqa: BLE001
        logger.debug("缓存读取失败 %s: %s", path, e)
        return None


def fetch_market_valuation(refresh: bool = False,
                           config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """全 A 估值（月频）。返回 index=日期，列 pe_ttm / pe_lyr / pb（均取中位数）。

    **自带分位列全为 NaN，本模块自己算分位**（见 `rolling_percentile`）。
    """
    p = _cache_dir(config) / "market_valuation.pkl"
    d = None if refresh else _read(p)
    if d is None:
        import akshare as ak

        frames = {}
        for name, fn in (("pe", ak.stock_a_ttm_lyr), ("pb", ak.stock_a_all_pb)):
            try:
                raw = fn()
            except Exception as e:  # noqa: BLE001
                logger.warning("全A估值获取失败 %s: %s", name, e)
                continue
            if raw is None or raw.empty:
                continue
            r = raw.copy()
            r["date"] = pd.to_datetime(r["date"], errors="coerce")
            if name == "pe":
                col = "middlePETTM" if "middlePETTM" in r.columns else r.columns[1]
                s = pd.to_numeric(r[col], errors="coerce")
            else:
                col = "middlePB" if "middlePB" in r.columns else r.columns[1]
                s = pd.to_numeric(r[col], errors="coerce")
            frames[name] = pd.Series(s.to_numpy(), index=pd.DatetimeIndex(r["date"]))
        if not frames:
            return pd.DataFrame()
        d = pd.concat(frames, axis=1).sort_index()
        d = d[~d.index.duplicated(keep="last")]
        d = d.rename(columns={"pe": "pe_ttm", "pb": "pb"})
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            d.to_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.debug("缓存写入失败 %s: %s", p, e)
    return d


def rolling_percentile(series: pd.Series, window: int = 60) -> pd.Series:
    """**滚动**历史分位（0~1），只用当前及以前的数据（无未来函数）。

    window=60 表示"过去 60 期（月频=5 年）内的分位"。
    """
    s = pd.to_numeric(series, errors="coerce")
    mp = min(int(window), max(3, int(window) // 3))
    return s.rolling(window, min_periods=mp).apply(
        lambda w: float((w <= w[-1]).mean()), raw=True)


def valuation_level(pct: Optional[float],
                    config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """分位 -> 五档 + 动作（不改总仓位）。"""
    c = _cfg(config)
    b1 = float(c.get("very_low", 0.10))
    b2 = float(c.get("low", 0.30))
    b3 = float(c.get("high", 0.70))
    b4 = float(c.get("very_high", 0.90))
    if pct is None or (isinstance(pct, float) and np.isnan(pct)):
        lv = "unknown"
    else:
        v = float(pct)
        lv = ("very_low" if v < b1 else "low" if v < b2 else
              "mid" if v < b3 else "high" if v < b4 else "very_high")
    plan = dict(PLAYBOOK[lv])
    return {"level": lv, "percentile": None if pct is None else round(float(pct), 4),
            "text": LEVEL_TEXT[lv], "cap_mult": 1.0, **plan}


def fetch_margin_balance(refresh: bool = False,
                         config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """融资融券余额（沪+深，日频 2010 起）。返回 index=日期，列 balance/buy_amount。

    **杠杆拥挤度**：与 I2 的"成交额拥挤度"机制不同（借钱持有 vs 当日换手）。
    """
    p = _cache_dir(config) / "margin_balance.pkl"
    d = None if refresh else _read(p)
    if d is None:
        import akshare as ak

        frames = {}
        for name, fn in (("sh", ak.macro_china_market_margin_sh),
                         ("sz", ak.macro_china_market_margin_sz)):
            try:
                raw = fn()
            except Exception as e:  # noqa: BLE001
                logger.warning("融资余额获取失败 %s: %s", name, e)
                continue
            if raw is None or raw.empty or "融资余额" not in raw.columns:
                continue
            r = raw.copy()
            dcol = "日期" if "日期" in r.columns else r.columns[0]
            idx = pd.DatetimeIndex(pd.to_datetime(r[dcol], errors="coerce"))
            frames[f"{name}_bal"] = pd.Series(
                pd.to_numeric(r["融资余额"], errors="coerce").to_numpy(), index=idx)
            if "融资买入额" in r.columns:
                frames[f"{name}_buy"] = pd.Series(
                    pd.to_numeric(r["融资买入额"], errors="coerce").to_numpy(), index=idx)
        if not frames:
            return pd.DataFrame()
        d = pd.concat(frames, axis=1).sort_index()
        d = d[~d.index.duplicated(keep="last")]
        bal_cols = [c for c in d.columns if c.endswith("_bal")]
        buy_cols = [c for c in d.columns if c.endswith("_buy")]
        out = pd.DataFrame(index=d.index)
        if bal_cols:
            out["balance"] = d[bal_cols].sum(axis=1, min_count=1)
        if buy_cols:
            out["buy_amount"] = d[buy_cols].sum(axis=1, min_count=1)
        d = out.dropna(subset=["balance"])
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            d.to_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.debug("缓存写入失败 %s: %s", p, e)
    return d


def margin_heat(panel: pd.DataFrame, window: int = 250,
                growth_win: int = 20) -> pd.DataFrame:
    """杠杆拥挤度：融资余额的**滚动分位** + **20 日增速**。

    两项都比"绝对余额"更有意义（余额随市值增长自然抬升）。
    """
    if panel is None or panel.empty or "balance" not in panel.columns:
        return pd.DataFrame()
    bal = pd.to_numeric(panel["balance"], errors="coerce").dropna()
    out = pd.DataFrame(index=bal.index)
    out["balance"] = bal
    out["pct"] = rolling_percentile(bal, window)
    out["growth"] = bal.pct_change(growth_win)
    return out


def margin_level(pct: Optional[float], growth: Optional[float] = None,
                 config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """杠杆拥挤度分档（与估值分开命名，避免混淆）。"""
    base = valuation_level(pct, config=config)
    g = None if growth is None or (isinstance(growth, float) and np.isnan(growth)) else float(growth)
    hints = []
    if g is not None and g > 0.15:
        hints.append(f"融资余额 20 日 {g:+.1%}（快速加杠杆）")
    elif g is not None and g < -0.10:
        hints.append(f"融资余额 20 日 {g:+.1%}（去杠杆）")
    return {**base, "growth": g, "hints": hints}


def valuation_snapshot(panel: Optional[pd.DataFrame] = None,
                       margin: Optional[pd.DataFrame] = None,
                       config: Optional[Mapping[str, Any]] = None,
                       window: int = 60) -> Dict[str, Any]:
    """市场级快照：PE/PB 分位 + 杠杆拥挤度（**行业级估值不可得，已在文档标注**）。"""
    if panel is None:
        try:
            panel = fetch_market_valuation(config=config)
        except Exception as e:  # noqa: BLE001
            logger.warning("I3 估值取数失败: %s", e)
            panel = pd.DataFrame()
    out: Dict[str, Any] = {"as_of": None, "pe": None, "pe_pct": None,
                           "pb": None, "pb_pct": None, "level": "unknown",
                           "margin_pct": None, "margin_growth": None}
    if panel is not None and not panel.empty and "pe_ttm" in panel.columns:
        s = pd.to_numeric(panel["pe_ttm"], errors="coerce").dropna()
        if len(s):
            pct = rolling_percentile(s, window)
            out.update({"pe": round(float(s.iloc[-1]), 2),
                        "pe_pct": None if pd.isna(pct.iloc[-1]) else round(float(pct.iloc[-1]), 4),
                        "as_of": str(s.index[-1])[:10]})
            out.update(valuation_level(out["pe_pct"], config=config))
    if panel is not None and not panel.empty and "pb" in panel.columns:
        s = pd.to_numeric(panel["pb"], errors="coerce").dropna()
        if len(s):
            pct = rolling_percentile(s, window)
            out.update({"pb": round(float(s.iloc[-1]), 2),
                        "pb_pct": None if pd.isna(pct.iloc[-1]) else round(float(pct.iloc[-1]), 4)})
    if margin is None:
        try:
            margin = fetch_margin_balance(config=config)
        except Exception as e:  # noqa: BLE001
            logger.warning("I3 融资余额取数失败: %s", e)
            margin = pd.DataFrame()
    if margin is not None and not margin.empty:
        h = margin_heat(margin)
        if not h.empty:
            mp = h["pct"].iloc[-1]
            mg = h["growth"].iloc[-1]
            out["margin_pct"] = None if pd.isna(mp) else round(float(mp), 4)
            out["margin_growth"] = None if pd.isna(mg) else round(float(mg), 4)
    return out


def format_valuation_line(snap: Mapping[str, Any]) -> str:
    if not snap:
        return "I3: 数据缺失"

    def f(v, fmt="{:.2f}"):
        return "n/a" if v is None else fmt.format(v)

    def p(v):
        return "n/a" if v is None else f"{v:.0%}"

    growth = snap.get("margin_growth")
    g_txt = "n/a" if growth is None else f"{growth:+.1%}"
    return (f"I3: {snap.get('level')}（PE {f(snap.get('pe'))} 分位 {p(snap.get('pe_pct'))} / "
            f"PB {f(snap.get('pb'))} 分位 {p(snap.get('pb_pct'))}）| "
            f"杠杆分位 {p(snap.get('margin_pct'))} 增速 {g_txt}")



