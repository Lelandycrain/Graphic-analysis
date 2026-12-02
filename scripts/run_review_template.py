# -*- coding: utf-8 -*-
"""中短线复盘模板（A~H + 盘前/盘中/周）—— **纯规则渲染，无大模型**。

用法：
    py run.py review_template 20261202                  # 盘后全量（A~H）
    py run.py review_template 20261202 --fast           # 资金面只取「即时」档
    py run.py review_template 20261202 --no-float       # 跳过自由流通股本（观察池会空）
    py run.py review_template --phase pre               # 盘前（外围 + 竞价提示）
    py run.py review_template --phase intra             # 盘中（涨停池 + 板块 + 持仓）
    py run.py review_template 20261202 --phase weekly   # 周复盘（情绪序列 5 日）
    py run.py review_template --dry-run                 # 只打印计划，不取数

产物：`output/review_template_<date>.txt` 与 `.md`（同一份数据两种载体）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from typing import Any, Dict, List, Optional

PHASES = ("post", "pre", "intra", "weekly")

PLAN: Dict[str, List[str]] = {
    "post": ["关键信息", "一句话结论", "A 大盘与情绪", "B 连板梯队与龙头", "C 主线题材与板块强度",
             "D 资金面与龙虎榜", "E 亏钱效应与风险排查", "F 持仓诊断",
             "G 明日预案与观察池", "H 边际变化与消息面"],
    "pre": ["关键信息", "一句话结论", "盘前-隔夜外围", "盘前-竞价"],
    "intra": ["关键信息", "一句话结论", "盘中-涨停池", "盘中-板块", "盘中-持仓"],
    "weekly": ["关键信息", "一句话结论", "周-情绪序列", "周-主线"],
}


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="中短线复盘模板（规则渲染）")
    ap.add_argument("date", nargs="?", default="", help="YYYYMMDD，缺省=今天")
    ap.add_argument("--phase", choices=PHASES, default="post")
    ap.add_argument("--out-dir", default="output")
    ap.add_argument("--fast", action="store_true", help="资金面只取即时档（3/5/10/20 日跳过）")
    ap.add_argument("--no-float", action="store_true", help="跳过自由流通股本（观察池会为空）")
    ap.add_argument("--max-candidates", type=int, default=30, help="观察池候选上限（热度榜前 N）")
    ap.add_argument("--dry-run", action="store_true")
    return ap.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    a = parse_args(argv)
    date = a.date or dt.datetime.now().strftime("%Y%m%d")
    if a.dry_run:
        print("phase=%s date=%s" % (a.phase, date))
        for i, name in enumerate(PLAN[a.phase], 1):
            print("  %d. %s" % (i, name))
        print("（dry-run：不取数、不写文件）")
        return 0

    from src.output import report_template as RT
    from src.output import review_build as RB

    kw: Dict[str, Any] = {}
    if a.phase == "post":
        kw = dict(fast=a.fast, with_float=not a.no_float,
                  max_candidates=a.max_candidates)
    data = RB.build(a.phase, date, **kw)
    paths = RT.save(data, date=date, out_dir=a.out_dir)
    print("done -> %s | %s" % (paths.get("txt"), paths.get("md")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
