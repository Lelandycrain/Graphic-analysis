# -*- coding: utf-8 -*-
"""新浪日线（非东财）：用于 C5「60 日位置」等个股量价位置判断。

接口：money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData
      ?symbol=sz002579&scale=240&ma=no&datalen=70      # 240=日线
返回：[{day, open, high, low, close, volume}, ...] 前复权口径（新浪为不复权，用于位置判断够用）
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import requests

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
URL = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
       "CN_MarketData.getKLineData?symbol=%s&scale=240&ma=no&datalen=%d")


def _sina_symbol(code: str) -> str:
    c = str(code).zfill(6)
    if c[0] == "6":
        return "sh" + c
    if c[:2] in ("43", "83", "87", "92"):
        return "bj" + c
    return "sz" + c


def daily_bars(code: str, n: int = 70) -> List[Dict[str, Any]]:
    try:
        r = requests.get(URL % (_sina_symbol(code), n), headers=UA, timeout=10)
        r.encoding = "gbk"
        txt = (r.text or "").strip()
        if not txt.startswith("["):
            return []
        rows = json.loads(txt)
        return [{"day": x["day"], "open": float(x["open"]), "high": float(x["high"]),
                 "low": float(x["low"]), "close": float(x["close"]),
                 "volume": float(x.get("volume") or 0)} for x in rows]
    except Exception:  # noqa: BLE001
        return []


def position_60(bars: List[Dict[str, Any]], window: int = 60) -> Optional[Dict[str, Any]]:
    """60 日位置：close 在 [min(low), max(high)] 中的百分位；附 20 日涨幅、距高点回撤。"""
    if not bars or len(bars) < 5:
        return None
    w = bars[-window:]
    lo = min(b["low"] for b in w)
    hi = max(b["high"] for b in w)
    close = w[-1]["close"]
    pos = 0.0 if hi <= lo else 100.0 * (close - lo) / (hi - lo)
    ret20 = None
    if len(bars) >= 21:
        base = bars[-21]["close"]
        ret20 = 100.0 * (close / base - 1) if base else None
    return {
        "pos60": round(pos, 1),
        "close": close,
        "high60": hi,
        "low60": lo,
        "drawdown_from_high": round(100.0 * (close / hi - 1), 2) if hi else None,
        "ret20": round(ret20, 2) if ret20 is not None else None,
        "bars": len(bars),
        "last_day": bars[-1]["day"],
    }


# ---------------- 实时快照 / 指数成交额（v6.75 统一入口） ----------------
HQ = "https://hq.sinajs.cn/list="


def hq_quote(codes: List[str]) -> Dict[str, Dict[str, Any]]:
    """批量实时快照（完整行情）。

    返回 {code: {name, open, preclose, price, high, low, volume, amount, pct}}
    字段序：name, open, preclose, price, high, low, ?, ?, volume(股), amount(元), ...
    """
    out: Dict[str, Dict[str, Any]] = {}
    cs = [str(c).zfill(6) for c in codes]
    for i in range(0, len(cs), 60):
        batch = cs[i:i + 60]
        try:
            r = requests.get(HQ + ",".join(_sina_symbol(c) for c in batch),
                             headers=UA, timeout=12)
            r.encoding = "gbk"
            for ln in r.text.splitlines():
                if "=" not in ln:
                    continue
                code = ln.split("=")[0].split("_")[-1][2:]
                p = ln.split("=", 1)[1].strip().strip('";').split(",")
                if len(p) < 10:
                    continue
                try:
                    pre, px = float(p[2]), float(p[3])
                except Exception:  # noqa: BLE001
                    continue
                out[code] = {
                    "name": p[0], "open": float(p[1] or 0), "preclose": pre, "price": px,
                    "high": float(p[4] or 0), "low": float(p[5] or 0),
                    "volume": float(p[8] or 0), "amount": float(p[9] or 0),
                    "pct": (100 * (px / pre - 1)) if pre else 0.0,
                }
        except Exception:  # noqa: BLE001
            continue
    return out


def index_amount(markets=("sh", "sz", "bj")) -> Dict[str, float]:
    """沪深京成交额（亿元）。

    ⚠️ 单位差异（实测，勿统一换算）：
        s_sh000001 / s_sz399001 : 第 6 字段 = **万元**
        s_bj899050             : 第 6 字段 = **元**（2026-11 实测 177.78 亿
                                  ≈ 逐股汇总 175.96 亿，已交叉验证）
    返回 {"sh","sz","bj","hs"=沪深,"hsz"/"total"=沪深京}
    """
    out = {"sh": 0.0, "sz": 0.0, "bj": 0.0}
    want = [("sh", "s_sh000001", 1e4), ("sz", "s_sz399001", 1e4), ("bj", "s_bj899050", 1e8)]
    want = [w for w in want if w[0] in markets]
    if want:
        try:
            r = requests.get(HQ + ",".join(w[1] for w in want), headers=UA, timeout=8)
            r.encoding = "gbk"
            for ln in r.text.splitlines():
                if "=" not in ln or "_" not in ln:
                    continue
                sym = ln.split("=")[0].split("_")[-1]
                p = ln.split("=", 1)[1].strip().strip('";').split(",")
                if len(p) < 6:
                    continue
                for key, s, div in want:
                    if s.endswith(sym):
                        try:
                            out[key] = float(p[5]) / div
                        except Exception:  # noqa: BLE001
                            pass
        except Exception:  # noqa: BLE001
            pass
    out["hs"] = out["sh"] + out["sz"]
    out["hsz"] = out["hs"] + out["bj"]
    out["total"] = out["hsz"]
    return out


INDEX_NAMES = {"上证指数": "上证", "深证成指": "深成", "创业板指": "创业板", "北证50": "北证50"}
INDEX_SYMS = {"s_sh000001": "上证", "s_sz399001": "深成", "s_sz399006": "创业板",
              "s_bj899050": "北证50"}


def index_snapshot() -> Dict[str, Dict[str, float]]:
    """四大指数实时快照（非东财）：{名称: {close, pct, amount_yi}}。

    沪深 amount 为万元→亿元，北证为元→亿元（见 index_amount 说明）。
    """
    out: Dict[str, Dict[str, float]] = {}
    try:
        r = requests.get(HQ + ",".join(INDEX_SYMS), headers=UA, timeout=8)
        r.encoding = "gbk"
        for ln in r.text.splitlines():
            if "=" not in ln:
                continue
            sym = ln.split("=")[0].split("_")[-1]          # sh000001 / bj899050
            nm = next((v for k, v in INDEX_SYMS.items() if k.endswith(sym)), None)
            if not nm:
                continue
            p = ln.split("=", 1)[1].strip().strip('";').split(",")
            if len(p) < 4:
                continue
            try:
                amt = (float(p[5]) / (1e8 if "bj" in sym else 1e4)) if len(p) > 5 else 0.0
                out[nm] = {"close": float(p[1]), "pct": float(p[3]), "amount_yi": amt}
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    return out

