# -*- coding: utf-8 -*-
"""区间统计的核心计算（纯函数，便于单测）。

口径（与 docs/区间统计.md 一致，**改这里必须同步文档**）
    个股 区间涨跌幅 = close[区间末] / close[区间前一交易日] − 1
        用「区间前一交易日收盘」作基准，等价于"在区间第一天开盘前买入"；
        前复权价，故不受除权影响。
    个股 区间成交额 = Σ amount[区间内各交易日]（缺失日不计）
    行业 / 概念 / 地域
        涨跌幅 = 成分股**等权平均**（无市值数据，不假装市值加权；成分股为空的跳过）
        成交额 = 成分股**求和**（资金量天然可加）
    金额单位：元 → 展示层统一换算成亿元。
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd


def _slice_index(dates: pd.DatetimeIndex, start, end) -> Tuple[int, int]:
    """把 start/end 对齐到面板里的交易日，返回闭区间 [i0, i1]。

    i0 = 第一个 ≥ start 的交易日（若 start 晚于末日则取末日）
    i1 = 最后一个 ≤ end 的交易日（若 end 早于首日则取首日）
    """
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    if e < s:
        s, e = e, s
    n = len(dates)
    i0 = int(dates.searchsorted(s, side="left"))
    i0 = min(max(i0, 0), n - 1)
    i1 = int(dates.searchsorted(e, side="right")) - 1
    i1 = min(max(i1, 0), n - 1)
    return i0, max(i0, i1)


def stock_stats(close: pd.DataFrame, amount: Optional[pd.DataFrame],
                dates: pd.DatetimeIndex, start, end) -> pd.DataFrame:
    """逐只个股的区间统计 → DataFrame[code, pct, amount, n_days]。

    关键：**每只股票用自己的有效日**
      * 区间末值 = 区间内**最后一个有成交的收盘**（面板末日可能只有部分股票有数据）
      * 基准   = 区间开始前**最后一个有成交的收盘**（ffill 跨停牌，不引入区间内的值）
    这样不会因为"面板最后一天缺数据"导致全市场 pct 变成 NaN。
    """
    i0, i1 = _slice_index(dates, start, end)
    win = close.iloc[i0:i1 + 1]
    last = win.ffill().iloc[-1]                     # 区间内最后有效收盘
    if i0 > 0:
        base = close.iloc[:i0].ffill().iloc[-1]     # 区间前最后有效收盘
    else:
        base = pd.Series(np.nan, index=close.columns)
    pct = last / base.where(base > 0) - 1.0

    amt = (amount.iloc[i0:i1 + 1].sum(min_count=1) if amount is not None
           else pd.Series(np.nan, index=close.columns))
    n_days = win.notna().sum()

    out = pd.DataFrame({"pct": pct, "amount": amt, "n_days": n_days})
    out.index.name = "code"
    return out


def aggregate(stats: pd.DataFrame, members: Mapping[str, Iterable[str]],
              min_members: int = 1) -> List[Dict]:
    """按成分把个股统计聚合成分组统计（等权涨跌幅 + 求和成交额）。"""
    pct = stats["pct"]
    amt = stats["amount"]
    rows: List[Dict] = []
    for name, codes in members.items():
        idx = [c for c in codes if c in pct.index]
        if len(idx) < min_members:
            continue
        p = pct.reindex(idx).dropna()
        a = amt.reindex(idx).dropna()
        if p.empty and a.empty:
            continue
        rows.append({
            "name": name,
            "pct": float(p.mean()) if len(p) else None,
            "amount": float(a.sum()) if len(a) else None,
            "n": int(len(p)) if len(p) else int(len(a)),
            "n_members": int(len(idx)),
        })
    return rows


def rank(items: Sequence[Mapping], by: str = "pct", top: Optional[int] = None,
         descending: bool = True) -> List[Dict]:
    """按 pct / amount 排序；**空值一律排最后**（不参与名次）。"""
    def ok(r):
        v = r.get(by)
        return v is not None and not (isinstance(v, float) and np.isnan(v))

    vals = [r for r in items if ok(r)]
    miss = [r for r in items if not ok(r)]
    vals.sort(key=lambda r: r[by], reverse=descending)
    out = vals + miss
    return out[:top] if top else out


def coverage(stats: pd.DataFrame, dim_total: int) -> Dict[str, float]:
    """覆盖率：有涨跌幅的股票数 / 该维度成员总数。"""
    ok = int(stats["pct"].notna().sum())
    return {"with_pct": ok, "total_codes": int(len(stats)),
            "dim_total": int(dim_total),
            "ratio": round(ok / len(stats), 4) if len(stats) else 0.0}
