# -*- coding: utf-8 -*-
"""补齐 2024-2026 日线缓存（baostock，前复权），供 walk-forward 使用。

用法：
    py download_hist_2024_2026.py [N]        # 默认 120 只
写入：data/cache/bulk_hist/{code}_20240101_20261120.pkl（与回测同 schema）
可断点续传：已存在的文件会跳过。
"""
from __future__ import annotations

import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

CACHE = ROOT / "data" / "cache" / "bulk_hist"
CACHE.mkdir(parents=True, exist_ok=True)
LOG = Path(r"D:\VS Code workspace\dl2426.txt")
START, END = "2024-01-01", "2026-11-20"
TAG = "20240101_20261120"

N = int(sys.argv[1]) if len(sys.argv) > 1 else 120
OFF = int(sys.argv[2]) if len(sys.argv) > 2 else 0
SPAN = int(sys.argv[3]) if len(sys.argv) > 3 else N
man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes_all = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
step = len(codes_all) / float(N)
codes_full = [codes_all[int(i * step)] for i in range(N)]
codes = codes_full[OFF:OFF + SPAN]


def log(m):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(m + "\n")
        f.flush()


def bs_code(code: str) -> str:
    return ("sh." if code.startswith(("6", "5", "9")) else "sz.") + code


LOG.write_text(f"=== START n={N} {START}~{END}\n", encoding="utf-8")

import baostock as bs  # noqa: E402

lg = bs.login()
log(f"login={lg.error_code} {lg.error_msg}")

done = skip = fail = 0
t0 = time.time()
for i, code in enumerate(codes, 1):
    p = CACHE / f"{code}_{TAG}.pkl"
    if p.exists() and p.stat().st_size > 1000:
        skip += 1
        continue
    try:
        rs = bs.query_history_k_data_plus(
            bs_code(code), "date,code,open,high,low,close,volume,amount,pctChg,turn",
            start_date=START, end_date=END, frequency="d", adjustflag="2")  # 2=前复权
        rows = []
        while (rs.error_code == "0") and rs.next():
            rows.append(rs.get_row_data())
    except Exception as e:  # noqa: BLE001
        fail += 1
        log(f"{code}: ERR {type(e).__name__}")
        continue
    if not rows:
        fail += 1
        log(f"{code}: EMPTY (rc={rs.error_code})")
        continue
    d = pd.DataFrame(rows, columns=["date", "code", "open", "high", "low", "close",
                                    "volume", "amount", "pct_chg", "turn"])
    for c in ("open", "high", "low", "close", "volume", "amount", "pct_chg", "turn"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d = d.dropna(subset=["date", "close"]).sort_values("date")
    d.to_pickle(p)
    done += 1
    if i % 10 == 0:
        log(f"  {i}/{len(codes)} done={done} skip={skip} fail={fail} "
            f"({time.time() - t0:.0f}s)")

bs.logout()
log(f"=== DONE done={done} skip={skip} fail={fail} elapsed={time.time() - t0:.0f}s")
print("DOWNLOAD_DONE", flush=True)
