# -*- coding: utf-8 -*-
"""一键复盘（按《A股短线交易知识问答》M/I/C/X 因素专项输出）。

用法：py run_review.py [YYYYMMDD]      # 默认 20261123
流程：run_review_fetch.py → run_review_bars.py → run_review_report.py
产物：output/review_<date>_v2.txt（因素专项版）+ output/review_<date>.txt（简版）
"""
from __future__ import annotations

import subprocess
import sys

DATE = sys.argv[1] if len(sys.argv) > 1 else "20261123"
STEPS = [("抓取涨停/炸板池 + 概念成分", ["run_review_fetch.py", DATE]),
         ("补个股日线（腾讯前复权，可断点续传）", ["run_review_bars.py"]),
         ("按 M/I/C/X 出报告", ["run_review_report.py"])]

for name, args in STEPS:
    print(f"[review] {name} ...", flush=True)
    r = subprocess.run([sys.executable] + args)
    if r.returncode != 0:
        print(f"[review] 失败：{name}（code={r.returncode}）", flush=True)
        sys.exit(r.returncode)
print(f"[review] 完成：output/review_{DATE}_v2.txt", flush=True)
