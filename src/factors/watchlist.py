# -*- coding: utf-8 -*-
"""G 模块：明日观察池（中短线）筛选规则 —— **纯函数**。

口径（v1，2026-12-02 用户确认）：
    1. 同花顺热度排名 1~200
    2. 近 30 日「涨停或炸板」天数 ≥ 2（含一字未开板、炸板回封、炸板）
    3. 近 30 日「实际换手 ≥ 20%」天数 ≥ 2
    4. 均线完全多头：close > MA10 > MA20 > MA30 且 close > MA60/90/120/250
       —— 直接复用 `technical.add_indicators` 的 `ma_bullish`（不看 MA5）
    5. 非 ST；上市 ≥ 120 个交易日
    6. 10 日涨跌幅 ≥ 20%（**硬门槛**），按 10 日涨幅降序取前 40

换手口径（重要）：
    本模块只吃「每日换手率序列」，**口径由调用方决定**并在报告里标注：
      · `basis="free"`：自由流通换手率（Tushare `daily_basic.turnover_rate_f`）
      · `basis="circ"`：兜底 = 成交额 / (流通股本 × 收盘)，属**流通股本口径**，会偏小
    同花顺/腾讯/东财/新浪公开数据都只有流通口径；要真·自由流通需 Tushare Token。
"""
from __future__ import annotations

import glob
import json
import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set

# —— 阈值（一次性集中在模块顶部，便于单测与后续挪到 config）——
POOL_WINDOW = 30          # 「近 N 个交易日」
TURNOVER_THRESHOLD = 0.20  # 实际换手 ≥ 20%
MIN_ACTIVE_DAYS = 2        # 涨停或炸板天数下限
MIN_TURNOVER_DAYS = 2      # 实际换手 ≥20% 的天数下限
MIN_PCT10 = 0.20           # 10 日涨幅硬门槛
TOP_N = 40                 # 输出前 N
MIN_LISTED_DAYS = 120      # 剔除上市不足 N 个交易日的新股
HOT_MAX_RANK = 200         # 热度排名 1~200


def _norm(code: Any) -> str:
    s = "".join(ch for ch in str(code or "") if ch.isdigit())
    return s.zfill(6) if s else ""


def load_pools(cache_dir: str = os.path.join("data", "cache", "limit_pool")) -> Dict[str, Dict[str, List[str]]]:
    """读 `limit_pool/YYYYMMDD.json` → {date: {"zt": [...], "zb": [...]}}。

    文件结构（run_pool_backfill 产物）：`{date, zt, dt, zb}`，元素为带 ticker 的记录或代码字符串。
    缺失/损坏的文件跳过（宁少不猜）。
    """
    out: Dict[str, Dict[str, List[str]]] = {}
    for p in sorted(glob.glob(os.path.join(cache_dir, "*.json"))):
        try:
            with open(p, encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:  # noqa: BLE001
            continue
        day = str(d.get("date") or os.path.basename(p).split(".")[0])
        rec: Dict[str, List[str]] = {}
        for k in ("zt", "zb"):
            block = d.get(k)
            items = block.get("item") if isinstance(block, dict) else block
            codes: List[str] = []
            for it in items or []:
                if isinstance(it, dict):
                    c = it.get("ticker") or it.get("thscode") or it.get("code")
                else:
                    c = it
                c = _norm(c)
                if c:
                    codes.append(c)
            rec[k] = codes
        out[day] = rec
    return out


def active_days(
    code: str,
    pools: Mapping[str, Mapping[str, Iterable[str]]],
    window: int = POOL_WINDOW,
) -> int:
    """近 `window` 个交易日里，该股「涨停或炸板」出现的**天数**（distinct date）。

    `pools` = {date: {"zt": [...], "zb": [...]}}；按日期升序取最后 window 天。
    """
    c = _norm(code)
    if not c or not pools:
        return 0
    days = sorted(pools)[-max(1, int(window)):]
    n = 0
    for d in days:
        rec = pools.get(d) or {}
        if c in set(rec.get("zt") or ()) or c in set(rec.get("zb") or ()):
            n += 1
    return n


def turnover_series(
    amounts: Sequence[Optional[float]],
    closes: Sequence[Optional[float]],
    shares: Optional[float],
) -> List[Optional[float]]:
    """逐日换手率（小数）= 成交额 / (股本 × 收盘)。

    `shares` 传**自由流通股本**即为「实际换手」（口径见 `src/data/free_float.py`）；
    传流通股本则为普通换手。为 None/0 → 全部返回 None（不猜、不补 0）。
    长度为 amounts 与 closes 的较短者；逐位对齐（调用方保证同日序）。
    """
    if not shares or shares <= 0:
        return [None] * min(len(amounts), len(closes))
    out: List[Optional[float]] = []
    for a, c in zip(amounts, closes):
        try:
            a, c = float(a), float(c)
        except (TypeError, ValueError):
            out.append(None)
            continue
        mcap = c * float(shares)
        out.append(round(a / mcap, 6) if mcap > 0 else None)
    return out


def turnover_days(series: Iterable[Optional[float]], threshold: float = TURNOVER_THRESHOLD) -> int:
    """换手率序列里 ≥ 阈值的天数（None 不计入）。"""
    return sum(1 for x in series if x is not None and x >= threshold)


def watchlist(
    rows: Sequence[Mapping[str, Any]],
    *,
    hot_codes: Iterable[str],
    active_count: Mapping[str, int],
    turnover_count: Mapping[str, int],
    st_codes: Iterable[str] = (),
    min_pct10: float = MIN_PCT10,
    top: int = TOP_N,
    min_listed: int = MIN_LISTED_DAYS,
    min_active: int = MIN_ACTIVE_DAYS,
    min_turnover: int = MIN_TURNOVER_DAYS,
) -> List[Dict[str, Any]]:
    """按 5 条规则筛出观察池，**按 10 日涨幅降序取前 top**。

    `rows[]` 需要字段：code / name / pct10（10 日涨幅，小数）/ ma_bullish（bool）/ listed_days。
    任一硬条件不满足即淘汰；缺失字段按"不满足"处理（保守）。
    """
    hot: Set[str] = {_norm(c) for c in hot_codes if _norm(c)}
    st: Set[str] = {_norm(c) for c in st_codes if _norm(c)}
    out: List[Dict[str, Any]] = []
    for r in rows:
        code = _norm(r.get("code"))
        if not code or code in st:
            continue
        if hot and code not in hot:
            continue
        pct10 = r.get("pct10")
        if pct10 is None or float(pct10) < float(min_pct10):
            continue
        if not r.get("ma_bullish"):
            continue
        listed = r.get("listed_days")
        if listed is None or int(listed) < int(min_listed):
            continue
        if int(active_count.get(code, 0)) < int(min_active):
            continue
        if int(turnover_count.get(code, 0)) < int(min_turnover):
            continue
        out.append(dict(r, code=code))
    out.sort(key=lambda x: -(float(x.get("pct10") or 0)))
    return out[:max(1, int(top))]
