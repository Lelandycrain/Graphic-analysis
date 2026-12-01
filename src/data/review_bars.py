# -*- coding: utf-8 -*-
"""复盘用日线/指数取数：**同花顺优先**，指数走腾讯，偏离值按交易所口径（区间相减）。

为什么单独一个模块
----------------
复盘要做三件事，都需要「到 T 日为止」的日线：
    ① C5 位置（60 日）
    ② **dev10 / dev30**（12.3.1 口径：个股区间涨跌幅 − 板块基准指数区间涨跌幅）
    ③ 近 20 日涨停次数（强势股画像）

数据源优先级（0.5 约定：同花顺 > 东财 > 其他）：
    个股：本地 `bulk_hist/{code}_THS*.pkl`（同花顺前复权）→ 缺失/过期时**用同花顺重抓**
    指数：腾讯 `web.ifzq.gtimg.cn`（非东财）；本地 `index_dev/*.csv` 只作补充

**禁止替代**：取不到该股所属板块的基准指数就返回 N/A，绝不拿别的指数顶上。
"""
from __future__ import annotations

import glob
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests

from src.utils import get_benchmark_index

CACHE = os.path.join("data", "cache", "bulk_hist")
IDX_DIR = os.path.join("data", "cache", "index_dev")
TX = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,,%d,"
IDX_SYMBOL = {"000002": "sh000002", "399107": "sz399107", "399102": "sz399102",
              "000688": "sh000688", "899050": "bj899050"}


# ---------------- 指数 ----------------
def index_closes(code: str, need: int = 70) -> Dict[str, float]:
    """返回 {YYYY-MM-DD: close}；腾讯为主，本地 csv 补早段。取不到返回空字典。"""
    out: Dict[str, float] = {}
    csv_path = os.path.join(IDX_DIR, "%s.csv" % code)
    if os.path.exists(csv_path):
        try:
            d = pd.read_csv(csv_path)
            d["date"] = pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d")
            for dt, v in zip(d["date"], pd.to_numeric(d["close"], errors="coerce")):
                if pd.notna(v):
                    out[dt] = float(v)
        except Exception:  # noqa: BLE001
            pass
    sym = IDX_SYMBOL.get(code)
    if sym:
        try:
            r = requests.get(TX % (sym, max(need, 10)),
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            js = r.json() or {}
            d = (js.get("data") or {}).get(sym) or {}
            arr = d.get("day") or d.get("qfqday") or []
            for row in arr:
                if len(row) >= 3:            # [date, open, close, high, low, volume]
                    try:
                        out[str(row[0])] = float(row[2])
                    except Exception:  # noqa: BLE001
                        continue
        except Exception:  # noqa: BLE001
            pass
    return out


def load_index_map(codes: List[str], need: int = 70) -> Dict[str, Dict[str, float]]:
    """批量取基准指数序列。"""
    out: Dict[str, Dict[str, float]] = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        for c, s in zip(codes, ex.map(lambda c: index_closes(c, need), codes)):
            if s:
                out[c] = s
    return out



# ---------------- 个股（同花顺 pkl） ----------------
@lru_cache(maxsize=1)
def _dir_index() -> Dict[str, List[str]]:
    """目录索引：code → [pkl 路径]，**只扫一次目录**。

    v7.07：原来每只票都 `glob()` 一遍 1 万个文件，500 只票=500 次目录扫描；
    改为扫一次建索引，实测整篇复盘再省 10~20 秒。
    """
    idx: Dict[str, List[str]] = {}
    for f in glob.glob(os.path.join(CACHE, "*_*.pkl")):
        code = os.path.basename(f).split("_")[0]
        if len(code) == 6 and code.isdigit():
            idx.setdefault(code, []).append(f)
    return {k: sorted(v) for k, v in idx.items()}


def _pkl_of(code: str) -> Optional[str]:
    fs = [f for f in _dir_index().get(str(code).zfill(6), []) if "_THS" in f]
    if not fs:
        fs = _dir_index().get(str(code).zfill(6), [])          # 其它来源的旧缓存
    return max(fs) if fs else None


def _load_bars_uncached(code: str) -> Optional[pd.DataFrame]:
    p = _pkl_of(code)
    if not p:
        return None
    try:
        d = pd.read_pickle(p)
    except Exception:  # noqa: BLE001
        return None
    if d is None or d.empty:
        return None
    d = d.copy()
    d["date"] = pd.to_datetime(d["date"])
    return d.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)


# v7.07 ②：一次复盘会对同一只票反复取日线（C5 位置 / dev_pack / limit_up_count），
# 加进程内缓存后磁盘读取从 ~1500 次降到「每只一次」，实测整篇复盘省 30 秒以上。
# 注意：返回的是 **copy**，调用方可随意修改；同一次运行内 pkl 不会变（sync 在复盘之前）。
@lru_cache(maxsize=4096)
def _load_bars_cached(code: str) -> Optional[pd.DataFrame]:
    return _load_bars_uncached(code)


def load_bars(code: str) -> Optional[pd.DataFrame]:
    """读本地 pkl（date/open/high/low/close/volume/amount/pct_chg），带进程内缓存。"""
    d = _load_bars_cached(code)
    return None if d is None else d.copy()


def clear_bars_cache() -> None:
    """复盘开始前 / 补完日线后调用，保证读到新文件。"""
    _load_bars_cached.cache_clear()
    _dir_index.cache_clear()


def last_date(code: str) -> Optional[str]:
    d = load_bars(code)
    return None if d is None else str(d["date"].max())[:10]


def refresh_ths_bars(code: str, y0: int = 2024, y1: int = 2026) -> str:
    """刷新一只票的日线：**保留历史 + 避免复权基准错位**（v6.71）。

    1. 先只抓 2026（1 次请求），与本地旧数据比**重叠日期**收盘价
    2. 重叠一致（≤0.5%）→ 复权基准未变 → **合并**（旧行 + 新行）
    3. 重叠不一致 → 期间除权，旧行不可用 → **全量重抓 2024–2026** 覆盖
    4. 无本地数据 → 全量重抓
    返回：ok:new / ok:merge / ok:refetch / ok:merge-unaligned / fail:xxx
    """
    try:
        from scripts.download_hist_ths import fetch                     # 复用同一份解析
    except Exception:  # noqa: BLE001
        return "fail:import"
    old = load_bars(code)
    try:
        new = fetch(code, 2026, 2026)
    except Exception:  # noqa: BLE001
        try:
            new = fetch(code, y0, y1)
        except Exception as e:  # noqa: BLE001
            return "fail:%s" % type(e).__name__
    if new is None or new.empty:
        return "fail:empty"
    merged, mode = new, "new"
    if old is not None and not old.empty:
        o = old.set_index("date")["close"].astype(float)
        n = new.set_index("date")["close"].astype(float)
        common = o.index.intersection(n.index)
        aligned = True
        if len(common):
            diff = ((n[common] - o[common]).abs() / o[common]).max()
            aligned = bool(diff <= 0.005)
        if aligned:
            keep = old[~old["date"].isin(new["date"])]
            merged = pd.concat([keep, new], ignore_index=True)
            mode = "merge"
        else:
            try:
                full = fetch(code, y0, y1)
                if full is not None and not full.empty:
                    merged, mode = full, "refetch"
            except Exception:  # noqa: BLE001
                mode = "merge-unaligned"
    merged = merged.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
    tag = "THS%s" % str(merged["date"].max())[:10].replace("-", "")
    for f in glob.glob(os.path.join(CACHE, "%s_*.pkl" % code)):
        try:
            os.remove(f)
        except Exception:  # noqa: BLE001
            pass
    merged.to_pickle(os.path.join(CACHE, "%s_%s.pkl" % (code, tag)))
    return "ok:%s" % mode


def ensure_bars(codes: List[str], target: str, workers: int = 4,
                years: Tuple[int, int] = (2024, 2026)) -> Dict[str, str]:
    """保证这些股票的 pkl 至少到 target（YYYYMMDD）。同花顺优先，失败保留旧数据。"""
    tgt = "%s-%s-%s" % (target[:4], target[4:6], target[6:8])
    todo = [c for c in codes if (last_date(c) or "") < tgt]
    if not todo:
        return {"_": "uptodate:%d" % len(codes)}
    # v7.07：官方批量优先（10 只/请求，比逐只网页快一个量级；无 Key 自动跳过）
    try:
        from src.data import hithink as _H
        from src.data.review_bars_fast import ensure_bars_official

        if _H.enabled():
            _r = ensure_bars_official(todo, target, start="%d0101" % years[0])
            _ok = sum(1 for k, v in _r.items()
                      if k != "_" and isinstance(v, str) and v.startswith("ok:"))
            if _ok or str(_r.get("_", "")).startswith("uptodate"):
                return _r
    except Exception:  # noqa: BLE001
        pass
    res: Dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for c, st in zip(todo, ex.map(lambda c: refresh_ths_bars(c, years[0], years[1]), todo)):
            res[c] = st
    ok = sum(1 for v in res.values() if v == "ok")
    res["_"] = "refreshed:%d/%d" % (ok, len(todo))
    return res


# ---------------- 偏离值（交易所口径，12.3.1） ----------------
def window_return(closes: Dict[str, float], dates: List[str], end: str,
                  n: int) -> Optional[float]:
    """区间涨跌幅（%）：close[end] / close[dates[i-n]] − 1；停牌按之前最近收盘。"""
    if end not in closes or end not in dates:
        return None
    i = dates.index(end)
    if i - n < 0:
        return None
    base = dates[i - n]
    if base not in closes:
        for k in range(i - n, -1, -1):
            if dates[k] in closes:
                base = dates[k]
                break
        else:
            return None
    c0, c1 = closes.get(base), closes.get(end)
    if not c0 or not c1:
        return None
    return (c1 / c0 - 1.0) * 100.0


def trading_calendar(idx_map: Dict[str, Dict[str, float]], end: str) -> List[str]:
    """交易日列表：取覆盖最全的指数序列并截到 end。"""
    if not idx_map:
        return []
    best = max(idx_map.values(), key=len)
    return sorted(d for d in best if d <= end)


def dev_n(bars: pd.DataFrame, idx: Dict[str, float], end: str, n: int,
          calendar: List[str]) -> Optional[float]:
    """devN = 个股区间涨跌幅 − 基准指数区间涨跌幅（含复利，禁逐日累加）。"""
    if bars is None or bars.empty or not idx:
        return None
    closes = {str(d)[:10]: float(c) for d, c in
              zip(bars["date"], pd.to_numeric(bars["close"], errors="coerce"))
              if pd.notna(c)}
    r1 = window_return(closes, calendar, end, n)
    r2 = window_return(idx, calendar, end, n)
    if r1 is None or r2 is None:
        return None
    return r1 - r2


def dev_pack(code: str, idx_map: Dict[str, Dict[str, float]], end: str,
             calendar: List[str]) -> Dict[str, Optional[float]]:
    """{'dev10','dev30','bench','bars_end'}；缺失一律 None（严格基准，不替代）。"""
    bcode = get_benchmark_index(code)
    idx = idx_map.get(bcode) or {}
    bars = load_bars(code)
    out = {"dev10": None, "dev30": None, "bench": bcode, "bars_end": None}
    if bars is None:
        return out
    out["bars_end"] = str(bars["date"].max())[:10]
    if not idx:
        return out
    out["dev10"] = dev_n(bars, idx, end, 10, calendar)
    out["dev30"] = dev_n(bars, idx, end, 30, calendar)
    # 官方口径用「N 个交易日内」→ 同时给出 ratio10 / ratio30 与各自取到最大值的 n
    try:
        from src.factors.dev_windows import dev_windows, red_line
        from src.utils import get_limit_pct
        try:
            lim = float(get_limit_pct(code)) * 100.0
        except Exception:  # noqa: BLE001
            lim = 10.0
        closes = {str(d)[:10]: float(c) for d, c in
                  zip(bars["date"], pd.to_numeric(bars["close"], errors="coerce"))
                  if pd.notna(c)}
        wins = dev_windows(closes, idx, calendar, end, windows=range(3, 31), thr3=lim)
        out["wins"] = wins
        out["red"] = red_line(wins)
    except Exception:  # noqa: BLE001
        out["wins"] = []
        out["red"] = {}
    return out


def pct_from_close(bars: pd.DataFrame) -> pd.Series:
    """涨跌幅一律用收盘价环比现算。

    ⚠️ 旧 pkl（2026-11-26 之前下载）的 `pct_chg` 列装的其实是**换手率**
    （THS 原始字段 f[7]），不能直接使用；close 是前复权价，可靠。
    """
    cl = pd.to_numeric(bars["close"], errors="coerce")
    return (cl / cl.shift(1) - 1) * 100


def limit_up_count(bars: Optional[pd.DataFrame], end: str, days: int = 20,
                   board_limit: float = 10.0) -> Optional[int]:
    """近 N 个交易日涨停次数（收盘价环比 ≥ 限幅 −0.3pct）。"""
    if bars is None or bars.empty:
        return None
    d = bars[bars["date"] <= pd.Timestamp(end)].copy()
    if d.empty:
        return 0
    pct = pct_from_close(d)
    d = d.assign(_p=pct).tail(days)
    return int((d["_p"] >= board_limit - 0.3).sum())
