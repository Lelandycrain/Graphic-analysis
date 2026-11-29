# -*- coding: utf-8 -*-
"""涨停池温度（T / ΔT）：只用**同花顺涨停池**可得的口径，可回溯 60 日。

5 个分项（每个都算「过去 N 日分位」再取均值，0~100）：
    涨停家数(+)    封板率(+)=涨停/(涨停+炸板)   连板家数(+)
    最高连板(+)    跌停家数(−)

口径说明：这不是交易所指标，是**情绪温度**，用于 `sentiment.classify_cycle_temperature`；
与文档 1.6.3 表 B 的阶段判定一致（T、ΔT、炸板率三输入）。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import pandas as pd

KEYS = [("zt", +1), ("seal_rate", +1), ("lianban", +1), ("max_board", +1), ("dt", -1)]


def parse_pool_stats(payload: Dict[str, Any], rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """THS `limit_up_pool` 响应 → 当日情绪读数。

    `payload` 为该接口的 `data` 段（含 limit_up_count / limit_down_count）；
    `rows` 为当日涨停池明细（用于 max_board / 连板家数）。
    """
    lu = (payload.get("limit_up_count") or {}).get("today") or {}
    ld = (payload.get("limit_down_count") or {}).get("today") or {}
    zt = int(lu.get("num") or 0)
    zt_hist = int(lu.get("history_num") or zt)
    zb = int(lu.get("open_num") or max(0, zt_hist - zt))
    dt = int(ld.get("num") or 0)

    def _board(hd: Any) -> int:
        try:
            return int(str(hd).split("板")[0].split("天")[-1])
        except Exception:  # noqa: BLE001
            return 1

    boards = [_board(r.get("high_days")) for r in rows or []]
    return {
        "zt": zt, "zt_history": zt_hist, "zb": zb,
        "seal_rate": (zt / (zt + zb)) if (zt + zb) else 0.0,
        "zhaban_rate": (zb / (zt + zb)) if (zt + zb) else 0.0,
        "dt": dt,
        "max_board": max(boards) if boards else 0,
        "lianban": sum(1 for b in boards if b >= 2),
    }


def recompute_lianban(history: List[Dict[str, Any]],
                      calendar: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """用**带代码的池历史**逐日回溯，重算 `lianban` / `max_board`（原地修改并返回）。

    为什么必须重算（v7.03，2026-11-27 与官方对账发现）：
        旧实现解析 `high_days`（"4天3板"）取尾数当连板 → 把**累计板数**当**连续板数**，
        11-27 报 38 家 / 7 板；官方 `continue_day_cnt` 口径是 29 家 / 6 板（同花顺 App 显示 29）。

    口径：
        连板数(某股, T) = 从 T 起向前逐交易日连续出现在 `zt_codes` 的天数；
        最高板 = max(连板数)；连板家数 = count(连板数 ≥ 2)。
        只对**有数据**的交易日推进；`calendar` 给了交易日序列就按它走，
        遇到「日历是交易日但当日无数据」→ 连板链**断开**（宁可少算，不虚增）。
    """
    by_date = {str(h.get("date")): h for h in history if h.get("date")}
    dates = [str(d) for d in (calendar or sorted(by_date))]
    streak: Dict[str, int] = {}
    for d in dates:
        h = by_date.get(d)
        if h is None or h.get("zt") is None:
            streak = {}                      # 断链：无数据日不推断
            continue
        codes = {str(c).zfill(6) for c in (h.get("zt_codes") or [])}
        streak = {c: streak.get(c, 0) + 1 for c in codes}
        boards = list(streak.values())
        h["max_board_today"] = max(boards) if boards else 0    # 当日连板高度
        h["lianban_cnt"] = sum(1 for b in boards if b >= 2)   # 当日连板家数（≥2板）
        # 兼容旧键：把「按 high_days 算的」原始值留档，避免丢失可追溯性
        h.setdefault("max_board_legacy", h.get("max_board"))
        h.setdefault("lianban_legacy", h.get("lianban"))
        h["max_board"] = h["max_board_today"]
        h["lianban"] = h["lianban_cnt"]
    return history


def _pct_rank(series: List[float], value: float) -> float:
    """value 在 series（含历史）中的分位（0~1，含并列取中位）。"""
    if not series:
        return 0.5
    arr = pd.Series(series, dtype="float64")
    lo = int((arr < value).sum())
    eq = int((arr == value).sum())
    return (lo + 0.5 * eq) / len(arr)


def temperature(history: List[Dict[str, Any]],
                date: str,
                lookback: int = 60) -> Dict[str, Any]:
    """历史序列（按日期升序，含当日）→ {temperature, temperature_delta, zhaban_rate, parts}。

    每个分项取「截至当日的 lookback 日」分位；方向已按 KEYS 处理；
    T = 各分项分位均值 × 100。ΔT = 今日 T − 前一日 T（前一日用同样窗口）。
    """
    hist = [h for h in history if h.get("date") and h.get("zt") is not None]
    hist = sorted(hist, key=lambda h: h["date"])
    idx = next((i for i, h in enumerate(hist) if h["date"] == date), None)
    if idx is None:
        return {"temperature": None, "temperature_delta": None, "error": "date 不在序列中"}

    def _t_at(i: int) -> Optional[float]:
        win = hist[max(0, i - lookback + 1): i + 1]
        if len(win) < 5:
            return None
        cur = hist[i]
        parts = {}
        for k, sign in KEYS:
            s = [float(h.get(k) or 0) for h in win]
            v = float(cur.get(k) or 0)
            parts[k] = _pct_rank(s, v) if sign > 0 else 1 - _pct_rank(s, v)
        return 100.0 * sum(parts.values()) / len(parts), parts

    cur = _t_at(idx)
    if cur is None:
        return {"temperature": None, "temperature_delta": None, "error": "样本不足（<5 日）"}
    t, parts = cur
    prev = _t_at(idx - 1) if idx >= 1 else None
    return {
        "temperature": round(t, 1),
        "temperature_delta": round(t - prev[0], 1) if prev else None,
        "zhaban_rate": hist[idx].get("zhaban_rate"),
        "prev_zt_premium": hist[idx].get("prev_zt_premium"),
        "window": len(hist[max(0, idx - lookback + 1): idx + 1]),
        "parts": {k: round(v * 100, 1) for k, v in parts.items()},
    }


def format_temp_line(res: Dict[str, Any]) -> str:
    if not res or res.get("error"):
        return "X1 温度: " + (res.get("error") if res else "无数据")
    parts = res.get("parts") or {}
    return ("X1 温度: T=%.1f（%d 日分位）｜ΔT=%+.1f｜炸板率 %.0f%%｜分项 涨停%.0f/封板%.0f/连板%.0f/最高板%.0f/跌停%.0f"
            % (res["temperature"], res.get("window") or 0, res.get("temperature_delta") or 0,
               100 * (res.get("zhaban_rate") or 0), parts.get("zt", 0), parts.get("seal_rate", 0),
               parts.get("lianban", 0), parts.get("max_board", 0), parts.get("dt", 0)))
