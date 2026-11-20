"""大盘量价形态识别（P1~P8）：量（分歧程度）× 价（博弈结果）× 位置（趋势阶段）。

口径来源：docs/A股短线交易知识问答.md 第 2 章；阈值全部取自 config["pattern"]（[需回测校准]）。

优先级（同日命中多个时取唯一形态，doc 2.3.3）：
    P8 天量天价 > P7 地量地价 > P5 放量滞涨 > P1 放量上涨
    > P3 放量下跌 > P2 缩量上涨 > P4 缩量下跌 > P6 缩量横盘

多日确认（doc 2.3.4）：默认要求最近 N 日形态一致，否则标记 P0（混沌）。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily

logger = logging.getLogger(__name__)

PATTERN_NAMES: Dict[str, str] = {
    "P0": "混沌/无信号",
    "P1": "放量上涨",
    "P2": "缩量上涨",
    "P3": "放量下跌",
    "P4": "缩量下跌",
    "P5": "放量滞涨",
    "P6": "缩量横盘",
    "P7": "地量地价",
    "P8": "天量天价",
}

PATTERN_ACTION: Dict[str, str] = {
    "P0": "等待",
    "P1": "进攻",
    "P2": "谨慎持有",
    "P3": "撤退",
    "P4": "观察/潜伏",
    "P5": "减仓",
    "P6": "等待",
    "P7": "潜伏",
    "P8": "清仓",
}

# 从高到低
PATTERN_PRIORITY: Sequence[str] = ("P8", "P7", "P5", "P1", "P3", "P2", "P4", "P6")


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("pattern") or {}))


def compute_features(
    df: pd.DataFrame,
    config: Optional[Mapping[str, Any]] = None,
) -> pd.DataFrame:
    """计算 mkt_* 特征列（向量化，最后一行为最新交易日）。

    新增列：
        mkt_pct_chg      涨跌幅（小数，0.01 = 1%）
        mkt_vol_ratio    量比（当日量 / 前 N 日均量）
        mkt_pos_{20/60}  位置（0~1，>0.8 高位，<0.2 低位）
        mkt_upper_shadow 上影线（相对开盘价）
        mkt_vol_pctile   当日量在近 M 日中的分位（0~1）
    """
    c = _cfg(config)
    d = standardize_daily(df)
    if d.empty:
        return d
    out = d.copy()
    close = out["close"]

    out["mkt_pct_chg"] = close.pct_change()

    vw = max(1, int(c.get("volume_window", 5)))
    vol_ma = out["volume"].shift(1).rolling(vw, min_periods=max(1, vw // 2)).mean()
    out["mkt_vol_ratio"] = out["volume"] / vol_ma.replace(0, pd.NA)

    for w in (int(c.get("pos_short", 20)), int(c.get("pos_long", 60))):
        min_p = max(2, w // 2)
        mn = close.rolling(w, min_periods=min_p).min()
        mx = close.rolling(w, min_periods=min_p).max()
        span = (mx - mn).replace(0, pd.NA)
        out[f"mkt_pos_{w}"] = (close - mn) / span

    body_top = out[["open", "close"]].max(axis=1)
    out["mkt_upper_shadow"] = (out["high"] - body_top) / out["open"].replace(0, pd.NA)

    pw = int(c.get("pctile_window", 250))
    mp = int(c.get("pctile_min_periods", 60))
    out["mkt_vol_pctile"] = out["volume"].rolling(pw, min_periods=mp).apply(
        lambda a: float((a <= a[-1]).mean()), raw=True
    )
    return out


def _conditions(feat: pd.DataFrame, c: Dict[str, Any]) -> Dict[str, pd.Series]:
    """8 种形态的布尔条件（P0 为兜底，不在此列出）。"""
    pct_th = float(c.get("pct_threshold", 0.005))
    vol_high = float(c.get("vol_high", 1.2))
    vol_low = float(c.get("vol_low", 0.8))
    vol_spike = float(c.get("vol_spike", 1.5))
    ush = float(c.get("upper_shadow_threshold", 0.01))
    p_high = float(c.get("pctile_high", 0.95))
    p_low = float(c.get("pctile_low", 0.10))
    pos_high = float(c.get("pos_high", 0.80))
    pos_low = float(c.get("pos_low", 0.20))
    trend_pos_max = float(c.get("trend_pos_max", 0.70))

    pct = feat["mkt_pct_chg"]
    vr = feat["mkt_vol_ratio"]
    pos_s = feat[f"mkt_pos_{int(c.get('pos_short', 20))}"]
    pos_l = feat[f"mkt_pos_{int(c.get('pos_long', 60))}"]
    pip = feat["mkt_vol_pctile"]
    up = feat["mkt_upper_shadow"]

    def _b(s: pd.Series) -> pd.Series:
        return s.fillna(False).astype(bool)

    return {
        "P8": _b((pip >= p_high) & (pos_l > pos_high)),
        "P7": _b((pip <= p_low) & (pos_l < pos_low)),
        "P5": _b((vr > vol_spike) & (pct.abs() < pct_th) & (up > ush)),
        "P1": _b((pct > pct_th) & (vr > vol_high) & (pos_s < trend_pos_max)),
        "P3": _b((pct < -pct_th) & (vr > vol_high)),
        "P2": _b((pct > pct_th) & (vr < vol_low)),
        "P4": _b((pct < -pct_th) & (vr < vol_low)),
        "P6": _b((vr < vol_low) & (pct.abs() < pct_th)),
    }


def tag_patterns(
    df: pd.DataFrame,
    config: Optional[Mapping[str, Any]] = None,
) -> pd.DataFrame:
    """给日线逐行标记形态（新增列 mkt_pattern / mkt_pattern_name）。"""
    c = _cfg(config)
    feat = compute_features(df, config)
    if feat.empty:
        return feat
    conds = _conditions(feat, c)
    out = pd.Series("P0", index=feat.index, dtype=object)
    # 优先级低的先写，高的覆盖 -> 保证同日只保留唯一形态
    for code in reversed(PATTERN_PRIORITY):
        out[conds[code]] = code
    feat["mkt_pattern"] = out
    feat["mkt_pattern_name"] = out.map(PATTERN_NAMES)
    return feat


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else round(f, 6)


def _row_result(code: str, feat: pd.Series, matched: List[str]) -> Dict[str, Any]:
    return {
        "pattern": code,
        "name": PATTERN_NAMES.get(code, code),
        "action": PATTERN_ACTION.get(code, "等待"),
        "matched": matched,
        "features": {
            "pct_chg": _num(feat.get("mkt_pct_chg")),
            "vol_ratio": _num(feat.get("mkt_vol_ratio")),
            "pos_20": _num(feat.get(f"mkt_pos_20")),
            "pos_60": _num(feat.get(f"mkt_pos_60")),
            "upper_shadow": _num(feat.get("mkt_upper_shadow")),
            "vol_pctile": _num(feat.get("mkt_vol_pctile")),
        },
        "date": feat.get("date"),
    }


def classify_row(
    feat: pd.Series,
    config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """对单行特征判定形态（单日，不做多日确认）。"""
    c = _cfg(config)
    frame = feat.to_frame().T
    for col in (
        "mkt_pct_chg", "mkt_vol_ratio", "mkt_upper_shadow", "mkt_vol_pctile",
        f"mkt_pos_{int(c.get('pos_short', 20))}", f"mkt_pos_{int(c.get('pos_long', 60))}",
    ):
        if col not in frame.columns:
            frame[col] = float("nan")
    conds = _conditions(frame, c)
    matched = [code for code in PATTERN_PRIORITY if bool(conds[code].iloc[0])]
    code = matched[0] if matched else "P0"
    return _row_result(code, feat, matched)


def confirm_pattern(days: Sequence[str], strict: bool = True) -> str:
    """多日确认（doc 2.3.4）。

    strict=True  : 最近 N 日完全一致才算确认，否则 P0（混沌）
    strict=False : 取众数；并列时返回 P0
    """
    seq = [d for d in days if d]
    if not seq:
        return "P0"
    if strict:
        return seq[0] if all(d == seq[0] for d in seq) else "P0"
    counts: Dict[str, int] = {}
    for d in seq:
        counts[d] = counts.get(d, 0) + 1
    top = max(counts.values())
    winners = [d for d, n in counts.items() if n == top]
    return winners[0] if len(winners) == 1 else "P0"


def classify_pattern(
    df: pd.DataFrame,
    config: Optional[Mapping[str, Any]] = None,
    strict: bool = True,
) -> Dict[str, Any]:
    """最新交易日的形态（含多日确认结果）。

    返回:
        pattern    : 确认后的形态（P0 表示混沌）
        raw_pattern: 最新单日形态
        confirmed  : 是否被多日确认
        series     : 最近 N 日的形态序列
        name / action / features / matched
    """
    c = _cfg(config)
    tagged = tag_patterns(df, config)
    if tagged.empty:
        return {
            "pattern": "P0", "raw_pattern": "P0", "confirmed": False, "series": [],
            "name": PATTERN_NAMES["P0"], "action": PATTERN_ACTION["P0"],
            "matched": [], "features": {}, "date": None,
        }
    win = max(1, int(c.get("confirm_window", 3)))
    series = [str(x) for x in tagged.tail(win)["mkt_pattern"].tolist()]
    last = tagged.iloc[-1]
    raw = classify_row(last, config)
    confirmed_code = confirm_pattern(series, strict=strict)
    if confirmed_code == raw["pattern"]:
        result = dict(raw)
        result["pattern"] = confirmed_code
        result["confirmed"] = True
    else:
        result = {
            "pattern": confirmed_code,
            "name": PATTERN_NAMES.get(confirmed_code, confirmed_code),
            "action": PATTERN_ACTION.get(confirmed_code, "等待"),
            "matched": raw["matched"],
            "features": raw["features"],
            "date": raw["date"],
            "confirmed": False,
        }
    result["raw_pattern"] = raw["pattern"]
    result["series"] = series
    return result


def pattern_series(
    df: pd.DataFrame,
    config: Optional[Mapping[str, Any]] = None,
) -> pd.Series:
    """逐日形态序列（回测用，不做多日确认）。"""
    tagged = tag_patterns(df, config)
    if tagged.empty:
        return pd.Series(dtype=object)
    return tagged["mkt_pattern"]

