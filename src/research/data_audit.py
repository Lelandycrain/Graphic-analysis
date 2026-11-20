"""F10 数据与研究过程审计：把"幻觉"变成可测指标。

四件事：
1. 数据质量（涨跌幅一致性、重复、零成交、缺日）
2. 前视偏差（静态扫描可疑写法）
3. 样本抽样离散度（同一策略、不同样本 → 结论晃动多少）
4. 多重检验（做了多少次试验 → Bonferroni 阈值）
"""

from __future__ import annotations

import os
import re
from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

SUSPICIOUS = [
    (r"\.shift\(\s*-\s*\d+", "负 shift（取未来数据）"),
    (r"\.iloc\[\s*-1\s*\]", "取最后一行（若序列含未来则前视）"),
    (r"\]\.max\(\)", "对整列取 max（需确认不含未来值）"),
    (r"expanding\(\)", "expanding 统计（需确认是否含当日未来）"),
    (r"cummax\(\)", "累计最大值（需确认时点）"),
]


def audit_frame(df: pd.DataFrame, calendar: Optional[Iterable] = None) -> Dict[str, float]:
    """单只股票的数据质量指标。"""
    d = df.copy()
    d["date"] = pd.to_datetime(d["date"])
    n = len(d)
    out = {"rows": float(n)}

    dup = int(d["date"].duplicated().sum())
    out["dup_dates"] = float(dup)

    close = d["close"].astype(float)
    recomputed = close.pct_change() * 100.0
    if "pct_chg" in d.columns:
        diff = (d["pct_chg"].astype(float) - recomputed).abs()
        out["pct_mismatch_rate"] = float((diff > 0.5).sum() / max(n - 1, 1))
    else:
        out["pct_mismatch_rate"] = float("nan")

    out["zero_volume_rate"] = float((d["volume"].astype(float) <= 0).sum() / max(n, 1))
    out["nonpos_close"] = float((close <= 0).sum())

    if calendar is not None:
        cal = set(pd.to_datetime(list(calendar)))
        have = set(d["date"])
        out["missing_days"] = float(len([c for c in cal if c not in have]))
    return out


def aggregate_audit(audits: List[Dict[str, float]]) -> Dict[str, float]:
    """把多只股票的审计结果汇总（加权/均值）。"""
    df = pd.DataFrame(audits)
    return {
        "stocks": float(len(df)),
        "rows": float(df["rows"].sum()),
        "dup_rate": float(df["dup_dates"].sum() / max(df["rows"].sum(), 1)),
        "pct_mismatch_rate": float(df["pct_mismatch_rate"].mean()),
        "zero_volume_rate": float(df["zero_volume_rate"].mean()),
        "nonpos_close": float(df["nonpos_close"].sum()),
        "missing_days_mean": float(df["missing_days"].mean()) if "missing_days" in df else float("nan"),
    }


def lookahead_scan(paths: Iterable[str]) -> List[Dict[str, object]]:
    """扫描可疑写法（静态，不执行）。"""
    hits = []
    for path in paths:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                for pattern, label in SUSPICIOUS:
                    if re.search(pattern, stripped):
                        hits.append({"file": path, "line": i, "label": label,
                                     "code": stripped[:90]})
    return hits


def sample_dispersion(returns: Iterable[float]) -> Dict[str, float]:
    """不同样本下同一策略结果有多晃（离散度）。"""
    a = np.asarray(list(returns), dtype=float)
    if a.size == 0:
        return {}
    return {
        "n": float(a.size),
        "mean": float(a.mean()),
        "std": float(a.std(ddof=1)) if a.size > 1 else 0.0,
        "min": float(a.min()),
        "max": float(a.max()),
        "range": float(a.max() - a.min()),
        "sign_flips": float((np.sign(a) != np.sign(a.mean())).sum()),
    }


def bonferroni(n_tests: int, alpha: float = 0.05) -> float:
    """多重检验后的单次显著性阈值。"""
    return float(alpha) / max(int(n_tests), 1)


def effect_vs_noise(effect: float, noise_std: float) -> float:
    """效应量 / 噪声标准差（>1 才算"信号大于抖动"）。"""
    if noise_std <= 0:
        return float("inf")
    return float(effect) / float(noise_std)
