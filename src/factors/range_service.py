# -*- coding: utf-8 -*-
"""区间统计的服务层：把「数据层（面板）」与「计算层（纯函数）」拼成一次查询。

给 `app_server` 的 `/api/range` 与 `/api/index_daily` 提供数据。
口径见 `src/factors/range_stats.py` 顶部说明与 `docs/区间统计.md`。
"""
from __future__ import annotations

import functools
from typing import Any, Dict, List, Optional

import pandas as pd

from src.data import range_data as RD
from src.factors import range_stats as RS

DIMS = ("industry", "concept", "region", "stock")
BYS = ("pct", "amount")


@functools.lru_cache(maxsize=8)
def _members(dim: str) -> Dict[str, set]:
    return RD.memberships(dim)


@functools.lru_cache(maxsize=1)
def _names() -> Dict[str, str]:
    return RD.names()


def _fmt_stock(code: str, row, nm: Dict[str, str]) -> Dict[str, Any]:
    pct = row["pct"]
    amt = row["amount"]
    return {"code": code, "name": nm.get(code) or code,
            "pct": None if pd.isna(pct) else float(pct),
            "amount_yi": None if pd.isna(amt) else round(float(amt) / 1e8, 2),
            "n_days": int(row["n_days"]) if not pd.isna(row["n_days"]) else 0}


def query(start: str, end: str, dim: str = "industry", by: str = "pct",
          top: int = 50, progress=None) -> Dict[str, Any]:
    """区间统计主入口。

    start/end : YYYYMMDD 或 YYYY-MM-DD（自动对齐到面板里的交易日）
    dim       : industry / concept / region / stock
    by        : pct（区间涨跌幅）/ amount（区间成交额）
    top       : 返回前 N 条（0 表示全部）
    """
    if dim not in DIMS:
        raise ValueError("dim 必须是 %s" % "/".join(DIMS))
    if by not in BYS:
        raise ValueError("by 必须是 %s" % "/".join(BYS))

    panel = RD.load_panel(progress=progress)
    dates, close, amount = panel["dates"], panel["close"], panel["amount"]
    stats = RS.stock_stats(close, amount, dates, start, end)
    i0, i1 = RS._slice_index(dates, start, end)

    meta: Dict[str, Any] = {
        "start": str(dates[i0].date()), "end": str(dates[i1].date()),
        "n_days": int(i1 - i0 + 1),
        "panel": {"start": str(dates[0].date()), "end": str(dates[-1].date()),
                  "n_codes": panel.get("n_codes"), "n_dates": panel.get("n_dates")},
        "dim": dim, "by": by,
    }

    if dim == "stock":
        nm = _names()
        codes = [c for c in stats.index if c in nm]        # 只保留 A 股（有名称的）
        rows = [_fmt_stock(c, stats.loc[c], nm) for c in codes]
        # 成交额：聚合口径用亿元；个股也统一成亿元
        items = rows
        meta["universe"] = "A 股（有名称缓存）"
    else:
        members = _members(dim)
        agg = RS.aggregate(stats, members)
        items = [{"name": a["name"], "pct": a["pct"],
                  "amount_yi": None if a["amount"] is None else round(a["amount"] / 1e8, 2),
                  "n": a["n"], "n_members": a["n_members"]} for a in agg]
        meta["universe"] = "%s 分组 %d 个" % (dim, len(members))

    ranked = RS.rank(items, by="amount_yi" if by == "amount" else "pct",
                     top=(top or None))
    meta["total"] = len(items)
    meta["returned"] = len(ranked)
    meta["coverage"] = RS.coverage(stats, len(items))
    return {"meta": meta, "items": ranked}


def index_daily(start: Optional[str] = None, end: Optional[str] = None) -> Dict[str, Any]:
    """上证指数日K（给前端画背景）：含 OHLC + 成交额。"""
    df = RD.index_daily(start, end)
    if df.empty:
        return {"code": RD.INDEX_CODE, "name": "上证指数", "items": []}

    def f(v):
        return None if pd.isna(v) else round(float(v), 2)

    items = []
    for _, r in df.iterrows():
        items.append({"date": str(pd.Timestamp(r["date"]).date()),
                      "open": f(r.get("open")), "high": f(r.get("high")),
                      "low": f(r.get("low")), "close": f(r["close"]),
                      "amount_yi": f(r.get("amount_yi"))})
    return {"code": RD.INDEX_CODE, "name": "上证指数", "items": items}


def panel_info() -> Dict[str, Any]:
    return RD.panel_info()
