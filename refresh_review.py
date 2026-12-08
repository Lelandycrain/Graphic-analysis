# -*- coding: utf-8 -*-
"""一键：强制取全量当日数据 → 出深度复盘报告。

用法（在仓库根目录执行）
------------------------
    py refresh_review.py                      # 今天、按当前时段口径、深度段、自动打开
    py refresh_review.py 20261207             # 指定日期
    py refresh_review.py 20261207 --phase post --no-open
    py refresh_review.py --no-dump            # 跳过第①步（近10日全A日线）
    py refresh_review.py --no-backfill        # 跳过第②步（强制刷新库）
    py refresh_review.py --fast               # 第③步用 --fast（资金只取即时档）
    py refresh_review.py --dry-run            # 只打印将要执行的三条命令

三步分别做什么
--------------
① `scripts/migrate_dump_10d.py --fresh`
     官方 market-dumps/daily-k-10d（未复权）→ `t_daily_bar(adjust='none')`
     覆盖最近 10 个交易日、全市场约 5,500 只/日；--fresh 会先删本地 parquet 再重下。
     作用：振幅 / 盘中回落 / 链上均值 / 全A成交额等"当日历史计算"立即可用。

② `run.py backfill --force --days 1 --segment <段>`
     把当日所有"每日预取型"数据项**强制重取**（无视 t_fetch_task 的 fetched 状态）：
     涨停/跌停/炸板池（整日替换，炸板股会被移出涨停池）、涨停统计、连板天梯、
     龙虎榜、股票快照、估值、热榜、异动、快讯、财务指标、除复权、板块目录/成分、
     指数日K、产业链快照、两融、汇率、QVIX …
     不含：6 张重型表（全A快照/估值快照/财报三表/个股板块/板块成分）与 5 个
     "仅当日实时"项（竞价/异动/飙升/个股资金/板块涨幅）——见 app_server 的 /api/backfill。

③ `run.py review <日期> --phase <段> --deep`
     生成单文件 HTML 复盘报告：A~H 快报 + 深度段 M(宏观)/I(产业)/X(执行)/
     FIN(财务)/TARGET(标的)/CHAIN(产业链，含近5日演进)。

退出码：0 全成功；非 0 表示某一步失败（已跑的步骤不会回滚，数据库是幂等 upsert）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable or "py"

# Windows 控制台默认 GBK，输出中文/符号会 UnicodeEncodeError → 统一切 UTF-8（与其它脚本一致）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass


def _run(title: str, argv: list, dry: bool) -> bool:
    """顺序执行一条子命令；打印耗时与结果。返回是否成功。"""
    print("\n=== %s ===" % title, flush=True)
    print("  " + " ".join(argv), flush=True)
    if dry:
        return True
    t0 = time.time()
    rc = subprocess.call(argv, cwd=ROOT)
    cost = time.time() - t0
    if rc == 0:
        print("  [OK] 完成（%.1fs）" % cost, flush=True)
        return True
    print("  [FAIL] rc=%s（%.1fs）—— 继续下一步，请检查上面的日志" % (rc, cost), flush=True)
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="一键：强制取全量当日数据 → 出深度复盘报告",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例：py refresh_review.py 20261207 --phase post --deep --open")
    ap.add_argument("date", nargs="?", default="", help="YYYYMMDD，默认今天")
    ap.add_argument("--phase", default="auto",
                    choices=["auto", "pre", "auction_live", "auction_final", "am", "midday",
                             "pm", "tail", "close", "after", "overnight", "weekly",
                             "post", "intra"],
                    help="报告时段（auto=按当前时刻；post/intra 为旧名兼容）")
    ap.add_argument("--no-dump", action="store_true", help="跳过①近10日全A日线")
    ap.add_argument("--no-backfill", action="store_true", help="跳过②强制刷新库")
    ap.add_argument("--days", type=int, default=1, help="②补最近 N 个交易日（默认 1）")
    ap.add_argument("--fast", action="store_true", help="③资金面只取即时档（更快）")
    ap.add_argument("--no-deep", action="store_true", help="③不加载 M/I/X/FIN/TARGET/CHAIN 深度段")
    ap.add_argument("--open", dest="open_html", action="store_true", default=True,
                    help="③生成后自动打开（默认开）")
    ap.add_argument("--no-open", dest="open_html", action="store_false")
    ap.add_argument("--dry-run", action="store_true", help="只打印命令，不执行")
    a = ap.parse_args(argv)

    date = (a.date or dt.datetime.now().strftime("%Y%m%d")).replace("-", "")
    if len(date) != 8 or not date.isdigit():
        print("[错误] 日期格式应为 YYYYMMDD，收到：%s" % a.date)
        return 2

    # ② 的时段：报告用 close/after 时才补"收盘定稿"口径；盘中段只补当日已定稿的部分
    seg = {"post": "after", "intra": "am"}.get(a.phase, a.phase)
    if seg == "auto":
        seg = ""            # 交给 repo 按当前时刻判定

    print("一键复盘：date=%s phase=%s%s" % (date, a.phase, "（dry-run）" if a.dry_run else ""))

    ok = True
    if not a.no_dump:
        ok &= _run("① 近10日全A日线（官方 dump，未复权）",
                   [PY, os.path.join("scripts", "migrate_dump_10d.py"), "--fresh"], a.dry_run)
    else:
        print("\n=== ① 已跳过（--no-dump）===")

    if not a.no_backfill:
        cmd = [PY, os.path.join(ROOT, "run.py"), "backfill", "--force", "--days", str(a.days)]
        if seg:
            cmd += ["--segment", seg]
        ok &= _run("② 强制刷新当日数据（无视 fetched 状态）", cmd, a.dry_run)
    else:
        print("\n=== ② 已跳过（--no-backfill）===")

    cmd = [PY, os.path.join(ROOT, "run.py"), "review", date, "--phase", a.phase]
    if not a.no_deep:
        cmd.append("--deep")
    if a.fast:
        cmd.append("--fast")
    if a.open_html:
        cmd.append("--open")
    ok &= _run("③ 生成深度复盘报告（单文件 HTML）", cmd, a.dry_run)

    # 产物提示（命中磁盘才提示，不猜文件名）
    from src.output import review_build as RB
    out = os.path.join(ROOT, "output", "%s_%s.html" % (RB.segment_prefix(RB.resolve_segment(a.phase)), date))
    print("\n" + ("[OK] 全部完成" if ok else "[WARN] 有步骤失败，请检查上面日志"))
    if os.path.exists(out):
        print("   报告：%s" % out)
    else:
        print("   报告：预计写入 %s（若失败请查看日志）" % out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
