# -*- coding: utf-8 -*-
"""一键复盘：**按时段自动路由**（10 段），不用记 `--phase`。

    py run.py review                     # 自动判断（盘前/竞价/盘中/午间/尾盘/收盘/盘后/隔夜）
    py run.py review --phase midday      # 强制某一段（10 段可选）
    py run.py review 20261202            # 指定日期（默认今天）
    py run.py review --fast              # 收盘定稿：资金只取即时档
    py run.py review --no-float          # 收盘定稿：跳过自由流通股本（G 观察池更快）
    py run.py review --open              # 生成后直接打开 HTML
    py run.py review --dry-run           # 只打印计划，不取数

时段（10 段 + 周）：pre / auction_live / auction_final / am / midday / pm /
                    tail / close / after / overnight / weekly
产物：output/<段前缀>_<date>.html（前缀见 review_build.SEGMENT_PREFIX；
      close 沿用历史名 review_template_<date>.html）
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from typing import List, Optional

from src.output import report_template as RT
from src.output import review_build as RB


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="review", description="一键复盘（按时段自动路由）")
    ap.add_argument("date", nargs="?", default="", help="YYYYMMDD，默认今天")
    ap.add_argument("--phase", default="auto",
                    choices=sorted(set(list(RB.SEGMENTS) + list(RB.PHASES) + ["auto"])),
                    help="auto=按当前时间判定 10 段（默认）；也接受旧名 post/intra")
    ap.add_argument("--fast", action="store_true", help="盘后：资金面只取即时档")
    ap.add_argument("--no-float", action="store_true", help="盘后：跳过自由流通股本（G 更快）")
    ap.add_argument("--max-candidates", type=int, default=30, help="G 观察池候选数（默认 30）")
    ap.add_argument("--out-dir", default="output")
    ap.add_argument("--prefetch-days", type=int, default=5,
                    help="盘后顺带预生成近 N 日报告（默认 5；0=关闭）")
    ap.add_argument("--skip-days", action="store_true", help="等价 --prefetch-days 0")
    ap.add_argument("--deep", action="store_true", help="含 M/I/X/FIN 深度段（宏观/产业/执行/财务）")
    ap.add_argument("--open", action="store_true", help="生成后打开 HTML")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划")
    ap.add_argument("--quiet", action="store_true", help="只打印产物路径")
    return ap.parse_args(argv)


def run(a: argparse.Namespace) -> int:
    date = a.date or dt.datetime.now().strftime("%Y%m%d")
    seg = RB.resolve_segment(a.phase)
    prefix = RB.segment_prefix(seg)

    if not a.quiet:
        print("[review] 时段=%s（%s） 日期=%s" % (seg, RB.SEGMENT_LABEL.get(seg, seg), date))
    if a.dry_run:
        print("[dry-run] 将执行 build_segment(%r, %r) → %s_%s.html" % (seg, date, prefix, date))
        return 0

    kw = {}
    if seg == "close":
        kw = dict(fast=a.fast, with_float=not a.no_float, max_candidates=a.max_candidates)
        if a.deep:
            kw["deep"] = True
    data = RB.build_segment(seg, date, **kw)
    paths = RT.save(data, date=date, out_dir=a.out_dir, prefix=prefix)

    if a.quiet:
        for k in ("txt", "md", "html"):
            if paths.get(k):
                print(paths[k])
    else:
        concl = str(data.get("conclusion") or "").strip()
        if concl:
            print("  结论：%s" % concl)
        for line in (data.get("key_info") or [])[:4]:
            print("  · %s" % line)
        print("  产物：")
        for k in ("txt", "md", "html"):
            if paths.get(k):
                print("    %-4s %s" % (k.upper(), paths[k]))

    if a.open and paths.get("html"):
        try:
            os.startfile(paths["html"])  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001  非 Windows 或没有关联程序
            print("  （未能自动打开，请手动打开：%s）" % paths["html"])

    # v7.50：盘后顺手把近 N 日都生成好（报告页切日秒开）；失败不影响本次复盘
    n_days = 0 if a.skip_days else int(a.prefetch_days or 0)
    if seg == "close" and n_days > 0:
        print("\n[prefetch] 预生成近 %d 日报告（切日秒开）…" % n_days)
        try:
            from run_review_days import main as days_main
            days_main(["--days", str(n_days), "--date", date])
        except SystemExit:
            pass
        except Exception as e:  # noqa: BLE001
            print("  （预生成跳过：%s: %s）" % (type(e).__name__, e))
    elif seg == "close" and n_days == 0:
        print("\n[prefetch] 已跳过预生成（--skip-days / --prefetch-days 0）")

    return 0


def main(argv: Optional[List[str]] = None) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
