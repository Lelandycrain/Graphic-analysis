# -*- coding: utf-8 -*-
"""本地名称缓存（`data/cache/all_a_names.json`）与 **ST 名单**。

为什么单独一层：
    ST 判定只需要「代码 → 名称」，不需要任何接口。而东财 push2 系在本机会被限流
    （实测 2026-12-02：`stock_zh_a_st_em` 直接 Push2RateLimitError），
    名称缓存本来就在维护（新浪 hs_a 全量，5,580 只），过滤一次即可。

缓存格式兼容（`scripts/run_name_meme_check.all_a_names()` 写的是第 ① 种）：
    ① [[code, name], ...]
    ② {code: name}
    ③ {code: [code, name]}
缺失/损坏 → 返回空字典（调用方按「无名单」降级，**不猜、不编**）。

判据与 `src.utils.is_st` 一致：名称含 "ST"（大写化、去空格）；
**不把「退」当 ST**（退市整理期不是风险警示板口径，见 utils.is_st 注释）。
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Dict, Iterable, Mapping, Optional, Set

from src.config import PROJECT_ROOT

NAMES_FILE = os.path.join(str(PROJECT_ROOT), "data", "cache", "all_a_names.json")


def _pairs(raw: object) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if isinstance(raw, list):
        for it in raw:
            if isinstance(it, (list, tuple)) and len(it) >= 2 and it[0]:
                out[str(it[0]).zfill(6)] = str(it[1])
    elif isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                out[str(k).zfill(6)] = str(v[1])
            elif v is not None:
                out[str(k).zfill(6)] = str(v)
    return out


def load_names(path: Optional[str] = None) -> Dict[str, str]:
    """读名称缓存 → {code: name}；文件缺失/损坏返回 {}。

    按 **(路径, mtime)** 缓存：同一文件只解析一次，改文件后自动失效
    （排雷会对几百只票调用，不能每次都重读 5,580 条 JSON）。
    """
    p = path or NAMES_FILE
    try:
        mtime = os.path.getmtime(p)
    except OSError:
        return {}
    try:
        return dict(_load_cached(p, mtime))
    except Exception:  # noqa: BLE001  损坏/非 JSON → 当无名单
        return {}


@lru_cache(maxsize=8)
def _load_cached(path: str, mtime: float) -> Dict[str, str]:
    with open(path, encoding="utf-8") as fh:
        return _pairs(json.load(fh))


def st_codes(names: Optional[Mapping[str, str]] = None) -> Set[str]:
    """风险警示股（ST/*ST）代码集合（6 位代码）。

    传 `names` 可直接用内存字典（便于单测与复用已加载的缓存），
    不传则读 `data/cache/all_a_names.json`。
    """
    nm = load_names() if names is None else dict(names)
    return {c for c, n in nm.items() if "ST" in str(n).upper().replace(" ", "")}


def is_st_code(code: str, names: Optional[Mapping[str, str]] = None) -> bool:
    """单只判断（等价于 `code in st_codes(names)`）。"""
    nm = load_names() if names is None else dict(names)
    return str(code).zfill(6) in st_codes(nm)
