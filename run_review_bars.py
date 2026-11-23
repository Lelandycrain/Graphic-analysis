# -*- coding: utf-8 -*-
"""补：被复盘个股 2024-01-01~2026-11-23 日线（腾讯前复权 K 线）。"""
import json
import os
import time

import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}
CACHE = "data/cache/bulk_hist"
out = []

raw = json.load(open("_rv_data.json", encoding="utf-8"))
TODAY = raw.get("today") or "20261123"
END_DAY = "%s-%s-%s" % (TODAY[:4], TODAY[4:6], TODAY[6:])
TAG = "20240101_%s" % TODAY
zt = ((raw.get("hist") or {}).get(TODAY) or {}).get("zt_pool") or []
named = ["000530", "002242", "002685", "002148"]
all_zt = [str(x.get("c")).zfill(6) for x in zt]
core = [str(x.get("c")).zfill(6) for x in zt
        if int(x.get("lbc") or 1) >= 2 or (x.get("fund") or 0) >= 8e7]
codes = sorted(set(named) | set(core) | set(all_zt))   # 全量 146 只，保证 C6 分类完整
out.append("codes=%d" % len(codes))


def tencent(code):
    sym = ("sh" if code.startswith(("6", "5", "9")) else "sz") + code
    for attempt in range(3):
        try:
            js = requests.get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                              params={"param": "%s,day,2024-01-01,%s,900,qfq" % (sym, END_DAY)},
                              headers=UA, timeout=10).json()
        except Exception as e:  # noqa: BLE001
            time.sleep(0.8)
            if attempt == 2:
                return None, str(e)[:60]
            continue
        d = ((js or {}).get("data") or {}).get(sym) or {}
        rows = d.get("qfqday") or d.get("day") or []
        if not rows:
            time.sleep(0.8)
            if attempt == 2:
                return None, "no rows"
            continue
        break
    recs = []
    for r in rows:
        try:
            recs.append({"date": r[0], "open": float(r[1]), "close": float(r[2]),
                         "high": float(r[3]), "low": float(r[4]),
                         "volume": float(r[5]) if len(r) > 5 and r[5] else None})
        except Exception:  # noqa: BLE001
            continue
    df = pd.DataFrame(recs)
    if df.empty:
        return None, "parse empty"
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").drop_duplicates("date")
    df["pct_chg"] = (df["close"].pct_change() * 100).round(4)
    df["amount"] = None
    df["turnover"] = None
    return df[["date", "open", "high", "low", "close", "volume", "amount", "turnover", "pct_chg"]], ""


def snapshot(cs):
    secids = ",".join(("1." if c.startswith("6") else "0.") + c for c in cs)
    try:
        js = requests.get("https://push2.eastmoney.com/api/qt/ulist.np/get",
                          params={"fltt": "2", "fields": "f2,f3,f12", "secids": secids},
                          headers={"User-Agent": "Mozilla/5.0",
                                   "Referer": "https://quote.eastmoney.com/"}, timeout=8).json()
        rows = ((js or {}).get("data") or {}).get("diff") or []
        return {str(r.get("f12")).zfill(6): (r.get("f2"), r.get("f3")) for r in rows}
    except Exception:  # noqa: BLE001
        return {}


snap = snapshot(codes)
out.append("snapshot=%d" % len(snap))
ok = fail = skip = 0
for c in codes:
    path = "%s/%s_%s.pkl" % (CACHE, c, TAG)
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        skip += 1
        continue
    df, err = tencent(c)
    if df is None:
        fail += 1
        out.append("  fail %s %s" % (c, err))
        continue
    if df["date"].max() < pd.Timestamp(END_DAY) and c in snap:
        px, pct = snap[c]
        if isinstance(px, (int, float)) and px > 0:
            df = pd.concat([df, pd.DataFrame([{
                "date": pd.Timestamp(END_DAY), "open": None, "high": None, "low": None,
                "close": float(px), "volume": None, "amount": None, "turnover": None,
                "pct_chg": float(pct) if isinstance(pct, (int, float)) else None}])],
                ignore_index=True)
    df.to_pickle("%s/%s_%s.pkl" % (CACHE, c, TAG))
    ok += 1
    time.sleep(0.05)
out.append("bars ok=%d fail=%d skip=%d" % (ok, fail, skip))
json.dump({"snapshot": {k: list(v) for k, v in snap.items()}, "codes": codes},
          open("_rv_aux.json", "w", encoding="utf-8"), ensure_ascii=False)
open("_rv_bars.txt", "w", encoding="utf-8", newline="").write("\n".join(out) + "\n")
