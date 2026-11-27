# -*- coding: utf-8 -*-
"""按「内」字口径（3~10 日取 max 对 100%、3~30 日取 max 对 200%）+ 明日推演，输出观察名单。"""
import io
import sys

import requests

sys.path.insert(0, ".")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass
from src.factors.dev_windows import (dev_windows, forecast_red_line,  # noqa: E402
                                     format_red_line, red_line)
from src.utils import get_board, get_limit_pct  # noqa: E402

BMAP = {"sh_main": "000002", "sz_main": "399107", "chinext": "399102",
        "star": "000688", "bse": "899050"}
TX = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,,120,"
WATCH = {"603324": ("sh", "盛剑科技"), "002771": ("sz", "真视通"),
         "002579": ("sz", "中京电子"), "301391": ("sz", "卡莱特"),
         "301413": ("sz", "安培龙"), "300703": ("sz", "创源股份"),
         "002242": ("sz", "九阳股份"), "603960": ("sh", "克来机电"),
         "603030": ("sh", "全筑股份"), "300324": ("sz", "旋极信息")}
IDX = {"000002": "sh000002", "399107": "sz399107", "399102": "sz399102",
       "000688": "sh000688", "899050": "bj899050"}


def kline(sym):
    js = requests.get(TX % sym, headers={"User-Agent": "Mozilla/5.0"}, timeout=12).json() or {}
    d = (js.get("data") or {}).get(sym) or {}
    arr = d.get("qfqday") or d.get("day") or []
    out = {}
    for r in arr:
        if len(r) >= 3:
            try:
                out[str(r[0])] = float(r[2])
            except Exception:  # noqa: BLE001
                pass
    return out


idx = {k: kline(v) for k, v in IDX.items()}
cal = sorted(idx["399107"])
END = cal[-1]
L = ["红线判据（「内」字口径）：10 日线 = max(dev3..10)/100%；30 日线 = max(dev3..30)/200%；取大者"]
L.append("数据源：腾讯 fqkline（前复权，基准=%s）｜指数末值 上证A %.2f / 深证A %.2f / 创业板综 %.2f"
         % (END, idx["000002"].get(END, 0), idx["399107"].get(END, 0), idx["399102"].get(END, 0)))
L.append("")
L.append("代码   名称        今日红线   等级  明日平收  明日+3%  明日+5%")
for code, (mkt, nm) in WATCH.items():
    s = kline(mkt + code)
    if END not in s:
        L.append("%s %-8s 无今日数据" % (code, nm))
        continue
    b = BMAP.get(get_board(code), "")
    ib = idx.get(b) or {}
    try:
        lim = float(get_limit_pct(code)) * 100
    except Exception:  # noqa: BLE001
        lim = 10.0
    wins = dev_windows(s, ib, cal, END, windows=range(3, 31), thr3=lim)
    rl = red_line(wins, thr10=100.0, thr30=200.0)
    fc = forecast_red_line(s, ib, cal, END, moves=(0.0, 0.03, 0.05),
                           thr10=100.0, thr30=200.0)
    fcm = {round(f["move"], 4): f["ratio"] for f in fc}
    L.append("%s %-8s %6.1f%% %-9s %7s %8s %8s"
             % (code, nm,
                100 * (rl["ratio"] or 0), rl["level"],
                ("%.1f%%" % (100 * fcm.get(0.0, 0))) if 0.0 in fcm else "-",
                ("%.1f%%" % (100 * fcm.get(0.03, 0))) if 0.03 in fcm else "-",
                ("%.1f%%" % (100 * fcm.get(0.05, 0))) if 0.05 in fcm else "-"))
    for ln in format_red_line(rl, fc):
        L.append("      " + ln.strip())
io.open("output/red_line_20261127.txt", "w", encoding="utf-8").write("\n".join(L))
print("\n".join(L))
