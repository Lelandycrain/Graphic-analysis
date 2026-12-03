# -*- coding: utf-8 -*-
"""F 模块：持仓来源（纸面账户 + 手动自选覆盖）。

口径（2026-12-02 用户确认）：
    · 持仓源 = **纸面账户**（`src/paper/store.py` 的 state.json）；
    · 同时允许**手动录入/覆盖**（`data/cache/paper/holdings_manual.json`），
      用于"没有纸面成交记录但有实际持仓"的场景；
    · 手动项**只覆盖同代码的股数与成本**，不写回纸面账本（避免污染账本）。

`view_holdings()` 返回 `(列表, 来源标记)`，来源 ∈ `paper` / `manual` / `paper+manual`。
"""
from __future__ import annotations

import io
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from src.paper import store

MANUAL_FILE = os.path.join("data", "cache", "paper", "holdings_manual.json")


def _norm(code: Any) -> str:
    s = "".join(ch for ch in str(code or "") if ch.isdigit())
    return s.zfill(6) if s else ""


def load_holdings(base: Optional[str] = None) -> List[Dict[str, Any]]:
    """纸面账户当前持仓 → [{code,shares,avg_cost,lots,first_date,last_date}]。"""
    book, is_new = store.load_book(base)
    if is_new:
        return []
    out: List[Dict[str, Any]] = []
    for code in sorted(book.hold_codes()):
        lots = book.lots.get(code) or []
        if not lots:
            continue
        out.append({"code": _norm(code), "shares": int(book.shares(code)),
                    "avg_cost": round(float(book.avg_cost(code)), 4),
                    "lots": len(lots),
                    "first_date": str(min(l.date for l in lots).date()),
                    "last_date": str(max(l.date for l in lots).date())})
    return out


def load_manual(path: str = MANUAL_FILE) -> List[Dict[str, Any]]:
    """手动持仓/自选：[{code, shares, price, date}]；缺失或损坏返回 []。"""
    try:
        with io.open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception:  # noqa: BLE001
        return []
    out: List[Dict[str, Any]] = []
    for it in raw if isinstance(raw, list) else []:
        c = _norm((it or {}).get("code"))
        if not c:
            continue
        out.append({"code": c, "shares": int((it or {}).get("shares") or 0),
                    "price": float((it or {}).get("price") or 0.0),
                    "date": str((it or {}).get("date") or "")})
    return out


def save_manual(items: List[Dict[str, Any]], path: str = MANUAL_FILE) -> str:
    """写手动持仓（先写临时文件再替换）。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = [{"code": _norm(x.get("code")), "shares": int(x.get("shares") or 0),
                "price": float(x.get("price") or 0.0), "date": str(x.get("date") or "")}
               for x in items if _norm(x.get("code"))]
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, indent=1))
    os.replace(tmp, path)
    return path


def view_holdings(base: Optional[str] = None,
                  manual_path: str = MANUAL_FILE) -> Tuple[List[Dict[str, Any]], str]:
    """合并视图：纸面持仓 + 手动覆盖（同代码以手动为准，来源标记 `override=True`）。

    约定（v7.52）：手动项 `shares <= 0` 表示**隐藏该代码**——用于"纸面账本里有、但实际已不持有"，
    不需要重建纸面账本即可从报告 F 段隐去。
    """
    paper = {r["code"]: r for r in load_holdings(base)}
    man = load_manual(manual_path)
    hidden = {r["code"] for r in man if int(r.get("shares") or 0) <= 0}
    manual = {r["code"]: r for r in man if int(r.get("shares") or 0) > 0}
    paper = {c: r for c, r in paper.items() if c not in hidden}
    if not manual:
        return list(paper.values()), ("paper" if paper else "empty")
    merged: Dict[str, Dict[str, Any]] = {}
    for code, r in paper.items():
        m = manual.get(code)
        if m:
            merged[code] = dict(r, shares=int(m["shares"] or r["shares"]),
                                avg_cost=float(m["price"] or r["avg_cost"]),
                                override=True)
        else:
            merged[code] = dict(r, override=False)
    for code, m in manual.items():
        if code in merged:
            continue
        merged[code] = {"code": code, "shares": int(m["shares"]), "avg_cost": float(m["price"]),
                        "lots": 0, "first_date": m.get("date") or "",
                        "last_date": m.get("date") or "", "override": True}
    src = "paper+manual" if paper else "manual"
    return sorted(merged.values(), key=lambda x: x["code"]), src
