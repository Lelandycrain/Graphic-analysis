"""M3 政策面：政策事件的**级别 × 方向 × 衰减**（催化层，不改仓位乘数）。

为什么和"交易制度"放一起但分开算：
    制度 = 硬约束（能不能做、涨跌停、T+1、费用），是规则；
    政策 = 事件催化（支持/限制某方向），是**排序与偏好**，不是闸门。

分级（[硬约束]=规则；级别=经验，[需回测校准]）：
    L1 = 政治局会议 / 中央经济工作会议 / 国新办重磅发布会   -> 3 分
    L2 = 国常会 / 部委（证监会、发改委、工信部等）文件       -> 2 分
    L3 = 地方 / 行业协会 / 单个部门表态                      -> 1 分
    方向：support(+1) / restrict(-1)

压力值（对某个交易日 t）：
    pressure(t) = Σ  grade_i × direction_i × 0.5 ** (days_since_i / half_life)
    半衰期默认 20 个自然日（[可调参数]）——政策效应会衰减，不能一直算作利好。

输出只用于：① 日报提示；② 板块池加分/回避排序（I4/I5 的辅助）。
**不提供 cap 乘数**——没有证据前不加约束（与 M1/M2/M6 的教训一致）。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG, PROJECT_ROOT

logger = logging.getLogger(__name__)

GRADE_SCORE: Dict[str, int] = {"L1": 3, "L2": 2, "L3": 1}
DIRECTION_SIGN: Dict[str, int] = {"support": 1, "restrict": -1}
POLICY_CSV = PROJECT_ROOT / "data" / "macro" / "policy.csv"


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("policy") or {}))


def load_policy_events(path: Optional[str | Path] = None) -> pd.DataFrame:
    """读取政策事件表：date,grade,target,direction,note。缺失返回空表。"""
    p = Path(path) if path else Path(_cfg().get("policy_path") or POLICY_CSV)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    if not p.exists():
        return pd.DataFrame(columns=["date", "grade", "target", "direction", "note"])
    try:
        d = pd.read_csv(p)
        d.columns = [str(c).strip().lower() for c in d.columns]
        if "date" not in d.columns:
            return pd.DataFrame(columns=["date", "grade", "target", "direction", "note"])
        d["date"] = pd.to_datetime(d["date"], errors="coerce")
        d["grade"] = d.get("grade", "L2").astype(str).str.upper().str.strip()
        d["direction"] = d.get("direction", "support").astype(str).str.lower().str.strip()
        d["score"] = d["grade"].map(GRADE_SCORE).fillna(2).astype(int) * \
            d["direction"].map(DIRECTION_SIGN).fillna(1).astype(int)
        return d.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    except Exception as e:  # noqa: BLE001
        logger.warning("读取政策事件失败 %s: %s", p, e)
        return pd.DataFrame(columns=["date", "grade", "target", "direction", "note"])


def policy_pressure(
    dates: pd.Index,
    events: Optional[pd.DataFrame] = None,
    half_life_days: Optional[float] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> pd.Series:
    """每个交易日的政策压力（衰减加权，正=支持，负=限制）。"""
    c = _cfg(config)
    hl = float(half_life_days if half_life_days is not None else c.get("half_life_days", 20))
    ev = events if events is not None else load_policy_events()
    idx = pd.DatetimeIndex(pd.to_datetime(dates)).normalize()
    out = pd.Series(0.0, index=idx)
    if ev is None or ev.empty or hl <= 0:
        return out
    for _, row in ev.iterrows():
        d = pd.Timestamp(row["date"]).normalize()
        later = idx[idx >= d]
        if len(later) == 0:
            continue
        days = (later - d).days.to_numpy(dtype=float)
        out.loc[later] += float(row["score"]) * np.power(0.5, days / hl)
    return out


def policy_snapshot(
    date: Optional[pd.Timestamp | str] = None,
    events: Optional[pd.DataFrame] = None,
    lookback_days: int = 30,
    config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """当日政策状态：压力值 + 近 N 天事件 + 受影响方向（提示用，不改仓位）。"""
    c = _cfg(config)
    d = pd.Timestamp(date) if date is not None else pd.Timestamp.today()
    ev = events if events is not None else load_policy_events()
    if ev is None or ev.empty:
        return {"as_of": str(d)[:10], "pressure": 0.0, "regime": "unknown",
                "recent": [], "targets": [], "cap_mult": 1.0,
                "text": "政策事件表为空（data/macro/policy.csv）"}
    pr = float(policy_pressure(pd.DatetimeIndex([d]), ev, config=config).iloc[0])
    lo = d - pd.Timedelta(days=int(lookback_days))
    recent = ev[(ev["date"] >= lo) & (ev["date"] <= d)]
    targets = sorted({str(t) for t in recent.get("target", pd.Series(dtype=str)).dropna()})
    regime = "support" if pr >= 1.0 else ("restrict" if pr <= -1.0 else "neutral")
    text = (f"{regime}（压力 {pr:+.1f}）｜近 {lookback_days} 天 {len(recent)} 条"
            + (f"｜关注：{'、'.join(targets[:5])}" if targets else ""))
    return {"as_of": str(d)[:10], "pressure": round(pr, 2), "regime": regime,
            "recent": recent.tail(8).to_dict("records"), "targets": targets,
            "cap_mult": 1.0, "text": text}


def sector_policy_bias(
    sector: str,
    snapshot: Optional[Mapping[str, Any]] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> float:
    """某个板块的政策偏向分数（用于板块池排序，不直接进仓位）。

    命中近 N 天政策事件的 target（字符串包含匹配）→ 压力值；否则 0。
    """
    snap = dict(snapshot) if snapshot is not None else policy_snapshot(config=config)
    if not sector:
        return 0.0
    hit = [t for t in snap.get("targets", []) if sector in str(t) or str(t) in sector]
    return float(snap.get("pressure", 0.0)) if hit else 0.0
