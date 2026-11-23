"""C 层 / 第 13 章：强势股 11 因子评分（A1~A11）。

[与文档 13.2 的差异（有意为之）]
    13.2 早先把 11 项权重写死、缺失项按 0.75 归一（等于默认缺失项得 0 分，
    对"封单/人气/资金流拿不到"的票是**系统性低估**）。
    本模块改为**通用归一**：

        score = 100 × Σ_{k∈已计入} w_k·x_k / Σ_{k∈已计入} w_k

    → 缺什么就不计什么，不会把"没有数据"当成"表现差"；
      返回值里显式给出 `used` / `missing`，便于审稿与回测分组。

[11 项（权重先验，[可调参数]）]
    A1  ma_bullish                     15%  均线多头
    A2  pct_chg_5d（/0.20 截断）        15%  多日涨幅
    A3  is_new_high                    10%  N 日新高
    A4  volume_ratio > 1.2 或 vol_pullback 15% 量价配合
    A5  limit_up_20d（/2 截断）         10%  涨停基因
    A6  0.05 ≤ turnover_5d ≤ 0.20      10%  换手适中
    A7  seal_ratio（/0.02 截断）         5%  封板质量（需调用方给封单额）
    A8  theme_purity                    5%  题材纯正度（可传 theme_type 结果）
    A9  main_net_inflow_5d > 0           5%  资金流入
    A10 popularity_rank ≤ 100            5%  人气排名
    A11 break_key_level                  5%  突破关键位
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional, Union

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.factors.technical import add_indicators
from src.utils import get_limit_pct

logger = logging.getLogger(__name__)

FACTORS = ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10", "A11")

DEFAULT_WEIGHTS: Dict[str, float] = {
    "A1": 0.15, "A2": 0.15, "A3": 0.10, "A4": 0.15, "A5": 0.10, "A6": 0.10,
    "A7": 0.05, "A8": 0.05, "A9": 0.05, "A10": 0.05, "A11": 0.05,
}

# 题材类型 → 纯正度（0~1）。这是**规则映射**，不是估值：只用于给"名称梗/科学叙事"降权。
THEME_PURITY: Dict[str, float] = {
    "industry": 1.00,        # 客观行业：逻辑最纯
    "industry_chain": 1.00,  # 有商品价格/库存
    "concept_tech": 0.80,    # 有产业路径
    "concept_policy": 0.60,  # 政策可验证但落地慢
    "concept_science": 0.25, # 不可证伪
    "name_meme": 0.00,       # 名称梗：无主张
    "unknown": 0.50,
}

GRADE_TEXT = {"S": "极强（龙头级）", "A": "强势", "B": "中性偏强（只观察）", "C": "弱势（不参与）"}
# reverse 方向下同一分数含义相反：S = 原分最低（最该关注），C = 原分最高（最不该追）
GRADE_TEXT_REV = {"S": "最该关注（原分最低）", "A": "值得关注", "B": "中性", "C": "最不该关注（原分最高）"}


def _num(value: Any) -> Optional[float]:
    """转 float；None/NaN/不可解析 → None（**不是 0**）。"""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if not np.isfinite(v) else v


def _clip01(v: float) -> float:
    return float(min(1.0, max(0.0, v)))


def theme_purity(theme: Union[None, str, Mapping[str, Any], float],
                 config: Optional[Mapping[str, Any]] = None) -> Optional[float]:
    """题材纯正度：可传 `classify_theme()` 的返回字典、类型字符串，或直接给 0~1 的数。"""
    if theme is None:
        return None
    if isinstance(theme, (int, float, np.integer, np.floating)):
        return _clip01(float(theme))
    table = dict(((config or CONFIG).get("strong_score") or {}).get("theme_purity") or THEME_PURITY)
    key = theme.get("type") if isinstance(theme, Mapping) else str(theme)
    key = str(key or "unknown").lower()
    return _clip01(float(table.get(key, table.get("unknown", 0.5))))


def stock_score(
    row: Mapping[str, Any],
    *,
    seal_ratio: Optional[float] = None,
    theme: Union[None, str, Mapping[str, Any], float] = None,
    main_net_inflow_5d: Optional[float] = None,
    popularity_rank: Optional[float] = None,
    break_key_level: Optional[bool] = None,
    vol_pullback: Optional[bool] = None,
    direction: Optional[str] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """按 13.2 给一只票打分（0~100）。

    `row` 的键用**代码列名**：`ma_bullish` / `pct_chg_5d` / `is_new_high` /
    `volume_ratio` / `limit_up_20d` / `turnover_5d`（或 `turnover`）。
    缺失的键 → 该项不计入（返回在 `missing` 里），**不会当成 0 分**。

    `direction`：`"raw"`（原分=强度，越高越强）/ `"reverse"`（反向分 = 100 − 原分）。
    缺省读 `config.strong_score.direction`；实测（见 13.2）三期 IC 均为负 → 默认 `reverse`。
    无论方向如何，返回值都保留 `raw_score`，便于审计。
    """
    cfg = dict(((config or CONFIG).get("strong_score") or {}))
    weights = {k: float(v) for k, v in (cfg.get("weights") or DEFAULT_WEIGHTS).items()}
    band = cfg.get("turnover_band") or [0.05, 0.20]
    lo_turn, hi_turn = float(band[0]), float(band[1])
    vol_high = float(cfg.get("vol_high", 1.2))
    pct_cap = float(cfg.get("pct_5d_cap", 0.20))
    seal_cap = float(cfg.get("seal_ratio_cap", 0.02))
    pop_rank = float(cfg.get("popularity_rank_max", 100))

    ma_bull = row.get("ma_bullish")
    if ma_bull is None:                     # 短历史（<250 日）没有完整口径时退回核心 3 条
        ma_bull = row.get("ma_bullish_short")
    pct5 = _num(row.get("pct_chg_5d"))
    new_high = row.get("is_new_high")
    vr = _num(row.get("volume_ratio"))
    lu20 = _num(row.get("limit_up_20d"))
    turn = _num(row.get("turnover_5d")) if row.get("turnover_5d") is not None else _num(row.get("turnover"))
    seal = _num(seal_ratio)
    purity = theme_purity(theme, config)
    inflow = _num(main_net_inflow_5d)
    pop = _num(popularity_rank)
    brk = break_key_level

    comp: Dict[str, Optional[float]] = {}
    comp["A1"] = None if ma_bull is None else (1.0 if bool(ma_bull) else 0.0)
    comp["A2"] = None if pct5 is None else _clip01(pct5 / pct_cap if pct_cap else 0.0)
    comp["A3"] = None if new_high is None else (1.0 if bool(new_high) else 0.0)
    if vr is None and vol_pullback is None:
        comp["A4"] = None
    else:
        hit = bool(vr is not None and vr > vol_high) or bool(vol_pullback)
        comp["A4"] = 1.0 if hit else 0.0
    comp["A5"] = None if lu20 is None else _clip01(lu20 / 2.0)
    comp["A6"] = None if turn is None else (1.0 if lo_turn <= turn <= hi_turn else 0.0)
    comp["A7"] = None if seal is None else _clip01(seal / seal_cap if seal_cap else 0.0)
    comp["A8"] = purity
    comp["A9"] = None if inflow is None else (1.0 if inflow > 0 else 0.0)
    comp["A10"] = None if pop is None else (1.0 if pop <= pop_rank else 0.0)
    comp["A11"] = None if brk is None else (1.0 if bool(brk) else 0.0)

    used = [k for k in FACTORS if comp.get(k) is not None]
    missing = [k for k in FACTORS if comp.get(k) is None]
    wsum = sum(weights.get(k, 0.0) for k in used)
    raw = (100.0 * sum(weights.get(k, 0.0) * float(comp[k]) for k in used) / wsum) if wsum > 0 else 0.0

    d = str(direction or cfg.get("direction") or "raw").lower()
    if d not in ("raw", "reverse"):
        d = "raw"
    score = (100.0 - raw) if d == "reverse" else raw

    grades = dict(cfg.get("grade") or {"S": 80, "A": 60, "B": 40})
    if score >= float(grades.get("S", 80)):
        g = "S"
    elif score >= float(grades.get("A", 60)):
        g = "A"
    elif score >= float(grades.get("B", 40)):
        g = "B"
    else:
        g = "C"

    return {
        "score": round(float(score), 1),
        "raw_score": round(float(raw), 1),
        "direction": d,
        "grade": g,
        "grade_text": (GRADE_TEXT_REV if d == "reverse" else GRADE_TEXT)[g],
        "open_ok": bool(score >= float(cfg.get("open_threshold", 60))),
        "used": used,
        "missing": missing,
        "weight_sum": round(float(wsum), 4),
        "components": {k: (None if comp[k] is None else round(float(comp[k]), 4)) for k in FACTORS},
    }


def break_key_level_series(df: pd.DataFrame, window: int = 60) -> pd.Series:
    """突破关键位（首次突破前 N 日高点，**不含当日**，无未来函数）。"""
    d = standardize_daily(df)
    if d.empty or len(d) < 12:
        return pd.Series(dtype=bool)
    c = pd.to_numeric(d["close"], errors="coerce")
    h = pd.to_numeric(d["high"], errors="coerce")
    mp = max(5, int(window) // 2)
    prev_high = h.rolling(int(window), min_periods=mp).max().shift(1)
    out = (c > prev_high) & (c.shift(1) <= prev_high)
    return out.fillna(False).rename("break_key_level")


def format_score_line(res: Mapping[str, Any]) -> str:
    """日报一行：方向 / 分数 / 等级 / 计入项 / 缺失项 / 原分。"""
    if not res:
        return "13.2: 数据缺失"
    miss = ",".join(res.get("missing") or []) or "无"
    tag = "反向" if res.get("direction") == "reverse" else "原分"
    raw = res.get("raw_score")
    raw_txt = "" if raw is None or tag == "原分" else f"｜原分 {raw}"
    return (f"13.2[{tag}]: {res.get('score')} 分（{res.get('grade')}·{res.get('grade_text')}）"
            f"｜计入 {len(res.get('used') or [])}/11｜缺 {miss}{raw_txt}")


# ---------------------------------------------------------------------------
# A7 / A9 / A10 的数据通路（输入仍由调用方取，模块只做解析与判定）
#   A7 seal_ratio  ← 涨停池的「封板资金 / 流通市值」
#   A9 inflow_5d   ← 个股资金流「主力净流入-净额」近 5 日合计
#   A10 hot_rank   ← 人气榜「当前排名」
# 全部容错：缺列/空表 → None（→ 该项不计入，不影响归一）
# ---------------------------------------------------------------------------
_SEAL_COLS = ("封板资金", "封单额", "封单资金", "封单金额")
_MKTCAP_COLS = ("流通市值", "自由流通市值")
_FLOW_COLS = ("主力净流入-净额", "主力净流入", "main_net_inflow", "net_main_inflow")
_FLOW_DATE_COLS = ("日期", "date")
_HOT_CODE_COLS = ("代码", "股票代码", "code")
_HOT_RANK_COLS = ("当前排名", "排名", "rank")


def _pick_num(row: Mapping[str, Any], cols) -> Optional[float]:
    for c in cols:
        if c in row:
            v = _num(row.get(c))
            if v is not None:
                return v
    return None


def seal_ratio_from_row(row: Mapping[str, Any]) -> Optional[float]:
    """涨停池一行 → 封单额/流通市值（A7）。两列缺一即 None。"""
    fund = _pick_num(row, _SEAL_COLS)
    cap = _pick_num(row, _MKTCAP_COLS)
    if fund is None or cap is None or cap <= 0:
        return None
    return fund / cap


def inflow_5d_from_df(df: pd.DataFrame, asof: Optional[Any] = None,
                      window: int = 5) -> Optional[float]:
    """个股资金流表 → 近 N 日「主力净流入」合计（A9）。单位与接口一致（元）。"""
    if df is None or getattr(df, "empty", True):
        return None
    d = df.copy()
    col = next((c for c in _FLOW_COLS if c in d.columns), None)
    if col is None:
        return None
    date_col = next((c for c in _FLOW_DATE_COLS if c in d.columns), None)
    if date_col is not None:
        d[date_col] = pd.to_datetime(d[date_col], errors="coerce")
        d = d.sort_values(date_col)
        if asof is not None:
            d = d[d[date_col] <= pd.Timestamp(asof)]
    vals = pd.to_numeric(d[col], errors="coerce").dropna()
    if vals.empty:
        return None
    return float(vals.tail(int(window)).sum())


def hot_rank_map(df: pd.DataFrame) -> Dict[str, int]:
    """人气榜 → {代码: 排名}（A10）。无匹配列 → 空字典。"""
    if df is None or getattr(df, "empty", True):
        return {}
    code_col = next((c for c in _HOT_CODE_COLS if c in df.columns), None)
    rank_col = next((c for c in _HOT_RANK_COLS if c in df.columns), None)
    if code_col is None or rank_col is None:
        return {}
    out: Dict[str, int] = {}
    for code, rank in zip(df[code_col].astype(str), pd.to_numeric(df[rank_col], errors="coerce")):
        if pd.isna(rank):
            continue
        out[str(code).zfill(6)] = int(rank)
    return out


# ---------------------------------------------------------------------------
# 从日线抽 6 个核心输入（A1~A6）+ 逐日评分
#   向量化版本，供日报"候选首票"与回测脚本使用；与 `stock_score` 同权重、同截断，
#   只是没有 A7~A11（那 5 项权重 0.25 通过归一自动剔除）。
# ---------------------------------------------------------------------------
def _prep(df: pd.DataFrame, code: str = "", config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """标准化 + 指标 + A5 涨停计数 + A6 5 日均换手。"""
    sel = dict(((config or CONFIG).get("selection") or {}))
    win = int(sel.get("new_high_window", 60))
    d = add_indicators(df, new_high_window=win)
    if d.empty:
        return d
    lim = get_limit_pct(code or "600000") - 0.005
    pct = pd.to_numeric(d["pct_chg"], errors="coerce") / 100.0     # 标准 schema 是百分数
    d["is_limit_up"] = pct >= lim
    d["limit_up_20d"] = d["is_limit_up"].rolling(20, min_periods=5).sum()
    d["turnover_5d"] = pd.to_numeric(d["turnover"], errors="coerce").rolling(5).mean()
    return d


def features_from_daily(df: pd.DataFrame, code: str = "",
                        config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """最新一日 → `stock_score` 需要的 6 个核心输入（缺失项为 None）。"""
    d = _prep(df, code, config)
    if d.empty:
        return {}
    r = d.iloc[-1]

    def _f(key: str) -> Optional[float]:
        return _num(r.get(key))

    def _b(key: str) -> Optional[bool]:
        v = r.get(key)
        return None if v is None or (isinstance(v, float) and pd.isna(v)) else bool(v)

    return {
        "ma_bullish": _b("ma_bullish"),
        "ma_bullish_short": _b("ma_bullish_short"),
        "pct_chg_5d": _f("pct_chg_5d"),
        "is_new_high": _b("is_new_high"),
        "volume_ratio": _f("volume_ratio"),
        "limit_up_20d": _f("limit_up_20d"),
        "turnover_5d": _f("turnover_5d"),
    }


def score_series(df: pd.DataFrame, code: str = "",
                 config: Optional[Mapping[str, Any]] = None,
                 direction: Optional[str] = None) -> pd.Series:
    """逐日 6 因子得分（0~100，与 `stock_score` 同权重、同截断；方向可切换）。"""
    d = _prep(df, code, config)
    if d.empty:
        return pd.Series(dtype=float)
    cfg = dict(((config or CONFIG).get("strong_score") or {}))
    band = cfg.get("turnover_band") or [0.05, 0.20]
    lo_turn, hi_turn = float(band[0]), float(band[1])
    vol_high = float(cfg.get("vol_high", 1.2))
    pct_cap = float(cfg.get("pct_5d_cap", 0.20))
    w = dict(cfg.get("weights") or DEFAULT_WEIGHTS)

    a1 = d["ma_bullish"].astype(float)
    a2 = (pd.to_numeric(d["pct_chg_5d"], errors="coerce") / pct_cap).clip(0, 1)
    a3 = d["is_new_high"].astype(float)
    a4 = (pd.to_numeric(d["volume_ratio"], errors="coerce") > vol_high).astype(float)
    a5 = (pd.to_numeric(d["limit_up_20d"], errors="coerce") / 2.0).clip(0, 1)
    t5 = pd.to_numeric(d["turnover_5d"], errors="coerce")
    a6 = ((t5 >= lo_turn) & (t5 <= hi_turn)).astype(float)

    num = (w["A1"] * a1 + w["A2"] * a2 + w["A3"] * a3
           + w["A4"] * a4 + w["A5"] * a5 + w["A6"] * a6)
    den = sum(w[k] for k in ("A1", "A2", "A3", "A4", "A5", "A6"))
    out = (100.0 * num / den).round(1)      # 与 stock_score 同为 1 位小数
    d_dir = str(direction or cfg.get("direction") or "raw").lower()
    if d_dir == "reverse":
        out = (100.0 - out).round(1)
    out.index = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    return out.rename("stk_strong_score")


def score_from_daily(df: pd.DataFrame, code: str = "",
                     seal_ratio: Optional[float] = None,
                     theme: Union[None, str, Mapping[str, Any], float] = None,
                     main_net_inflow_5d: Optional[float] = None,
                     popularity_rank: Optional[float] = None,
                     direction: Optional[str] = None,
                     config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """日线 + 可选 4 个外部输入 → 11 因子评分（日报/单票体检用）。"""
    feats = features_from_daily(df, code, config)
    if not feats:
        return {}
    brk: Optional[bool] = None
    try:
        flags = break_key_level_series(df)
        if not flags.empty:
            brk = bool(flags.iloc[-1])
    except Exception:  # noqa: BLE001
        brk = None
    return stock_score(feats, seal_ratio=seal_ratio, theme=theme,
                       main_net_inflow_5d=main_net_inflow_5d,
                       popularity_rank=popularity_rank,
                       break_key_level=brk, direction=direction, config=config)


