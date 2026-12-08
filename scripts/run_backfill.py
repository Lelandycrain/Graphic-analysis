# -*- coding: utf-8 -*-
"""启动 / 强制补齐数据（库）。

用法：
    py run.py backfill                        # 按当前时段补最近 1 个交易日（只补 pending/missing）
    py run.py backfill --days 5               # 最近 5 个交易日
    py run.py backfill --force --days 1       # **强制重取**最近 1 日全部可预取项（无视 fetched）
    py run.py backfill --segment close --force  # 指定时段（close/after/overnight/weekly/am…）
    py run.py backfill --force --dry-run      # 只看会补哪些（不写库）

说明：重型项（全A快照/财报/除复权/成分）与「仅当日实时」项不在本命令范围，
      分别用 /api/backfill?items=... 与每日快照定时任务处理。
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data import repo  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="补齐/强制刷新数据库")
    ap.add_argument("--days", type=int, default=1, help="最近 N 个交易日（默认 1）")
    ap.add_argument("--segment", default="", help="指定时段（默认按当前时刻自动判定）")
    ap.add_argument("--force", action="store_true",
                    help="强制重取（无视 already-fetched；池类整日替换）")
    ap.add_argument("--dry-run", action="store_true", help="只统计将补多少项，不写库")
    ap.add_argument("--max-items", type=int, default=200, help="历史缺口最多补多少条")
    a = ap.parse_args(argv)

    summary = repo.startup_backfill(max_items=a.max_items, days=max(1, a.days),
                                    segment=(a.segment or None),
                                    force=a.force, dry_run=a.dry_run)
    print("backfill:", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
