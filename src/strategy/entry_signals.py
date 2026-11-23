"""X2 买点与节点：四型买点的**向量化**版本（供回测；逐日判定用 entry_rules）。

[为什么必须向量化]
    `entry_rules.classify_buy_point` 每次调用都要 `add_indicators(整段 df)`：
    300 只 × 688 日 = 20 万次调用 -> 跑不动（>60s）。
    本模块把**完全相同的判定条件**用 rolling 一次性算出（毫秒级），
    并用单测锁定"与原函数同判决"（`tests/test_entry_signals.py`）。

[四型条件（与 entry_rules 一一对应）]
    打板   : pct >= 涨停阈值-0.5% 且 close ≈ high        （tradable=False，收盘买不进）
    半路   : 3% <= pct <= 7% 且 量比>=1.5 且 close > MA5
    低吸   : low <= MA5*1.01 且 close >= MA5*0.99 且 close > MA20 且 量比<0.9
    弱转强 : open >= prev_close*1.015 且 close > open 且 pct > 2%
    优先级：打板 -> 半路 -> 低吸 -> 弱转强（与原函数一致）
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.utils import get_limit_pct

KINDS = ("打板", "半路", "低吸", "弱转强")

PLAYBOOK: Dict[str, Dict[str, Any]] = {
    "打板": {"max_hold_days": 1, "overnight": True, "tradable": False},
    "半路": {"max_hold_days": 3, "overnight": True, "tradable": True},
    "低吸": {"max_hold_days": 5, "overnight": True, "tradable": True},
    "弱转强": {"max_hold_days": 2, "overnight": True, "tradable": True},
}


def entry_flags(df: pd.DataFrame, code: str = "") -> pd.DataFrame:
    """逐日四型买点标记（布尔列）+ 指标列。无未来函数。"""
    d = standardize_daily(df)
    if d.empty or len(d) < 25:
        return pd.DataFrame()
    c = pd.to_numeric(d["close"], errors="coerce")
    o = pd.to_numeric(d["open"], errors="coerce")
    h = pd.to_numeric(d["high"], errors="coerce")
    lo = pd.to_numeric(d["low"], errors="coerce")
    v = pd.to_numeric(d["volume"], errors="coerce")
    pct = pd.to_numeric(d.get("pct_chg"), errors="coerce")
    if pct.isna().all():
        pct = c.pct_change() * 100.0

    ma5 = c.rolling(5).mean()
    ma20 = c.rolling(20).mean()
    vr = v / v.rolling(5).mean().replace(0, pd.NA)
    lim = get_limit_pct(code) * 100.0 - 0.5

    is_board = (pct >= lim) & (c >= h - 0.005)
    is_half = (pct >= 3.0) & (pct <= 7.0) & (vr >= 1.5) & (c > ma5)
    is_dip = ((lo <= ma5 * 1.01) & (c >= ma5 * 0.99) & (c > ma20) & (vr < 0.9))
    prev_close = c.shift(1)
    is_wts = ((o >= prev_close * 1.015) & (c > o) & (pct > 2.0))

    out = pd.DataFrame({"ma5": ma5, "ma20": ma20, "volume_ratio": vr,
                        "pct_chg": pct, "is_board": is_board, "is_half": is_half,
                        "is_dip": is_dip, "is_wts": is_wts},
                       index=pd.DatetimeIndex(pd.to_datetime(d["date"])))
    # 优先级：打板 > 半路 > 低吸 > 弱转强（互斥标签）
    kind = np.select(
        [is_board.to_numpy(), is_half.to_numpy(), is_dip.to_numpy(), is_wts.to_numpy()],
        ["打板", "半路", "低吸", "弱转强"], default=None)
    out["kind"] = pd.Series(kind, index=out.index)
    return out


def entry_playbook(kind: Optional[str],
                   config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """买点类型 → 持有期/隔夜/是否可成交（**不改总仓位**）。"""
    k = kind if kind in PLAYBOOK else None
    if k is None:
        return {"kind": None, "cap_mult": 1.0, "max_hold_days": 3,
                "overnight": True, "tradable": True, "text": "未触发四型：不做"}
    return {"kind": k, "cap_mult": 1.0,
            "text": ("收盘封板，按收盘价买不进（只能次日打板/竞价）"
                     if k == "打板" else f"{k}买点成立"), **PLAYBOOK[k]}


def format_entry_line(kind: Optional[str]) -> str:
    p = entry_playbook(kind)
    if p["kind"] is None:
        return "X2: 未触发四型"
    return (f"X2: {p['kind']}（{p['text']}）｜ 最长持 {p['max_hold_days']} 日"
            f" ｜ 隔夜 {p['overnight']} ｜ 可成交 {p['tradable']}")


# ---------------------------------------------------------------------------
# G4 量价配合：放量突破 或 **缩量回踩不破**（后者此前只有定义、没有实现）
#   定义（7.x / 13.1 A4 的"缩量回踩不破 5 日线、量比 < 0.8"）：
#       量比  = 当日量 / 前 N 日均量（**用 shift(1)，不含当日**，否则自己稀释自己）
#       回踩  = 最低价触及 MA5 附近（lo ≤ MA5 × (1 + touch_tol)）
#       不破  = 收盘 ≥ MA5
#   三个条件同时成立 → vol_pullback = True
# ---------------------------------------------------------------------------
def vol_pullback_flags(df: pd.DataFrame,
                       config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """逐日"缩量回踩不破"标记（无未来函数）。返回列：ma5 / volume_ratio / vol_pullback。"""
    cfg = dict(((config or CONFIG).get("entry") or {}).get("vol_pullback") or {})
    win = int(cfg.get("ma_window", 5))
    vol_low = float(cfg.get("vol_low", 0.8))
    tol = float(cfg.get("touch_tol", 0.01))

    d = standardize_daily(df)
    if d.empty or len(d) < win + 5:
        return pd.DataFrame()
    c = pd.to_numeric(d["close"], errors="coerce")
    lo = pd.to_numeric(d["low"], errors="coerce")
    v = pd.to_numeric(d["volume"], errors="coerce")

    ma = c.rolling(win).mean()
    vr = v / v.shift(1).rolling(win, min_periods=max(2, win // 2)).mean().replace(0, pd.NA)
    touch = lo <= ma * (1.0 + tol)
    hold = c >= ma
    flag = (vr < vol_low) & touch & hold

    out = pd.DataFrame({"ma5": ma.to_numpy(), "volume_ratio": vr.to_numpy(),
                        "vol_pullback": flag.fillna(False).to_numpy()},
                       index=pd.DatetimeIndex(pd.to_datetime(d["date"])))
    out["vol_pullback"] = out["vol_pullback"].astype(bool)
    return out


def is_vol_pullback(df: pd.DataFrame,
                    config: Optional[Mapping[str, Any]] = None) -> bool:
    """最新一日是否构成"缩量回踩不破"（G4 的第二个判定分支）。"""
    fl = vol_pullback_flags(df, config)
    return bool((not fl.empty) and bool(fl["vol_pullback"].iloc[-1]))

