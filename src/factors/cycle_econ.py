"""M4 经济与盈利周期：PMI / PPI / 工业增加值 / GDP（月度、季度）。

为什么这一层最容易做错：**月频数据有"统计月"与"公布日"的时滞**
    PMI：当月最后一天/次月 1 日公布         -> lag ≈ 1 天
    PPI / CPI / 工业增加值：次月 9~16 日公布 -> lag ≈ 12 天
    GDP：季后约 15~20 天公布                -> lag ≈ 20 天
若直接用"统计月"对齐交易日，就是**未来函数**（在 10 月的最后一天就知道了 10 月的 PMI）。
本模块统一把每个观测值映射到 `统计期末 + release_lag_days` 再 ffill 到日频。

[A 股用法（本章结论）]
    M4 对**短线（1~5 日）几乎无直接解释力**：它是慢变量，且数据滞后 1 个月。
    正确用法只有两个：
      ① 背景：四象限（复苏/扩张/放缓/收缩）只影响**风格排序**，不改仓位；
      ② 事件：数据公布日本身是事件（进 M6 的 events，或由本模块的 release_calendar 提示）。
    **不提供 cap 乘数、不提供持有期约束**（无证据前不加约束）。
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Mapping, Optional

import pandas as pd

from src.config import CONFIG

logger = logging.getLogger(__name__)

REGIMES = ("recovery", "expansion", "slowdown", "contraction")

REGIME_TEXT: Dict[str, str] = {
    "recovery": "复苏（PMI<50 但上行）：早周期占优，题材/小盘弹性好，可逐步加风险",
    "expansion": "扩张（PMI≥50 且上行）：顺周期与金融占优，题材可持续",
    "slowdown": "放缓（PMI≥50 但下行）：成长/必需消费占优，降频、控回撤",
    "contraction": "收缩（PMI<50 且下行）：防御（红利/公用）占优，短线只做情绪驱动",
}

STYLE_HINT: Dict[str, str] = {
    "recovery": "早周期：券商/地产链/小盘题材",
    "expansion": "顺周期：有色/化工/机械/银行",
    "slowdown": "防御成长：食品饮料/医药/公用",
    "contraction": "防御：红利/公用/黄金",
}

# 持有期提示（交易日）：只由"实测在 cluster 检验下稳健"的差异驱动
#   recovery   -> 5：复苏期涨停接力 T+5 日度均值 +3.69%，p=0.002（唯一稳健结论）
#   slowdown   -> 2：T+1/T+3/T+5 全面偏弱（方向性，未达显著）
#   其余       -> 3：中性
DEFAULT_HOLD_HINT: Dict[str, int] = {
    "recovery": 5, "expansion": 3, "slowdown": 2, "contraction": 3}

# 各指标的公布滞后（自然日）[硬约束口径的经验值，可配置]
DEFAULT_RELEASE_LAG: Dict[str, int] = {"pmi": 1, "ppi": 12, "ind": 12, "gdp": 20}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("econ") or {}))


def _month_end(v: Any) -> Optional[pd.Timestamp]:
    """'2026年10月份' / '202610' / '2026-10' -> 该月最后一天。"""
    m = re.match(r"(\d{4})\D*?(\d{1,2})", str(v).strip())
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    if not (1990 <= y <= 2100 and 1 <= mo <= 12):
        return None
    return pd.Timestamp(year=y, month=mo, day=1) + pd.offsets.MonthEnd(0)


def _quarter_end(v: Any) -> Optional[pd.Timestamp]:
    """'2026年第1-3季度' / '2026Q3' -> 累计季度末。"""
    s = str(v)
    m = re.match(r"(\d{4})", s)
    if not m:
        return None
    y = int(m.group(1))
    qs = re.findall(r"(\d)\s*季度", s) or re.findall(r"[Qq](\d)", s)
    if not qs:
        return None
    q = max(int(x) for x in qs)
    if not 1 <= q <= 4:
        return None
    return pd.Timestamp(year=y, month=q * 3, day=1) + pd.offsets.MonthEnd(0)


def _to_index(df: pd.DataFrame, col: str, kind: str, lag_days: int) -> pd.Series:
    """把"统计期"列转成"可用日期"索引的序列（统计期末 + 公布滞后）。"""
    if df is None or df.empty or col not in df.columns:
        return pd.Series(dtype=float)
    d = df.copy()
    mapper = _quarter_end if kind == "quarter" else _month_end
    d["_stat_end"] = d[col].map(mapper)
    d = d.dropna(subset=["_stat_end"])
    d["_avail"] = d["_stat_end"] + pd.Timedelta(days=int(lag_days))
    val_col = next((c for c in d.columns if c not in (col, "_stat_end", "_avail")), None)
    if val_col is None:
        return pd.Series(dtype=float)
    s = pd.to_numeric(d[val_col], errors="coerce")
    out = pd.Series(s.to_numpy(), index=pd.DatetimeIndex(d["_avail"]))
    return out.dropna().sort_index()


def fetch_econ_panel(start_date: str = "20150101") -> pd.DataFrame:
    """取 M4 面板（按**公布日**索引，已消除未来函数）。列：pmi/ppi_yoy/ind_yoy/gdp_yoy。"""
    import akshare as ak

    c = _cfg()
    lag = dict(DEFAULT_RELEASE_LAG)
    lag.update(dict(c.get("release_lag_days") or {}))
    parts: Dict[str, pd.Series] = {}

    try:
        d = ak.macro_china_pmi()
        if "制造业-指数" in d.columns:
            d = d[["月份", "制造业-指数"]].copy()
        parts["pmi"] = _to_index(d, "月份", "month", int(lag.get("pmi", 1)))
    except Exception as e:  # noqa: BLE001
        logger.warning("PMI 获取失败: %s", e)

    try:
        d = ak.macro_china_ppi()
        d = d[["月份", "当月同比增长"]].copy()
        parts["ppi_yoy"] = _to_index(d, "月份", "month", int(lag.get("ppi", 12)))
    except Exception as e:  # noqa: BLE001
        logger.warning("PPI 获取失败: %s", e)

    try:
        d = ak.macro_china_gyzjz()
        d = d[["月份", "同比增长"]].copy()
        parts["ind_yoy"] = _to_index(d, "月份", "month", int(lag.get("ind", 12)))
    except Exception as e:  # noqa: BLE001
        logger.warning("工业增加值获取失败: %s", e)

    try:
        d = ak.macro_china_gdp()
        d = d[["季度", "国内生产总值-同比增长"]].copy()
        parts["gdp_yoy"] = _to_index(d, "季度", "quarter", int(lag.get("gdp", 20)))
    except Exception as e:  # noqa: BLE001
        logger.warning("GDP 获取失败: %s", e)

    parts = {k: v for k, v in parts.items() if v is not None and not v.empty}
    if not parts:
        return pd.DataFrame()
    panel = pd.concat(parts, axis=1).sort_index()
    panel = panel[~panel.index.duplicated(keep="last")]
    lo = pd.to_datetime(start_date, errors="coerce")
    if lo is not None and not pd.isna(lo):
        panel = panel[panel.index >= lo]
    return panel.ffill(limit=45)          # 月频最多顺延 45 天（跨月）


def econ_features(panel: pd.DataFrame, config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """读数：PMI 水平与 3 个月趋势、PPI/工业增加值/GDP 同比。"""
    c = _cfg(config)
    win = int(c.get("trend_window", 3))
    out: Dict[str, Any] = {"as_of": None, "pmi": None, "pmi_ma3": None,
                           "pmi_chg_3m": None, "ppi_yoy": None,
                           "ind_yoy": None, "gdp_yoy": None}
    if panel is None or panel.empty:
        return out

    def col(name: str) -> Optional[pd.Series]:
        if name not in panel.columns:
            return None
        s = pd.to_numeric(panel[name], errors="coerce").dropna()
        return s if not s.empty else None

    pmi = col("pmi")
    if pmi is not None:
        out["pmi"] = round(float(pmi.iloc[-1]), 2)
        out["pmi_ma3"] = round(float(pmi.tail(win).mean()), 2)
        n = min(win, len(pmi) - 1)
        if n > 0:
            out["pmi_chg_3m"] = round(float(pmi.iloc[-1] - pmi.iloc[-n - 1]), 2)
    for key in ("ppi_yoy", "ind_yoy", "gdp_yoy"):
        s = col(key)
        if s is not None:
            out[key] = round(float(s.iloc[-1]), 2)
    stamps = [s.index[-1] for s in (pmi, col("ppi_yoy"), col("ind_yoy"), col("gdp_yoy")) if s is not None]
    if stamps:
        out["as_of"] = str(max(stamps))[:10]
    return out


def econ_regime(features: Dict[str, Any], config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """四象限：PMI 是否 ≥ 50（扩张/收缩）× 3 个月方向（上行/下行）。"""
    c = _cfg(config)
    mid = float(c.get("pmi_mid", 50.0))
    pmi = features.get("pmi")
    chg = features.get("pmi_chg_3m")
    if pmi is None:
        return {"regime": "unknown", "style": "", "reasons": ["缺 PMI 数据"],
                "cap_mult": 1.0, "max_hold_days": None, "hold_hint": None}
    up = (chg is None) or (chg > 0)
    if pmi >= mid:
        regime = "expansion" if up else "slowdown"
    else:
        regime = "recovery" if up else "contraction"
    reasons = [f"PMI {pmi:.1f}（{'≥' if pmi >= mid else '<'} {mid:.0f}）",
               f"3 个月变化 {chg:+.1f}" if chg is not None else "3 个月变化 n/a"]
    if features.get("ppi_yoy") is not None:
        reasons.append(f"PPI 同比 {features['ppi_yoy']:+.1f}%")
    if features.get("ind_yoy") is not None:
        reasons.append(f"工业增加值 {features['ind_yoy']:+.1f}%")
    hints = dict(DEFAULT_HOLD_HINT)
    hints.update(dict(c.get("hold_hint_days") or {}))
    return {"regime": regime, "style": STYLE_HINT[regime], "reasons": reasons,
            "cap_mult": 1.0, "max_hold_days": None,          # 不改仓位
            "hold_hint": hints.get(regime)}                   # 仅"提示"，非强制


def econ_regime_series(panel: pd.DataFrame, config: Optional[Mapping[str, Any]] = None,
                       shift_bars: int = 0) -> pd.Series:
    """逐日 regime（panel 已按公布日索引，因此天然 point-in-time）。

    shift_bars=1 用于研究：T 日只用 T−1 的宏观读数（双保险）。
    """
    if panel is None or panel.empty or "pmi" not in panel.columns:
        return pd.Series(dtype=object)
    c = _cfg(config)
    win = int(c.get("trend_window", 3))
    mid = float(c.get("pmi_mid", 50.0))
    pmi = pd.to_numeric(panel["pmi"], errors="coerce")
    chg = pmi - pmi.shift(win)
    vals = []
    for p, d in zip(pmi.to_numpy(dtype=float), chg.to_numpy(dtype=float)):
        if p != p:
            vals.append("unknown")
            continue
        up = (d != d) or (d > 0)
        vals.append(("expansion" if up else "slowdown") if p >= mid
                    else ("recovery" if up else "contraction"))
    s = pd.Series(vals, index=panel.index, dtype=object)
    # 铺到每个**工作日**：把稀疏的公布日 regime 前向填充到日频（仍无未来函数：
    # 在下一个公布日之前，只能看到上一期已公布的数据）
    cal = pd.date_range(s.index.min(), s.index.max(), freq="B")
    s = s.reindex(s.index.union(cal)).sort_index().ffill().reindex(cal)
    if shift_bars > 0:
        s = s.shift(shift_bars)
    return s.dropna()


def release_calendar(year: int, config: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """数据公布日历（盘前提示"今天有没有数据"）。日期为经验值，[需按统计局公告校准]。"""
    c = _cfg(config)
    lag = dict(DEFAULT_RELEASE_LAG)
    lag.update(dict(c.get("release_lag_days") or {}))
    rows: List[Dict[str, Any]] = []
    for m in range(1, 13):
        me = pd.Timestamp(year=year, month=m, day=1) + pd.offsets.MonthEnd(0)
        rows.append({"date": (me + pd.Timedelta(days=int(lag.get("pmi", 1)))).strftime("%Y-%m-%d"),
                     "type": "PMI", "note": f"{m} 月 PMI"})
        rows.append({"date": (me + pd.Timedelta(days=int(lag.get("ppi", 12)))).strftime("%Y-%m-%d"),
                     "type": "CPI/PPI", "note": f"{m} 月物价"})
        rows.append({"date": (me + pd.Timedelta(days=int(lag.get("ind", 12)))).strftime("%Y-%m-%d"),
                     "type": "工业增加值", "note": f"{m} 月工业增加值"})
    return sorted(rows, key=lambda x: x["date"])


def econ_snapshot(panel: Optional[pd.DataFrame] = None,
                  config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """一步到位：特征 → 四象限 → 风格提示（**不改仓位、不改持有期**）。"""
    if panel is None:
        try:
            panel = fetch_econ_panel()
        except Exception as e:  # noqa: BLE001
            logger.warning("M4 取数失败，降级：%s", e)
            panel = pd.DataFrame()
    feats = econ_features(panel, config)
    scored = econ_regime(feats, config)
    return {**feats, **scored,
            "text": REGIME_TEXT.get(scored["regime"], "数据不足，按情绪与板块执行")}


def format_econ_line(snapshot: Mapping[str, Any]) -> str:
    """日报一行。"""
    if not snapshot:
        return "M4: 数据缺失"

    def f(v, fmt="{:.1f}"):
        return "n/a" if v is None else fmt.format(v)

    return (f"M4: {snapshot.get('regime')}（{snapshot.get('style') or 'n/a'}）| "
            f"PMI {f(snapshot.get('pmi'))}（3m {f(snapshot.get('pmi_chg_3m'), '{:+.1f}')}）"
            f" / PPI {f(snapshot.get('ppi_yoy'), '{:+.1f}')}%"
            f" / 工业增加值 {f(snapshot.get('ind_yoy'), '{:+.1f}')}%"
            f" / GDP {f(snapshot.get('gdp_yoy'), '{:+.1f}')}%"
            f" / 持有期提示 {snapshot.get('hold_hint') or 'n/a'} 日")



