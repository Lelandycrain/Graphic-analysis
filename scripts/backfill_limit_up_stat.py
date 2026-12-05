# -*- coding: utf-8 -*-
"""回填 t_limit_up_stat 的空列（zt/zb/dt/lianban/max_board）。

背景：官方 `limit-up-statistics` 返回嵌套字段，早期 `_t_limit_up_stat` 未解析 → 少数日
（2026-12-02/03/04）zt_count 等为空；且其 exact_boards 在个别日会漏档（12-04 max 只到 3，
实际 6 板）。故此处用**池表**回填（t_limit_up_pool / _limit_down_pool / _limit_break_pool），
口径与其它历史行一致、且 max_board 更可靠。

用法：
    py scripts/backfill_limit_up_stat.py            # 只补 zt_count IS NULL 的行
    py scripts/backfill_limit_up_stat.py --all      # 全部按池表重算（谨慎）
"""
from __future__ import annotations

import argparse
import sys

sys.path.insert(0, ".")

from sqlalchemy import text  # noqa: E402

from src.data import db  # noqa: E402


def _one(cur, d):
    up = cur.execute(text("SELECT COUNT(*) FROM t_limit_up_pool WHERE trade_date=:d"),
                     {"d": d}).scalar() or 0
    if not up:
        return None
    br = cur.execute(text("SELECT COUNT(*) FROM t_limit_break_pool WHERE trade_date=:d"),
                     {"d": d}).scalar() or 0
    dn = cur.execute(text("SELECT COUNT(*) FROM t_limit_down_pool WHERE trade_date=:d"),
                     {"d": d}).scalar() or 0
    lb = cur.execute(text("SELECT COUNT(*) FROM t_limit_up_pool "
                          "WHERE trade_date=:d AND continue_day_cnt>=2"),
                     {"d": d}).scalar() or 0
    mb = cur.execute(text("SELECT MAX(continue_day_cnt) FROM t_limit_up_pool WHERE trade_date=:d"),
                     {"d": d}).scalar()
    seal = (up / (up + br)) if (up + br) else None
    # 跌停池未抓取时 dn=0 不能当「0 家跌停」，仅当池有记录才写 dt
    return {"zt": up, "zb": br, "dt": (dn if dn > 0 else None),
            "lb": (lb if lb > 0 else None), "mb": mb, "seal": seal}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="全部按池表重算（默认只补空行）")
    a = ap.parse_args()

    eng = db.get_engine()
    with eng.connect() as c:
        if a.all:
            dates = [str(r[0]) for r in c.execute(text(
                "SELECT trade_date FROM t_limit_up_stat ORDER BY trade_date"))]
        else:
            dates = [str(r[0]) for r in c.execute(text(
                "SELECT trade_date FROM t_limit_up_stat WHERE zt_count IS NULL "
                "ORDER BY trade_date"))]
    print("targets:", len(dates))
    ok = skip = 0
    with eng.begin() as c:
        for d in dates:
            v = _one(c, d)
            if not v:
                print("  skip %s（涨停池无数据）" % d)
                skip += 1
                continue
            c.execute(text(
                "UPDATE t_limit_up_stat SET zt_count=:zt, zb_count=:zb, dt_count=:dt, "
                "lianban_count=:lb, max_board=:mb, seal_rate=:seal, source='pool_count' "
                "WHERE trade_date=:d"),
                {"zt": v["zt"], "zb": v["zb"], "dt": v["dt"], "lb": v["lb"],
                 "mb": v["mb"], "seal": v["seal"], "d": d})
            print("  fill %s  zt=%s zb=%s dt=%s lianban=%s max=%s seal=%s" % (
                d, v["zt"], v["zb"], v["dt"], v["lb"], v["mb"],
                round(v["seal"], 4) if v["seal"] is not None else None))
            ok += 1
    with eng.connect() as c:
        left = c.execute(text("SELECT COUNT(*) FROM t_limit_up_stat WHERE zt_count IS NULL")).scalar()
    print("DONE ok=%d skip=%d  zt_null_left=%s" % (ok, skip, left))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
