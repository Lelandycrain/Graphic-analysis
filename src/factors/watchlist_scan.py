# -*- coding: utf-8 -*-
"""G 观察池「数据装配」：把本地日线 / 池历史 / 热度 / 自由流通股本拼成 `watchlist` 的输入。

分工：
    · 纯规则在 `src/factors/watchlist.py`（无 I/O，可单测）；
    · 本模块只做**取数与字段拼装**（读 `data/cache`，不联网）。
调用方（后续 `run_review_template`）传热度榜与池历史，离线即可跑。
"""
from __future__ import annotations

import os
import pickle
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from src.factors import watchlist as W
from src.factors.technical import add_indicators

HIST_DIR = os.path.join("data", "cache", "bulk_hist")


def load_bars(code: str, hist_dir: str = HIST_DIR):
    """读日线：**库优先（t_daily_bar 前复权）** → review_bars（THS 前复权）→ plain pkl。

    库优先：与「库唯一数据层」一致；库缺时回退 review_bars / bulk_hist pkl。
    """
    try:
        from src.data import query as _q
        df = _q.daily_bar_df(str(code).zfill(6), adjust="forward")
        if df is not None and len(df) and "trade_date" in df.columns:
            return df.rename(columns={"trade_date": "date"})
    except Exception:  # noqa: BLE001
        pass
    try:
        from src.data.review_bars import load_bars as _rb
        df = _rb(code)
        if df is not None and len(df):
            return df
    except Exception:  # noqa: BLE001
        pass
    p = os.path.join(hist_dir, "%s.pkl" % str(code).zfill(6))
    try:
        with open(p, "rb") as fh:
            return pickle.load(fh)
    except Exception:  # noqa: BLE001
        return None


def is_fresh(df, as_of: Optional[str] = None, max_lag_days: int = 10) -> bool:
    """日线是否覆盖到 `as_of`（允许 max_lag_days 自然日滞后）；as_of 为空则不校验。"""
    if df is None or not len(df) or not as_of:
        return True
    try:
        import pandas as pd
        last = pd.Timestamp(df["date"].max())
        want = pd.Timestamp(str(as_of))
        return (want - last).days <= int(max_lag_days)
    except Exception:  # noqa: BLE001
        return True


def row_from_bars(code: str, df, name: str = "", window: int = W.POOL_WINDOW,
                  as_of: Optional[str] = None, max_lag_days: int = 3) -> Optional[Dict[str, Any]]:
    """日线 → 单只候选行（pct10 / ma_bullish / listed_days / amounts / closes / as_of）。

    · `as_of`：分析日（YYYYMMDD）。给了就**截断到该日**再算，且若最后交易日落后
      超过 `max_lag_days` 个自然日 → 返回 None（**不用旧数据冒充当日**）；
    · `pct10` 用**前复权收盘**环比（close[-1]/close[-11]-1），不足 11 根返回 None；
    · `ma_bullish` 复用 `technical.add_indicators` 的严格口径（含 MA250）；
    · `listed_days` 用**本地可见 K 线根数**近似（缓存起点 2019，老股恒 >120）。
    """
    try:
        if df is None or len(df) < 11:
            return None
        import pandas as pd
        d = df.copy()
        d["date"] = pd.to_datetime(d["date"])
        d = d.sort_values("date")
        if as_of is not None:
            d = d[d["date"] <= pd.Timestamp(str(as_of))]
            if len(d) < 11:
                return None
            if (pd.Timestamp(str(as_of)) - d["date"].max()).days > int(max_lag_days):
                return None                      # 数据过期：宁可不出
        out = add_indicators(d)
        close = out["close"].astype(float)
        last = float(close.iloc[-1])
        pct10 = last / float(close.iloc[-11]) - 1.0 if float(close.iloc[-11]) else None
        ma_ok = bool(out["ma_bullish"].iloc[-1]) if "ma_bullish" in out.columns else False
        tail = out.tail(max(1, int(window)))
        return {"code": str(code).zfill(6), "name": name or "",
                "pct10": pct10, "ma_bullish": ma_ok, "listed_days": int(len(out)),
                "as_of": str(out["date"].iloc[-1].date()),
                "amounts": [float(x) if x == x else None for x in tail.get("amount", [])],
                "closes": [float(x) if x == x else None for x in tail["close"]]}
    except Exception:  # noqa: BLE001
        return None


def assemble(bars: Mapping[str, Any], *,
             names: Optional[Mapping[str, str]] = None,
             shares: Optional[Mapping[str, Optional[float]]] = None,
             pools: Optional[Mapping[str, Mapping[str, Iterable[str]]]] = None,
             hot_codes: Iterable[str] = (),
             st_codes: Iterable[str] = (),
             window: int = W.POOL_WINDOW,
             as_of: Optional[str] = None,
             **kw: Any) -> List[Dict[str, Any]]:
    """装配 → 直接调用 `watchlist.watchlist()` 输出观察池（按 10 日涨幅取前 N）。"""
    names = names or {}
    shares = shares or {}
    pools = pools or {}
    rows: List[Dict[str, Any]] = []
    active: Dict[str, int] = {}
    turn: Dict[str, int] = {}
    for code, df in bars.items():
        c = str(code).zfill(6)
        r = row_from_bars(c, df, names.get(c, ""), window=window, as_of=as_of)
        if r is None:
            continue
        active[c] = W.active_days(c, pools)
        turn[c] = W.turnover_days(
            W.turnover_series(r.pop("amounts"), r.pop("closes"), shares.get(c)))
        rows.append(r)
    return W.watchlist(rows, hot_codes=hot_codes, active_count=active,
                       turnover_count=turn, st_codes=st_codes, **kw)
