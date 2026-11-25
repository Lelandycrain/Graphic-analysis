# -*- coding: utf-8 -*-
"""去掉报告正文里的重复定义（已在摘要前预取）。"""
import io

P = "run_review_ths.py"
L = io.open(P, encoding="utf-8", newline="").read().split("\n")

# 1) X2 段：删掉重复的 fbt_bins 构建（保留 log 行）
i0 = next(i for i, ln in enumerate(L) if ln.startswith("fbt_bins = Counter()"))
i1 = next(i for i, ln in enumerate(L) if ln.startswith('log("  X2 买点'))
del L[i0:i1]

# 2) 主线段：删掉重复 import 与 _META/_NAMES/_REASONS
for ln in ('from src.factors.chain_breakdown import chain_breakdown, format_chain_breakdown  # noqa: E402',
           '_META = {c: (SC.get(c) if isinstance(SC.get(c), dict) else {}) for c in today_codes}',
           '_NAMES = {r["code"]: r["name"] for r in rows}',
           '_REASONS = {r["code"]: r["reason"] for r in rows}'):
    while ln in L:
        L.remove(ln)

io.open(P, "w", encoding="utf-8", newline="").write("\n".join(L))
print("ok")
