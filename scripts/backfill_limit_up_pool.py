# -*- coding: utf-8 -*-
"""回补涨停池：对 t_limit_up_pool 已有交易日逐日光调官方 limit_up_pool 覆盖残缺行。

背景：legacy_web 行只有 code+trade_date（缺 name/原因/时间/连板），本脚本逐日重取官方
      完整数据 upsert 覆盖（同 trade_date+code 唯一键）。官方无换手率字段，turnover_pct 留空。

用法：  py scripts/backfill_limit_up_pool.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from src.data import db, repo  # noqa: E402


def main() -> int:
    eng = db.get_engine()
    with eng.connect() as c:
        dates = [r[0] for r in c.execute(text(
            "SELECT DISTINCT trade_date FROM t_limit_up_pool ORDER BY trade_date")).fetchall()]
    print("to backfill dates:", len(dates), flush=True)
    ok = empty = fail = 0
    for d in dates:
        try:
            df, src = repo.get_data("limit_up_pool", d)   # task未fetched→取数入库并登记
            ds = d.strftime("%Y%m%d") if hasattr(d, "strftime") else str(d)
            if len(df) == 0:
                empty += 1
                print(ds, "empty(保留legacy)", flush=True)
            else:
                ok += 1
                print(ds, src, len(df), flush=True)
        except Exception as e:  # noqa: BLE001
            fail += 1
            print(d, "ERR", type(e).__name__, str(e)[:80], flush=True)
    print("DONE ok=%d empty=%d fail=%d" % (ok, empty, fail), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
