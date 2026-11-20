"""可复现的样本抽取：同一 N 永远得到同一批股票（缓存到 output/universe_<N>.txt）。

背景：早期研究用 `int(i × len/N)` 等距抽样，**改变 N 会几乎整体换掉样本**
（443 只 −8.68% vs 435 只 −60.64%），导致跨次结果不可比。这里把结果固化。
"""

from __future__ import annotations

import os
from typing import List, Optional

import numpy as np

DEFAULT_MANIFEST = "data/cache/universe_manifest.txt"
DEFAULT_CACHE_DIR = "output"


def sample_codes(n: int,
                 manifest_path: str = DEFAULT_MANIFEST,
                 cache_dir: str = DEFAULT_CACHE_DIR) -> List[str]:
    """等距抽取 N 只股票，并把结果缓存（同 N 复用同一份名单）。"""
    cache = os.path.join(cache_dir, f"universe_{n}.txt")
    if os.path.exists(cache):
        return open(cache, encoding="utf-8").read().split()
    codes = open(manifest_path, encoding="utf-8").read().split()
    if not codes:
        return []
    n = max(1, min(int(n), len(codes)))
    idx = np.linspace(0, len(codes) - 1, n).round().astype(int)
    sel = [codes[i] for i in idx]
    os.makedirs(cache_dir, exist_ok=True)
    with open(cache, "w", encoding="utf-8") as f:
        f.write("\n".join(sel) + "\n")
    return sel


def load_cached(n: int, cache_dir: str = DEFAULT_CACHE_DIR) -> Optional[List[str]]:
    """只读缓存（不存在返回 None），供脚本在不触发重新抽样时使用。"""
    cache = os.path.join(cache_dir, f"universe_{n}.txt")
    if not os.path.exists(cache):
        return None
    return open(cache, encoding="utf-8").read().split()
