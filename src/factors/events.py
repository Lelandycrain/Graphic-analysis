"""E 层（事件与黑天鹅）：把"新闻冲击"转成可执行的开关。

为什么单独一层（而不是塞进 M1）：
    M1 用 20 日变化衡量"趋势性松紧"，对黑天鹅**当天**反应不过来
    （实测 2020-02-03 QVIX 5 日 +15.1、2022-04-25 单日 +7.2，而 20 日窗口要一个月才反应过来）。
    但事件又不能各自建一套模型，否则与 M1 重复计权 -> 因此做成**覆盖层**：
    作用在同一组输出上（cap 乘数 + 模式白名单 + 隔夜规则），合成时取更严格的一侧（min）。

两类事件，两种处理：
    ① 可日历化（FOMC/CPI/非农/大选/两会/OPEC）：事前 N 天**降隔夜敞口**，不盲目降 cap；
    ② 突发冲击（战争/恐袭/流动性危机/监管突变）：事后按**跳变幅度 + 方向**分级，
       且必须区分 "恐慌"（跌 + 波动升）与 "亢奋"（涨 + 波动升，如 2024-09-30 QVIX +36）。

关键实测（2019–2023 分位）：
    QVIX 1 日 p99 = +4.21；QVIX 5 日 p99 = +10.05
    人民币中间价 1 日 p99 = +0.66%；美债 10Y 1 日 p1 = −15bp（避险买债）
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG, PROJECT_ROOT

logger = logging.getLogger(__name__)

LEVELS = ("none", "euphoria", "minor", "major", "crisis")
LEVEL_ORDER = {k: i for i, k in enumerate(LEVELS)}

# 事件类型 -> 基础严重度（1=提示 2=重要 3=危机级）
EVENT_SEVERITY: Dict[str, int] = {
    "FOMC": 2, "CPI": 2, "NFP": 1, "GDP": 1, "PMI": 1,
    "ELECTION": 3, "WAR": 3, "CRISIS": 3, "SANCTION": 2,
    "OPEC": 2, "POLICY": 2, "REFORM": 2, "OTHER": 1,
}

LEVEL_TEXT: Dict[str, str] = {
    "none": "无异常冲击：按 M1 与情绪执行",
    "euphoria": "波动放大且方向向上（亢奋）：不降档；实测 T+1 +3.4% 但 T+3 −1.3%（p=0.002）-> **T+3 前必须离场**",
    "minor": "局部冲击：只提示，不缩减仓位、不限模式",
    "major": "重大冲击（跌 + 波动/汇率异动）：实测按天 cluster T+1 +6.1%(p=0.032)/T+5 +14.2%(p=0.020) -> **跌透即机会，不缩仓、不回避打板**",
    "crisis": "危机级冲击（QVIX 5日+15 或水平≥38）：均值无显著负（3 天，p=0.14），但打板 T+1 中位 −5.2%/胜率 25% -> **不缩总仓，只禁追高、单票≤10%**",
}

CALENDAR_CSV = PROJECT_ROOT / "data" / "macro" / "events.csv"


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("events") or {}))


def load_event_calendar(path: Optional[str | Path] = None) -> pd.DataFrame:
    """事件日历：date,type,severity(可选),note。缺失返回空表。"""
    p = Path(path) if path else Path(_cfg().get("calendar_path") or CALENDAR_CSV)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    if not p.exists():
        return pd.DataFrame(columns=["date", "type", "severity", "note"])
    try:
        d = pd.read_csv(p)
        d.columns = [str(c).strip().lower() for c in d.columns]
        if "date" not in d.columns:
            return pd.DataFrame(columns=["date", "type", "severity", "note"])
        d["date"] = pd.to_datetime(d["date"], errors="coerce")
        d["type"] = d.get("type", "OTHER").astype(str).str.upper().str.strip()
        if "severity" in d.columns:
            d["severity"] = pd.to_numeric(d["severity"], errors="coerce")
        else:
            d["severity"] = np.nan
        d["severity"] = d["severity"].fillna(d["type"].map(EVENT_SEVERITY)).fillna(1).astype(int)
        return d.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    except Exception as e:  # noqa: BLE001
        logger.warning("读取事件日历失败 %s: %s", p, e)
        return pd.DataFrame(columns=["date", "type", "severity", "note"])


def event_pressure(
    dates: pd.Index,
    calendar: Optional[pd.DataFrame] = None,
    before_days: int = 1,
    after_days: int = 0,
) -> pd.Series:
    """每个交易日附近（T−before ~ T+after）的最大事件严重度（0=无）。"""
    cal = calendar if calendar is not None else load_event_calendar()
    idx = pd.DatetimeIndex(pd.to_datetime(dates)).normalize()
    out = pd.Series(0, index=idx, dtype=int)
    if cal is None or cal.empty:
        return out
    for _, ev in cal.iterrows():
        d = pd.Timestamp(ev["date"]).normalize()
        sev = int(ev["severity"])
        lo = d - pd.Timedelta(days=max(0, before_days))
        hi = d + pd.Timedelta(days=max(0, after_days))
        mask = (idx >= lo) & (idx <= hi)
        if mask.any():
            out.loc[mask] = np.maximum(out.loc[mask], sev)
    return out


def shock_series(
    panel: pd.DataFrame,
    index_ret: Optional[pd.Series] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> pd.DataFrame:
    """逐日冲击检测（只用当日及以前数据）。

    列：qvix_1d / qvix_5d / cny_1d / us10y_1d_bp / direction / level
    """
    c = _cfg(config)
    if panel is None or panel.empty:
        return pd.DataFrame(columns=["qvix_1d", "qvix_5d", "cny_1d", "us10y_1d_bp", "direction", "level"])

    df = panel.sort_index()
    qvix = df["qvix_50"] if "qvix_50" in df.columns else df.get("qvix_300")
    cny = df.get("cny")
    us = df.get("us10y")

    out = pd.DataFrame(index=df.index)
    out["qvix_level"] = qvix if qvix is not None else np.nan
    out["qvix_1d"] = qvix.diff() if qvix is not None else np.nan
    out["qvix_5d"] = qvix.diff(5) if qvix is not None else np.nan
    out["cny_1d"] = cny.pct_change() if cny is not None else np.nan
    out["us10y_1d_bp"] = (us.diff() * 100.0) if us is not None else np.nan
    if index_ret is not None:
        r = pd.Series(index_ret).copy()
        r.index = pd.to_datetime(r.index)
        out["index_ret"] = r.reindex(out.index).ffill(limit=1)
    else:
        out["index_ret"] = np.nan

    up1 = float(c.get("qvix_1d_major", 4.0))
    up5 = float(c.get("qvix_5d_major", 10.0))
    up5_crisis = float(c.get("qvix_5d_crisis", 15.0))
    fx = float(c.get("cny_1d_major", 0.006))
    relief = float(c.get("us10y_1d_relief_bp", -15.0))
    lv_major = float(c.get("qvix_level_major", 30.0))
    lv_crisis = float(c.get("qvix_level_crisis", 38.0))

    q1, q5 = out["qvix_1d"], out["qvix_5d"]
    q_level = out["qvix_level"]
    surging = (q1 >= up1) | (q5 >= up5) | (q_level >= lv_major)
    down = out["index_ret"] < 0
    up = out["index_ret"] > 0
    fx_shock = out["cny_1d"] >= fx
    relief_shock = out["us10y_1d_bp"] <= relief

    level = pd.Series("none", index=out.index, dtype=object)
    level[surging.fillna(False) & up.fillna(False)] = "euphoria"
    level[(surging.fillna(False) | fx_shock.fillna(False)) & down.fillna(False)] = "major"
    crisis_mask = ((q5.fillna(-99) >= up5_crisis) | (q_level.fillna(-99) >= lv_crisis)) & down.fillna(False)
    level[crisis_mask] = "crisis"
    # 只有"避险买债"、A股未跌：提示级（如 2023-03-10 硅谷银行，A 股无感）
    only_relief = (relief_shock.fillna(False)) & (~surging.fillna(False)) & (~down.fillna(False))
    level[only_relief & (level == "none")] = "minor"
    # 方向未知时保守降为 minor（不假装是 major 也不假装无风险）
    unknown_dir = out["index_ret"].isna()
    level[unknown_dir & (level == "none") & surging.fillna(False)] = "minor"
    level[(level == "major") & unknown_dir] = "minor"
    level[(level == "crisis") & unknown_dir] = "major"
    out["level"] = level
    return out


def calendar_level(pressure: pd.Series) -> pd.Series:
    """事件日历压力（0/1/2/3）-> 等级标签。只用于**隔夜提示**，不直接降 cap。"""
    mapping = {0: "none", 1: "minor", 2: "minor", 3: "major"}
    return pressure.map(lambda v: mapping.get(int(v), "none"))


def combine_levels(*levels) -> pd.Series:
    """多组等级取最严（用于"日历事件 vs 突发冲击"合成）。"""
    series = [pd.Series(x) if not isinstance(x, pd.Series) else x for x in levels if x is not None]
    if not series:
        return pd.Series(dtype=object)
    df = pd.concat(series, axis=1)
    codes = df.apply(lambda r: max((int(LEVEL_ORDER.get(v, 0)) for v in r if isinstance(v, str)), default=0),
                     axis=1)
    return codes.map(lambda i: LEVELS[int(min(max(i, 0), len(LEVELS) - 1))])


def event_cap_mult(level: str, config: Optional[Mapping[str, Any]] = None) -> float:
    c = _cfg(config)
    # 实测（2024-01~2026-11，600 只/5522 事件，**按天 cluster 检验**）：
    #   major  T+1 +6.08%(p=0.032) / T+5 +14.16%(p=0.020)  -> 显著为正，绝不打折
    #   crisis T+1 −0.74%(p=0.144, 仅 3 天) / T+3 +9.69%(p=0.044) -> 无"减仓"证据
    # 因此**所有档位 cap 均为 1.0**；风险控制改由"模式白名单 + 单票上限"承担（见 event_playbook）。
    default = {"none": 1.0, "euphoria": 1.0, "minor": 1.0, "major": 1.0, "crisis": 1.0}
    m = dict(c.get("cap_mult") or default)
    return float(m.get(level, default.get(level, 1.0)))


def event_playbook(level: str) -> Dict[str, Any]:
    key = level if level in LEVELS else "none"
    all_ok = {"打板": True, "半路": True, "低吸": True, "弱转强": True}
    modes = {"none": dict(all_ok), "euphoria": dict(all_ok), "minor": dict(all_ok),
             "major": dict(all_ok),
             # crisis：禁"追高类"（打板/半路/弱转强），保留低吸。
             # 依据：crisis 日打板 T+1 中位数 −5.17%、胜率 25%（分布左尾），
             # 但**均值**按天 cluster 后不显著 -> 不该靠"减总仓位"解决，而该靠"不追高"解决。
             "crisis": {"打板": False, "半路": False, "低吸": True, "弱转强": False}}[key]
    overnight = {"none": "允许隔夜", "euphoria": "允许隔夜（**T+3 前必须离场**）", "minor": "允许隔夜",
                 "major": "允许隔夜（跌透后次日多为反弹）",
                 "crisis": "允许但单票 ≤10%（禁打板过夜）"}[key]
    return {"level": key, "cap_mult": event_cap_mult(key), "modes": modes,
            "overnight": overnight, "text": LEVEL_TEXT[key]}


def final_cap(
    cycle_cap: float,
    macro_mult: Optional[float] = None,
    event_level: Optional[str] = None,
) -> float:
    """情绪 cap × min(M1 乘数, 事件乘数)。

    用 min 而不是相乘：两个开关测的是同一件事（风险偏好），相乘会双重打折。
    """
    m = 1.0 if macro_mult is None else float(macro_mult)
    e = event_cap_mult(event_level) if event_level else 1.0
    return max(0.0, float(cycle_cap) * min(m, e))


def event_snapshot(
    panel: Optional[pd.DataFrame] = None,
    index_ret: Optional[pd.Series] = None,
    calendar: Optional[pd.DataFrame] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """当日事件状态（给日报/闸门用）：日历压力 + 突发冲击，取更严。"""
    if panel is None:
        try:
            from src.factors.macro import fetch_macro_panel
            panel = fetch_macro_panel()
        except Exception as e:  # noqa: BLE001
            logger.warning("E 层取数失败，降级为 none：%s", e)
            panel = pd.DataFrame()
    if panel is None or panel.empty:
        return {**event_playbook("none"), "as_of": None, "detail": {}}
    shock = shock_series(panel, index_ret=index_ret, config=config)
    if shock.empty:
        return {**event_playbook("none"), "as_of": None, "detail": {}}
    last = shock.iloc[-1]
    cal = calendar if calendar is not None else load_event_calendar()
    c = _cfg(config)
    pressure = event_pressure(shock.index, cal, before_days=int(c.get("before_days", 1)),
                              after_days=int(c.get("after_days", 0)))
    cal_lv = calendar_level(pressure).iloc[-1] if len(pressure) else "none"
    combined = combine_levels(pd.Series([last["level"]], index=[shock.index[-1]]),
                              pd.Series([cal_lv], index=[shock.index[-1]])).iloc[0]
    snap = event_playbook(combined)
    snap["as_of"] = str(shock.index[-1])[:10]
    snap["shock_level"] = last["level"]
    snap["calendar_level"] = cal_lv
    snap["detail"] = {k: (None if pd.isna(last[k]) else round(float(last[k]), 4))
                      for k in ("qvix_level", "qvix_1d", "qvix_5d", "cny_1d", "us10y_1d_bp")}
    return snap


def shock_performance(
    events: pd.DataFrame,
    levels: pd.Series,
    horizon: int = 1,
    n_perm: int = 1000,
    baseline: str = "none",
) -> pd.DataFrame:
    """按事件等级统计事件收益（复用 Welch t + 置换检验），baseline 默认 none。"""
    from src.research.macro_regime_study import permutation_p, welch_t

    if events is None or events.empty or levels is None or levels.empty:
        return pd.DataFrame()
    col = f"ret_{horizon}d"
    if col not in events.columns:
        return pd.DataFrame()
    ev = events.copy()
    ev["date"] = pd.to_datetime(ev["date"])
    lv = levels.copy()
    lv.index = pd.to_datetime(lv.index)
    lv = lv[~lv.index.duplicated(keep="last")]
    ev["level"] = ev["date"].map(lv)
    ev = ev.dropna(subset=["level", col])
    if ev.empty:
        return pd.DataFrame()

    base = ev.loc[ev["level"] == baseline, col].to_numpy(dtype=float)
    rows: List[Dict[str, Any]] = []
    for lvl in LEVELS + ("unknown",):
        sub = ev.loc[ev["level"] == lvl, col]
        if sub.empty:
            continue
        arr = sub.to_numpy(dtype=float)
        row: Dict[str, Any] = {
            "level": lvl, "n_events": int(len(arr)),
            "mean_ret": round(float(arr.mean()), 5),
            "median_ret": round(float(np.median(arr)), 5),
            "win_rate": round(float((arr > 0).mean()), 4),
        }
        if lvl != baseline and len(base) > 1:
            row["gap_vs_baseline"] = round(float(arr.mean() - base.mean()), 5)
            row["t"] = round(welch_t(arr, base), 2)
            row["p"] = round(permutation_p(arr, base, n_perm=n_perm), 4)
        rows.append(row)
    return pd.DataFrame(rows)

