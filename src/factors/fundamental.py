"""财务质量因子（C 层）：ROE、现金流/净利润、毛利率、负债率、成长性。

数据来源：akshare `stock_financial_analysis_indicator`（中文列、按报告期）。
本模块只做**纯解析与判定**，不联网，便于离线回测与单测；取数由调用方负责。

阈值（docs 1.3.2 L1/L2，[需回测校准]）：
    ROE 3 年平均 >= 15%
    经营现金流 / 净利润 >= 0.8
    资产负债率 < 60%
    营收 / 利润增速 >= 15%
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Mapping, Optional

import pandas as pd

from src.config import CONFIG, PROJECT_ROOT

logger = logging.getLogger(__name__)

DATE_COLS = ["日期", "报告期", "trade_date", "end_date", "报告日期"]
ROE_COLS = ["净资产收益率(%)", "净资产收益率", "加权净资产收益率(%)", "roe"]
GROSS_COLS = ["销售毛利率(%)", "销售毛利率", "毛利率(%)", "gross_margin"]
DEBT_COLS = ["资产负债率(%)", "资产负债率", "debt_ratio"]
REV_GROWTH_COLS = ["主营业务收入增长率(%)", "营业收入同比增长率(%)", "营业收入增长率(%)", "revenue_yoy"]
PROFIT_GROWTH_COLS = ["净利润增长率(%)", "净利润同比增长率(%)", "profit_yoy"]
CASH_RATIO_COLS = ["经营现金净流量与净利润的比率(%)", "经营现金净流量对销售收入比率(%)", "cash_to_profit"]
PROFIT_COLS = ["净利润(元)", "净利润"]
OCF_COLS = ["经营活动产生的现金流量净额(元)", "经营现金流量净额(元)", "每股经营性现金流(元)"]


def _find(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def to_pct(value: Any) -> Optional[float]:
    """把 '15.2%' / '15.2' / '--' 之类统一成小数（0.152）。"""
    if value is None:
        return None
    s = str(value).strip().replace(",", "")
    if s in ("", "--", "None", "nan", "NaN"):
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group()) / 100.0
    except ValueError:
        return None


def parse_financials(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """标准化财务指标表：date, roe, gross_margin, debt_ratio, revenue_yoy, profit_yoy, cash_to_profit。"""
    if df is None or df.empty:
        return pd.DataFrame(columns=["date", "roe", "gross_margin", "debt_ratio",
                                     "revenue_yoy", "profit_yoy", "cash_to_profit"])
    out = pd.DataFrame()
    date_col = _find(df, DATE_COLS)
    out["date"] = pd.to_datetime(df[date_col], errors="coerce") if date_col else pd.NaT

    for name, cols in (
        ("roe", ROE_COLS),
        ("gross_margin", GROSS_COLS),
        ("debt_ratio", DEBT_COLS),
        ("revenue_yoy", REV_GROWTH_COLS),
        ("profit_yoy", PROFIT_GROWTH_COLS),
        ("cash_to_profit", CASH_RATIO_COLS),
    ):
        c = _find(df, cols)
        if not c:
            out[name] = None
            continue
        if name == "cash_to_profit":
            # 该列可能是"倍数"(1.2) 也可能是"百分数"(120)，按量级自适应
            raw = pd.to_numeric(
                df[c].astype(str).str.replace("%", "", regex=False).str.replace(",", "", regex=False),
                errors="coerce",
            )
            if raw.notna().any() and float(raw.abs().max()) <= 5.0:
                out[name] = raw.astype(float)
            else:
                out[name] = df[c].map(to_pct)
        else:
            out[name] = df[c].map(to_pct)

    # 现金流/净利润：优先用直接比率列；否则用 经营现金流 / 净利润
    if out["cash_to_profit"].isna().all():
        ocf_col, np_col = _find(df, OCF_COLS), _find(df, PROFIT_COLS)
        if ocf_col and np_col:
            ocf = pd.to_numeric(df[ocf_col], errors="coerce")
            profit = pd.to_numeric(df[np_col], errors="coerce").replace(0, pd.NA)
            out["cash_to_profit"] = (ocf / profit).astype(float)

    out = out.dropna(subset=["date"]).sort_values("date", ascending=False).reset_index(drop=True)
    return out


def fundamental_metrics(df: Optional[pd.DataFrame], periods: int = 12) -> Dict[str, Any]:
    """汇总最近 `periods` 个报告期（默认 12 期 ≈ 3 年）的质量指标。"""
    f = parse_financials(df)
    if f.empty:
        return {"available": False, "reason": "无财务数据"}
    head = f.head(periods)

    def _avg(col: str) -> Optional[float]:
        s = pd.to_numeric(head[col], errors="coerce").dropna()
        return None if s.empty else round(float(s.mean()), 4)

    def _last(col: str) -> Optional[float]:
        s = pd.to_numeric(head[col], errors="coerce").dropna()
        return None if s.empty else round(float(s.iloc[0]), 4)

    return {
        "available": True,
        "n_periods": int(len(head)),
        "latest_date": str(head["date"].iloc[0])[:10],
        "roe_avg": _avg("roe"),
        "roe_latest": _last("roe"),
        "gross_margin_latest": _last("gross_margin"),
        "debt_ratio_latest": _last("debt_ratio"),
        "cash_to_profit": _avg("cash_to_profit"),
        "revenue_growth_avg": _avg("revenue_yoy"),
        "profit_growth_avg": _avg("profit_yoy"),
    }


def quality_gate(
    metrics: Dict[str, Any],
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """按 docs L1/L2 阈值判定质量门（0~100 打分 + 是否通过）。"""
    c = dict(((config or CONFIG).get("fundamental") or {}))
    roe_min = float(c.get("roe_min", 0.15))
    cash_min = float(c.get("cash_to_profit_min", 0.80))
    debt_max = float(c.get("debt_ratio_max", 0.60))
    growth_min = float(c.get("growth_min", 0.15))

    if not metrics or not metrics.get("available"):
        return {"passed": False, "score": 0.0, "reasons": ["无财务数据（不可判定 -> 不做底仓）"]}

    reasons: List[str] = []
    score = 0.0

    roe = metrics.get("roe_avg")
    if roe is not None:
        if roe >= roe_min:
            score += 30
        else:
            reasons.append(f"ROE 均值 {roe:.1%} < {roe_min:.0%}")

    cash = metrics.get("cash_to_profit")
    if cash is not None:
        if cash >= cash_min:
            score += 20
        else:
            reasons.append(f"现金流/净利润 {cash:.2f} < {cash_min:.2f}")

    debt = metrics.get("debt_ratio_latest")
    if debt is not None:
        if debt < debt_max:
            score += 15
        else:
            reasons.append(f"资产负债率 {debt:.1%} >= {debt_max:.0%}")

    rev = metrics.get("revenue_growth_avg")
    prof = metrics.get("profit_growth_avg")
    growth_ok = [g for g in (rev, prof) if g is not None]
    if growth_ok:
        avg_growth = sum(growth_ok) / len(growth_ok)
        if avg_growth >= growth_min:
            score += 25
        else:
            reasons.append(f"增速均值 {avg_growth:.1%} < {growth_min:.0%}")

    gm = metrics.get("gross_margin_latest")
    if gm is not None and gm > 0:
        score += 10

    return {
        "passed": score >= 60 and not reasons,
        "score": round(score, 1),
        "reasons": reasons,
        "thresholds": {"roe_min": roe_min, "cash_to_profit_min": cash_min,
                       "debt_ratio_max": debt_max, "growth_min": growth_min},
    }


# ---------------------------------------------------------------------------
# C1-① 取数（单股财务指标，Sina，按报告期）
# ---------------------------------------------------------------------------
def fetch_financials(symbol: str, start_year: Optional[str] = None,
                     refresh: bool = False,
                     config: Optional[Dict[str, Any]] = None) -> pd.DataFrame:
    """单股财务指标（`stock_financial_analysis_indicator`），按股票缓存。

    实测（2026-11-21）：600519 返回 19 行 × 86 列，耗时 ~1.7s。
    关键列：`净资产收益率(%)` / `销售毛利率(%)` / `资产负债率(%)` /
    `经营现金净流量与净利润的比率(%)` / `主营业务收入增长率(%)` / `净利润增长率(%)`。
    """
    import akshare as ak

    c = dict(((config or CONFIG).get("fundamental") or {}))
    cache_dir = PROJECT_ROOT / c.get("cache_dir", "data/cache/fin")
    cache_dir.mkdir(parents=True, exist_ok=True)
    p = cache_dir / f"{symbol}.pkl"
    if not refresh and p.exists():
        try:
            d = pd.read_pickle(p)
            if isinstance(d, pd.DataFrame) and not d.empty:
                return d
        except Exception as e:  # noqa: BLE001
            logger.debug("财务缓存读取失败 %s: %s", p, e)
    sy = str(start_year or c.get("start_year", "2021"))
    try:
        d = ak.stock_financial_analysis_indicator(symbol=symbol, start_year=sy)
    except Exception as e:  # noqa: BLE001
        logger.warning("财务指标获取失败 %s: %s", symbol, e)
        return pd.DataFrame()
    if d is None or d.empty:
        return pd.DataFrame()
    try:
        d.to_pickle(p)
    except Exception as e:  # noqa: BLE001
        logger.debug("财务缓存写入失败 %s: %s", p, e)
    return d


# ---------------------------------------------------------------------------
# C1-② 业绩预告（事件层：暴雷 vs 超预期）
# ---------------------------------------------------------------------------
FORECAST_BAD = ("预减", "略减", "首亏", "增亏", "续亏")
FORECAST_GOOD = ("预增", "略增", "扭亏", "续盈")


def forecast_type_group(t: Any) -> str:
    """预告类型 → bad / good / neutral（事件研究分组用）。"""
    if not isinstance(t, str) or not t.strip():
        return "unknown"
    s = t.strip()
    if s in FORECAST_BAD:
        return "bad"
    if s in FORECAST_GOOD:
        return "good"
    if "减" in s or "亏" in s:
        return "bad"
    if "增" in s or "盈" in s:
        return "good"
    return "neutral"


def parse_forecasts(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """标准化业绩预告表 → code/name/date(公告日)/ftype/group/chg_pct。

    每个 (股票, 公告日) 只保留**一条**（优先"归属于上市公司股东的净利润"，
    否则扣非）：否则同一事件被算两次，样本量与显著性都会被放大。
    """
    cols = ["code", "name", "date", "ftype", "group", "chg_pct"]
    if df is None or df.empty:
        return pd.DataFrame(columns=cols)
    need = ["股票代码", "公告日期", "预告类型"]
    if any(c not in df.columns for c in need):
        return pd.DataFrame(columns=cols)
    d = df.copy()
    d["code"] = d["股票代码"].astype(str).str.zfill(6)
    d["name"] = d.get("股票简称", "")
    d["date"] = pd.to_datetime(d["公告日期"], errors="coerce")
    d["ftype"] = d["预告类型"].astype(str)
    d["group"] = d["ftype"].map(forecast_type_group)
    d["chg_pct"] = pd.to_numeric(d.get("业绩变动幅度"), errors="coerce")
    metric = d.get("预测指标", pd.Series([""] * len(d))).astype(str)
    d["_pref"] = metric.str.contains("归属于上市公司股东", na=False).astype(int)
    d = d.dropna(subset=["date"])
    d = d.sort_values(["code", "date", "_pref"], ascending=[True, True, False])
    d = d.drop_duplicates(subset=["code", "date"], keep="first")
    return d[cols].reset_index(drop=True)


# ---------------------------------------------------------------------------
# C1-③ 护城河评分（ROE 水平 + 稳定性 + 毛利率 + 现金流匹配）
# ---------------------------------------------------------------------------
def moat_metrics(fin_df: Optional[pd.DataFrame], periods: int = 12) -> Dict[str, Any]:
    """从财务指标表算"护城河"读数（默认最近 12 期 ≈ 3 年）。

    **稳定性用变异系数（std/|mean|）而不是标准差**：否则
    "ROE 均值 25%、波动 3%" 与 "均值 5%、波动 3%" 会被判成一样稳。
    """
    f = parse_financials(fin_df)
    if f.empty:
        return {"available": False, "reason": "无财务数据"}
    head = f.head(periods)

    def _stat(col: str):
        if col not in head.columns:
            return None, None
        s = pd.to_numeric(head[col], errors="coerce").dropna()
        if s.empty:
            return None, None
        m = float(s.mean())
        cv = float(s.std(ddof=1) / abs(m)) if len(s) > 1 and m != 0 else None
        return round(m, 4), (None if cv is None else round(cv, 4))

    roe_m, roe_cv = _stat("roe")
    gm_m, gm_cv = _stat("gross_margin")
    cash_m, _ = _stat("cash_to_profit")
    return {"available": True, "n_periods": int(len(head)),
            "latest_date": str(head["date"].iloc[0])[:10],
            "roe_mean": roe_m, "roe_cv": roe_cv,
            "gm_mean": gm_m, "gm_cv": gm_cv,
            "cash_mean": cash_m}


def moat_score(metrics: Optional[Dict[str, Any]],
               config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """护城河 0~100 → A/B/C/D（**不产生仓位乘数**，只决定"能不能做底仓"）。"""
    if not metrics or not metrics.get("available"):
        return {"level": "unknown", "score": 0.0, "text": "无财务数据：不做底仓",
                "reasons": ["无财务数据"], "cap_mult": 1.0,
                "hold_as_core": False, "overnight_ok": True}

    s = 0.0
    reasons: List[str] = []
    roe, roe_cv = metrics.get("roe_mean"), metrics.get("roe_cv")
    gm, gm_cv = metrics.get("gm_mean"), metrics.get("gm_cv")
    cash = metrics.get("cash_mean")

    if roe is not None:
        s += 30 if roe >= 0.20 else 24 if roe >= 0.15 else 12 if roe >= 0.10 else 0
        if roe < 0.10:
            reasons.append(f"ROE 均值 {roe:.1%} < 10%（无护城河迹象）")
    if roe_cv is not None:
        s += 20 if roe_cv <= 0.25 else 12 if roe_cv <= 0.50 else 4
        if roe_cv > 0.50:
            reasons.append(f"ROE 变异系数 {roe_cv:.2f} > 0.5（盈利不稳）")
    if gm is not None:
        s += 20 if gm >= 0.40 else 12 if gm >= 0.25 else 6 if gm >= 0.15 else 0
    if gm_cv is not None:
        s += 15 if gm_cv <= 0.15 else 8 if gm_cv <= 0.30 else 2
        if gm_cv > 0.30:
            reasons.append(f"毛利率变异系数 {gm_cv:.2f} > 0.3（定价权不稳）")
    if cash is not None:
        s += 15 if cash >= 1.0 else 10 if cash >= 0.8 else 4 if cash >= 0.5 else 0
        if cash < 0.5:
            reasons.append(f"现金流/净利润 {cash:.2f} < 0.5（利润含金量低）")

    lv = "A" if s >= 75 else "B" if s >= 60 else "C" if s >= 40 else "D"
    text = {"A": "宽护城河（可做中线底仓，回撤敢加）",
            "B": "较优质（可小仓位做中线）",
            "C": "一般（只做短线，不做底仓）",
            "D": "无护城河（**只做事件/情绪，禁做底仓**）"}[lv]
    return {"level": lv, "score": round(s, 1), "text": text, "reasons": reasons,
            "cap_mult": 1.0, "hold_as_core": lv in ("A", "B"),
            "overnight_ok": lv != "D", "metrics": metrics}


def blowup_window(forecast_group: Optional[str], days_to_deadline: Optional[int] = None,
                  config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """业绩暴雷开关：**预告为负** 或 **财报截止日前 N 日且无预告** → 禁隔夜/禁接力。

    days_to_deadline: 距下一个法定披露截止日的交易日数（M5 `disclosure_flags` 提供）。
    """
    c = dict(((config or CONFIG).get("fundamental") or {}))
    win = int(c.get("blowup_window_days", 5))
    g = (forecast_group or "unknown").lower()
    if g == "bad":
        return {"block_overnight": True, "block_relay": True, "window": win,
                "text": "预告为负（预减/首亏/增亏）：**禁隔夜、禁接力**，持有不超过 2 日"}
    if days_to_deadline is not None and 0 <= days_to_deadline <= win and g == "unknown":
        return {"block_overnight": True, "block_relay": False, "window": win,
                "text": f"距财报截止 {days_to_deadline} 个交易日且无预告：**不留隔夜**（信息不对称峰值）"}
    return {"block_overnight": False, "block_relay": False, "window": win,
            "text": "无暴雷窗口约束"}


def format_quality_line(res: Mapping[str, Any]) -> str:
    """一行日报：C1 护城河档位 + 关键读数。"""
    if not res:
        return "C1: 数据缺失"
    m = res.get("metrics") or {}

    def p(v):
        return "n/a" if v is None else f"{v:.1%}"

    def f2(v):
        return "n/a" if v is None else f"{v:.2f}"

    if res.get("level") == "unknown":
        return "C1: unknown（无财务数据 → 不做底仓）"
    return (f"C1: {res.get('level')}（{res.get('score')} 分）| "
            f"ROE {p(m.get('roe_mean'))}（变异 {f2(m.get('roe_cv'))}）/ "
            f"毛利率 {p(m.get('gm_mean'))}（变异 {f2(m.get('gm_cv'))}）/ "
            f"现金流/利润 {f2(m.get('cash_mean'))}")


# ---------------------------------------------------------------------------
# C2 成长性与加速度
#   与 C1 的分工：C1 问"利润真不真"，C2 问"增长快不快、在加速还是减速"。
#   数据现实：接口只给**同比增速(%)**，不给营收/利润绝对值 -> **CAGR 不可直接算**，
#            本模块用"近 4 期均值增速"替代，并在文档里标注。
# ---------------------------------------------------------------------------
GROWTH_LEVELS = ("high_growth", "steady", "slowing", "declining", "turnaround", "unknown")

GROWTH_TEXT: Dict[str, str] = {
    "high_growth": "高增长（≥30% 且在加速）：中线核心，短线只作背景",
    "steady": "稳健增长（15%~30%）：可跟踪",
    "slowing": "增速放缓（<15% 或环比下滑）：中线降级，短线不追",
    "declining": "负增长：**不进中线池**，短线只做事件",
    "turnaround": "**增速拐点（由负转正）**：预期差最大的一类",
    "unknown": "无数据：不做成长判断",
}


def growth_metrics(fin_df: Optional[pd.DataFrame], periods: int = 4) -> Dict[str, Any]:
    """从财务指标表算成长读数（默认最近 4 期）。

    返回：`g_profit_latest` / `g_profit_prev` / `accel`（百分点）/
          `g_profit_avg` / `g_rev_latest` / `persist`（近 periods 期增速>15% 的占比）
    """
    f = parse_financials(fin_df)
    if f.empty:
        return {"available": False, "reason": "无财务数据"}

    def _series(col: str) -> pd.Series:
        if col not in f.columns:
            return pd.Series(dtype=float)
        return pd.to_numeric(f[col], errors="coerce").dropna()

    prof = _series("profit_yoy")
    rev = _series("revenue_yoy")
    if prof.empty and rev.empty:
        return {"available": False, "reason": "无增速数据"}

    src = prof if not prof.empty else rev
    g_latest = float(src.iloc[0])
    g_prev = float(src.iloc[1]) if len(src) > 1 else None
    accel = (g_latest - g_prev) if g_prev is not None else None
    head = src.head(periods)
    persist = float((head >= 0.15).mean()) if len(head) else None
    return {"available": True, "latest_date": str(f["date"].iloc[0])[:10],
            "g_profit_latest": g_latest,
            "g_profit_prev": g_prev,
            "accel": (None if accel is None else round(accel, 4)),
            "g_profit_avg": round(float(head.mean()), 4),
            "g_rev_latest": (float(rev.iloc[0]) if not rev.empty else None),
            "persist": (None if persist is None else round(persist, 2)),
            "source": "profit_yoy" if not prof.empty else "revenue_yoy"}


def growth_level(metrics: Optional[Dict[str, Any]],
                 config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """成长五档 + 拐点标记。

    **短线唯一用法是 `turnaround`（由负转正）**：它对应最大的预期差；
    `high_growth` 对短线只是背景（高增速通常已被定价）。
    """
    if not metrics or not metrics.get("available"):
        return {"level": "unknown", "score": 0.0, "text": GROWTH_TEXT["unknown"],
                "turnaround": False, "accel": None, "cap_mult": 1.0}

    g = metrics.get("g_profit_latest")
    gp = metrics.get("g_profit_prev")
    accel = metrics.get("accel")
    if g is None:
        return {"level": "unknown", "score": 0.0, "text": GROWTH_TEXT["unknown"],
                "turnaround": False, "accel": None, "cap_mult": 1.0}

    turnaround = bool(g > 0 and gp is not None and gp < 0)
    if turnaround:
        lv = "turnaround"
    elif g >= 0.30 and (accel is None or accel >= 0):
        lv = "high_growth"
    elif g >= 0.15:
        lv = "steady"
    elif g >= 0:
        lv = "slowing"
    else:
        lv = "declining"

    # 排序分（只用于"同类里谁更好"的排序，不进总仓位）
    score = {"turnaround": 2.0, "high_growth": 1.0, "steady": 0.5,
             "slowing": -0.5, "declining": -1.0, "unknown": 0.0}[lv]
    if accel is not None:
        score += 0.5 if accel >= 0.10 else (-0.5 if accel <= -0.10 else 0.0)
    return {"level": lv, "score": round(score, 2), "text": GROWTH_TEXT[lv],
            "turnaround": turnaround, "accel": accel, "cap_mult": 1.0,
            "actions": (["可做事件（拐点预期差）", "可提高排序权重"] if turnaround
                        else ["按情绪与板块执行"])}


def format_growth_line(res: Mapping[str, Any]) -> str:
    """一行日报：C2 成长档位 + 增速/加速度。"""
    if not res:
        return "C2: 数据缺失"
    if res.get("level") == "unknown":
        return "C2: unknown（无增速数据）"

    def p(v):
        return "n/a" if v is None else f"{v:+.1%}"

    a = res.get("accel")
    a_txt = "n/a" if a is None else f"{a * 100:+.1f}pct"
    flag = " ⚡拐点" if res.get("turnaround") else ""
    return (f"C2: {res.get('level')}{flag}（{res.get('score')}）| "
            f"利润增速 {p(res.get('g_profit_latest'))}（环比 {a_txt}）")
