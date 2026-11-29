# -*- coding: utf-8 -*-
"""B2：同花顺全市场 Parquet dump 下载 + 校验（近 10 日增量优先）。

用法：
    py run_hithink_dump.py --kind daily-k-10d --check     # 推荐：先跑增量
    py run_hithink_dump.py --kind adjustment-factors --check
    py run_hithink_dump.py --kind daily-k --check         # 十年全量（大文件）

产物：
    data/cache/hithink_dumps/<kind>.parquet    （gitignored）
    data/cache/hithink_dumps/state.json         （大小/行数/时间）
    output/hithink_dump_<kind>.txt              （体检报告）
"""
from __future__ import annotations

import datetime as dt
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data import hithink as H  # noqa: E402
from src.data import hithink_dump as D  # noqa: E402

args = sys.argv[1:]
KIND = args[args.index("--kind") + 1] if "--kind" in args else "daily-k-10d"
CHECK = "--check" in args
NO_DL = "--no-download" in args          # 复用已下载的 parquet（十年全量 174MB，别重复下）

OUT = os.path.join("output", "hithink_dump_%s.txt" % KIND)
os.makedirs("output", exist_ok=True)
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")
    o.flush()


w("同花顺 Market Dump 体检  %s" % dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
w("kind=%s   check=%s" % (KIND, CHECK))
w("")
if not H.enabled():
    w("⚠️ 未配置 API Key，无法取签名")
    o.close()
    print("no key")
    raise SystemExit(2)

# 1) 下载
w("=== 1. 下载（预签名 5 分钟有效，取到即用） ===")
if NO_DL:
    w("  --no-download：复用已有 %s" % D._path(KIND))
else:
    try:
        r = D.download(KIND)
        w("  %s ｜ %.2f MB" % (r["path"], r["bytes"] / 1024 / 1024))
    except Exception as e:  # noqa: BLE001
        w("  失败：%s: %s" % (type(e).__name__, str(e)[:200]))
        o.close()
        print("download failed ->", OUT)
        raise SystemExit(1)

# 2) 规模
w("")
w("=== 2. 规模 ===")
df = D.load(KIND)
cols = list(df.columns)
w("  列：%s" % ", ".join(cols))
if KIND == "adjustment-factors":
    w("  行数 %d ｜ 股票 %d ｜ 除权日 %s ~ %s"
      % (len(df), df["thscode"].nunique(),
         int(df["ex_date_ms"].min()), int(df["ex_date_ms"].max())))
    w("  说明：复权事件流，主键 (thscode, ex_date_ms)")
else:
    s = D.summary(df)
    for k in ("rows", "stocks", "dates", "date_min", "date_max",
              "per_day_median", "per_day_min", "per_day_max"):
        w("  %-15s %s" % (k, s[k]))
    D.save_state({"last_kind": KIND, "last_at": dt.datetime.now().isoformat(timespec="seconds"),
                  **{k: s[k] for k in ("rows", "stocks", "dates", "date_min", "date_max")}})

# 3) 对账
if CHECK and KIND in ("daily-k", "daily-k-10d"):
    w("")
    w("=== 3. 与本地 pkl 对账（比值法，规避复权基准差异） ===")
    cmp = D.compare_with_local(df, sample=40)
    if cmp.get("error"):
        w("  跳过：%s" % cmp["error"])
    else:
        w("  抽样 %d 只 ｜ 最差日涨跌幅差 %.6f（阈值 0.01）"
          % (cmp["checked"], cmp["worst"] if cmp["worst"] is not None else -1))
        if cmp["bad"]:
            w("  ⚠️ 超阈值 %d 只：" % len(cmp["bad"]))
            for b in cmp["bad"][:10]:
                w("    %s 最大差 %.4f（n=%d）" % (b["code"], b["max_abs_diff"], b["n"]))
            p = D.save_suspect(cmp, dates=sorted(D.to_daily(df)["date"].unique())[-10:])
            w("  已记档：%s（只记录嫌疑，不自动改 pkl）" % p)
        else:
            w("  ✅ 全部在阈值内（无除权跳变/无错位）")

w("")
w("提示：dump 是 adjusted=none 的**未复权**价；复权请配合 adjustment-factors 事件流。")
w("     每日增量建议：py run_hithink_dump.py --kind daily-k-10d --check")
o.close()
print("done ->", OUT)
