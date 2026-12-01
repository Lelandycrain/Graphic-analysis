# -*- coding: utf-8 -*-
"""区间统计的数据层：上证指数日K + 全市场个股日线「面板」（构建并缓存）。

为什么要「面板」
----------------
`data/cache/bulk_hist/` 是**每只股票一个 pkl**（10,214 个）。区间统计要全市场 5000+ 只，
如果每次请求都逐个读 pkl（≈30-60 秒），前端拖动滚动条根本无法交互。

所以这里把「日期 × 代码」拼成两个二维矩阵（收盘价 / 成交额）缓存到
`data/cache/range_panel.pkl`：一次构建（约 30-60 秒）、之后读一次约 1 秒，
区间查询变成纯 numpy 切片（毫秒级）。

只读原始缓存，不修改它；本文件生成的缓存可随时删除重建。
"""
from __future__ import annotations

import glob
import io
import json
import os
import pickle
from typing import Any, Dict, List, Optional

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _p(*a: str) -> str:
    return os.path.join(ROOT, *a)


HIST_DIR = _p("data", "cache", "bulk_hist")
PANEL_FILE = _p("data", "cache", "range_panel.pkl")
NAMES_FILE = _p("data", "cache", "all_a_names.json")
CONCEPTS_FILE = _p("data", "cache", "ths_stock_concepts.json")

INDEX_CODE = "1A0001"          # 上证指数（同花顺口径）
INDEX_CACHE = _p("data", "cache", "index_daily_1A0001.pkl")
_PANEL: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------- 指数日K
def index_daily(start: Optional[str] = None, end: Optional[str] = None) -> pd.DataFrame:
    """上证指数日线（date/close/amount_yi）。

    取数顺序：**本地缓存 → 同花顺年度线**（取到就回写缓存）。
    网络失败且无缓存时返回空表（前端提示"指数背景不可用"，不影响统计本身）。
    """
    df = pd.DataFrame()
    if os.path.exists(INDEX_CACHE):
        try:
            df = pd.read_pickle(INDEX_CACHE)
        except Exception:  # noqa: BLE001
            df = pd.DataFrame()
    need = not len(df)
    if not need and end:
        need = pd.to_datetime(df["date"]).max() < pd.Timestamp(end) - pd.Timedelta(days=3)
    if need:
        try:
            from src.data import ths_market

            y0 = int((start or "2023")[:4])
            y1 = int((end or str(pd.Timestamp.now().year))[:4])
            rows: List[Dict[str, Any]] = []
            for y in range(y0, min(y1, pd.Timestamp.now().year) + 1):
                kl = ths_market.year_kline(INDEX_CODE, str(y)) or {}
                for d, v in kl.items():
                    rows.append({"date": d, "open": v.get("open"), "high": v.get("high"),
                                 "low": v.get("low"), "close": v.get("close"),
                                 "amount_yi": v.get("amount_yi")})
            if rows:
                fresh = pd.DataFrame(rows)
                fresh["date"] = pd.to_datetime(fresh["date"], format="%Y%m%d", errors="coerce")
                fresh = (fresh.dropna(subset=["date"]).sort_values("date")
                         .drop_duplicates("date", keep="last"))
                df = fresh
                os.makedirs(os.path.dirname(INDEX_CACHE), exist_ok=True)
                df.to_pickle(INDEX_CACHE)
        except Exception:  # noqa: BLE001
            pass                                   # 网络失败：沿用已有缓存
    if df is None or df.empty:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "amount_yi"])
    if "open" not in df.columns:                   # 旧缓存（只有收盘）→ 触发重取
        try:
            from src.data import ths_market

            rows = []
            for y in range(int((start or "2023")[:4]), pd.Timestamp.now().year + 1):
                for d, v in (ths_market.year_kline(INDEX_CODE, str(y)) or {}).items():
                    rows.append({"date": d, **v})
            if rows:
                fresh = pd.DataFrame(rows)
                fresh["date"] = pd.to_datetime(fresh["date"], format="%Y%m%d", errors="coerce")
                df = (fresh.dropna(subset=["date"]).sort_values("date")
                      .drop_duplicates("date", keep="last"))
                df.to_pickle(INDEX_CACHE)
        except Exception:  # noqa: BLE001
            pass
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date")
    if start:
        df = df[df["date"] >= pd.Timestamp(start)]
    if end:
        df = df[df["date"] <= pd.Timestamp(end)]
    return df.reset_index(drop=True)


# ---------------------------------------------------------------- 面板
def _build_panel(progress=None) -> Dict[str, Any]:
    files = sorted(glob.glob(os.path.join(HIST_DIR, "*.pkl")))
    sc: Dict[str, pd.Series] = {}
    sa: Dict[str, pd.Series] = {}
    for i, f in enumerate(files):
        code = os.path.basename(f).split("_")[0].zfill(6)
        try:
            d = pd.read_pickle(f)
        except Exception:  # noqa: BLE001
            continue
        if d is None or len(d) == 0 or "date" not in getattr(d, "columns", []):
            continue
        d = d.copy()
        d["date"] = pd.to_datetime(d["date"], errors="coerce")
        d = d.dropna(subset=["date"]).drop_duplicates("date", keep="last").sort_values("date")
        idx = pd.DatetimeIndex(d["date"])
        sc[code] = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
        if "amount" in d.columns:
            sa[code] = pd.Series(pd.to_numeric(d["amount"], errors="coerce").to_numpy(), index=idx)
        if progress and i and i % 3000 == 0:
            progress("  读取 pkl %d/%d" % (i, len(files)))

    if not sc:
        raise RuntimeError("bulk_hist 为空，无法构建区间统计面板")
    close = pd.concat(sc, axis=1).sort_index()
    amount = pd.concat(sa, axis=1).reindex(close.index) if sa else \
        pd.DataFrame(index=close.index, columns=close.columns, dtype="float64")
    panel = {
        "dates": close.index,
        "codes": [str(c) for c in close.columns],
        "close": close.astype("float32"),
        "amount": amount.astype("float32"),
        "built": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "n_codes": int(close.shape[1]),
        "n_dates": int(close.shape[0]),
    }
    os.makedirs(os.path.dirname(PANEL_FILE), exist_ok=True)
    tmp = PANEL_FILE + ".tmp"
    with open(tmp, "wb") as fh:
        pickle.dump(panel, fh, protocol=4)
    os.replace(tmp, PANEL_FILE)
    return panel


def load_panel(rebuild: bool = False, progress=None) -> Dict[str, Any]:
    """读取面板（缺失或 rebuild=True 时构建）。进程内缓存，避免重复 IO。"""
    global _PANEL
    if _PANEL is not None and not rebuild:
        return _PANEL
    if not rebuild and os.path.exists(PANEL_FILE):
        try:
            with open(PANEL_FILE, "rb") as fh:
                _PANEL = pickle.load(fh)
            return _PANEL
        except Exception:  # noqa: BLE001
            pass                        # 缓存损坏 → 重建
    if progress:
        progress("首次构建区间面板（约 30~60 秒，只需一次）…")
    _PANEL = _build_panel(progress=progress)
    if progress:
        progress("面板已缓存：%d 只 × %d 个交易日" % (_PANEL["n_codes"], _PANEL["n_dates"]))
    return _PANEL


# ---------------------------------------------------------------- 名称 / 成分
def names() -> Dict[str, str]:
    """code → 名称。兼容两种缓存格式：
        ① `all_a_names.json` = [[code, name], ...]（当前格式）
        ② {code: name} 字典
    """
    try:
        d = json.load(io.open(NAMES_FILE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, str] = {}
    try:
        if isinstance(d, dict):
            for k, v in d.items():
                out[str(k).zfill(6)] = str(v)
        elif isinstance(d, list):
            for it in d:
                if isinstance(it, (list, tuple)) and len(it) >= 2:
                    out[str(it[0]).zfill(6)] = str(it[1])
                elif isinstance(it, dict) and it.get("code"):
                    out[str(it["code"]).zfill(6)] = str(it.get("name") or it["code"])
    except Exception:  # noqa: BLE001
        return out
    return out


def memberships(dim: str) -> Dict[str, set]:
    """返回 {分组名: {code,...}}；dim ∈ industry（一级）/ concept / region。"""
    d = json.load(io.open(CONCEPTS_FILE, encoding="utf-8")).get("data") or {}
    out: Dict[str, set] = {}
    for code, it in d.items():
        if not isinstance(it, dict):
            continue
        c = str(code).zfill(6)
        if dim == "region":
            keys = [(it.get("r") or "").strip()]
        elif dim == "industry":
            keys = [(it.get("h1") or "").strip()]
        elif dim == "concept":
            keys = [str(k).strip() for k in (it.get("c") or [])]
        else:
            return {}
        for k in keys:
            if k:
                out.setdefault(k, set()).add(c)
    return out


def panel_info() -> Dict[str, Any]:
    """只读元信息（不加载矩阵），用于前端显示数据范围。"""
    if not os.path.exists(PANEL_FILE):
        return {"exists": False}
    try:
        with open(PANEL_FILE, "rb") as fh:
            p = pickle.load(fh)
        return {"exists": True, "start": str(p["dates"][0].date()),
                "end": str(p["dates"][-1].date()),
                "n_codes": p.get("n_codes"), "n_dates": p.get("n_dates"),
                "built": p.get("built")}
    except Exception:  # noqa: BLE001
        return {"exists": False}

    return df.reset_index(drop=True)
