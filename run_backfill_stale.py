# -*- coding: utf-8 -*-
"""分批补齐陈旧日线（同花顺，合并模式，可断点续跑）。

为什么需要：历史 pkl 的复权基准是「下载那天」，若之后除权，直接与今日价比较会失真。
`refresh_ths_bars` 已改为「重叠比对 → 一致合并 / 不一致全量重抓」，本脚本只负责分批调度。

用法：
    py run_backfill_stale.py                # 目标 = 最近交易日的最后一天（默认 20261127）
    py run_backfill_stale.py 20261127 500 60   # 目标日 / 每批只数 / 批间隔秒
"""
from __future__ import annotations

import io
import os
import sys
import time

sys.path.insert(0, ".")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass
from src.data.review_bars import CACHE, last_date, refresh_ths_bars  # noqa: E402

TARGET = sys.argv[1] if len(sys.argv) > 1 else "20261127"
BATCH = int(sys.argv[2]) if len(sys.argv) > 2 else 500
GAP = int(sys.argv[3]) if len(sys.argv) > 3 else 60
TGT = "%s-%s-%s" % (TARGET[:4], TARGET[4:6], TARGET[6:8])
LOG = os.path.join("output", "backfill_stale.log")


def log(s):
    line = "%s %s" % (time.strftime("%H:%M:%S"), s)
    print(line)
    with io.open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    codes = sorted({f.split("_")[0].split(".")[0] for f in os.listdir(CACHE) if f.endswith(".pkl")})
    stale = [c for c in codes if (last_date(c) or "") < TGT]
    log("=== 目标 %s｜总 %d 只｜陈旧 %d 只（批 %d，间隔 %ds）"
        % (TGT, len(codes), len(stale), BATCH, GAP))
    ok = fail = 0
    from concurrent.futures import ThreadPoolExecutor

    for start in range(0, len(stale), BATCH):
        chunk = stale[start:start + BATCH]
        with ThreadPoolExecutor(max_workers=4) as ex:
            for c, st in zip(chunk, ex.map(refresh_ths_bars, chunk)):
                if st.startswith("ok"):
                    ok += 1
                else:
                    fail += 1
        done = start + len(chunk)
        log("  %d/%d ok=%d fail=%d" % (done, len(stale), ok, fail))
        if done < len(stale):
            log("  ---- 本批完成，休眠 %ds 规避限流 ----" % GAP)
            time.sleep(GAP)
    log("=== DONE ok=%d fail=%d（共 %d）" % (ok, fail, len(stale)))


if __name__ == "__main__":
    main()
