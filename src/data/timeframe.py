# -*- coding: utf-8 -*-
"""时段定义（**唯一事实来源**）：原子取数层与视图层共用，避免两处漂移。

11 段 = 10 个交易时段 + 周末（周末仍有资讯/静态字典等可入库数据）。

口径（按本地时钟，写死便于复算）：
    05:00 前                → overnight（隔夜）
    05:00–09:15             → pre（盘前）
    09:15–09:25             → auction_live（竞价·撮合）
    09:25–09:30             → auction_final（竞价·定盘）
    09:30–11:30             → am（上午盘中）
    11:30–13:00             → midday（午间）
    13:00–14:57             → pm（下午盘中）
    14:57–15:00             → tail（尾盘竞价）
    15:00–15:30             → close（收盘定稿）
    15:30–19:00             → after（盘后数据）
    19:00 点后              → overnight（隔夜）
    周六/周日               → weekly（周末）
"""
from __future__ import annotations

from typing import Any, Dict, Optional

SEGMENTS = ("pre", "auction_live", "auction_final", "am", "midday",
            "pm", "tail", "close", "after", "overnight", "weekly")

SEGMENT_LABEL: Dict[str, str] = {
    "pre": "盘前（05:00–09:15）",
    "auction_live": "开盘竞价·撮合（09:15–09:25）",
    "auction_final": "开盘竞价·定盘（09:25–09:30）",
    "am": "上午盘中（09:30–11:30）",
    "midday": "午间（11:30–13:00）",
    "pm": "下午盘中（13:00–14:57）",
    "tail": "尾盘竞价（14:57–15:00）",
    "close": "收盘定稿（15:00–15:30）",
    "after": "盘后数据（15:30–19:00）",
    "overnight": "隔夜（19:00–次日05:00）",
    "weekly": "周复盘（周末）",
}

# 段 → 旧 4 段（兼容 /report?phase=post|intra 等历史调用）
SEG2PHASE = {
    "pre": "pre", "auction_live": "pre", "auction_final": "pre",
    "am": "intra", "midday": "intra", "pm": "intra", "tail": "intra",
    "close": "post", "after": "post", "overnight": "post", "weekly": "weekly",
}


def detect_segment(now: Optional[Any] = None) -> str:
    """按本地时间判定当前时段（11 段；周末→weekly）。"""
    import datetime as dt

    t = now or dt.datetime.now()
    if t.weekday() >= 5:
        return "weekly"
    m = t.hour * 60 + t.minute
    if m < 5 * 60:
        return "overnight"
    if m < 9 * 60 + 15:
        return "pre"
    if m < 9 * 60 + 25:
        return "auction_live"
    if m < 9 * 60 + 30:
        return "auction_final"
    if m < 11 * 60 + 30:
        return "am"
    if m < 13 * 60:
        return "midday"
    if m < 14 * 60 + 57:
        return "pm"
    if m < 15 * 60:
        return "tail"
    if m < 15 * 60 + 30:
        return "close"
    if m < 19 * 60:
        return "after"
    return "overnight"


def phases_to_segment(phase: str) -> str:
    """旧 4 段名 → 段名（intra→am、post→close；其余原样）。"""
    p = (phase or "").strip().lower()
    return {"intra": "am", "post": "close"}.get(p, p)
