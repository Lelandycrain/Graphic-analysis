"""M5 时间日历：交易日历 / 长假 / 财报窗口 / 交割日 / 指数调仓 / 解禁高峰。

[与 M6 的分工（重要，避免重复计权）]
    M6 = **不可预知**的冲击（战争、关税、突发危机）+ 少量可日历化事件的分级
    M5 = **必然发生、周期固定、可提前数月知道**的结构性日历：
         交易日历 / 长假 / 财报披露窗口 / 期货·期权交割 / 指数调仓 / 解禁
    M5 的输出只有两种形态：
        ① blackout（禁区：不新开仓 / 不留隔夜）
        ② notice（提示：降杠杆、避免追高）
    **不产生仓位乘数**（实测支持见 docs/因素专项_M5_时间日历.md §10）。

[核心洞察]
    长假不需要手工维护：**从交易日历的"工作日缺口"即可自动推导**（2025 国庆 6 个工作日、
    2026 春节 6 个工作日均被正确识别）。这消除了"手工日历必然漏事件"的问题。
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import pandas as pd

from src.config import CONFIG

logger = logging.getLogger(__name__)

LEVELS = ("none", "notice", "blackout")

# 长假名称推断 [可调]：1 月下旬起算春节（2025-01-28、2026-02 等）
def _holiday_name(start: pd.Timestamp) -> str:
    m, dd = start.month, start.day
    if m == 1:
        return "春节" if dd >= 15 else "元旦"
    if m == 2:
        return "春节"
    if m == 4:
        return "清明"
    if m == 5:
        return "劳动节"
    if m == 6:
        return "端午"
    if m == 9:
        return "中秋"
    if m == 10:
        return "国庆"
    return "停市"


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("calendar") or {}))


def _cache_path(config: Optional[Mapping[str, Any]] = None) -> Path:
    c = _cfg(config)
    p = Path(c.get("cache_path", "data/cache/trade_dates.pkl"))
    return p if p.is_absolute() else Path.cwd() / p


def load_trade_dates(
    start: Optional[str] = None,
    end: Optional[str] = None,
    refresh: bool = False,
    config: Optional[Mapping[str, Any]] = None,
) -> pd.DatetimeIndex:
    """交易日历（Sina，1990-12-19 ~ 未来年份末）。缓存为 pkl，7 天有效期由调用方控制。"""
    p = _cache_path(config)
    dates: Optional[pd.DatetimeIndex] = None
    if not refresh and p.exists():
        try:
            cached = pd.read_pickle(p)
            dates = pd.DatetimeIndex(pd.to_datetime(cached))
        except Exception as e:  # noqa: BLE001
            logger.debug("交易日历缓存读取失败: %s", e)
            dates = None
    if dates is None or len(dates) == 0:
        import akshare as ak

        df = ak.tool_trade_date_hist_sina()
        col = "trade_date" if "trade_date" in df.columns else df.columns[0]
        dates = pd.DatetimeIndex(pd.to_datetime(df[col]).dropna()).sort_values()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            pd.to_pickle(dates, p)
        except Exception as e:  # noqa: BLE001
            logger.debug("交易日历缓存写入失败: %s", e)
    if start:
        dates = dates[dates >= pd.Timestamp(start)]
    if end:
        dates = dates[dates <= pd.Timestamp(end)]
    return dates


def is_trading_day(date: Any, dates: Optional[pd.DatetimeIndex] = None,
                   config: Optional[Mapping[str, Any]] = None) -> bool:
    d = pd.Timestamp(date).normalize()
    cal = dates if dates is not None else load_trade_dates(config=config)
    return bool(len(cal) and d in set(cal))


def shift_trade_day(date: Any, n: int = 1, dates: Optional[pd.DatetimeIndex] = None,
                    config: Optional[Mapping[str, Any]] = None) -> Optional[pd.Timestamp]:
    """按交易日前后移动（n>0 向后，n<0 向前）。越界返回 None。"""
    cal = dates if dates is not None else load_trade_dates(config=config)
    if not len(cal):
        return None
    d = pd.Timestamp(date).normalize()
    idx = cal.searchsorted(d)
    if n > 0:
        # 当天若为交易日，先落到当天
        pos = idx - 1 if (idx < len(cal) and cal[idx] > d) else idx
        j = pos + n
        return cal[j] if 0 <= j < len(cal) else None
    if idx >= len(cal):
        idx = len(cal)
    j = idx - 1 + (n + 1)
    return cal[j] if 0 <= j < len(cal) else None


def find_long_holidays(
    dates: Optional[pd.DatetimeIndex] = None,
    min_gap: int = 2,
    config: Optional[Mapping[str, Any]] = None,
) -> pd.DataFrame:
    """从交易日历的**工作日缺口**自动推导停市段（长假）。

    返回列：start / end / n_missing / name / size（short|long）
    """
    cal = dates if dates is not None else load_trade_dates(config=config)
    if cal is None or len(cal) == 0:
        return pd.DataFrame(columns=["start", "end", "n_missing", "name", "size"])
    bd = pd.bdate_range(cal.min(), cal.max())
    have = set(pd.DatetimeIndex(cal))
    gaps = [d for d in bd if d not in have]
    runs: List[List[pd.Timestamp]] = []
    cur: List[pd.Timestamp] = []
    for d in gaps:
        if cur and (d - cur[-1]).days <= 4:
            cur.append(d)
        else:
            if len(cur) >= min_gap:
                runs.append(cur)
            cur = [d]
    if len(cur) >= min_gap:
        runs.append(cur)
    rows = []
    for r in runs:
        start, end = r[0], r[-1]
        name = _holiday_name(start)
        rows.append({"start": start, "end": end, "n_missing": len(r), "name": name,
                     "size": "long" if len(r) >= 3 else "short"})
    return pd.DataFrame(rows)


def holiday_context(date: Any, holidays: Optional[pd.DataFrame] = None,
                    config: Optional[Mapping[str, Any]] = None,
                    dates: Optional[pd.DatetimeIndex] = None) -> Dict[str, Any]:
    """当天距离最近长假的位置。**用交易日计数**（不是自然日/工作日）。"""
    c = _cfg(config)
    pre_days = int(c.get("pre_holiday_days", 2))
    post_days = int(c.get("post_holiday_days", 1))
    hol = holidays if holidays is not None else find_long_holidays(config=config)
    cal = dates
    if cal is None:
        try:
            cal = load_trade_dates(config=config)
        except Exception:  # noqa: BLE001
            cal = None
    d = pd.Timestamp(date).normalize()
    out = {"holiday": None, "position": "normal", "days_to": None, "size": None}
    if hol is None or hol.empty:
        return out

    def n_trading(lo: pd.Timestamp, hi: pd.Timestamp, include_lo: bool, include_hi: bool) -> int:
        """[lo, hi] 内的交易日数（端点可选）。"""
        if cal is not None and len(cal):
            m = (cal >= lo) & (cal <= hi)
            if not include_lo:
                m &= cal > lo
            if not include_hi:
                m &= cal < hi
            return int(m.sum())
        rng = pd.bdate_range(lo, hi)
        return sum(1 for x in rng
                   if (include_lo or x > lo) and (include_hi or x < hi))

    for _, r in hol.iterrows():
        start, end = pd.Timestamp(r["start"]), pd.Timestamp(r["end"])
        if start <= d <= end:
            out.update({"holiday": r["name"], "position": "in_holiday", "days_to": 0,
                        "size": r["size"]})
            return out
        if d < start:
            n = n_trading(d, start, include_lo=True, include_hi=False)   # 到节前还剩几个交易日
            if 1 <= n <= pre_days:
                out.update({"holiday": r["name"], "position": "pre_holiday",
                            "days_to": n, "size": r["size"]})
                return out
        elif d > end:
            n = n_trading(end, d, include_lo=False, include_hi=True)     # 节后第几个交易日
            if 1 <= n <= post_days:
                out.update({"holiday": r["name"], "position": "post_holiday",
                            "days_to": n - 1, "size": r["size"]})
                return out
    return out


def nth_weekday(year: int, month: int, weekday: int, n: int) -> pd.Timestamp:
    """某月第 n 个星期 weekday（weekday: 周一=0）。"""
    first = pd.Timestamp(year=year, month=month, day=1)
    offset = (weekday - first.weekday()) % 7
    return first + pd.Timedelta(days=offset + 7 * (n - 1))


def expiry_flags(date: Any, config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """交割日：股指期货/期权=第三个周五；ETF 期权=第四个周三。"""
    c = _cfg(config)
    d = pd.Timestamp(date).normalize()
    fw = int(c.get("futures_expiry_weekday", 4))
    fn = int(c.get("futures_expiry_nth", 3))
    ow = int(c.get("option_expiry_weekday", 2))
    on = int(c.get("option_expiry_nth", 4))
    fut = nth_weekday(d.year, d.month, fw, fn)
    opt = nth_weekday(d.year, d.month, ow, on)
    return {
        "futures_expiry": bool(d == fut),
        "option_expiry": bool(d == opt),
        "days_to_futures": int((fut - d).days),
        "days_to_option": int((opt - d).days),
    }


def rebalance_flags(date: Any, config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """指数调仓：每年 6/12 月第二个周五公布、**下一交易日生效**
    （沪深300/中证500/上证50/科创50 同规则）。"""
    c = _cfg(config)
    d = pd.Timestamp(date).normalize()
    months = list(c.get("rebalance_months") or [6, 12])
    wd = int(c.get("rebalance_weekday", 4))
    nth = int(c.get("rebalance_nth", 2))
    out = {"rebalance_announce": False, "rebalance_effective": False, "days_to": None}
    best: Optional[int] = None
    for y in (d.year - 1, d.year, d.year + 1):
        for m in months:
            ann = nth_weekday(y, m, wd, nth)
            eff = ann + pd.Timedelta(days=1)
            while eff.weekday() >= 5:            # 顺延到交易日
                eff += pd.Timedelta(days=1)
            if ann == d:
                out["rebalance_announce"] = True
            if eff == d:
                out["rebalance_effective"] = True
            gap = (eff - d).days
            if 0 <= gap <= 10 and (best is None or gap < best):
                best = gap
    out["days_to"] = best
    return out


# 财报披露窗口（法定截止月与含义）[硬约束：交易所规则]
DISCLOSURE_RULES = (
    {"name": "年报", "deadline_md": (4, 30), "start_md": (1, 1)},
    {"name": "一季报", "deadline_md": (4, 30), "start_md": (4, 1)},
    {"name": "半年报", "deadline_md": (8, 31), "start_md": (7, 1)},
    {"name": "三季报", "deadline_md": (10, 31), "start_md": (10, 1)},
)


def disclosure_flags(date: Any, dates: Optional[pd.DatetimeIndex] = None,
                     config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """财报窗口：是否处于披露期、距最近截止日还有几个交易日、是否进入"扎堆期"。"""
    c = _cfg(config)
    warn = int(c.get("disclosure_warn_days", 5))
    d = pd.Timestamp(date).normalize()
    cal = dates if dates is not None else load_trade_dates(config=config)
    out: Dict[str, Any] = {"in_window": False, "window": None, "deadline": None,
                           "days_left": None, "peak": False}
    for year in (d.year - 1, d.year):
        for r in DISCLOSURE_RULES:
            sm, sd = r["start_md"]
            em, ed = r["deadline_md"]
            start = pd.Timestamp(year=year, month=sm, day=sd)
            end = pd.Timestamp(year=year, month=em, day=ed)
            if not (start <= d <= end):
                continue
            left = int(cal[(cal >= d) & (cal <= end)].size) if len(cal) else None
            out.update({"in_window": True, "window": f"{year}{r['name']}",
                        "deadline": end, "days_left": left,
                        "peak": bool(left is not None and 0 < left <= warn)})
    return out


def calendar_flags(date: Any, dates: Optional[pd.DatetimeIndex] = None,
                   holidays: Optional[pd.DataFrame] = None,
                   config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """把 5 类日历信号合成 dict + level（none/notice/blackout）。"""
    cal = dates if dates is not None else load_trade_dates(config=config)
    d = pd.Timestamp(date).normalize()
    hol = holiday_context(d, holidays=holidays, config=config, dates=cal)
    exp = expiry_flags(d, config)
    reb = rebalance_flags(d, config)
    dis = disclosure_flags(d, dates=cal, config=config)
    trading = is_trading_day(d, dates=cal)

    reasons: List[str] = []
    level = "none"
    _order = {"none": 0, "notice": 1, "blackout": 2}

    def bump(lv: str, why: str) -> None:
        nonlocal level
        if _order[lv] > _order[level]:
            level = lv
        reasons.append(why)

    if hol["position"] == "pre_holiday":
        if hol["days_to"] == 1 and hol["size"] == "long":
            bump("blackout", f"{hol['holiday']}前最后 1 个交易日（长假隔夜敞口不可控）")
        else:
            bump("notice", f"{hol['holiday']}前 {hol['days_to']} 个交易日（降杠杆）")
    if hol["position"] == "post_holiday":
        bump("notice", f"{hol['holiday']}后第 {hol['days_to'] + 1} 个交易日（情绪未定，等 30 分钟）")
    if dis["peak"]:
        bump("notice", f"{dis['window']}截止剩 {dis['days_left']} 个交易日（财报扎堆）")
    if exp["futures_expiry"]:
        bump("notice", "股指期货交割日（尾盘波动放大）")
    if exp["option_expiry"]:
        bump("notice", "ETF 期权到期日（权重股尾盘异动）")
    if reb["rebalance_effective"]:
        bump("notice", "指数调仓生效日（尾盘权重异动、次日回归）")
    if not trading:
        bump("notice", "非交易日")

    return {"date": d, "is_trading_day": trading, "level": level,
            "reasons": reasons, "holiday": hol, "expiry": exp,
            "rebalance": reb, "disclosure": dis,
            "bias": holiday_bias(hol.get("holiday"))}


PLAYBOOK = {
    "none": {"cap_mult": 1.0, "overnight": "允许", "max_hold_days": None,
             "actions": ["按常规执行"]},
    "notice": {"cap_mult": 1.0, "overnight": "可留但减半", "max_hold_days": None,
               "actions": ["隔夜仓位减半", "不追尾盘异动", "不新开重仓"]},
    # 数据修正（见 docs §10 A 段）：节前最后 1 个交易日指数 +0.49%/胜率 67.5%（t=3.26），
    # 因此 blackout **不是"禁止开仓"，而是"限仓 + 禁打板"**（打板=满仓过夜 + 依赖次日情绪）
    "blackout": {"cap_mult": 1.0, "overnight": "允许但≤30%", "max_hold_days": None,
                 "actions": ["禁止打板（停市期间无法止损）", "过夜仓位≤30%",
                             "不追尾盘异动"]},
}

# 长假效应的实测差异（沪深指数，1991–2026，见 docs §10 A）[需定期重校准]
HOLIDAY_STATS = {
    "春节": {"pre5": 0.0152, "post5": 0.0188, "n": 36, "bias": "strong"},
    "元旦": {"pre5": 0.0358, "post5": 0.0277, "n": 9, "bias": "strong"},
    "国庆": {"pre5": -0.0002, "post5": 0.0048, "n": 31, "bias": "neutral"},
    "劳动节": {"pre5": 0.0054, "post5": 0.0079, "n": 21, "bias": "neutral"},
    "中秋": {"pre5": 0.0132, "post5": -0.0047, "n": 10, "bias": "neutral"},
    "清明": {"pre5": -0.0068, "post5": 0.0101, "n": 10, "bias": "neutral"},
    "端午": {"pre5": -0.0091, "post5": -0.0163, "n": 6, "bias": "neutral"},
}


def holiday_bias(name: Optional[str]) -> Dict[str, Any]:
    """长假偏强/中性（**只用于提示，不改变仓位公式**）。"""
    st = HOLIDAY_STATS.get(str(name)) if name else None
    if not st:
        return {"bias": "unknown", "stats": None}
    return {"bias": st["bias"], "stats": st}


def calendar_playbook(flags: Mapping[str, Any]) -> Dict[str, Any]:
    """档位 → 动作。**cap_mult 恒为 1.0**：M5 只管"能不能做/留不留"，不缩总仓位。"""
    plan = dict(PLAYBOOK.get(str(flags.get("level", "none")), PLAYBOOK["none"]))
    plan["level"] = flags.get("level", "none")
    plan["reasons"] = list(flags.get("reasons") or [])
    return plan


def format_calendar_line(flags: Mapping[str, Any]) -> str:
    """日报一行。"""
    if not flags:
        return "M5: 数据缺失"
    d = flags.get("date")
    hol = flags.get("holiday") or {}
    dis = flags.get("disclosure") or {}
    parts = [f"M5: {flags.get('level')}"]
    if hol.get("position") and hol.get("position") not in ("normal", "in_holiday"):
        parts.append(f"{hol.get('holiday')}·{hol.get('position')}(T-{hol.get('days_to')})")
    if dis.get("in_window"):
        parts.append(f"{dis.get('window')}剩{dis.get('days_left')}日"
                     + ("·扎堆" if dis.get("peak") else ""))
    exp = flags.get("expiry") or {}
    if exp.get("futures_expiry"):
        parts.append("期货交割")
    if exp.get("option_expiry"):
        parts.append("期权到期")
    reb = flags.get("rebalance") or {}
    if reb.get("rebalance_effective"):
        parts.append("调仓生效")
    txt = " | ".join(parts)
    bias = (flags.get("bias") or {}).get("bias")
    if bias == "strong":
        txt += "·节前偏强(春节/元旦)"
    if d is not None:
        txt += f"（{pd.Timestamp(d):%Y-%m-%d}{'·交易日' if flags.get('is_trading_day') else '·休市'}）"
    return txt


def calendar_snapshot(date: Any = None, config: Optional[Mapping[str, Any]] = None,
                      n_upcoming: int = 8) -> Dict[str, Any]:
    """一步到位：flags + playbook + 一行摘要 + 未来 N 日提示。"""
    try:
        cal = load_trade_dates(config=config)
        hol = find_long_holidays(dates=cal, config=config)
    except Exception as e:  # noqa: BLE001
        logger.warning("M5 交易日历不可用，降级：%s", e)
        cal, hol = pd.DatetimeIndex([]), pd.DataFrame()
    if date is not None:
        d = pd.Timestamp(date).normalize()
    else:
        d = cal[-1] if len(cal) else pd.Timestamp.today().normalize()
    flags = calendar_flags(d, dates=cal, holidays=hol, config=config)
    plan = calendar_playbook(flags)
    return {**flags, "plan": plan, "text": format_calendar_line(flags),
            "upcoming": upcoming_events(d, n=n_upcoming, holidays=hol, dates=cal,
                                        config=config)}


def upcoming_events(date: Any, n: int = 10, holidays: Optional[pd.DataFrame] = None,
                    dates: Optional[pd.DatetimeIndex] = None,
                    config: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """未来 n 个交易日内的日历提示（按日期排序）。"""
    cal = dates if dates is not None else load_trade_dates(config=config)
    if cal is None or len(cal) == 0:
        return []
    d = pd.Timestamp(date).normalize()
    horizon = cal[cal >= d][: max(n, 1)]
    hol = holidays if holidays is not None else find_long_holidays(dates=cal, config=config)
    rows: List[Dict[str, Any]] = []
    for day in horizon:
        f = calendar_flags(day, dates=cal, holidays=hol, config=config)
        if f["level"] != "none":
            rows.append({"date": day, "level": f["level"], "reasons": f["reasons"]})
    return rows


def fetch_unlock_detail(start_date: str, end_date: str) -> pd.DataFrame:
    """个股解禁明细（东财）。含「占解禁前流通市值比例」「解禁前/后 20 日涨跌幅」。"""
    import akshare as ak

    try:
        df = ak.stock_restricted_release_detail_em(start_date=start_date, end_date=end_date)
    except Exception as e:  # noqa: BLE001
        logger.warning("解禁明细获取失败 %s~%s: %s", start_date, end_date, e)
        return pd.DataFrame()
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()
    if "解禁时间" in df.columns:
        df["date"] = pd.to_datetime(df["解禁时间"], errors="coerce")
    return df


def unlock_ratio_column(df: pd.DataFrame) -> Optional[str]:
    """定位"占流通市值比例"列（列名在不同版本略有差异）。"""
    for c in df.columns:
        if "占" in str(c) and "流通" in str(c) and "比例" in str(c):
            return c
    return None




