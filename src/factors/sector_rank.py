# -*- coding: utf-8 -*-
"""概念 / 行业 / 特色指数「当日涨跌幅」排名（C 主线、D 资金面的板块口径）。

数据源（`source_priority` = ths）：
    · `hithink.index_catalog(tag)`   → 指数清单（`cn_concept` / `industry` / `tszs` / `region`）
    · `hithink.index_snapshot(codes)` → `price_change_ratio_pct`（百分数）

约定：
    · 排名按 `tag` 分开做（行业与概念不混排）；
    · 快照按 50 个一批（URL 长度可控），取不到的标 None 并剔除；
    · **不做单位换算**：`pct` 原样为百分数（3.21 = +3.21%）。
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

from src.data import hithink as H

TAGS = ("cn_concept", "industry", "tszs", "region")
CHUNK = 50


def day_pct(codes: Sequence[str]) -> Dict[str, float]:
    """批量取指数当日涨跌幅（%）→ {thscode: pct}；缺失的指数直接跳过。"""
    out: Dict[str, float] = {}
    for i in range(0, len(codes), CHUNK):
        snap = H.index_snapshot(codes[i:i + CHUNK])
        for k, it in (snap or {}).items():
            p = (it or {}).get("price_change_ratio_pct")
            if p is not None:
                try:
                    out[str(k)] = float(p)
                except (TypeError, ValueError):
                    continue
    return out


def rank(tag: str = "cn_concept", top: int = 10, bottom: int = 5,
         catalog: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """单个 tag 的板块涨跌排名。

    返回 `{tag, total, top:[{code,name,pct}], bottom:[...]}`；
    `bottom` 按「跌幅最大」在前。`catalog` 可注入（便于离线测试）。
    """
    if tag not in TAGS:
        raise ValueError("tag ∈ %s" % (TAGS,))
    items = list(catalog if catalog is not None else (H.index_catalog(tag) or []))
    names = {str(it.get("thscode")): str(it.get("name") or "") for it in items if it.get("thscode")}
    pct = day_pct(list(names))
    rows = [{"code": c, "name": names.get(c, ""), "pct": p}
            for c, p in pct.items() if c in names]
    rows.sort(key=lambda r: -float(r["pct"]))
    n = max(1, int(bottom))
    return {"tag": tag, "total": len(rows),
            "top": rows[:max(1, int(top))],
            "bottom": list(reversed(rows[-n:]))}


def rank_multi(tags: Sequence[str] = ("industry", "cn_concept"), top: int = 10,
               bottom: int = 5) -> Dict[str, Dict[str, Any]]:
    """多 tag 分别排名 → {tag: rank()}（失败不抛，返回空 top/bottom）。"""
    out: Dict[str, Dict[str, Any]] = {}
    for t in tags:
        try:
            out[t] = rank(t, top=top, bottom=bottom)
        except Exception:  # noqa: BLE001  单个 tag 失败不影响其它
            out[t] = {"tag": t, "total": 0, "top": [], "bottom": []}
    return out
