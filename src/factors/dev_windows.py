# -*- coding: utf-8 -*-
"""偏离值「全窗口 + 滚动预警」模块（合规判定与前瞻分离）。

为什么需要它
-----------
交易所只认 **3 日（异常波动）/ 10 日（+100%）/ 30 日（+200%）** 三个窗口，
但窗口是**每日滚动重算**的：明天算"连续 10 个交易日"时，基期会往后挪一天。
所以同一只股票今天 `dev9` 很高、`dev10` 却不那么高（基期差异），
而 **今天的 dev9 恰好就是明天的 dev10**（只差明天一天的涨跌）。

结论：**判定/禁开仓只用 dev10 / dev30（官方口径）**；
`dev7/dev8/dev9/dev11` 与"明日推演"只作**前瞻预警**，不能写进否决规则。

对外函数
--------
dev_windows(stock_closes, idx_closes, calendar, end) -> [{n, stock, index, dev, thr, ratio}]
official_level(dev10, dev30, thr10=100, thr30=200) -> (level, ratio)
rolling_forecast(stock_closes, idx_closes, calendar, end, moves) -> [{move, dev10, ratio}]
format_dev_block(...) -> [str]
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from src.data.review_bars import window_return

# 展示/预警用的窗口（官方只有 10/30，其余仅前瞻）
WINDOWS: Tuple[int, ...] = (3, 5, 7, 8, 9, 10, 11, 30)
# 官方阈值（%）：3 日 = 异常波动（按板块 20/30/40），10 日 = 100，30 日 = 200
THRESH = {3: 20.0, 10: 100.0, 30: 200.0}
# 四级预警（红线占比 = dev / 阈值）
LEVELS = ((0.90, "RED"), (0.80, "ORANGE"), (0.65, "YELLOW"))
LEVEL_CN = {"TRIGGERED": "已触发", "RED": "红", "ORANGE": "橙", "YELLOW": "黄",
            "NORMAL": "正常", "no_data": "无数据"}


def _thr(n: int, thr3: float = 20.0) -> float:
    if n == 3:
        return thr3
    if n <= 10:
        return THRESH[10]
    return THRESH[30]


def dev_windows(stock_closes: Dict[str, float], idx_closes: Dict[str, float],
                calendar: Sequence[str], end: str,
                windows: Sequence[int] = WINDOWS,
                thr3: float = 20.0) -> List[Dict]:
    """给定窗口的区间偏离（个股区间涨跌幅 − 基准指数区间涨跌幅）。"""
    out: List[Dict] = []
    for n in windows:
        a = window_return(stock_closes, calendar, end, n)
        b = window_return(idx_closes, calendar, end, n)
        if a is None or b is None:
            continue
        dev = a - b
        thr = _thr(n, thr3)
        out.append({"n": n, "stock": a, "index": b, "dev": dev,
                    "thr": thr, "ratio": dev / thr if thr else None})
    return out


def official_level(dev10: Optional[float], dev30: Optional[float],
                   thr10: float = 100.0, thr30: float = 200.0) -> Tuple[str, Optional[float]]:
    """只按**官方窗口**给等级：触发 / 红 / 橙 / 黄 / 正常。"""
    ratios = []
    if dev10 is not None:
        ratios.append(dev10 / thr10)
    if dev30 is not None:
        ratios.append(dev30 / thr30)
    if not ratios:
        return "no_data", None
    r = max(ratios)
    if r >= 1.0:
        return "TRIGGERED", r
    for lo, name in LEVELS:
        if r >= lo:
            return name, r
    return "NORMAL", r


def rolling_forecast(stock_closes: Dict[str, float], idx_closes: Dict[str, float],
                     calendar: Sequence[str], end: str,
                     moves: Sequence[float] = (0.0, 0.03, 0.05, 0.08),
                     idx_move: float = 0.0,
                     n: int = 10) -> List[Dict]:
    """**明日** n 日窗口的偏离推演（基期滚出窗口一天）。

    明日 dev_n = 个股[明日]/个股[基期] − 1 − (指数[明日]/指数[基期] − 1)
    其中基期 = calendar 中 end 往前 (n−1) 个交易日。
    """
    if end not in calendar or end not in stock_closes or end not in idx_closes:
        return []
    i = calendar.index(end)
    if i - (n - 1) < 0:
        return []
    base = calendar[i - (n - 1)]
    c0, i0 = stock_closes.get(base), idx_closes.get(base)
    c1, i1 = stock_closes[end], idx_closes[end]
    if None in (c0, i0, c1, i1) or not c0 or not i0:
        return []
    out = []
    for m in moves:
        cn = c1 * (1 + m)
        iN = i1 * (1 + idx_move)
        dev = (cn / c0 - 1) * 100 - (iN / i0 - 1) * 100
        out.append({"move": m, "dev": dev, "ratio": dev / THRESH[10]})
    return out


def format_dev_block(wins: List[Dict], level: Tuple[str, Optional[float]],
                     fc: List[Dict], thr3: float = 20.0) -> List[str]:
    """把窗口/官方判定/明日推演格式化成可读文本。"""
    L = []
    if wins:
        parts = []
        for w in wins:
            mark = "**dev%d %+.2f%%（%.1f%%）**" % (w["n"], w["dev"], 100 * w["ratio"]) \
                if w["n"] == 10 else "dev%d %+.2f%%" % (w["n"], w["dev"])
            parts.append(mark)
        L.append("  " + " ｜ ".join(parts))
    lv, r = level
    if r is not None:
        L.append("  官方口径（10/30 日）：%s（红线占比 %.1f%%）%s"
                 % (LEVEL_CN.get(lv, lv), 100 * r,
                    " → **禁开仓**" if r >= 0.80 else ""))
    if fc:
        seg = "｜".join("%s → dev10 %.1f%%（红线 %.0f%%）" % (
            "平收" if abs(f["move"]) < 1e-9 else ("涨%.0f%%" % (100 * f["move"])),
            f["dev"], 100 * f["ratio"]) for f in fc)
        L.append("  明日推演（指数按 0%%；10 日窗口基期后移一天）：%s" % seg)
        hi = max(f["ratio"] for f in fc)
        if hi >= 1.0:
            L.append("  ⚠️ 明日存在**越线**情形（≥100%）→ 触发严重异常波动")
        elif hi >= 0.90:
            L.append("  ⚠️ 明日可能进入 RED（≥90%）→ 禁隔夜")
    return L


def red_line(wins: List[Dict], thr10: float = 100.0,
             thr30: float = 200.0) -> Dict:
    """按「连续 N 个交易日**内**」的保守口径给红线占比。

    交易所原文是「连续十个交易日内…达到 +100%」「连续三十个交易日内…+200%」，
    "内" 意味着**区间内任一子窗口达标即成立**，所以：
        ratio10 = max{ dev_n / 100% : n = 3..10 }
        ratio30 = max{ dev_n / 200% : n = 3..30 }     # 覆盖 dev28/dev29 > dev30 的情形
        ratio   = max(ratio10, ratio30)
    wins 需含 n=3..30（由 dev_windows(..., windows=range(3,31)) 生成）。
    """
    def _best(lo: int, hi: int, thr: float):
        best, bn = None, None
        for w in wins:
            if lo <= w["n"] <= hi:
                r = w["dev"] / thr
                if best is None or r > best:
                    best, bn = r, w["n"]
        return best, bn

    r10, n10 = _best(3, 10, thr10)
    r30, n30 = _best(3, 30, thr30)
    cand = [x for x in (r10, r30) if x is not None]
    if not cand:
        return {"ratio": None, "level": "no_data", "ratio10": None, "ratio30": None}
    ratio = max(cand)
    if ratio >= 1.0:
        level = "TRIGGERED"
    elif ratio >= 0.90:
        level = "RED"
    elif ratio >= 0.80:
        level = "ORANGE"
    elif ratio >= 0.65:
        level = "YELLOW"
    else:
        level = "NORMAL"
    return {"ratio": ratio, "level": level, "ratio10": r10, "worst_n10": n10,
            "ratio30": r30, "worst_n30": n30}


def forecast_red_line(stock_closes: Dict[str, float], idx_closes: Dict[str, float],
                      calendar: Sequence[str], end: str,
                      moves: Sequence[float] = (0.0, 0.03, 0.05, 0.08),
                      thr10: float = 100.0, thr30: float = 200.0,
                      idx_move: float = 0.0) -> List[Dict]:
    """**明日**红线占比推演（与 red_line 同口径，但窗口整体后移一天）。

    明日 n 日窗口基期 = calendar 中 end 往前 (n−1) 个交易日（因为明天多算一天）。
    每条结果都带 ratio10/ratio30 与各自取到最大值的 n（便于复核）。
    """
    if end not in calendar or end not in stock_closes or end not in idx_closes:
        return []
    i = calendar.index(end)
    out = []
    for m in moves:
        c1 = stock_closes[end] * (1 + m)
        i1 = idx_closes[end] * (1 + idx_move)
        r10 = r30 = None
        n10 = n30 = None
        for n in range(3, 31):
            k = i - (n - 1)
            if k < 0:
                continue
            base = calendar[k]
            c0, i0 = stock_closes.get(base), idx_closes.get(base)
            if None in (c0, i0) or not c0 or not i0:
                continue
            dev = (c1 / c0 - 1) * 100 - (i1 / i0 - 1) * 100
            if n <= 10:
                r = dev / thr10
                if r10 is None or r > r10:
                    r10, n10 = r, n
            r = dev / thr30
            if r30 is None or r > r30:
                r30, n30 = r, n
        cand = [x for x in (r10, r30) if x is not None]
        if not cand:
            continue
        out.append({"move": m, "ratio": max(cand), "ratio10": r10, "ratio30": r30,
                    "n10": n10, "n30": n30})
    return out


def format_red_line(rl: Dict, fc: List[Dict]) -> List[str]:
    """红线 + 明日推演（两位小数、标注取到最大值时的 n；取更严者执行）。"""
    L = []
    if rl.get("ratio") is not None:
        L.append("  今日红线 **%.2f%%** → %s ｜10日线 **%.2f%%**（n=%s）｜30日线 **%.2f%%**（n=%s）"
                 % (100 * rl["ratio"], LEVEL_CN.get(rl["level"], rl["level"]),
                    100 * rl["ratio10"], rl.get("worst_n10"),
                    100 * rl["ratio30"], rl.get("worst_n30")))
    if fc:
        seg = "｜".join("%s **%.2f%%**（10日线 %.2f%% n=%s｜30日线 %.2f%% n=%s）" % (
            "平收" if abs(f["move"]) < 1e-9 else ("涨%.0f%%" % (100 * f["move"])),
            100 * f["ratio"], 100 * (f.get("ratio10") or 0), f.get("n10"),
            100 * (f.get("ratio30") or 0), f.get("n30")) for f in fc)
        L.append("  明日推演：%s" % seg)
        worst = max(f["ratio"] for f in fc)
        if worst >= 1.0:
            L.append("  ⚠️ 明日存在**越线**（≥100.00%）→ 按禁开仓处理")
        elif worst >= 0.90:
            L.append("  ⚠️ 明日进入 RED（≥90.00%）→ 禁隔夜")
    return L
