"""I6 增量资金：谁在买、买了多少（资金的"来源"与"速度"，不是价格）。

[为什么必须先去重 —— 否则同一笔钱被算两次]
    I3 的"拥挤度" = **融资余额存量分位**（外面借了多少钱、有多拥挤）
    I6 的"增量资金" = **净流入的方向与速度**（还在往里进吗）
    两融已在 I3 落地并实证（分位有效 p=0.002 / 增速无效 p=0.29），
    因此 I6 **不再做两融**，只在其文档里指回 I3。

    I2 的 ETF 份额 = **板块 ETF**（行业内轮动，5 只行业 ETF）
    I6 的 ETF 份额 = **宽基 ETF**（市场级被动增量，沪深300/中证500/上证50/中证1000）
    机制不同（行业轮动 vs 全市场配置），但仍需相关性检验（见 docs §10.4）。

[数据现实（2026-11-21 实测，必须如实告知）]
    ✅ 北向：stock_hsgt_hist_em（沪股通 2014-11-17~2026-11-20，2794 行）
       ❌ **2024-08-19 起取消日度净买入披露** -> 之后全 NaN，**实盘不可用，只能历史研究**
       ❌ stock_hsgt_fund_flow_summary_em 对北向返回 **0.0（假零）**：
          直接相减会得出"今日北向零流入"的假信号，必须显式识别并剔除
    ✅ 新发偏股基金：fund_new_found_em（7240 只，成立日 2022-10~2026-11，
       募集份额单位=亿份；基金类型含"股票型/混合型-偏股/指数型-股票"）
    ✅ 宽基 ETF 份额：fund_etf_scale_sse(date=)（上交所，927 只/日，可回溯任意交易日）
    ❌ 产业资本增减持：stock_ggcg_em 本机 >90s 未返回（超时，未接入）

[四档定义（只改持有期/隔夜/接力意愿，**不产生仓位乘数**）]
    inflow  净流入（资金在进）   -> 可接力、可隔夜
    neutral 中性                 -> 按情绪与板块执行
    outflow 净流出（资金在撤）   -> 不接力、缩短隔夜
    unknown 数据缺失             -> 保守（不因"没数据"而加仓）
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from src.config import CONFIG, PROJECT_ROOT
from src.factors.valuation import rolling_percentile

logger = logging.getLogger(__name__)

LEVELS = ("inflow", "neutral", "outflow", "unknown")

LEVEL_TEXT: Dict[str, str] = {
    "inflow": "增量资金在进（净申购/净买入）：可接力、可适度隔夜",
    "neutral": "增量资金中性：按情绪与板块阶段执行",
    "outflow": "增量资金在撤（净赎回/净卖出）：不接力、缩短隔夜",
    "unknown": "增量资金数据缺失：保守处理，**不得因缺数据而加仓**",
}

# 各档动作（**cap_mult 恒 1.0**：I6 只有 2~4 年样本，不构成砍仓位的证据）
PLAYBOOK: Dict[str, Dict[str, Any]] = {
    "inflow": {"max_hold_days": 5, "overnight": True, "relay": True,
               "actions": ["可做接力", "可适度隔夜"]},
    "neutral": {"max_hold_days": 3, "overnight": True, "relay": True,
                "actions": ["按情绪与板块执行"]},
    "outflow": {"max_hold_days": 2, "overnight": False, "relay": False,
                "actions": ["不做接力", "不留隔夜", "优先了结"]},
    "unknown": {"max_hold_days": 3, "overnight": False, "relay": False,
                "actions": ["保守处理", "不加仓"]},
}

# 宽基 ETF（上交所；深市 159xxx 不在 fund_etf_scale_sse 覆盖范围）
BROAD_ETF: Dict[str, str] = {
    "510300": "沪深300ETF",
    "510500": "中证500ETF",
    "510050": "上证50ETF",
    "512100": "中证1000ETF",
}

# 偏股口径（严格：股票型 + 偏股混合 + 股票指数）
EQUITY_FUND_TYPES: Sequence[str] = ("股票型", "混合型-偏股", "指数型-股票")


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("capital_flow") or {}))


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


# ---------------------------------------------------------------------------
# 1) 北向（历史可用，**2024-08-19 起停止披露**）
# ---------------------------------------------------------------------------
def fetch_northbound(refresh: bool = False,
                     config: Optional[Mapping[str, Any]] = None,
                     symbols: Sequence[str] = ("沪股通", "深股通")) -> pd.DataFrame:
    """北向净买入（沪股通 + 深股通，日频，亿元）。index=日期，列 net_buy。

    **按 symbol 分别落盘**（`northbound_沪股通.pkl` / `northbound_深股通.pkl`）：
    东财接口偶发挂起，分文件缓存可保住已取到的部分，也让重跑不必重抓。
    **只保留有数值的行**（2024-08-19 之后接口返回 NaN）。
    """
    cdir = _cache_dir(config)
    frames: Dict[str, pd.Series] = {}
    for sym in symbols:
        p = cdir / f"northbound_{sym}.pkl"
        d = None if refresh else _read(p)
        if d is None:
            import akshare as ak

            try:
                raw = ak.stock_hsgt_hist_em(symbol=sym)
            except Exception as e:  # noqa: BLE001
                logger.warning("北向获取失败 %s: %s", sym, e)
                continue
            if raw is None or raw.empty or "当日成交净买额" not in raw.columns:
                continue
            r = raw.copy()
            dcol = "日期" if "日期" in r.columns else r.columns[0]
            idx = pd.DatetimeIndex(pd.to_datetime(r[dcol], errors="coerce"))
            s = pd.Series(pd.to_numeric(r["当日成交净买额"], errors="coerce").to_numpy(), index=idx)
            s = s[~s.index.isna()]
            d = s.to_frame("net_buy").sort_index()
            d = d[~d.index.duplicated(keep="last")]
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                d.to_pickle(p)
            except Exception as e:  # noqa: BLE001
                logger.debug("缓存写入失败 %s: %s", p, e)
        if d is not None and not d.empty:
            col = "net_buy" if "net_buy" in d.columns else d.columns[0]
            frames[sym] = pd.to_numeric(d[col], errors="coerce")

    if not frames:
        return pd.DataFrame()
    wide = pd.concat(frames, axis=1).sort_index()
    wide = wide[~wide.index.duplicated(keep="last")]
    out = pd.DataFrame(index=wide.index)
    out["net_buy"] = wide.sum(axis=1, min_count=1)
    out = out.dropna(subset=["net_buy"])
    out.attrs["symbols"] = list(frames.keys())
    if not out.empty:
        out.attrs["last_date"] = out.index.max()
    return out


def northbound_flow(panel: pd.DataFrame, window: int = 20,
                    pct_window: int = 250) -> pd.DataFrame:
    """北向 20 日累计净买入 + 其滚动分位（无未来函数：rolling 只用过去）。"""
    if panel is None or panel.empty or "net_buy" not in panel.columns:
        return pd.DataFrame()
    s = pd.to_numeric(panel["net_buy"], errors="coerce").dropna()
    if s.empty:
        return pd.DataFrame()
    out = pd.DataFrame(index=s.index)
    out["net"] = s
    out["cum"] = s.rolling(window, min_periods=max(3, window // 2)).sum()
    out["pct"] = rolling_percentile(out["cum"].dropna(), pct_window).reindex(out.index)
    return out


# ---------------------------------------------------------------------------
# 2) 新发偏股基金（月度，2022-10 起）
# ---------------------------------------------------------------------------
def fetch_fund_issuance(refresh: bool = False,
                        config: Optional[Mapping[str, Any]] = None) -> pd.Series:
    """新发偏股基金月度成立规模（亿份）。index=月末日期。

    口径：只算 `EQUITY_FUND_TYPES`（股票型/混合型-偏股/指数型-股票），
    按**成立日期**归月（成立日才是资金真正到账/建仓的时点）。
    """
    p = _cache_dir(config) / "fund_issuance.pkl"
    d = None if refresh else _read(p)
    if d is None:
        import akshare as ak

        try:
            raw = ak.fund_new_found_em()
        except Exception as e:  # noqa: BLE001
            logger.warning("新发基金获取失败: %s", e)
            return pd.Series(dtype=float)
        if raw is None or raw.empty or "成立日期" not in raw.columns:
            return pd.Series(dtype=float)
        r = raw.copy()
        r["成立日期"] = pd.to_datetime(r["成立日期"], errors="coerce")
        r["募集份额"] = pd.to_numeric(r.get("募集份额"), errors="coerce")
        if "基金类型" in r.columns:
            keep = r["基金类型"].astype(str).str.contains(
                "|".join(EQUITY_FUND_TYPES), na=False)
            r = r[keep]
        r = r.dropna(subset=["成立日期", "募集份额"])
        if r.empty:
            return pd.Series(dtype=float)
        m = r.groupby(r["成立日期"].dt.to_period("M"))["募集份额"].sum()
        d = m.to_frame("issue_yi")
        d.index = d.index.to_timestamp(how="end").normalize()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            d.to_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.debug("缓存写入失败 %s: %s", p, e)
    if d is None or d.empty:
        return pd.Series(dtype=float)
    return pd.to_numeric(d["issue_yi"], errors="coerce").dropna()


def fund_issuance_features(issue: pd.Series, window: int = 3,
                           pct_window: int = 36) -> pd.DataFrame:
    """新发基金：3 月滚动合计 + 滚动分位（样本短，分位窗口用 36 月）。"""
    if issue is None or issue.empty:
        return pd.DataFrame()
    s = pd.to_numeric(issue, errors="coerce").dropna().sort_index()
    out = pd.DataFrame(index=s.index)
    out["issue_yi"] = s
    out["cum"] = s.rolling(window, min_periods=1).sum()
    out["pct"] = rolling_percentile(out["cum"].dropna(), pct_window).reindex(out.index)
    return out


# ---------------------------------------------------------------------------
# 3) 宽基 ETF 份额（月度采样，2024-05 起）
# ---------------------------------------------------------------------------
def fetch_etf_broad(months: int = 24,
                    config: Optional[Mapping[str, Any]] = None,
                    refresh: bool = False) -> pd.DataFrame:
    """宽基 ETF 份额（复用 I2 的上交所份额抓取，避免重复实现）。

    缓存"有列但全是 NaN"是最坑的情形（I2 时期只缓存过 5 只行业 ETF），
    因此这里按**有效期数**判断：完全不可用才强制刷新一次，部分可用就直接用
    （避免为了补全 30 个日期而触发 30 次串行请求，那会把整条流程拖死）。
    """
    from src.factors.trend_stage import fetch_etf_share_history

    codes = list(BROAD_ETF.keys())
    try:
        got = fetch_etf_share_history(codes, months=months, config=config, refresh=refresh)

        def _usable(frame: Optional[pd.DataFrame]) -> int:
            """同时含 4 只宽基有效值的期数（0 表示完全不可用）。"""
            if frame is None or frame.empty:
                return 0
            if any(c not in frame.columns for c in codes):
                return 0
            sub = frame[codes].apply(pd.to_numeric, errors="coerce").dropna()
            return len(sub)

        if _usable(got) < 2 and not refresh:
            logger.info("宽基 ETF 缓存完全不可用，强制刷新一次")
            got = fetch_etf_share_history(codes, months=months, config=config, refresh=True)
        return got if got is not None else pd.DataFrame()
    except Exception as e:  # noqa: BLE001
        logger.warning("宽基 ETF 份额获取失败: %s", e)
        return pd.DataFrame()


def etf_broad_features(share: pd.DataFrame) -> pd.DataFrame:
    """宽基 ETF 合计份额及**连续月度**变化率（申购=份额增加）。

    只在相邻两个采样点间隔 20~45 天时计算变化率：抓数有缺失时若不设这道闸，
    会把"隔了 18 个月"的差当成"月度增速"，进而给出完全错误的读数。
    """
    if share is None or share.empty:
        return pd.DataFrame()
    s = share.apply(pd.to_numeric, errors="coerce")
    total = s.sum(axis=1, min_count=1).dropna().sort_index()
    if total.empty:
        return pd.DataFrame()
    out = pd.DataFrame(index=total.index)
    out["share"] = total
    gap_days = pd.Series(out.index, index=out.index).diff().dt.days
    raw = total.pct_change(1)
    out["chg_1m"] = raw.where((gap_days >= 20) & (gap_days <= 45))
    out["gap_days"] = gap_days
    return out


# ---------------------------------------------------------------------------
# 4) 合成：特征 → 四档
# ---------------------------------------------------------------------------
def flow_features(north: Optional[pd.DataFrame] = None,
                  issue: Optional[pd.Series] = None,
                  etf_share: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
    """汇总三个来源的**最新**读数（任一缺失即为 None，不做插补）。"""
    out: Dict[str, Any] = {"as_of": None, "north_cum": None, "north_pct": None,
                           "north_last_date": None,
                           "issue_cum": None, "issue_pct": None,
                           "issue_as_of": None,
                           "etf_chg": None, "etf_as_of": None}

    if north is not None and not north.empty:
        nf = northbound_flow(north)
        if not nf.empty:
            last = nf["cum"].dropna()
            if len(last):
                out["north_cum"] = float(last.iloc[-1])
                out["north_last_date"] = str(last.index[-1])[:10]
                out["as_of"] = out["north_last_date"]
            pv = nf["pct"].dropna()
            out["north_pct"] = float(pv.iloc[-1]) if len(pv) else None

    if issue is not None and not issue.empty:
        ff = fund_issuance_features(issue)
        if not ff.empty:
            c = ff["cum"].dropna()
            if len(c):
                out["issue_cum"] = float(c.iloc[-1])
                out["issue_as_of"] = str(c.index[-1])[:10]
            pv = ff["pct"].dropna()
            out["issue_pct"] = float(pv.iloc[-1]) if len(pv) else None

    if etf_share is not None and not etf_share.empty:
        ef = etf_broad_features(etf_share)
        if not ef.empty:
            ch = ef["chg_1m"].dropna()
            if len(ch):
                out["etf_chg"] = float(ch.iloc[-1])
                out["etf_as_of"] = str(ch.index[-1])[:10]
                out["etf_share_1m"] = float(ef["share"].iloc[-1])
    # 过期判定：ETF 采样点比"最新可用时点"落后超过 stale_days 天 -> 不可用于当期决策
    stale_days = int(_cfg().get("stale_days", 45))
    latest = None
    for k in ("issue_as_of", "north_last_date", "etf_as_of"):
        v = out.get(k)
        if v:
            t = pd.Timestamp(v)
            latest = t if latest is None else max(latest, t)
    ref = max(latest, pd.Timestamp.today().normalize()) if latest is not None else None
    out["etf_stale"] = None
    if ref is not None:
        e = out.get("etf_as_of")
        out["etf_stale"] = True if not e else (ref - pd.Timestamp(e)).days > stale_days
    return out


def flow_regime(features: Optional[Mapping[str, Any]] = None,
                config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """四档判定：**用仍有效的来源（ETF/新发）为主，北向只作历史参照**。

    规则（阈值见 config: capital_flow）：
        inflow : ETF 月度份额增速 >= +2% **或** 新发基金分位 >= 70%
        outflow: ETF 月度份额增速 <= -2% **或** 新发基金分位 <= 30%
        其余   : neutral；全部缺失 -> unknown
    两票相加（ETF 一票、新发一票）：>0 = inflow、<0 = outflow、=0 = neutral。
    """
    c = _cfg(config)
    etf_in = float(c.get("etf_in", 0.02))
    etf_out = float(c.get("etf_out", -0.02))
    fund_hi = float(c.get("fund_pct_high", 0.70))
    fund_lo = float(c.get("fund_pct_low", 0.30))

    f = dict(features or {})
    etf = f.get("etf_chg")
    etf_stale = bool(f.get("etf_stale") or False)
    f_pct = f.get("issue_pct")
    reasons: List[str] = []

    if etf is not None:
        if etf_stale:
            reasons.append(f"宽基ETF份额月度 {etf:+.1%}（**数据过期 {f.get('etf_as_of')}，不计票**）")
            etf = None
        else:
            reasons.append(f"宽基ETF份额月度 {etf:+.1%}（{f.get('etf_as_of')}）")
    if f_pct is not None:
        reasons.append(f"新发偏股基金3月分位 {f_pct:.0%}（{f.get('issue_as_of')}）")
    if f.get("north_cum") is not None:
        reasons.append(f"北向20日累计 {f['north_cum']:+.0f}亿"
                       f"（停披前 {f.get('north_last_date') or 'n/a'}，仅历史参照）")

    if etf is None and f_pct is None:
        return {"level": "unknown", "score": None, "cap_mult": 1.0,
                "text": LEVEL_TEXT["unknown"], "reasons": reasons,
                "live_available": False, **PLAYBOOK["unknown"]}

    votes = []
    if etf is not None:
        votes.append(1 if etf >= etf_in else (-1 if etf <= etf_out else 0))
    if f_pct is not None:
        votes.append(1 if f_pct >= fund_hi else (-1 if f_pct <= fund_lo else 0))
    score = float(np.sum(votes))
    if score > 0:
        lv = "inflow"
    elif score < 0:
        lv = "outflow"
    else:
        lv = "neutral"

    return {"level": lv, "score": score, "cap_mult": 1.0,
            "text": LEVEL_TEXT[lv], "reasons": reasons,
            "live_available": True, **PLAYBOOK[lv]}


def flow_snapshot(config: Optional[Mapping[str, Any]] = None,
                  months: int = 24) -> Dict[str, Any]:
    """取数 + 合成（失败逐项降级，不抛异常）。"""
    north = pd.DataFrame()
    issue = pd.Series(dtype=float)
    etf_share = pd.DataFrame()
    try:
        north = fetch_northbound(config=config)
    except Exception as e:  # noqa: BLE001
        logger.warning("I6 北向取数失败: %s", e)
    try:
        issue = fetch_fund_issuance(config=config)
    except Exception as e:  # noqa: BLE001
        logger.warning("I6 新发基金取数失败: %s", e)
    try:
        etf_share = fetch_etf_broad(months=months, config=config)
    except Exception as e:  # noqa: BLE001
        logger.warning("I6 宽基 ETF 取数失败: %s", e)
    feats = flow_features(north, issue, etf_share)
    return {**feats, **flow_regime(feats, config=config)}


def data_status(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """数据可用性说明（供文档与日报核对，**不参与决策**）。"""
    return {
        "northbound": {
            "interface": "stock_hsgt_hist_em",
            "history": "2014-11-17 ~ 2024-08-16",
            "live": False,
            "note": "2024-08-19 起取消日度净买入披露；"
                    "stock_hsgt_fund_flow_summary_em 返回 0.0（假零），必须剔除",
        },
        "fund_issuance": {
            "interface": "fund_new_found_em",
            "history": "2022-10 ~ 至今（月度）",
            "live": True,
            "note": f"只算 {list(EQUITY_FUND_TYPES)}；样本约 4 年",
        },
        "etf_broad": {
            "interface": "fund_etf_scale_sse",
            "history": "可按日回溯（上交所）",
            "live": True,
            "note": "只覆盖上交所；深市 159xxx 需 fund_etf_scale_szse",
        },
        "industrial_capital": {
            "interface": "stock_ggcg_em",
            "history": "未知",
            "live": False,
            "note": "本机超时（>90s 未返回），未接入",
        },
        "margin": {
            "interface": "见 I3 valuation.fetch_margin_balance",
            "history": "2010-03 ~ 至今",
            "live": True,
            "note": "**归 I3**（杠杆拥挤度），I6 不重复计算",
        },
    }


def format_flow_line(snap: Mapping[str, Any]) -> str:
    if not snap:
        return "I6: 数据缺失"

    def p(v):
        return "n/a" if v is None else f"{v:.0%}"

    def g(v, fmt="{:+.0f}"):
        return "n/a" if v is None else fmt.format(v)

    return (f"I6: {snap.get('level')}（ETF月度 {p(snap.get('etf_chg'))} / "
            f"新发3月 {g(snap.get('issue_cum'))}亿 分位 {p(snap.get('issue_pct'))}）| "
            f"北向20日 {g(snap.get('north_cum'))}亿"
            f"（停披前 {snap.get('north_last_date') or 'n/a'}）")
