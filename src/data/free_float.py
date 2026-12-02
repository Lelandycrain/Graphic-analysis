# -*- coding: utf-8 -*-
"""自由流通股本（用于「实际换手率」）。

公式（用户 2026-12-02 确认）：
    实际换手率 = 成交股数 ÷ 自由流通股本 × 100%

数据现实（2026-12-02 实测，必须如实标注）：
    · 同花顺资金流页 / 腾讯 / 东财 / 新浪 的「换手率」都是**流通股本口径**；
    · 同花顺 F10 `equity.html` **没有**「自由流通」字段；
    · **东财 F10 `FREE_SHARES`** 可拿到（`emweb.securities.eastmoney.com/PC_HSF10/
      CapitalStockStructure/PageAjax`），但口径是「**非限售流通股**」——
      茅台实测 12.5 亿 ≈ 总股本 12.56 亿，**不等于剔除大股东后的实际自由流通**；
    · 真·自由流通：Tushare `daily_basic.free_share`（需 token；本机当前没有）。

因此 `free_shares(code)` 按优先级取，并**同时返回口径**：
    (股数, "free")     → Tushare 真自由流通
    (股数, "em_free")  → 东财非限售流通（近似，偏大 → 换手偏小）
    (None, None)       → 取不到，**不猜**
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Optional, Tuple

import requests

from src.config import PROJECT_ROOT

EM_URL = ("https://emweb.securities.eastmoney.com/PC_HSF10/"
          "CapitalStockStructure/PageAjax")
UA = {"User-Agent": "Mozilla/5.0",
      "Referer": "https://emweb.securities.eastmoney.com/"}
CACHE_FILE = os.path.join(str(PROJECT_ROOT), "data", "cache", "free_shares.json")
CACHE_DAYS = 30          # 自由流通股本季度才变，30 天内复用
_CACHE: Dict[str, Tuple[Optional[float], Optional[str]]] = {}
_LOADED = False


def em_symbol(code: str) -> str:
    """6 位代码 → 东财 F10 的 SH/SZ/BJ 前缀写法。"""
    c = "".join(ch for ch in str(code or "") if ch.isdigit()).zfill(6)
    if c.startswith(("60", "68", "90", "50", "51", "58")):
        return "SH" + c
    if c.startswith(("43", "83", "87", "88", "92")):
        return "BJ" + c
    return "SZ" + c


def parse_em_free_shares(text: str) -> Optional[float]:
    """从东财 F10 JSON 里取 `FREE_SHARES`（股）；取不到返回 None。"""
    try:
        m = re.search(r'"FREE_SHARES"\s*:\s*"?(-?\d+(?:\.\d+)?)', text or "")
        return float(m.group(1)) if m else None
    except Exception:  # noqa: BLE001
        return None


def fetch_em_free_shares(code: str, timeout: int = 15,
                         session: Optional[Any] = None) -> Optional[float]:
    """东财 F10 自由流通股本（**非限售口径**）；失败返回 None，不抛。"""
    try:
        get = (session or requests).get
        r = get(EM_URL, params={"code": em_symbol(code)}, headers=UA, timeout=timeout)
        return parse_em_free_shares(r.text)
    except Exception:  # noqa: BLE001
        return None


def _load_file() -> None:
    """懒加载本地缓存（`data/cache/free_shares.json`）；超过 CACHE_DAYS 的条目忽略。"""
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    try:
        import datetime as _dt
        with open(CACHE_FILE, encoding="utf-8") as fh:
            raw = json.load(fh)
        today = _dt.date.today()
        for code, v in (raw or {}).items():
            try:
                d = _dt.date.fromisoformat(str(v.get("date"))[:10])
            except Exception:  # noqa: BLE001
                continue
            if (today - d).days <= CACHE_DAYS and v.get("shares"):
                _CACHE[str(code).zfill(6)] = (float(v["shares"]), v.get("basis") or "em_free")
    except Exception:  # noqa: BLE001
        pass


def _save_file(code: str, shares: Optional[float], basis: Optional[str]) -> None:
    if not shares:
        return
    try:
        import datetime as _dt
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        data: Dict[str, Any] = {}
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, encoding="utf-8") as fh:
                    data = json.load(fh) or {}
            except Exception:  # noqa: BLE001
                data = {}
        data[code] = {"shares": float(shares), "basis": basis,
                      "date": _dt.date.today().isoformat()}
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=1))
        os.replace(tmp, CACHE_FILE)
    except Exception:  # noqa: BLE001
        pass


def free_shares(code: str, prefer: str = "tushare") -> Tuple[Optional[float], Optional[str]]:
    """按优先级取自由流通股本 → (股数, 口径)。

    prefer="tushare"（默认）：有 token 用 `daily_basic.free_share`，否则退化到东财；
    prefer="em"：强制东财（调试/离线场景）。
    结果按 code 缓存（**进程内 + `data/cache/free_shares.json`**，30 天有效）。
    """
    key = "".join(ch for ch in str(code or "") if ch.isdigit()).zfill(6)
    _load_file()
    if key in _CACHE:
        return _CACHE[key]
    out: Tuple[Optional[float], Optional[str]] = (None, None)
    if prefer == "tushare":
        shares = _tushare_free_share(key)
        if shares:
            out = (shares, "free")
    if out[0] is None:
        shares = fetch_em_free_shares(key)
        if shares:
            out = (shares, "em_free")
    _CACHE[key] = out
    if out[0]:
        _save_file(key, out[0], out[1])
    return out


def _tushare_free_share(code: str) -> Optional[float]:
    """Tushare `daily_basic.free_share`（万股）→ 股。无 token/无积分返回 None。"""
    try:
        import tushare as ts
        from src.config import CONFIG
        token = str((CONFIG.get("tushare") or {}).get("token") or "").strip()
        if not token:
            return None
        pro = ts.pro_api(token)
        df = pro.daily_basic(ts_code=_ts_code(code), fields="ts_code,free_share")
        if df is None or df.empty:
            return None
        v = float(df.iloc[0]["free_share"])
        return v * 1e4 if v > 0 else None
    except Exception:  # noqa: BLE001
        return None


def _ts_code(code: str) -> str:
    s = em_symbol(code)
    return s[:2] + "." + s[2:]


def turnover_pct(volume_shares: Optional[float] = None,
                 amount: Optional[float] = None,
                 price: Optional[float] = None,
                 free_share: Optional[float] = None) -> Optional[float]:
    """实际换手率（**百分数**）= 成交股数 ÷ 自由流通股本 × 100。

    成交股数优先用 `volume_shares`；没有则用 `amount / price` 估算（VWAP≈收盘）。
    任一关键项缺失 → None（不猜、不补 0）。
    """
    if not free_share or free_share <= 0:
        return None
    shares = volume_shares
    if (shares is None or shares <= 0) and amount and price and price > 0:
        shares = float(amount) / float(price)
    if not shares or shares <= 0:
        return None
    return round(float(shares) / float(free_share) * 100.0, 4)
