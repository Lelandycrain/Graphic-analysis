# -*- coding: utf-8 -*-
"""板块索引缓存（v7.10 ③）：6MB JSON 每次全量解析 → 改成 pickle 快照。

背景：`data/cache/ths_stock_concepts.json` 有 5,657 只 × （概念列表 + 地域 + 三级行业），
      `run_review_ths` 每次都要 json.load + 两轮遍历建 IND3/REG/CONC，实测占「②阶段」相当一部分。
做法：把**解析后的索引**缓存成 pickle（`data/cache/sector_index.pkl`），
      以源文件 mtime 为版本；源更新（run_ths_concepts.py 跑过）自动失效重建。
      纯读、不改任何口径。
"""
from __future__ import annotations

import io
import json
import os
import pickle
from typing import Any, Dict, Tuple

SRC = os.path.join("data", "cache", "ths_stock_concepts.json")
PKL = os.path.join("data", "cache", "sector_index.pkl")


def _build(src: str) -> Dict[str, Any]:
    sc = json.load(io.open(src, encoding="utf-8"))["data"]
    ind3: Dict[str, set] = {}
    reg: Dict[str, set] = {}
    conc: Dict[str, set] = {}
    for c, it in sc.items():
        if not isinstance(it, dict):
            continue
        r = (it.get("r") or "").strip()
        if r:
            reg.setdefault(r, set()).add(c)
        for n in it.get("c") or []:
            conc.setdefault(n, set()).add(c)
        h3 = it.get("h3")
        if h3:
            ind3.setdefault(h3, set()).add(c)
    return {"SC": sc, "IND3": ind3, "REG": reg, "CONC": conc}


def load(src: str = SRC, pkl: str = PKL) -> Tuple[Dict[str, Any], Dict[str, set],
                                                 Dict[str, set], Dict[str, set]]:
    """返回 (SC, IND3, REG, CONC)。优先读 pickle 快照（源文件 mtime 变则重建）。"""
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    src_m = os.path.getmtime(src)
    if os.path.exists(pkl) and os.path.getmtime(pkl) >= src_m:
        try:
            with open(pkl, "rb") as f:
                d = pickle.load(f)
            return d["SC"], d["IND3"], d["REG"], d["CONC"]
        except Exception:  # noqa: BLE001
            pass
    d = _build(src)
    try:
        with open(pkl, "wb") as f:
            pickle.dump(d, f, protocol=4)
    except Exception:  # noqa: BLE001
        pass
    return d["SC"], d["IND3"], d["REG"], d["CONC"]
