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
from typing import Any, Dict, List, Mapping, Optional, Sequence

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


def load_nev_history(path: Optional[str | Path] = None,
                     config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """手工层：年度渗透率（乘联会/中汽协公开年报，**手工录入，±2pct 误差**）。"""
    p = Path(path) if path else (_cfg(config).get("nev_history_path")
                                 or "data/macro/nev_penetration_history.csv")
    p = Path(p) if Path(p).is_absolute() else PROJECT_ROOT / p
    if not Path(p).exists():
        return pd.DataFrame(columns=["month", "nev", "source"])
    try:
        d = pd.read_csv(p)
        d.columns = [str(c).strip().lower() for c in d.columns]
        if "month" not in d.columns:
            return pd.DataFrame(columns=["month", "nev", "source"])
        m = d["month"].astype(str).str.slice(0, 7)
        d["month"] = pd.to_datetime(m, format="%Y-%m", errors="coerce")
        col = "nev_pct" if "nev_pct" in d.columns else ("nev" if "nev" in d.columns else None)
        if col is None:
            return pd.DataFrame(columns=["month", "nev", "source"])
        d["nev"] = pd.to_numeric(d[col], errors="coerce")
        if "source" not in d.columns:
            d["source"] = "manual"
        return (d.dropna(subset=["month", "nev"])[["month", "nev", "source"]]
                 .sort_values("month").reset_index(drop=True))
    except Exception as e:  # noqa: BLE001
        logger.warning("渗透率历史读取失败 %s: %s", p, e)
        return pd.DataFrame(columns=["month", "nev", "source"])


def merged_penetration(config: Optional[Mapping[str, Any]] = None,
                       refresh: bool = False) -> pd.DataFrame:
    """接口月度值（最近 12 个月）∪ 手工年度值，月度插值补全。

    返回列：month / nev / source(api|manual|interp)
    规则：**接口值永远优先**（覆盖同月的年度估算），手工值仅用于补历史。
    """
    api = fetch_nev_penetration(refresh=refresh, config=config)
    man = load_nev_history(config=config)
    frames = []
    if man is not None and not man.empty:
        frames.append(man[["month", "nev"]].assign(source="manual"))
    if api is not None and not api.empty:
        frames.append(api[["month", "nev"]].assign(source="api"))
    if not frames:
        return pd.DataFrame(columns=["month", "nev", "source"])
    allv = pd.concat(frames, ignore_index=True)
    allv["prio"] = (allv["source"] == "api").astype(int)
    allv = (allv.sort_values(["month", "prio"])
                .drop_duplicates(subset=["month"], keep="last")
                .drop(columns=["prio"])
                .sort_values("month"))
    base = allv.set_index("month")[["nev", "source"]]
    full = pd.date_range(base.index.min(), base.index.max(), freq="MS")
    base = base.reindex(full)
    vals = pd.to_numeric(base["nev"], errors="coerce").interpolate(
        method="time", limit_area="inside")
    src = base["source"].astype(object).fillna("interp")
    out = pd.DataFrame({"month": full, "nev": vals, "source": src})
    return out.dropna(subset=["nev"]).reset_index(drop=True)



def nev_stage(config: Optional[Mapping[str, Any]] = None,
              refresh: bool = False, use_history: bool = True) -> Dict[str, Any]:
    """新能源车当前阶段（真渗透率 + 斜率 + 加速度）。"""
    if use_history:
        df = merged_penetration(config=config, refresh=refresh)
        if df.empty:
            df = fetch_nev_penetration(refresh=refresh, config=config)
        if not df.empty and "source" not in df.columns:
            df["source"] = "api"
    else:
        df = fetch_nev_penetration(refresh=refresh, config=config)
    if df is None or df.empty:
        return {**penetration_stage(None, config=config), "name": "新能源车",
                "as_of": None}
    lv = float(df["nev"].iloc[-1])
    slope = None
    accel = None
    if len(df) >= 2:
        slope = float(df["nev"].iloc[-1] - df["nev"].iloc[-2]) / 100.0
    if len(df) >= 3:
        d1 = df["nev"].diff().iloc[-1]
        d0 = df["nev"].diff().iloc[-2]
        accel = float(d1 - d0) / 100.0
    out = penetration_stage(lv, slope, accel, config=config)
    out.update({"name": "新能源车", "as_of": str(df["month"].iloc[-1])[:7],
                "source": str(df["source"].iloc[-1]) if "source" in df.columns else "api"})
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
    """拥挤度阈值分档（只做提示，不改仓位）。**文案与阈值敏感性实测一致**。

    实测（4 行业 × 1887 日，2019-01~2026-11，见 docs §10.9）：
        hot 阈值 1.3/1.5/1.8/2.0/2.2/2.5/3.0 的 gap =
        +0.55% / +0.54% / +0.20% / **−0.04%** / −0.46% / −0.53% / −1.55%
        -> **2.0× 恰为无效点**；2.2~3.0 单调变差；1.3~1.5 反而"放量上涨"
        cold 侧不稳健（0.4/0.5/0.6 均不显著）-> 不给方向
    """
    c = _cfg(config)
    hot = float(c.get("attention_hot", 2.5))
    cold = float(c.get("attention_cold", 0.5))
    if ratio is None or (isinstance(ratio, float) and np.isnan(ratio)):
        return {"attention": None, "level": "unknown", "hint": "缺成交额数据"}
    r = float(ratio)
    if r >= hot:
        return {"attention": r, "level": "hot",
                "hint": f"拥挤（{r:.1f}×）：2.2~3.0× 区间 5 日收益单调变差"
                        f"（3.0× 时 −1.55%，p=0.002）→ **禁止追高**"}
    if r <= cold:
        return {"attention": r, "level": "cold",
                "hint": f"冷清（{r:.1f}×）：**无稳定证据**（不同样本期方向不一致），"
                        f"不构成买卖理由"}
    return {"attention": r, "level": "normal",
            "hint": f"正常（{r:.1f}×）：1.3~1.5× 为「放量上行」区间，可正常参与"}


def format_trend_line(result: Mapping[str, Any]) -> str:
    if not result:
        return "I2: 数据缺失"
    st = result.get("stage")
    lv = result.get("level")
    lv_txt = "n/a" if lv is None else f"{lv:.1%}"
    src = result.get("source")
    src_txt = "" if not src else f"·{src}"
    return (f"I2: {result.get('name', '')} {st}（渗透 {lv_txt}{src_txt}）| "
            f"最多持 {result.get('max_hold_days')} 日 | "
            f"隔夜 {'允许' if result.get('overnight') else '禁止'}")


# ---------------------------------------------------------------------------
# ETF 份额（拥挤度的**正交代理**：份额=持有量/长期配置，成交额=换手热度）
# ---------------------------------------------------------------------------
def fetch_etf_share_history(codes: Sequence[str], months: int = 24,
                            config: Optional[Mapping[str, Any]] = None,
                            refresh: bool = False) -> pd.DataFrame:
    """上交所 ETF 份额历史（`fund_etf_scale_sse`，按日期可取历史）。

    codes: 6 位代码（510/511/512/513/515/516/517/588 开头，**深市 159xxx 不支持**）
    返回：index=日期, columns=code（单位：份）
    采样：每月**最后一个交易日**（用交易日历），避免非交易日报错。
    """
    from src.factors.calendar_m5 import load_trade_dates

    p = _cache_dir(config) / "etf_share_sse.pkl"
    if not refresh and p.exists():
        try:
            cached = pd.read_pickle(p)
            if isinstance(cached, pd.DataFrame) and not cached.empty:
                cols = [c for c in codes if c in cached.columns]
                if cols:
                    return cached[cols]
        except Exception as e:  # noqa: BLE001
            logger.debug("ETF 份额缓存读取失败: %s", e)

    import akshare as ak

    try:
        cal = load_trade_dates(config=config)
    except Exception:  # noqa: BLE001
        cal = pd.DatetimeIndex([])
    end = pd.Timestamp.today().normalize()
    if len(cal):
        end = min(end, pd.Timestamp(cal.max()))
    start = end - pd.DateOffset(months=months)
    # 每月最后一个交易日
    if len(cal):
        sub = cal[(cal >= start) & (cal <= end)]
        if len(sub) == 0:
            return pd.DataFrame()
        s = pd.Series(sub, index=sub)
        days = s.groupby([sub.year, sub.month]).max().tolist()
    else:
        days = [d for d in pd.date_range(start, end, freq="B")]

    frames = {}
    for d in days:
        ds = d.strftime("%Y%m%d")
        try:
            df = ak.fund_etf_scale_sse(date=ds)
        except Exception as e:  # noqa: BLE001
            logger.debug("ETF 份额 %s 获取失败: %s", ds, e)
            continue
        if df is None or df.empty or "基金代码" not in df.columns:
            continue
        df = df.copy()
        df["基金代码"] = df["基金代码"].astype(str).str.zfill(6)
        share = pd.to_numeric(df["基金份额"], errors="coerce")
        frames[d] = pd.Series(share.to_numpy(), index=df["基金代码"].to_numpy())
    if not frames:
        return pd.DataFrame()
    out = pd.DataFrame(frames).T.sort_index()
    out = out.loc[:, [c for c in codes if c in out.columns]]
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        out.to_pickle(p)
    except Exception as e:  # noqa: BLE001
        logger.debug("ETF 份额缓存写入失败: %s", e)
    return out


def share_growth(share: pd.Series, window: int = 1) -> pd.Series:
    """份额增长率（window 期为间隔）。份额上升 = 真资金申购（长期配置）。"""
    s = pd.to_numeric(share, errors="coerce")
    return s.pct_change(window)


