# -*- coding: utf-8 -*-
"""大盘指数快照 / 当日成交额 / 指数年度线（**同花顺第一顺位**，§0.5 ⑦-1）。

实测（2026-11-28，免登录）：
    今日线  https://d.10jqka.com.cn/v6/line/zs_{code}/01/today.js
            字段 {1:日期, 7:开, 8:高, 9:低, 11:收, 13:成交量(股), 19:成交额(元)}
            ⚠️ 1968584 **不是**涨跌幅（实测与指数涨跌不符）→ 涨跌幅一律用年度线前收现算。
    年度线  https://d.10jqka.com.cn/v6/line/zs_{code}/01/{year}.js   → 历史成交额/收盘
    指数代码：上证 `1A0001`、创业板指 `399006`、创业板综 `399102`、深证综指 `399106`
    ❗ `zs_399001`（深证成指）返回 502、`zs_899050`（北证50）404/504 → 这两个指数 THS 不可用
"""
from __future__ import annotations

import json
from typing import Dict, Optional

import requests

UA = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
      "Referer": "https://q.10jqka.com.cn/"}

# 报告里用的名称 → THS 指数代码（深成指无 THS 端点，见模块说明）
THS_CODES = {"上证": "1A0001", "创业板": "399006", "创业板综": "399102", "深证综指": "399106"}


def _js(url: str) -> Optional[dict]:
    try:
        r = requests.get(url, headers=UA, timeout=10)
        r.encoding = "gbk"
        t = r.text or ""
        i, j = t.find("{"), t.rfind("}")
        if i < 0 or j <= i:
            return None
        return json.loads(t[i:j + 1])
    except Exception:  # noqa: BLE001
        return None


def today_quote(code: str) -> Dict[str, float]:
    """单只指数当日读数：{date, open, high, low, close, amount_yi}。"""
    d = _js("https://d.10jqka.com.cn/v6/line/zs_%s/01/today.js" % code) or {}
    o = d.get("zs_%s" % code) or {}
    if not o:
        return {}

    def f(k):
        try:
            return float(o.get(k))
        except Exception:  # noqa: BLE001
            return 0.0

    return {"date": str(o.get("1") or ""), "open": f("7"), "high": f("8"), "low": f("9"),
            "close": f("11"), "amount_yi": f("19") / 1e8}


def year_kline(code: str, year: str) -> Dict[str, Dict[str, float]]:
    """年度日线：{yyyymmdd: {open, high, low, close, amount_yi}}（用于算涨跌幅/历史成交额）。"""
    d = _js("https://d.10jqka.com.cn/v6/line/zs_%s/01/%s.js" % (code, year)) or {}
    raw = d.get("data")
    if not isinstance(raw, str):
        return {}
    out = {}
    for seg in raw.split(";"):
        p = seg.split(",")
        if len(p) < 7 or not p[0].isdigit():
            continue
        try:
            out[p[0]] = {"open": float(p[1]), "high": float(p[2]), "low": float(p[3]),
                         "close": float(p[4]), "amount_yi": float(p[6]) / 1e8}
        except Exception:  # noqa: BLE001
            continue
    return out


def market_snapshot() -> Dict[str, Dict[str, float]]:
    """四大指数快照（THS 能给几个给几个）：{名称: {close, pct, amount_yi}}。

    涨跌幅 = 今日收盘 / 年度线上一交易日收盘 − 1（today.js 无可靠涨跌幅字段）。
    """
    out: Dict[str, Dict[str, float]] = {}
    for name, code in THS_CODES.items():
        q = today_quote(code)
        if not q or not q.get("close"):
            continue
        yr = q["date"][:4] or "2026"
        kl = year_kline(code, yr)
        prev = None
        for d in sorted(kl):
            if d < q["date"]:
                prev = kl[d]["close"]
        out[name] = {"close": q["close"],
                     "pct": (100 * (q["close"] / prev - 1)) if prev else 0.0,
                     "amount_yi": q.get("amount_yi", 0.0), "date": q["date"]}
    return out


def market_amount(date: str = "") -> Dict[str, float]:
    """沪深两市成交额（亿元）：上证 1A0001 + 深证综指 399106（全市场口径）。

    返回 {"sh","sz","hs","date"}；date 为空则取今日。
    """
    if not date:
        q = today_quote("1A0001")
        date = q.get("date") or ""
    out = {"sh": 0.0, "sz": 0.0, "hs": 0.0, "date": date}
    for k, code in (("sh", "1A0001"), ("sz", "399106")):
        kl = year_kline(code, date[:4]) if date else {}
        if date and date in kl:
            out[k] = kl[date]["amount_yi"]
        else:
            q = today_quote(code)
            out[k] = q.get("amount_yi", 0.0) if q else 0.0
    out["hs"] = out["sh"] + out["sz"]
    return out
