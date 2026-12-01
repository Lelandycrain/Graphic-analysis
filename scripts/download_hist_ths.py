"""用**同花顺**下载个股日线（前复权），供偏离值/强势股研究使用。

数据源：`https://d.10jqka.com.cn/v6/line/hs_{code}/01/all.js`
        返回 `quotebridge_v6_line_hs_{code}_01_all({...})`，`data` 为分号分隔的
        `date,open,high,low,close,volume,amount,pct_chg,...`
产物：`data/cache/bulk_hist/{code}_THS{最后交易日}.pkl`（与回测同 schema）
断点续传：已存在 `*_THS*.pkl` 的股票跳过。

用法：
    py download_hist_ths.py [N] [OFF] [SPAN] [WORKERS]
        N=抽样只数（0=全量）；OFF/SPAN=分段；WORKERS=并发（默认 4）
        N=600 即从 universe_manifest 等距抽 600 只
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
CACHE = ROOT / "data" / "cache" / "bulk_hist"
CACHE.mkdir(parents=True, exist_ok=True)
LOG = ROOT / "dl_ths.txt"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
      "Referer": "https://stockpage.10jqka.com.cn/"}
SESSION = requests.Session()
SESSION.headers.update(UA)

CFG = {"n": 0, "off": 0, "span": 10 ** 9, "workers": 3,
       "y0": 2024, "y1": 2026, "codes": [], "force": False}


def log(m):
    with LOG.open("a", encoding="utf-8") as f:
        f.write("%s %s\n" % (time.strftime("%H:%M:%S"), m))


def codes_all():
    man = ROOT / "data" / "cache" / "universe_manifest.txt"
    if man.exists():
        return [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
    return sorted({f.split("_")[0].split(".")[0] for f in os.listdir(CACHE) if f.endswith(".pkl")})


def exists_ths(code):
    return bool([f for f in os.listdir(CACHE) if f.startswith(code + "_THS")])


def ths_symbol(code):
    """THS 市场前缀：沪 sh / 深 sz / 北 bj。"""
    c = str(code).zfill(6)
    if c[0] == "6":
        return "sh"
    if c[:2] in ("43", "83", "87", "92") or c[0] in ("4", "8", "9"):
        return "bj"
    return "sz"


def _get(url, retry=2):
    """带重试的 GET（THS 会 502/超时，退避后重试）。"""
    last = None
    for k in range(retry + 1):
        try:
            r = SESSION.get(url, timeout=12)
            if r.status_code == 200 and "quotebridge" in r.text[:80]:
                return r
            last = "status=%s" % r.status_code
        except Exception as e:  # noqa: BLE001
            last = type(e).__name__
        time.sleep(1.2 * (k + 1))
    raise ValueError(last or "unknown")


def fetch_year(code, year):
    """THS 原始字段：date,open,high,low,close,volume,amount,**换手率%**,...,主力净额,主力净量。

    ⚠️ 第 8 个字段（f[7]）是**换手率**，不是涨跌幅；涨跌幅在 `fetch()` 里用
    前复权收盘价环比现算（跨年也能接上），避免把换手率当涨跌幅用。
    """
    u = "https://d.10jqka.com.cn/v6/line/%s_%s/01/%d.js" % (ths_symbol(code), code, year)
    r = _get(u)
    r.encoding = "gbk"
    m = re.search(r"\((\{.*\})\)", r.text, re.S)
    if not m:
        return []
    obj = json.loads(m.group(1))
    data = obj.get("data") or ""
    rows = []
    for seg in data.split(";"):
        f = seg.split(",")
        if len(f) < 7:
            continue
        try:
            rows.append({"date": pd.Timestamp(f[0]),
                         "open": float(f[1]), "high": float(f[2]), "low": float(f[3]),
                         "close": float(f[4]), "volume": float(f[5]), "amount": float(f[6]),
                         "turnover": float(f[7]) if len(f) > 7 and f[7] not in ("", "-") else None})
        except Exception:  # noqa: BLE001
            continue
    return rows


def fetch(code, y0=None, y1=None):
    """分年抓取（all.js 只给年份索引，数据在 /{year}.js）。"""
    rows = []
    for y in range(int(y0 or CFG["y0"]), int(y1 or CFG["y1"]) + 1):
        try:
            rows += fetch_year(code, y)
        except Exception:  # noqa: BLE001
            continue
    if not rows:
        raise ValueError("data 为空")
    df = pd.DataFrame(rows).drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
    # 涨跌幅用前复权收盘价现算（THS 原始文本里没有涨跌幅列，只有换手率）
    cl = df["close"]
    df["pct_chg"] = (cl / cl.shift(1) - 1) * 100
    return df


def one(code, force=None):
    force = CFG["force"] if force is None else force
    if exists_ths(code) and not force:
        return code, "skip", 0
    try:
        df = fetch(code)
    except Exception as e:  # noqa: BLE001
        return code, "fail:" + type(e).__name__, 0
    tag = "THS%s" % str(df["date"].max())[:10].replace("-", "")
    if force:                                   # 覆盖：先删同一只的所有旧 pkl
        for old in [f for f in os.listdir(CACHE) if f.startswith(code + "_") and f.endswith(".pkl")]:
            try:
                os.remove(CACHE / old)
            except Exception:  # noqa: BLE001
                pass
    df.to_pickle(CACHE / ("%s_%s.pkl" % (code, tag)))
    return code, "ok", len(df)


def _parse_args():
    """位置参数 [N OFF SPAN WORKERS FROM TO] + 选项 --codes a,b,c / --force。"""
    a = sys.argv[1:]
    pos = [x for x in a if not x.startswith("--")]
    if "--codes" in a:
        CFG["codes"] = [c.strip() for c in a[a.index("--codes") + 1].split(",") if c.strip()]
    CFG["force"] = "--force" in a
    nums = []
    for x in pos:
        try:
            nums.append(int(x))
        except ValueError:
            CFG["codes"] += [c.strip() for c in x.split(",") if c.strip()]
    if len(nums) > 0:
        CFG["n"] = nums[0]
    if len(nums) > 1:
        CFG["off"] = nums[1]
    if len(nums) > 2:
        CFG["span"] = nums[2]
    if len(nums) > 3:
        CFG["workers"] = nums[3]
    if len(nums) > 4:
        CFG["y0"] = nums[4]
    if len(nums) > 5:
        CFG["y1"] = nums[5]


def main():
    _parse_args()
    if CFG["codes"]:
        codes = list(dict.fromkeys(CFG["codes"]))
    else:
        codes = codes_all()
        if CFG["n"] and CFG["n"] < len(codes):
            step = len(codes) / float(CFG["n"])
            codes = [codes[int(i * step)] for i in range(CFG["n"])]
        codes = codes[CFG["off"]:CFG["off"] + CFG["span"]]
    log("=== START n=%d off=%d span=%d workers=%d force=%s"
        % (len(codes), CFG["off"], CFG["span"], CFG["workers"], CFG["force"]))
    t0, ok, skip, fail = time.time(), 0, 0, 0
    with ThreadPoolExecutor(max_workers=CFG["workers"]) as ex:
        for i, (c, st, n) in enumerate(ex.map(one, codes), 1):
            if st == "ok":
                ok += 1
            elif st == "skip":
                skip += 1
            else:
                fail += 1
            if i % 50 == 0 or i == len(codes):
                el = time.time() - t0
                rate = i / el if el else 0
                eta = (len(codes) - i) / rate if rate else 0
                log("  %d/%d ok=%d skip=%d fail=%d (%.0fs, %.2f/s, ETA %.0fmin)"
                    % (i, len(codes), ok, skip, fail, el, rate, eta / 60))
    log("=== DONE ok=%d skip=%d fail=%d (%.0fs)" % (ok, skip, fail, time.time() - t0))


if __name__ == "__main__":
    main()
