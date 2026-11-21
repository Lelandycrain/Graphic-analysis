"""M2 国内货币与信用条件：价格型（LPR/回购）+ 数量型（M1/M2/社融）。

数据可用性（2026-11-21 实测 akshare）：
    ✅ macro_china_lpr()          -> LPR1Y / LPR5Y（日频，2019-08 起）
    ✅ repo_rate_query()          -> FR001/FR007/FR014（回购定盘利率，≈DR007；748 行）
    ✅ rate_interbank(...)        -> Shibor 隔夜（5025 行，2006 起，可做长历史代理）
    ✅ macro_china_money_supply() -> M2/M1 同比（月频，2008 起）
    ✅ macro_china_shrzgm()       -> 社融增量（月频，需自算 12M 滚动同比）
    ✅ bond_zh_us_rate()          -> 中国国债 10Y（日频）

四个读数（全部可算）：
    fr007_chg_bp_20d  资金面相对 20 日均值的变化（bp，正=收紧）
    m1_minus_m2       M1 同比 − M2 同比（百分点，负=资金不活化/需求弱）
    m2_yoy            M2 同比（%）
    tsf_yoy           社融 12 个月滚动同比（%）

定档（0~9 触发分，分高=紧）：easy / neutral / tight / credit_crunch
作用：只改 **仓位乘数 + 风格偏向**，不进选股打分（与 M1/M6 同构，避免重复计权）。
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG

logger = logging.getLogger(__name__)

REGIMES = ("easy", "neutral", "tight", "credit_crunch")

REGIME_TEXT: Dict[str, str] = {
    "easy": "货币信用双宽：贴现率下行 + 信用扩张，题材/小盘弹性放大",
    "neutral": "中性：按情绪与板块阶段执行，不做额外宏观加减仓",
    "tight": "货币/信用偏紧：资金成本抬升，降杠杆、只做低吸、控制隔夜",
    "credit_crunch": "信用收缩（宽货币紧信用）：只做防御/红利，禁题材追高",
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("credit") or {}))


def _month_to_date(v: Any) -> Optional[pd.Timestamp]:
    """'2008年01月份' / '202602' / '2026-02' -> 月末日期（保守：取当月最后一天）。"""
    s = str(v).strip()
    m = re.match(r"(\d{4})\D*?(\d{1,2})", s)
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    if not (1990 <= y <= 2100 and 1 <= mo <= 12):
        return None
    return pd.Timestamp(year=y, month=mo, day=1) + pd.offsets.MonthEnd(0)


def _uniq(s: Optional[pd.Series]) -> Optional[pd.Series]:
    if s is None or s.empty:
        return s
    s = pd.to_numeric(s, errors="coerce").dropna()
    return s[~s.index.duplicated(keep="last")].sort_index()


def fetch_credit_panel(
    start_date: str = "20150101",
    end_date: Optional[str] = None,
) -> pd.DataFrame:
    """取 M2 面板（每个接口独立 try，失败只降级）。返回列：lpr1y/lpr5y/fr007/shibor_on/m2_yoy/m1_yoy/tsf_yoy/cn10y"""
    import akshare as ak

    parts: Dict[str, pd.Series] = {}

    try:
        d = ak.macro_china_lpr()
        d["TRADE_DATE"] = pd.to_datetime(d["TRADE_DATE"], errors="coerce")
        d = d.dropna(subset=["TRADE_DATE"]).set_index("TRADE_DATE").sort_index()
        parts["lpr1y"] = _uniq(d["LPR1Y"])
        parts["lpr5y"] = _uniq(d["LPR5Y"])
    except Exception as e:  # noqa: BLE001
        logger.warning("LPR 获取失败: %s", e)

    try:
        r = ak.repo_rate_query()
        r["date"] = pd.to_datetime(r["date"], errors="coerce")
        parts["fr007"] = _uniq(r.dropna(subset=["date"]).set_index("date")["FR007"])
    except Exception as e:  # noqa: BLE001
        logger.warning("FR007 获取失败: %s", e)

    try:
        s = ak.rate_interbank(market="上海银行同业拆借市场", symbol="Shibor人民币", indicator="隔夜")
        s["报告日"] = pd.to_datetime(s["报告日"], errors="coerce")
        parts["shibor_on"] = _uniq(s.dropna(subset=["报告日"]).set_index("报告日")["利率"])
    except Exception as e:  # noqa: BLE001
        logger.warning("Shibor 获取失败: %s", e)

    try:
        m = ak.macro_china_money_supply()
        m["dt"] = m["月份"].map(_month_to_date)
        m = m.dropna(subset=["dt"]).set_index("dt").sort_index()
        parts["m2_yoy"] = _uniq(m["货币和准货币(M2)-同比增长"])
        parts["m1_yoy"] = _uniq(m["货币(M1)-同比增长"])
    except Exception as e:  # noqa: BLE001
        logger.warning("货币供应获取失败: %s", e)

    try:
        t = ak.macro_china_shrzgm()
        t["dt"] = t["月份"].map(_month_to_date)
        t = t.dropna(subset=["dt"]).set_index("dt").sort_index()
        inc = pd.to_numeric(t["社会融资规模增量"], errors="coerce").dropna()
        roll = inc.rolling(12, min_periods=12).sum()
        yoy = (roll / roll.shift(12) - 1.0) * 100.0
        # 增量口径噪声大（单月扰动），做 3 期平滑后再用
        parts["tsf_yoy"] = _uniq(yoy.rolling(3, min_periods=1).mean().dropna())
    except Exception as e:  # noqa: BLE001
        logger.warning("社融获取失败: %s", e)

    try:
        b = ak.bond_zh_us_rate(start_date=start_date)
        b["日期"] = pd.to_datetime(b["日期"], errors="coerce")
        b = b.dropna(subset=["日期"]).set_index("日期").sort_index()
        parts["cn10y"] = _uniq(b["中国国债收益率10年"])
    except Exception as e:  # noqa: BLE001
        logger.warning("中国国债收益率获取失败: %s", e)

    if not parts:
        return pd.DataFrame()
    panel = pd.concat(parts, axis=1).sort_index()
    panel = panel[~panel.index.duplicated(keep="last")]
    lo = pd.to_datetime(start_date, errors="coerce")
    if lo is not None and not pd.isna(lo):
        panel = panel[panel.index >= lo]
    # 日频指标顺延；月频指标最多顺延 40 天（跨月）
    daily_cols = [c for c in ("lpr1y", "lpr5y", "fr007", "shibor_on", "cn10y") if c in panel.columns]
    month_cols = [c for c in ("m2_yoy", "m1_yoy", "tsf_yoy") if c in panel.columns]
    if daily_cols:
        panel[daily_cols] = panel[daily_cols].ffill(limit=10)
    if month_cols:
        panel[month_cols] = panel[month_cols].ffill(limit=40)
    return panel


def credit_features(panel: pd.DataFrame, config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """把面板压成 4 个可算读数（缺列则为 None）。"""
    c = _cfg(config)
    lb = int(c.get("lookback", 20))
    out: Dict[str, Any] = {"as_of": None, "lpr1y": None, "lpr5y": None, "lpr_cut_90d": False,
                           "fr007_level": None, "fr007_ma20": None, "fr007_chg_bp_20d": None,
                           "m2_yoy": None, "m1_yoy": None, "m1_minus_m2": None,
                           "tsf_yoy": None, "cn10y": None}
    if panel is None or panel.empty:
        return out

    def col(name: str) -> Optional[pd.Series]:
        if name not in panel.columns:
            return None
        s = pd.to_numeric(panel[name], errors="coerce").dropna()
        return s if not s.empty else None

    lpr = col("lpr1y")
    fr = col("fr007")
    if fr is None:
        fr = col("shibor_on")
    m2, m1, tsf, cn10 = col("m2_yoy"), col("m1_yoy"), col("tsf_yoy"), col("cn10y")

    if lpr is not None:
        out["lpr1y"] = round(float(lpr.iloc[-1]), 4)
        lpr5 = col("lpr5y")
        if lpr5 is not None:
            out["lpr5y"] = round(float(lpr5.iloc[-1]), 4)
        window = lpr[lpr.index >= lpr.index[-1] - pd.Timedelta(days=90)]
        out["lpr_cut_90d"] = bool(len(window) > 1 and float(window.min()) < float(window.iloc[0]) - 1e-9)

    if fr is not None:
        out["fr007_level"] = round(float(fr.iloc[-1]), 4)
        out["fr007_ma20"] = round(float(fr.tail(lb).mean()), 4)
        n = min(lb, len(fr) - 1)
        if n > 0:
            out["fr007_chg_bp_20d"] = round(float((fr.iloc[-1] - fr.iloc[-n - 1]) * 100.0), 1)

    if m2 is not None:
        out["m2_yoy"] = round(float(m2.iloc[-1]), 2)
    if m1 is not None:
        out["m1_yoy"] = round(float(m1.iloc[-1]), 2)
    if out["m1_yoy"] is not None and out["m2_yoy"] is not None:
        out["m1_minus_m2"] = round(float(out["m1_yoy"] - out["m2_yoy"]), 2)
    if tsf is not None:
        out["tsf_yoy"] = round(float(tsf.iloc[-1]), 2)
    if cn10 is not None:
        out["cn10y"] = round(float(cn10.iloc[-1]), 4)

    stamps = [s.index[-1] for s in (lpr, fr, m2, tsf, cn10) if s is not None]
    if stamps:
        out["as_of"] = str(max(stamps))[:10]
    return out


def credit_score(features: Dict[str, Any], config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """0~9 触发分（分高=紧）-> 四档 regime -> 仓位乘数。

    计分（每项独立可复算）：
        FR007 相对 20 日均值 +30bp -> 2 分；+15bp -> 1 分；水平 >= 2.5% 再 +1
        M1−M2 剪刀差 <= -5pct -> 2 分；<= -2pct -> 1 分（资金不活化）
        M2 同比 <= 8% -> 2 分；<= 10% -> 1 分
        社融 12M 同比 <= 8% -> 2 分；<= 10% -> 1 分
        LPR 90 天内下调 -> -1 分（宽松）
    定档：>=5 credit_crunch；>=3 tight；>=1 neutral；否则 easy
    """
    c = _cfg(config)
    fr2 = float(c.get("fr007_bp_2", 30.0))
    fr1 = float(c.get("fr007_bp_1", 15.0))
    fr_high = float(c.get("fr007_high", 2.5))
    gap2 = float(c.get("m1_m2_gap_2", -5.0))
    gap1 = float(c.get("m1_m2_gap_1", -2.0))
    m2_2 = float(c.get("m2_yoy_2", 7.0))
    m2_1 = float(c.get("m2_yoy_1", 9.0))
    tsf_2 = float(c.get("tsf_yoy_2", -5.0))
    tsf_1 = float(c.get("tsf_yoy_1", 0.0))

    pts: Dict[str, int] = {}
    fr_chg = features.get("fr007_chg_bp_20d")
    fr_lv = features.get("fr007_level")
    p = 0
    if fr_chg is not None:
        p = 2 if fr_chg >= fr2 else (1 if fr_chg >= fr1 else 0)
        if fr_lv is not None and fr_lv >= fr_high:
            p += 1
    pts["fr007"] = p

    gap = features.get("m1_minus_m2")
    pts["m1_m2"] = 0 if gap is None else (2 if gap <= gap2 else (1 if gap <= gap1 else 0))

    m2 = features.get("m2_yoy")
    pts["m2"] = 0 if m2 is None else (2 if m2 <= m2_2 else (1 if m2 <= m2_1 else 0))

    tsf = features.get("tsf_yoy")
    pts["tsf"] = 0 if tsf is None else (2 if tsf <= tsf_2 else (1 if tsf <= tsf_1 else 0))

    total = max(0, int(sum(pts.values()) - (1 if features.get("lpr_cut_90d") else 0)))
    if total >= 5:
        regime = "credit_crunch"
    elif total >= 3:
        regime = "tight"
    elif total >= 1:
        regime = "neutral"
    else:
        regime = "easy"

    reasons: List[str] = []
    if fr_chg is not None and fr_chg >= fr2:
        reasons.append(f"FR007 20日 {fr_chg:+.0f}bp（>= {fr2:.0f}bp）资金面收紧")
    if gap is not None and gap <= gap2:
        reasons.append(f"M1−M2 剪刀差 {gap:.1f}pct（<= {gap2:.1f}）资金不活化")
    if m2 is not None and m2 <= m2_2:
        reasons.append(f"M2 同比 {m2:.1f}%（<= {m2_2:.0f}%）信用扩张偏弱")
    if tsf is not None and tsf <= tsf_2:
        reasons.append(f"社融 12M 同比 {tsf:.1f}%（<= {tsf_2:.0f}%）")
    if features.get("lpr_cut_90d"):
        reasons.append("近 90 天 LPR 下调（宽松，-1 分）")
    if not reasons:
        reasons.append("无收紧信号")

    cap_map = dict(c.get("cap_mult") or {})
    cap_mult = float(cap_map.get(regime, {"easy": 1.0, "neutral": 1.0,
                                          "tight": 1.0, "credit_crunch": 1.0}.get(regime, 1.0)))
    hold_map = dict(c.get("max_hold_days") or {})
    max_hold = hold_map.get(regime)
    return {"points": total, "regime": regime, "cap_mult": cap_mult,
            "max_hold_days": None if max_hold is None else int(max_hold),
            "detail": pts, "reasons": reasons}


def credit_playbook(regime: str) -> Dict[str, Any]:
    """档位 -> 风格偏向 + 持有期（用于选股/执行，不改评分）。"""
    key = regime if regime in REGIMES else "neutral"
    style = {"easy": "题材/小盘优先（可放宽市值上限）",
             "neutral": "按情绪与板块阶段决定",
             "tight": "偏大市值与低杠杆题材；不做高换手接力",
             "credit_crunch": "防御（红利/低估值），不参与题材炒作"}[key]
    c = _cfg()
    cap_map = dict(c.get("cap_mult") or {})
    cap_mult = float(cap_map.get(key, {"easy": 1.0, "neutral": 1.0,
                                       "tight": 1.0, "credit_crunch": 1.0}.get(key, 1.0)))
    hold_map = dict(c.get("max_hold_days") or {})
    max_hold = hold_map.get(key)
    return {"regime": key, "cap_mult": cap_mult,
            "max_hold_days": None if max_hold is None else int(max_hold),
            "style": style, "text": REGIME_TEXT[key]}


def credit_feature_series(panel: pd.DataFrame, config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """逐日读数（每行只用 ≤ 当日的数据），用于历史分档验证。"""
    c = _cfg(config)
    lb = int(c.get("lookback", 20))
    cols = ["lpr1y", "fr007_level", "fr007_chg_bp_20d", "m2_yoy", "m1_yoy",
            "m1_minus_m2", "tsf_yoy", "lpr_cut_90d"]
    if panel is None or panel.empty:
        return pd.DataFrame(columns=cols)
    df = panel.sort_index()
    out = pd.DataFrame(index=df.index)

    lpr = pd.to_numeric(df.get("lpr1y"), errors="coerce")
    fr = pd.to_numeric(df.get("fr007"), errors="coerce")
    if fr is None or fr.notna().sum() == 0:
        fr = pd.to_numeric(df.get("shibor_on"), errors="coerce")
    m2 = pd.to_numeric(df.get("m2_yoy"), errors="coerce")
    m1 = pd.to_numeric(df.get("m1_yoy"), errors="coerce")
    tsf = pd.to_numeric(df.get("tsf_yoy"), errors="coerce")

    out["lpr1y"] = lpr if lpr is not None else float("nan")
    out["fr007_level"] = fr if fr is not None else float("nan")
    out["fr007_chg_bp_20d"] = ((fr - fr.shift(lb)) * 100.0) if fr is not None else float("nan")
    out["m2_yoy"] = m2 if m2 is not None else float("nan")
    out["m1_yoy"] = m1 if m1 is not None else float("nan")
    out["m1_minus_m2"] = (m1 - m2) if (m1 is not None and m2 is not None) else float("nan")
    out["tsf_yoy"] = tsf if tsf is not None else float("nan")
    # 近 90 天是否下调（日频索引下 shift 60 ≈ 90 个自然日）
    if lpr is not None:
        out["lpr_cut_90d"] = (lpr < (lpr.shift(60) - 1e-9)).fillna(False)
    else:
        out["lpr_cut_90d"] = False
    return out[cols]


def credit_regime_series(
    panel: pd.DataFrame,
    config: Optional[Mapping[str, Any]] = None,
    shift_bars: int = 1,
) -> pd.Series:
    """逐日 regime（index=date）。shift_bars=1 -> T 日只可用 T−1 的宏观数据。"""
    feats = credit_feature_series(panel, config)
    if feats.empty:
        return pd.Series(dtype=object)
    vals = []
    for _, row in feats.iterrows():
        f = {}
        for k, v in row.items():
            if k == "lpr_cut_90d":
                f[k] = bool(v) if pd.notna(v) else False
            else:
                f[k] = None if pd.isna(v) else float(v)
        vals.append(credit_score(f, config).get("regime", "neutral"))
    s = pd.Series(vals, index=feats.index, dtype=object)
    if shift_bars > 0:
        s = s.shift(shift_bars)
    return s.dropna()


def credit_snapshot(
    panel: Optional[pd.DataFrame] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """一步到位：取数（可选）→ 特征 → 打分 → 动作。"""
    if panel is None:
        try:
            panel = fetch_credit_panel()
        except Exception as e:  # noqa: BLE001
            logger.warning("M2 取数失败，降级：%s", e)
            panel = pd.DataFrame()
    feats = credit_features(panel, config)
    scored = credit_score(feats, config)
    play = credit_playbook(scored["regime"])
    return {**feats, **scored, **play}


def format_credit_line(snapshot: Mapping[str, Any]) -> str:
    """日报一行（缺项显示 n/a，不做假）。"""
    if not snapshot:
        return "M2: 数据缺失"

    def f(v, fmt="{:.2f}"):
        return "n/a" if v is None else fmt.format(v)

    return (f"M2: {snapshot.get('regime')} (points {snapshot.get('points')}/9, "
            f"cap×{snapshot.get('cap_mult')}) | "
            f"LPR1Y {f(snapshot.get('lpr1y'))} / FR007 {f(snapshot.get('fr007_level'))}"
            f"(20d {f(snapshot.get('fr007_chg_bp_20d'), '{:+.0f}')}bp) | "
            f"M1−M2 {f(snapshot.get('m1_minus_m2'), '{:+.1f}')}pct / "
            f"M2 {f(snapshot.get('m2_yoy'), '{:.1f}')}% / "
            f"社融12M {f(snapshot.get('tsf_yoy'), '{:.1f}')}%")



