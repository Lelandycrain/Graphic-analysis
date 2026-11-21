"""I1 产业景气与供需：商品价格 + 库存 + 持仓 → 行业景气分。

[为什么这样设计]
    短线看行业，最容易犯的错是"用行业指数自己解释自己"（涨了说景气、跌了说衰退）。
    本模块坚持用**行业指数之外**的三个外生读数：
        ① 产品价格（期货主力连续，盘中实时可见）
        ② 库存（交易所仓单/社会库存，周频）
        ③ 持仓量（资金关注度，日频）
    → 三者与行业指数**不同源**，才可能提供增量信息（实测见 docs §10）。

[供需的四个状态（本质）]
    价格↑ + 库存↓ = 紧俏（tight）      → 行业有真业绩，可持股过夜
    价格↑ + 库存↑ = 补库（rebuild）     → 有价无市，做题材不做基本面
    价格↓ + 库存↓ = 去库（destock）     → 底部区域，等价格拐点
    价格↓ + 库存↑ = 过剩（glut）        → 最差组合，只做情绪不碰基本面

[数据可用性（2026-11-21 实测）]
    期货主力连续 futures_main_sina("RB0")                ✅ 698 行（日频）
    库存 futures_inventory_99("螺纹钢")                 ✅ 962~4457 行（周/日频，长历史）
    行业指数 stock_board_industry_index_ths("钢铁")      ✅ 698 行（同花顺，避开东财 push2）
    现货基差 futures_spot_price(...)                    ⏳ 太慢，未接入
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG, PROJECT_ROOT

logger = logging.getLogger(__name__)

LEVELS = ("tight", "rebuild", "destock", "glut", "unknown")

# ⚠️ 实测结论（2024-01~2026-11，5 条产业链 / 3360 组观测，见 docs §10）：
#   IC(mom_20 → 行业指数 T+1~T+5) = +0.031；tight vs glut 差 −0.08%（t=−0.37, p=0.685）
#   → **四象限对未来收益无解释力**，因此 SIGNAL_VALID=False：
#     本模块只做"状态描述/归因"（解释今天为什么涨），**不作为买卖信号、不参与排序打分**。
SIGNAL_VALID = False
CLAIM = "状态描述（实测无预测力，仅作归因与提示）"


LEVEL_TEXT: Dict[str, str] = {
    "tight": "紧俏（价涨库降）：有真业绩，可持股过夜、回调敢买",
    "rebuild": "补库（价涨库增）：有价无市，只做题材、不押基本面",
    "destock": "去库（价跌库降）：底部区域，等价格拐点再动手",
    "glut": "过剩（价跌库增）：最差组合，只做情绪、不碰基本面",
    "unknown": "数据不足：按情绪与板块阶段执行",
}

# 行业 ↔ 商品链条（THS 行业名 / Sina 主力连续 / 99期货库存名）
#   sign=+1：商品价格上行对该行业是利好；-1：成本上行是利空
CHAINS: Dict[str, Dict[str, Any]] = {
    "钢铁": {"ths": "钢铁", "futures": "RB0", "inv99": "螺纹钢", "sign": 1,
             "product": "螺纹钢"},
    "工业金属": {"ths": "工业金属", "futures": "CU0", "inv99": "铜", "sign": 1,
                 "product": "沪铜"},
    "煤炭开采加工": {"ths": "煤炭开采加工", "futures": "JM0", "inv99": "焦煤", "sign": 1,
                     "product": "焦煤"},
    "化学制品": {"ths": "化学制品", "futures": "MA0", "inv99": "甲醇", "sign": 1,
                 "product": "甲醇"},
    "建筑材料": {"ths": "建筑材料", "futures": "FG0", "inv99": "玻璃", "sign": 1,
                 "product": "玻璃"},
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("industry") or {}))


def _cache_dir(config: Optional[Mapping[str, Any]] = None) -> Path:
    c = _cfg(config)
    p = Path(c.get("cache_dir", "data/cache"))
    return p if p.is_absolute() else PROJECT_ROOT / p


def _read_cache(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        df = pd.read_pickle(path)
        return df if isinstance(df, pd.DataFrame) and not df.empty else None
    except Exception as e:  # noqa: BLE001
        logger.debug("缓存读取失败 %s: %s", path, e)
        return None


def fetch_futures_daily(code: str, start: str = "20200101", end: str = "20991231",
                        refresh: bool = False,
                        config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """期货主力连续日线（列：date/close/volume/oi）。缓存到 data/cache/fut_{code}.pkl。"""
    p = _cache_dir(config) / f"fut_{code}.pkl"
    df = None if refresh else _read_cache(p)
    if df is None:
        import akshare as ak

        try:
            raw = ak.futures_main_sina(symbol=code, start_date=start, end_date=end)
        except Exception as e:  # noqa: BLE001
            logger.warning("期货日线获取失败 %s: %s", code, e)
            return pd.DataFrame()
        if raw is None or raw.empty:
            return pd.DataFrame()
        d = pd.DataFrame({
            "date": pd.to_datetime(raw["日期"], errors="coerce"),
            "close": pd.to_numeric(raw["收盘价"], errors="coerce"),
            "volume": pd.to_numeric(raw.get("成交量"), errors="coerce"),
            "oi": pd.to_numeric(raw.get("持仓量"), errors="coerce"),
        }).dropna(subset=["date", "close"])
        df = d.set_index("date").sort_index()
        df = df[~df.index.duplicated(keep="last")]
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            df.to_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.debug("缓存写入失败 %s: %s", p, e)
    return df


def fetch_inventory_99(name: str, refresh: bool = False,
                       config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """99 期货网·库存+价格（长历史，周/日频不一）。缓存 data/cache/inv99_{name}.pkl。"""
    p = _cache_dir(config) / f"inv99_{name}.pkl"
    df = None if refresh else _read_cache(p)
    if df is None:
        import akshare as ak

        try:
            raw = ak.futures_inventory_99(symbol=name)
        except Exception as e:  # noqa: BLE001
            logger.warning("库存获取失败 %s: %s", name, e)
            return pd.DataFrame()
        if raw is None or raw.empty:
            return pd.DataFrame()
        d = pd.DataFrame({
            "date": pd.to_datetime(raw["日期"], errors="coerce"),
            "price": pd.to_numeric(raw.get("收盘价"), errors="coerce"),
            "inv": pd.to_numeric(raw.get("库存"), errors="coerce"),
        }).dropna(subset=["date"])
        df = d.set_index("date").sort_index()
        df = df[~df.index.duplicated(keep="last")]
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            df.to_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.debug("缓存写入失败 %s: %s", p, e)
    return df


def fetch_industry_index(ths_name: str, start: str = "20200101", end: str = "20991231",
                         refresh: bool = False,
                         config: Optional[Mapping[str, Any]] = None) -> pd.Series:
    """同花顺行业指数收盘（避开东财 push2 限流）。"""
    p = _cache_dir(config) / f"ths_ind_{ths_name}.pkl"
    s: Optional[pd.Series] = None
    if not refresh:
        df = _read_cache(p)
        if df is not None:
            s = pd.to_numeric(df["close"], errors="coerce").dropna()
    if s is None:
        import akshare as ak

        try:
            raw = ak.stock_board_industry_index_ths(symbol=ths_name, start_date=start,
                                                    end_date=end)
        except Exception as e:  # noqa: BLE001
            logger.warning("行业指数获取失败 %s: %s", ths_name, e)
            return pd.Series(dtype=float)
        if raw is None or raw.empty:
            return pd.Series(dtype=float)
        d = pd.DataFrame({
            "date": pd.to_datetime(raw["日期"], errors="coerce"),
            "close": pd.to_numeric(raw["收盘价"], errors="coerce"),
            # 同时保存成交额：拥挤度（成交额/250 日均值）依赖它
            "amount": pd.to_numeric(raw.get("成交额"), errors="coerce"),
        }).dropna(subset=["date", "close"]).set_index("date").sort_index()
        d = d[~d.index.duplicated(keep="last")]
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            d.to_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.debug("缓存写入失败 %s: %s", p, e)
        s = d["close"]
    return pd.to_numeric(s, errors="coerce").dropna().sort_index()


def chain_indicators(fut: pd.DataFrame, inv: pd.DataFrame,
                     config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """逐日指标（index 为**期货**交易日）。

    列：price / mom_20 / mom_60 / oi_chg_5d / inv / inv_pct / inv_chg_4w
    无未来函数：所有指标只用当日及以前的数据；库存按"发布日"对齐后 ffill。
    """
    c = _cfg(config)
    mom_short = int(c.get("mom_short", 20))
    mom_long = int(c.get("mom_long", 60))
    inv_window = int(c.get("inv_window", 260))      # 库存分位窗口（周频≈5 年 / 日频≈1 年）
    inv_chg_win = int(c.get("inv_chg_win", 20))

    if fut is None or fut.empty:
        return pd.DataFrame()
    out = pd.DataFrame(index=pd.DatetimeIndex(fut.index))
    px = pd.to_numeric(fut["close"], errors="coerce")
    out["price"] = px
    out["mom_20"] = px.pct_change(mom_short)
    out["mom_60"] = px.pct_change(mom_long)
    if "oi" in fut.columns:
        oi = pd.to_numeric(fut["oi"], errors="coerce")
        out["oi_chg_5d"] = oi.pct_change(5)

    if inv is not None and not inv.empty and "inv" in inv.columns:
        s = pd.to_numeric(inv["inv"], errors="coerce").dropna().sort_index()
        if len(s):
            # 对齐到期货交易日（库存按日/周频发布，用 ffill 表示"最近一次已知库存"）
            s = s.reindex(s.index.union(out.index)).sort_index().ffill().reindex(out.index)
            out["inv"] = s
            out["inv_pct"] = s.rolling(inv_window, min_periods=20).apply(
                lambda w: float((w <= w[-1]).mean()), raw=True)
            out["inv_chg_4w"] = s.pct_change(inv_chg_win)
    return out


def chain_score(ind: pd.Series, sign: int = 1,
                config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """单日 → 四象限 + 0~100 分。

    打分（三项，等权）：
        价格动量：mom_20 > 0 记 +1，> +5% 记 +2（sign=+1 时）；sign=-1 取反
        库存分位：inv_pct < 0.3 记 +2（紧俏），< 0.5 记 +1；> 0.8 记 -1
        库存变化：inv_chg_4w < 0 记 +1（去库）
    """
    c = _cfg(config)
    mom_thr = float(c.get("mom_thr", 0.05))
    inv_low = float(c.get("inv_low", 0.30))
    inv_mid = float(c.get("inv_mid", 0.50))
    inv_high = float(c.get("inv_high", 0.80))

    def g(k: str) -> Optional[float]:
        v = ind.get(k) if hasattr(ind, "get") else None
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return None
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return None if np.isnan(v) else v

    mom = g("mom_20")
    inv_pct = g("inv_pct")
    inv_chg = g("inv_chg_4w")
    if mom is None and inv_pct is None:
        return {"level": "unknown", "score": None, "price_up": None, "inv_low": None,
                "sign": sign, "reasons": ["缺价格与库存数据"]}

    pts = 0
    reasons: List[str] = []
    if mom is not None:
        m = mom * sign
        if m >= mom_thr:
            pts += 2
            reasons.append(f"价格动量 {mom:+.1%}（强）")
        elif m > 0:
            pts += 1
            reasons.append(f"价格动量 {mom:+.1%}")
        else:
            reasons.append(f"价格动量 {mom:+.1%}（弱）")
    if inv_pct is not None:
        if inv_pct <= inv_low:
            pts += 2
            reasons.append(f"库存分位 {inv_pct:.0%}（低位）")
        elif inv_pct <= inv_mid:
            pts += 1
            reasons.append(f"库存分位 {inv_pct:.0%}")
        elif inv_pct >= inv_high:
            pts -= 1
            reasons.append(f"库存分位 {inv_pct:.0%}（高位）")
    if inv_chg is not None and inv_chg < 0:
        pts += 1
        reasons.append(f"库存 4 周 {inv_chg:+.1%}（去库）")
    elif inv_chg is not None:
        reasons.append(f"库存 4 周 {inv_chg:+.1%}（累库）")

    price_up = None if mom is None else bool(mom * sign > 0)
    inv_low = None if inv_pct is None else bool(inv_pct <= inv_mid)
    if price_up is None or inv_low is None:
        level = "unknown"
    elif price_up and inv_low:
        level = "tight"
    elif price_up and not inv_low:
        level = "rebuild"
    elif (not price_up) and inv_low:
        level = "destock"
    else:
        level = "glut"
    score = int(np.clip(round(pts / 5.0 * 100), 0, 100))
    return {"level": level, "score": score, "price_up": price_up, "inv_low": inv_low,
            "sign": sign, "reasons": reasons, "mom_20": mom, "inv_pct": inv_pct,
            "inv_chg_4w": inv_chg}


PLAYBOOK: Dict[str, Dict[str, Any]] = {
    # 全部为"提示"，不是信号（SIGNAL_VALID=False）
    "tight": {"bias": 1, "overnight": "可持股过夜", "actions": ["回调敢买", "可做龙头"]},
    "rebuild": {"bias": 0, "overnight": "日内为主", "actions": ["只做题材", "不押基本面"]},
    "destock": {"bias": 0, "overnight": "可尝试", "actions": ["等价格拐点", "轻仓试错"]},
    "glut": {"bias": -1, "overnight": "不留", "actions": ["不碰基本面", "只做情绪脉冲"]},
    "unknown": {"bias": 0, "overnight": "按常规", "actions": ["数据不足，按板块阶段执行"]},
}


def chain_playbook(result: Mapping[str, Any]) -> Dict[str, Any]:
    """四象限 → 动作。**不产生仓位乘数、不产生排序权重**（`SIGNAL_VALID=False`）。"""
    plan = dict(PLAYBOOK.get(str(result.get("level", "unknown")), PLAYBOOK["unknown"]))
    plan.update({"level": result.get("level"), "score": result.get("score"),
                 "reasons": list(result.get("reasons") or []), "cap_mult": 1.0,
                 "claim": CLAIM, "signal_valid": SIGNAL_VALID})
    return plan


def industry_snapshot(names: Optional[List[str]] = None,
                      config: Optional[Mapping[str, Any]] = None,
                      refresh: bool = False) -> pd.DataFrame:
    """批量取数 → 每个行业一行（level/score/动量/库存分位/动作）。"""
    keys = names or list((_cfg(config).get("chains") or CHAINS.keys()))
    rows = []
    for name in keys:
        meta = CHAINS.get(name)
        if meta is None:
            continue
        try:
            fut = fetch_futures_daily(meta["futures"], refresh=refresh, config=config)
            inv = fetch_inventory_99(meta["inv99"], refresh=refresh, config=config)
        except Exception as e:  # noqa: BLE001
            logger.warning("I1 取数失败 %s: %s", name, e)
            continue
        ind = chain_indicators(fut, inv, config=config)
        if ind is None or ind.empty:
            rows.append({"industry": name, "level": "unknown", "score": None,
                         "product": meta.get("product"), "as_of": None})
            continue
        scored = chain_score(ind.iloc[-1], sign=int(meta.get("sign", 1)), config=config)
        plan = chain_playbook(scored)
        rows.append({
            "industry": name, "product": meta.get("product"),
            "futures": meta.get("futures"),
            "as_of": str(ind.index[-1])[:10],
            "price": float(ind["price"].iloc[-1]),
            "mom_20": scored.get("mom_20"), "inv_pct": scored.get("inv_pct"),
            "inv_chg_4w": scored.get("inv_chg_4w"),
            "level": scored.get("level"), "score": scored.get("score"),
            "bias": plan.get("bias"), "overnight": plan.get("overnight"),
            "actions": "；".join(plan.get("actions") or []),
            "claim": CLAIM,
        })
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows)
    # 注意：score 仅用于"归因展示"排序，不作为选股权重（SIGNAL_VALID=False）
    return out.sort_values("score", ascending=False, na_position="last").reset_index(drop=True)


def format_industry_line(snap: pd.DataFrame, top: int = 3) -> str:
    """日报一行（按分数排序，取前 top 个 + 最差 1 个）。"""
    if snap is None or snap.empty:
        return "I1: 数据缺失"
    parts = []
    for _, r in snap.head(top).iterrows():
        sc = "n/a" if pd.isna(r.get("score")) else f"{int(r['score'])}"
        parts.append(f"{r['industry']}({r['level']} {sc})")
    worst = snap.tail(1).iloc[0]
    if len(snap) > top:
        sc = "n/a" if pd.isna(worst.get("score")) else f"{int(worst['score'])}"
        parts.append(f"最弱 {worst['industry']}({worst['level']} {sc})")
    return "I1: " + " | ".join(parts)



