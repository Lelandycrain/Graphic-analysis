# -*- coding: utf-8 -*-
"""联合排序：13.2 强势分（**反向**）× G4 缩量回踩 → 一个可解释的排序。

为什么要把两者合起来（而不是各自排序后再挑）：
    * 13.2 实测 IC 为负（Q5−Q1 为负），单独当买点会**系统性买在顶**；
      `strong_score(direction="reverse")` 已把方向翻成"越高越该关注"；
    * G4 缩量回踩实测**没有独立超额**（T+1 差 −0.01pct、cluster t≈−0.5），
      但容错更好（盈亏比 1.15 vs 1.09、平均亏损更小）→ 它只适合当**过滤/择时**；
    * 因此：反向分给"选谁"，回踩给"什么时候"——合成一个 0 权重的加权排序。

口径约定（与 0.5「参数唯一来源」一致）：
    * 权重默认 `config.signal.joint_rank.weights`（strong 0.7 / pullback 0.3）；
    * 标准化由 `combiner.combine` 统一做（横截面 z-score，缺值不计分母）；
    * 回踩是 0/1 变量：命中 1、未命中 0，**不是 0 分**（标准化后才可比）。
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

import pandas as pd

from src.config import CONFIG
from src.factors.strong_score import score_from_daily
from src.signal.combiner import combine
from src.strategy.entry_signals import is_vol_pullback


def joint_rank(
    bars_by_code: Mapping[str, pd.DataFrame],
    *,
    direction: Optional[str] = None,
    weights: Optional[Mapping[str, float]] = None,
    config: Optional[Mapping[str, Any]] = None,
    top_n: int = 15,
    min_strong_used: Optional[float] = None,
    require_pullback: bool = False,
    extra: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """对给定股票池做「反向强势分 × 回踩」联合排序。

    bars_by_code: {code: 标准日线 DataFrame}（须含 open/high/low/close/volume/date）
    direction:    "reverse"（默认，按 13.2 实测）/ "raw"
    weights:      {"strong": w1, "pullback": w2}；缺省读 config
    min_strong_used: 反向分下限（默认读 config，不满足直接剔除）
    require_pullback: True 时只保留当日构成回踩的票
    extra:        {code: {...}} 额外字段（行业/概念/名称等），原样并入结果
    返回：按 score 降序的 [{rank, code, score, strong_used, strong_raw, pullback, ...}]
    """
    cfg = (config or CONFIG)
    jr = ((cfg.get("signal") or {}).get("joint_rank") or {})
    w = {"strong": 0.7, "pullback": 0.3}
    w.update({k: float(v) for k, v in (jr.get("weights") or {}).items()})
    if weights:
        w.update({k: float(v) for k, v in weights.items()})
    d_dir = str(direction or jr.get("direction") or "reverse").lower()
    floor = jr.get("min_strong_used") if min_strong_used is None else min_strong_used

    strong: Dict[str, float] = {}
    raw: Dict[str, float] = {}
    pull: Dict[str, float] = {}
    for code, df in (bars_by_code or {}).items():
        if df is None or len(df) < 30:
            continue
        try:
            sc = score_from_daily(df, str(code), direction=d_dir, config=cfg)
        except Exception:  # noqa: BLE001
            sc = {}
        if not sc:
            continue
        used = sc.get("score")
        if used is None:
            continue
        strong[str(code).zfill(6)] = float(used)
        raw[str(code).zfill(6)] = float(sc.get("raw_score") if sc.get("raw_score") is not None else used)
        try:
            pull[str(code).zfill(6)] = 1.0 if is_vol_pullback(df, cfg) else 0.0
        except Exception:  # noqa: BLE001
            pull[str(code).zfill(6)] = 0.0

    if floor is not None:
        strong = {c: v for c, v in strong.items() if v >= float(floor)}
        raw = {c: v for c, v in raw.items() if c in strong}
        pull = {c: v for c, v in pull.items() if c in strong}
    if require_pullback:
        keep = {c for c, v in pull.items() if v > 0}
        strong = {c: v for c, v in strong.items() if c in keep}
        raw = {c: v for c, v in raw.items() if c in keep}
    # 三张表必须同集合：否则 combine 会带出没有强势分的代码（KeyError）
    pull = {c: v for c, v in pull.items() if c in strong}

    if not strong:
        return []
    scores = combine({"strong": strong, "pullback": pull}, weights=w)
    out: List[Dict[str, Any]] = []
    for code, s in scores.items():
        row = {"code": code, "score": round(s, 6), "strong_used": round(strong[code], 2),
               "strong_raw": round(raw[code], 2), "pullback": bool(pull.get(code, 0) > 0),
               "direction": d_dir}
        if extra and code in extra:
            row.update({k: v for k, v in extra[code].items() if k not in row})
        out.append(row)
    out.sort(key=lambda x: -x["score"])
    for i, r in enumerate(out[:max(int(top_n), 0)], 1):
        r["rank"] = i
    return out


def format_joint_line(rows: List[Dict[str, Any]], limit: int = 6) -> str:
    """日报一行：`#1 002579(分 1.24｜反向 78.0｜回踩) ...`"""
    if not rows:
        return "无（候选池为空或缺日线）"
    seg = []
    for r in rows[:limit]:
        seg.append("%d.%s(%.2f｜反向%.0f%s)" % (
            r.get("rank", 0), r["code"], r["score"], r["strong_used"],
            "｜回踩" if r.get("pullback") else ""))
    return " ".join(seg)
