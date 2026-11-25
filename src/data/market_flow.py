# -*- coding: utf-8 -*-
"""M6 外围市场 / I6 ETF 资金（腾讯行情，非东财；免登录）。

- M6：美股三大指数、恒生指数 → 隔夜/外围情绪
- I6：宽基与主要行业 ETF 的涨跌幅 + 成交额 → 资金偏好（宽基 vs 行业、成长 vs 价值）

腾讯字段位（实测）：3=现价, 30=时间, 31=涨跌额, 32=涨跌幅%, 37=成交额
    美股指数成交额单位为元；A 股 ETF 为万元（本模块统一换算为**亿元**）。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

import requests

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}
OVERSEAS = {"usDJI": "道琼斯", "usIXIC": "纳斯达克", "usINX": "标普500", "hkHSI": "恒生指数"}
ETF = {
    "sh510300": "沪深300ETF", "sh510500": "中证500ETF", "sh588000": "科创50ETF",
    "sz159915": "创业板ETF", "sh512880": "证券ETF", "sh512480": "半导体ETF",
    "sh515790": "光伏ETF", "sh512690": "酒ETF", "sh512170": "医疗ETF",
    "sh516160": "新能源ETF",
}
WIDE = ("沪深300ETF", "中证500ETF", "科创50ETF", "创业板ETF")
WIDE_KEYS = ("sh510300", "sh510500", "sh588000", "sz159915")


def parse_quotes(text: str, amount_unit: str = "wan") -> Dict[str, Dict[str, Any]]:
    """腾讯行情文本 → {key: {name, close, pct, amount_yi, time}}。

    `amount_unit`：'wan'（A 股 ETF，成交额单位万元）或 'yuan'（海外指数，元）。
    """
    out: Dict[str, Dict[str, Any]] = {}
    for line in (text or "").split(";"):
        if "~" not in line:
            continue
        head = line.split("=", 1)[0].replace("v_", "").strip()
        f = line.split("~")

        def g(i):
            return f[i].strip() if len(f) > i else ""

        code = g(2)
        if not code:
            continue
        if re.fullmatch(r"(sh|sz|bj)\d{6}", head):
            key = head                       # ETF：保留 sh/sz 前缀（与 ETF/WIDE_KEYS 对齐）
        elif re.fullmatch(r"\d{6}", code):
            key = code
        else:
            key = head                       # 海外指数：usDJI / hkHSI
        try:
            close = float(g(3)) if g(3) else None
            pct = float(g(32)) if g(32) not in ("", "-") else None
            amt = float(g(37)) if g(37) not in ("", "-") else None
            amt_yi = None
            if amt is not None:
                amt_yi = amt / 1e4 if amount_unit == "wan" else amt / 1e8
        except Exception:  # noqa: BLE001
            continue
        out[key] = {"name": g(1) or OVERSEAS.get(head) or ETF.get(code, code),
                    "close": close, "pct": pct, "amount_yi": amt_yi, "time": g(30)}
    return out


def fetch_overseas() -> Dict[str, Dict[str, Any]]:
    try:
        r = requests.get("https://qt.gtimg.cn/q=" + ",".join(OVERSEAS), headers=UA, timeout=10)
        r.encoding = "gbk"
        d = parse_quotes(r.text, amount_unit="yuan")
        for k, v in d.items():
            v["name"] = OVERSEAS.get(k, v["name"])
        return d
    except Exception:  # noqa: BLE001
        return {}


def fetch_index() -> Dict[str, Dict[str, Any]]:
    """A 股三大指数（腾讯，作新浪的兜底）。"""
    keys = {"sh000001": "上证", "sz399001": "深成", "sz399006": "创业板"}
    try:
        r = requests.get("https://qt.gtimg.cn/q=" + ",".join(keys), headers=UA, timeout=10)
        r.encoding = "gbk"
        d = parse_quotes(r.text, amount_unit="wan")
        out = {}
        for k, v in d.items():
            nm = keys.get(k)
            if nm:
                out[nm] = v
        return out
    except Exception:  # noqa: BLE001
        return {}


def fetch_etf() -> Dict[str, Dict[str, Any]]:
    try:
        r = requests.get("https://qt.gtimg.cn/q=" + ",".join(ETF), headers=UA, timeout=10)
        r.encoding = "gbk"
        d = parse_quotes(r.text, amount_unit="wan")
        for k, v in d.items():
            v["name"] = ETF.get(k, v["name"])
        return d
    except Exception:  # noqa: BLE001
        return {}


def format_overseas_line(d: Dict[str, Dict[str, Any]]) -> str:
    if not d:
        return "M6 外围：N/A（腾讯行情取数失败）"
    parts = ["%s %+.2f%%" % (v["name"], v["pct"]) for v in d.values() if v["pct"] is not None]
    t = next((v["time"] for v in d.values() if v.get("time")), "")
    return "M6 外围：%s（时间 %s；若为北京时间 21:30 后的读数，属**A 股次一交易日**隔夜信息）" % (
        " ｜ ".join(parts), t)


def format_etf_line(d: Dict[str, Dict[str, Any]]) -> str:
    if not d:
        return "I6 ETF：N/A（腾讯行情取数失败）"
    rows = [(k, v) for k, v in d.items() if v.get("pct") is not None]
    rows.sort(key=lambda kv: -kv[1]["pct"])

    def _fmt(kv):
        v = kv[1]
        return "%s %+.2f%%(%.1f亿)" % (v["name"], v["pct"], v.get("amount_yi") or 0)

    top = "、".join(_fmt(kv) for kv in rows[:4])
    bot = "、".join(_fmt(kv) for kv in rows[-3:])
    wide = [v["pct"] for k, v in rows if k in WIDE_KEYS]
    ind = [v["pct"] for k, v in rows if k not in WIDE_KEYS]
    rel = ""
    if wide and ind:
        w_avg, i_avg = sum(wide) / len(wide), sum(ind) / len(ind)
        rel = "｜宽基均值 %+.2f%% vs 行业均值 %+.2f%%（%s占优）" % (
            w_avg, i_avg, "宽基" if w_avg > i_avg else "行业")
    return "I6 ETF：强 %s ｜弱 %s%s" % (top, bot, rel)
