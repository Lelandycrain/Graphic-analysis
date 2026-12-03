# -*- coding: utf-8 -*-
"""预生成近 N 个交易日的图文报告 —— 让报告页「切日」秒开。

    py run.py review_days                 # 近 5 日（今天按当前时段，历史用盘后）
    py run.py review_days --days 5 --force
    py run.py review_days --phase post    # 全部用盘后版

说明：
    · 已存在**当前版面版本**的报告会跳过（除非 --force），所以可反复跑；
    · 历史日默认走 `post`（A~G 更完整），今天走 `detect_phase()`；
    · 为了快：`post` 用 `fast=True, with_float=False`（资金只取即时档、跳过自由流通股本）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

from src.output import report_html as RH
from src.output import report_template as RT
from src.output import review_build as RB


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="review_days", description="预生成近 N 个交易日的报告")
    ap.add_argument("--days", type=int, default=5, help="生成最近几个交易日（默认 5）")
    ap.add_argument("--date", default="", help="锚点日（YYYYMMDD，默认今天）")
    ap.add_argument("--phase", default="auto", choices=list(RB.PHASES) + ["auto"],
                    help="auto=锚点日按当前时段、历史用 post（默认）")
    ap.add_argument("--force", action="store_true", help="已存在也重建")
    ap.add_argument("--out-dir", default="output")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = parse_args(argv)
    anchor = (a.date or dt.datetime.now().strftime("%Y%m%d")).strip()
    today = dt.datetime.now().strftime("%Y%m%d")
    days = RB.recent_days(anchor, a.days)
    if a.phase != "auto":
        plan = [(d, a.phase) for d in days]
    else:
        cur = RB.detect_phase()
        plan = [(d, cur if d == anchor else "post") for d in days]

    print("[review_days] 目标 %d 个交易日：%s" % (len(plan), ",".join(days)))
    phase_of = dict(plan)

    def _ready() -> list:
        """当前已就绪（存在且版面最新）的日期，供报告里切日条标注。"""
        out = []
        for d2 in days:
            ph2 = phase_of.get(d2, "post")
            if _is_current(os.path.join(a.out_dir, "%s_%s.html" % (RB.PREFIX[ph2], d2))):
                out.append(d2)
        return out

    ok = skip = fail = 0
    for d, ph in plan:
        prefix = RB.PREFIX[ph]
        path = os.path.join(a.out_dir, "%s_%s.html" % (prefix, d))
        if (not a.force) and os.path.exists(path) and _is_current(path):
            print("  [skip] %s %s（已是最新版面）" % (d, ph))
            skip += 1
            continue
        try:
            kw = dict(fast=True, with_float=False) if ph == "post" else {}
            data = RB.build(ph, d, **kw)
            data["phase"] = ph
            data["recent_days"] = days
            data["recent_ready"] = _ready()
            paths = RT.save(data, date=d, out_dir=a.out_dir, prefix=prefix)
            print("  [ok]   %s %s → %s" % (d, ph, paths["html"]))
            ok += 1
        except Exception as e:  # noqa: BLE001
            print("  [fail] %s %s → %s: %s" % (d, ph, type(e).__name__, e))
            fail += 1
    # 最后把 recent_ready 补回今天那份（若存在），让切日条能标「待生成」
    print("[review_days] 完成：新增/更新 %d，跳过 %d，失败 %d" % (ok, skip, fail))
    return 0 if fail == 0 else 1


def _is_current(path: str) -> bool:
    """文件是否已是当前版面版本（读头部即可）。"""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4096).decode("utf-8", "ignore")
    except Exception:  # noqa: BLE001
        return False
    return ('<meta name="report-version" content="%s">' % RH.REPORT_VERSION) in head


if __name__ == "__main__":
    sys.exit(main())
