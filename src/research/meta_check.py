"""X0 元因素：**研究过程本身的检验**（多重检验校正 / 样本外 / 数据审计）。

[为什么需要这一层]
    本专项共做了 25 个假设检验。只要检验够多，**5% 的假阳性率就意味着平均 1.25 个纯靠运气的"显著"**。
    所以"某一层 p=0.03" 本身不构成证据 —— 必须先做**多重检验校正**。

[本层的三个工具]
    ① `bonferroni`：阈值 = α/m（最严，控制 FWER）
    ② `bh_fdr`：Benjamini-Hochberg，控制 FDR（比 Bonferroni 宽松，适合探索性研究）
    ③ `confidence_stars`：把"p 值 + 样本外是否同号 + 是否过多重检验"压成星级

[实测结论（`run_meta_study.py`）]
    25 个检验中 p<0.05 有 16 个（64%）
    Bonferroni（0.05/25 = 0.002）下存活 **0 个** → 单个结论都承受不住 25 重检验
    BH-FDR（α=0.05）下存活 **13 个** → 这 13 个才是"值得当结论"的候选
    → 实用门槛：**p<0.01 且样本外同号**，其余只当"倾向"
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from src.config import CONFIG


def bonferroni(p: float, m: int, alpha: float = 0.05) -> Dict[str, Any]:
    """单个 p 值在 m 重检验下的 Bonferroni 判定。"""
    thr = alpha / max(1, int(m))
    return {"p": float(p), "m": int(m), "threshold": round(thr, 6),
            "pass": bool(float(p) < thr)}


def bh_fdr(p_values: Sequence[float], alpha: float = 0.05) -> List[Dict[str, Any]]:
    """Benjamini-Hochberg：返回每个假设的 rank / 临界值 / 是否存活。"""
    ps = [(float(p), i) for i, p in enumerate(p_values)]
    ps.sort()
    m = len(ps)
    out: List[Optional[Dict[str, Any]]] = [None] * m
    # BH：从最大 p 往回扫，找到满足 p_i <= alpha*i/m 的最大 i
    k_max = 0
    for i, (p, _) in enumerate(ps, 1):
        if p <= alpha * i / m:
            k_max = i
    for i, (p, orig) in enumerate(ps, 1):
        out[orig] = {"p": p, "rank": i, "crit": round(alpha * i / m, 6),
                     "pass": i <= k_max}
    return [x for x in out if x is not None]


def confidence_stars(p: Optional[float], oos_same_sign: Optional[bool] = None,
                     passed_bonf: bool = False,
                     config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """星级：★★★ 可直接用 / ★★ 需观察 / ★ 只当倾向 / ☆ 无数据。"""
    if p is None:
        return {"stars": "☆", "text": "无数据：只能写规则，不能写结论"}
    if passed_bonf and oos_same_sign is True:
        return {"stars": "★★★", "text": "样本内显著 + 样本外同号 + 过多重检验 -> 可直接用"}
    if float(p) < 0.01:
        return {"stars": "★★", "text": "名义显著（p<0.01）但样本外未复核 -> 需继续观察"}
    if float(p) < 0.05:
        return {"stars": "★", "text": "仅名义显著 -> 当倾向，不当规则"}
    return {"stars": "☆", "text": "不显著 -> 不可作为规则"}


def audit_period(filenames: Iterable[str]) -> Dict[str, int]:
    """按文件名统计缓存区间分布（审计"样本期混杂"）。"""
    cnt: Dict[str, int] = {}
    for fn in filenames:
        stem = str(fn)[:-4] if str(fn).endswith(".pkl") else str(fn)
        parts = stem.split("_")
        if len(parts) >= 3 and parts[-2].isdigit() and parts[-1].isdigit():
            key = f"{parts[-2]}_{parts[-1]}"
        else:
            key = "无后缀"
        cnt[key] = cnt.get(key, 0) + 1
    return cnt


def format_meta_line(res: Mapping[str, Any]) -> str:
    if not res:
        return "X0: 数据缺失"
    return (f"X0: {res.get('stars', '☆')}（p={res.get('p')}，"
            f"Bonferroni 阈值 {res.get('threshold')}）")
