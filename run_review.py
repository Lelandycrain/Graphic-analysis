# -*- coding: utf-8 -*-
"""【历史版本·已被取代】一键复盘（按《A股短线交易知识问答》M/I/C/X 因素专项输出）。

⚠️ 日常请用：`py run_review_ths.py [YYYYMMDD]`（同花顺口径，见 docs/复盘脚本说明.md）

用法：py run_review.py [YYYYMMDD]      # 默认今天
流程：run_review_fetch.py → run_review_bars.py → run_review_report.py
产物：output/review_<date>_v2.txt（因素专项版）；落盘情绪用 run_review_daily.py
"""
from __future__ import annotations

import datetime as _dt
import subprocess
import sys

DATE = sys.argv[1] if len(sys.argv) > 1 else _dt.date.today().strftime("%Y%m%d")
STEPS = [("抓取涨停/炸板池 + 概念成分", ["run_review_fetch.py", DATE]),
         ("抓产业链概念成分（chain_map → 成分缓存）", ["run_chain_fetch.py"]),
         ("取板块基准指数（偏离值判据用）", ["run_review_index.py"]),
         ("补个股日线（腾讯前复权，可断点续传）", ["run_review_bars.py"]),
         ("按 M/I/C/X 出报告", ["run_review_report.py"])]

for name, args in STEPS:
    print(f"[review] {name} ...", flush=True)
    r = subprocess.run([sys.executable] + args)
    if r.returncode != 0:
        # 链成分抓取属"尽力而为"：东财反爬/断连时降级为用日报自带的 10 个概念，不阻断复盘
        if args and args[0] == "run_chain_fetch.py":
            print(f"[review] 跳过（{name} 失败，code={r.returncode}）→ 用已有缓存/日报概念", flush=True)
            continue
        print(f"[review] 失败：{name}（code={r.returncode}）", flush=True)
        sys.exit(r.returncode)
print(f"[review] 完成：output/review_{DATE}_v2.txt", flush=True)
