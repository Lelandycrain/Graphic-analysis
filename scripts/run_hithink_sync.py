# -*- coding: utf-8 -*-
"""②' 用官方 dump 校验/校正本地 pkl 的最新 K（v7.05）。

思路（为什么不是简单覆盖）：
    dump 是**未复权**，本地 pkl 是**前复权**，直接把 dump 的 close 写进 pkl 会污染口径。
    所以：
      1) 先用「相邻日收盘价比」找出与 dump 不一致的票（除权日会被误报，见 2）；
      2) 对不一致的票，用官方 `prices/historical(adjust=forward)` 取**前复权**序列
         （与 pkl 同口径），只替换【最后 N 个交易日】的行 → 口径一致、不越权改历史；
      3) 每次改写前备份到 data/cache/bulk_hist/_bak/。

用法：
    py run_hithink_sync.py [YYYYMMDD]            # 检查并修复（默认最近 10 日）
    py run_hithink_sync.py --dry-run             # 只报不写
    py run_hithink_sync.py --codes 000029,002579 # 只处理指定票

产物：output/hithink_sync_<date>.txt
"""
from __future__ import annotations

import datetime as dt
import glob
import io
import json
import os
import shutil
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data import hithink as H  # noqa: E402
from src.data import hithink_dump as D  # noqa: E402

args = sys.argv[1:]
DATES = [a for a in args if a.isdigit() and len(a) == 8]
DATE = DATES[0] if DATES else dt.datetime.now().strftime("%Y%m%d")
DRY = "--dry-run" in args
REUSE = "--reuse" in args        # v7.12：复用本地 daily-k-10d（复盘每次跑，别重复下 1MB）
ONLY = []
if "--codes" in args:
    ONLY = [c.strip().zfill(6) for c in args[args.index("--codes") + 1].split(",") if c.strip()]

OUT = os.path.join("output", "hithink_sync_%s.txt" % DATE)
BAK = os.path.join("data", "cache", "bulk_hist", "_bak")
os.makedirs("output", exist_ok=True)
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")
    o.flush()


w("②' 官方 dump 校正本地 pkl  %s  目标日 %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), DATE))
w("")

if not H.enabled():
    w("跳过：未配置 API Key（不影响复盘；抓取口径照旧）")
    o.close()
    print("no key -> skip")
    raise SystemExit(0)

# 1) dump（近 10 日，够覆盖“最新 K”问题）
try:
    _need = True
    if REUSE:
        _st = os.path.join("data", "cache", "hithink_dumps", "state.json")
        if os.path.exists(_st):
            try:
                _s = json.load(io.open(_st, encoding="utf-8"))
                _need = str(_s.get("date_max") or "") < DATE
            except Exception:  # noqa: BLE001
                _need = True
        else:
            _need = True
        if not _need:
            w("dump: --reuse，本地 daily-k-10d 已覆盖 %s → 跳过下载" % DATE)
    if _need:
        D.download("daily-k-10d")
    dump = D.to_daily(D.load("daily-k-10d"))
except Exception as e:  # noqa: BLE001
    w("跳过：dump 下载失败（%s）" % type(e).__name__)
    o.close()
    print("dump failed -> skip")
    raise SystemExit(0)

dates = sorted(dump["date"].unique())
w("dump: %d 行 / %d 只 / %s~%s" % (len(dump), dump["ticker"].nunique(), dates[0], dates[-1]))
try:                                   # v7.12：记 state，供 --reuse 判断下次是否要重下
    D.save_state({"last_kind": "daily-k-10d",
                  "last_at": dt.datetime.now().isoformat(timespec="seconds"),
                  "rows": int(len(dump)), "stocks": int(dump["ticker"].nunique()),
                  "dates": int(len(dates)), "date_min": dates[0], "date_max": dates[-1]})
except Exception:  # noqa: BLE001
    pass
d2 = dump.pivot_table(index="date", columns="ticker", values="close", aggfunc="last")
pct_dump = d2.pct_change()

ALL_FILES = sorted(glob.glob(os.path.join("data", "cache", "bulk_hist", "*.pkl")))
_siblings: dict = {}
for _f in ALL_FILES:
    _siblings.setdefault(os.path.basename(_f).split("_")[0].zfill(6), []).append(_f)
files = list(ALL_FILES)
if ONLY:
    files = [f for f in files if os.path.basename(f).split("_")[0].zfill(6) in ONLY]
elif "--all" in args:
    pass
else:
    # 默认只查「复盘当日刷新的日线」(*_THS<date>.pkl) 与近 3 天改过的文件 —— 又快又覆盖今天的判据
    import time as _t

    cut = _t.time() - 3 * 86400
    files = [f for f in files
             if (("_THS" in os.path.basename(f) and DATE in os.path.basename(f))
                 or os.path.getmtime(f) >= cut)]
# 同一只票可能有多份（THS 单日 + 区间全量）→ 只取最新那份做判定，命中后全部一起修
by_code: dict = {}
for f in files:
    c = os.path.basename(f).split("_")[0].zfill(6)
    if c not in by_code or os.path.getmtime(f) > os.path.getmtime(by_code[c]):
        by_code[c] = f
files = sorted(by_code.values())
w("待检 pkl：%d 只（去重后）" % len(files))
w("")

fixed, ok_n, skip_n = 0, 0, 0
details = []
for f in files:
    code = os.path.basename(f).split("_")[0].zfill(6)
    if code not in d2.columns:
        skip_n += 1
        continue
    try:
        loc = pd.read_pickle(f)
    except Exception:  # noqa: BLE001
        skip_n += 1
        continue
    loc["date"] = pd.to_datetime(loc["date"], errors="coerce").dt.strftime("%Y%m%d")
    s = loc.set_index("date")["close"].reindex(d2.index)
    diff = (pct_dump[code] - s.pct_change()).abs()
    worst = float(diff.max()) if diff.notna().any() else 0.0
    if worst <= 0.01:
        ok_n += 1
        continue
    # 2) 用官方前复权序列校正最后 N 日
    try:
        rows = H.history(code, dates[0], dates[-1], adjust="forward")
    except Exception as e:  # noqa: BLE001
        details.append((code, worst, "取官方前复权失败 %s" % type(e).__name__))
        skip_n += 1
        continue
    if not rows:
        details.append((code, worst, "官方无数据"))
        skip_n += 1
        continue
    off = pd.DataFrame({
        "date": pd.to_datetime([r["date_ms"] for r in rows], unit="ms", utc=True)
                  .tz_convert("Asia/Shanghai").strftime("%Y%m%d"),
        "open": [r.get("open_price") for r in rows],
        "high": [r.get("high_price") for r in rows],
        "low": [r.get("low_price") for r in rows],
        "close": [r.get("close_price") for r in rows],
        "volume": [r.get("volume") for r in rows],
        "amount": [r.get("turnover") for r in rows],
    })
    off["pct_chg"] = off["close"].pct_change() * 100
    new = loc[~loc["date"].isin(off["date"])].copy()
    for c in ("turnover",):
        if c not in off.columns:
            off[c] = None
    merged = pd.concat([new, off], ignore_index=True).sort_values("date").reset_index(drop=True)
    chg = merged[merged["date"] == dates[-1]]
    old = loc[loc["date"] == dates[-1]]
    if old.empty or chg.empty:
        skip_n += 1
        continue
    o_close = float(old["close"].iloc[0])
    n_close = float(chg["close"].iloc[0])
    real = abs(o_close - n_close) > 1e-6
    if real:
        details.append((code, worst, "11-27 收盘 %.2f → **%.2f**" % (o_close, n_close), True))
    else:
        details.append((code, worst, "11-27 收盘 %.2f（未变，属除权日口径差）" % o_close, False))
    if not DRY:
        os.makedirs(BAK, exist_ok=True)
        for _f in _siblings.get(code, [f]):
            try:
                _t = pd.read_pickle(_f)
                _t["date"] = pd.to_datetime(_t["date"], errors="coerce").dt.strftime("%Y%m%d")
                _keep = _t[~_t["date"].isin(off["date"])].copy()
                for c in ("turnover",):
                    if c not in off.columns:
                        off[c] = None
                _m = pd.concat([_keep, off], ignore_index=True).sort_values("date")
                shutil.copy2(_f, os.path.join(BAK, os.path.basename(_f)))
                _m.to_pickle(_f)
            except Exception:  # noqa: BLE001
                continue
    fixed += 1

w("=== 结果 ===")
_n_real = sum(1 for d in details if len(d) > 3 and d[3])
w("  一致 %d 只｜被标记 %d 只（其中 **收盘真错 %d 只**，其余为除权日口径差）｜跳过 %d 只"
  % (ok_n, fixed, _n_real, skip_n))
if details:
    w("")
    w("  逐只明细（★ = 收盘被改正）：")
    for code, worst, msg, *_rest in details[:60]:
        w("    %s 最大日涨幅差 %.4f ｜ %s" % (code, worst, msg))
w("")
w("说明：只替换【%s~%s】区间的前复权行；改写前已备份到 %s" % (dates[0], dates[-1], BAK))
w("      %s" % ("（--dry-run：未写盘）" if DRY else ""))
o.close()
print("done ->", OUT, "fixed=%d ok=%d skip=%d" % (fixed, ok_n, skip_n))
