# -*- coding: utf-8 -*-
"""新闻面：同花顺 7×24 红字 + 财联社电报红字，抓**近 N 小时全部**（默认 24h）。

识别规则
--------
* 同花顺：接口 `tapp/news/push/stock`，字段 **`color=2`** 即红字（等价 `import=3`）
* 财联社：接口 `v1/roll/get_roll_list`（需 sign），字段 **`level`**：`A` 为红字要闻
  sign 算法：`md5(sha1(urlencode(sorted(params))))`

用法：py run_news_red.py [hours]   # 默认 24
产物：output/news_red_<ts>.txt
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import time
import urllib.parse
from datetime import datetime, timedelta

import requests

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

HOURS = float(sys.argv[1]) if len(sys.argv) > 1 else 24.0
CUT = datetime.now() - timedelta(hours=HOURS)
CUT_TS = int(CUT.timestamp())
UA_THS = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
          "Referer": "https://news.10jqka.com.cn/"}
UA_CLS = {"User-Agent": UA_THS["User-Agent"], "Referer": "https://www.cls.cn/telegraph"}


def ths_red(pages: int = 20):
    out = []
    for p in range(1, pages + 1):
        u = ("https://news.10jqka.com.cn/tapp/news/push/stock/"
             "?page=%d&tag=&track=website&pagesize=100" % p)
        try:
            js = requests.get(u, headers=UA_THS, timeout=12).json() or {}
        except Exception:  # noqa: BLE001
            break
        items = ((js.get("data") or {}).get("list")) or []
        if not items:
            break
        oldest = None
        for x in items:
            ts = int(x.get("ctime") or 0)
            oldest = ts if oldest is None else min(oldest, ts)
            if ts >= CUT_TS and str(x.get("color")) == "2":
                out.append({"src": "同花顺", "ts": ts,
                            "title": (x.get("title") or "").strip(),
                            "url": x.get("url") or "",
                            "tags": x.get("tag") or ""})
        if oldest and oldest < CUT_TS:
            break
        time.sleep(0.25)
    return out


def cls_red(pages: int = 30):
    out, last = [], ""
    lvl_cnt = {}
    for _ in range(pages):
        p = {"app": "CailianpressWeb", "os": "web", "sv": "7.7.5", "category": "",
             "last_time": last, "refresh_type": "1", "rn": "50"}
        p["sign"] = hashlib.md5(hashlib.sha1(
            urllib.parse.urlencode(sorted(p.items())).encode()).hexdigest().encode()).hexdigest()
        u = "https://www.cls.cn/v1/roll/get_roll_list?" + urllib.parse.urlencode(p)
        try:
            js = requests.get(u, headers=UA_CLS, timeout=12).json() or {}
        except Exception:  # noqa: BLE001
            break
        rolls = ((js.get("data") or {}).get("roll_data")) or []
        if not rolls:
            break
        oldest = None
        for x in rolls:
            ts = int(x.get("ctime") or 0)
            oldest = ts if oldest is None else min(oldest, ts)
            if ts < CUT_TS:
                continue
            lv = str(x.get("level") or "").strip().upper()
            lvl_cnt[lv or "(空)"] = lvl_cnt.get(lv or "(空)", 0) + 1
            # 财联社红字 = level "B"（实测 2547116 即 B 级，且唯一带 recommend=1/jpush=1）；
            # A 级更罕见（置顶特级），一并计入
            if lv in ("A", "B"):
                out.append({"src": "财联社", "ts": ts,
                            "title": (x.get("title") or x.get("brief") or "").strip(),
                            "url": "https://www.cls.cn/detail/%s" % (x.get("id") or ""),
                            "tags": "level=%s" % lv})
        if oldest and oldest < CUT_TS:
            break
        last = str(oldest or "")
        time.sleep(0.3)
    return out, lvl_cnt


def main():
    a = ths_red()
    b, lvl = cls_red()
    allx = a + b
    # 去重（标题前 30 字相同视为同一条）
    seen, uniq = set(), []
    for x in sorted(allx, key=lambda t: -t["ts"]):
        k = x["title"][:30]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(x)
    L = ["=== 近 %.0f 小时红字要闻（截至 %s）==="
         % (HOURS, datetime.now().strftime("%Y-%m-%d %H:%M")),
         "同花顺 %d 条｜财联社 %d 条（level 分布 %s）｜去重后 **%d 条**"
         % (len(a), len(b), lvl, len(uniq)), ""]
    for x in uniq:
        L.append("[%s][%s] %s"
                 % (time.strftime("%m-%d %H:%M", time.localtime(x["ts"])), x["src"], x["title"]))
    out = "output/news_red_%s.txt" % datetime.now().strftime("%Y%m%d_%H%M")
    io.open(out, "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))
    # 入库（v7.55）：红字→t_news_flash / 财联社→t_cls_telegraph，不再只是 txt 中间产物
    try:
        import pandas as pd
        from src.data import db, store
        nf, cl = [], []
        for x in uniq:
            ms = int(x["ts"]) * 1000
            dtv = datetime.fromtimestamp(x["ts"])
            if x["src"] == "同花顺":
                nid = ((x.get("url") or "").rstrip("/").rsplit("/", 1)[-1].split(".")[0]
                       or ("ths_%d" % x["ts"]))
                nf.append({"news_id": nid, "tag_id": None, "title": x["title"], "summary": None,
                           "create_time_ms": ms, "create_time": dtv,
                           "encoded_url": x.get("url"), "source": "ths"})
            else:
                cid = (x.get("url") or "").rstrip("/").rsplit("/", 1)[-1] or ("cls_%d" % x["ts"])
                lv = (x.get("tags") or "").split("=")[-1] if "=" in (x.get("tags") or "") else ""
                cl.append({"cls_id": cid, "level": lv, "title": x["title"], "content": None,
                           "ts": dtv, "url": x.get("url"), "recommend": None, "source": "cls"})
        if nf:
            store.upsert_df(db.get_engine(), "t_news_flash", pd.DataFrame(nf), ("news_id",))
        if cl:
            store.upsert_df(db.get_engine(), "t_cls_telegraph", pd.DataFrame(cl), ("cls_id",))
        print("[入库] 同花顺红字 %d｜财联社 %d" % (len(nf), len(cl)))
    except Exception as e:  # noqa: BLE001
        print("[入库跳过] %s" % e)


if __name__ == "__main__":
    main()
