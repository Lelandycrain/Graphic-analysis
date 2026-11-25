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
