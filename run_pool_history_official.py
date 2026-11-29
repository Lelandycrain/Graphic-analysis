# -*- coding: utf-8 -*-
"""③ 用官方 `limit-up-statistics` 重建池历史（T/ΔT 的输入），一年窗口。

为什么：现有 `pool_history_ths.json` 只有 174 天，且早期是**网页抓取口径**；
        官方统计支持**一年**、且与同花顺 App 一致（连板/封板率/晋级率）。

产出：`data/cache/pool_history_official.json`
    [{date, zt, zb, dt, seal_rate, zhaban_rate, lianban, max_board, source:"hithink"}]

用法：
    py run_pool_history_official.py [YYYYMMDD] [--with-dt] [--workers 5] [--days 250]
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data import hithink as H  # noqa: E402

args = sys.argv[1:]
D = next((a for a in args if a.isdigit() and len(a) == 8),
         dt.datetime.now().strftime("%Y%m%d"))
WITH_DT = "--with-dt" in args
WORKERS = int(args[args.index("--workers") + 1]) if "--workers" in args else 5
DAYS = int(args[args.index("--days") + 1]) if "--days" in args else 240
ONLY_MISSING = "--only-missing" in args      # 只补已有文件里失败的日期（v7.10）

OUT = os.path.join("data", "cache", "pool_history_official.json")
LOG = os.path.join("output", "pool_history_official.txt")
os.makedirs("output", exist_ok=True)
o = io.open(LOG, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")
    o.flush()


w("官方池历史重建  %s   目标日 %s   workers=%d days=%d with_dt=%s"
  % (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), D, WORKERS, DAYS, WITH_DT))
w("")
if not H.enabled():
    w("⚠️ 未配置 API Key")
    o.close()
    print("no key")
    raise SystemExit(2)

# 1) 交易日历
end_ts = dt.datetime.strptime(D, "%Y%m%d")
start = (end_ts - dt.timedelta(days=int(DAYS * 1.7))).strftime("%Y%m%d")
cal = H.trading_days(start, D)
cal = cal[-DAYS:]
w("交易日历：%d 个（%s ~ %s）" % (len(cal), cal[0] if cal else "-", cal[-1] if cal else "-"))


def one(day: str):
    """取单日统计（+可选跌停家数）。1003=超出官方一年保留期，单独标注而非「失败」。"""
    rec = {"date": day, "source": "hithink"}
    try:
        st = H.limit_up_statistics(day)
        rec["zt"] = st.get("limit_up_stock_count")
        rec["zb"] = st.get("open_stock_count")
        rec["seal_rate"] = st.get("seal_rate")
        pb = st.get("page_boards") or []
        cnt = {x.get("board_level"): x.get("stock_count") or 0 for x in pb}
        rec["lianban"] = sum(int(cnt.get(k) or 0)
                             for k in ("two", "three", "four", "five_plus"))
        ex = [int(x.get("board_num") or 0) for x in (st.get("exact_boards") or [])]
        rec["max_board"] = max(ex) if ex else (5 if cnt.get("five_plus") else 0)
        zt = rec.get("zt") or 0
        zb = rec.get("zb") or 0
        rec["zhaban_rate"] = (zb / (zt + zb)) if (zt + zb) else 0.0
    except H.HithinkError as e:
        rec["error"] = "HithinkError"
        rec["code"] = e.code
        if e.code == 1003:
            rec["out_of_range"] = True          # 官方仅保留近一年，属**设计限制**，不是故障
            rec["note"] = "超出官方一年保留期（code=1003）"
        elif e.code == 3002:
            rec["note"] = "数据未就绪（code=3002）"
    except Exception as e:  # noqa: BLE001
        rec["error"] = "%s" % type(e).__name__
    if WITH_DT:
        try:
            rec["dt"] = len(H.limit_down_pool(day))
        except Exception:  # noqa: BLE001
            rec["dt"] = None
    return rec


rows = []
if ONLY_MISSING and os.path.exists(OUT):
    old = json.load(io.open(OUT, encoding="utf-8"))
    have = {r["date"] for r in old if r.get("zt") is not None}
    need = [d for d in cal if d not in have]
    w("--only-missing：已有 %d 天成功，待补 %d 天" % (len(have), len(need)))
    if not need:
        w("  无缺失，直接退出")
        o.close()
        print("nothing missing")
        raise SystemExit(0)
    with ThreadPoolExecutor(max_workers=max(1, WORKERS)) as ex:
        new = {r["date"]: r for r in ex.map(one, need)}
    rows = [new.get(r["date"], r) for r in old]
    rows += [r for d, r in new.items() if d not in {x["date"] for x in old}]
    rows.sort(key=lambda r: r["date"])
else:
    with ThreadPoolExecutor(max_workers=max(1, WORKERS)) as ex:
        for i, rec in enumerate(ex.map(one, cal), 1):
            rows.append(rec)
            if i % 25 == 0 or i == len(cal):
                w("  进度 %d/%d（最新 %s：涨停 %s｜炸板 %s｜连板 %s｜最高 %s）"
                  % (i, len(cal), rec["date"], rec.get("zt"), rec.get("zb"),
                     rec.get("lianban"), rec.get("max_board")))

ok = [r for r in rows if r.get("zt") is not None]
oor = [r for r in rows if r.get("out_of_range")]
w("成功 %d / %d 天｜超出一年保留期 %d 天%s"
  % (len(ok), len(rows), len(oor),
     ("（%s ~ %s，官方设计限制，**不可补**）" % (oor[0]["date"], oor[-1]["date"])) if oor else ""))
json.dump(sorted(rows, key=lambda r: r["date"]),
          io.open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
w("已写 %s" % OUT)

# 2) 与现有（抓取）序列对比 T/ΔT
w("")
w("=== T/ΔT 对比（官方序列 vs 抓取序列，同一算法） ===")
try:
    from src.factors.pool_temp import format_temp_line, temperature

    new_t = temperature(sorted(ok, key=lambda r: r["date"]), D, lookback=60)
    w("  官方： " + format_temp_line(new_t))
    old_p = os.path.join("data", "cache", "pool_history_ths.json")
    if os.path.exists(old_p):
        old = [x for x in json.load(io.open(old_p, encoding="utf-8"))
               if x.get("zt") is not None]
        dts = sorted(x["date"] for x in old)
        if D <= dts[-1]:
            old_t = temperature(old, D, lookback=60)
            w("  抓取： " + format_temp_line(old_t))
            w("  差异： ΔT_T=%+.1f｜ΔT_ΔT=%+.1f｜窗口 官方 %s 天 vs 抓取 %s 天"
              % ((new_t.get("temperature") or 0) - (old_t.get("temperature") or 0),
                 (new_t.get("temperature_delta") or 0) - (old_t.get("temperature_delta") or 0),
                 new_t.get("window"), old_t.get("window")))
except Exception as e:  # noqa: BLE001
    w("  对比失败：%s" % type(e).__name__)

o.close()
print("done ->", OUT, "ok=%d/%d" % (len(ok), len(rows)))
