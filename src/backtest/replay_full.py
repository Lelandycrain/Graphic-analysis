"""全市场流式回测（内存友好）。

与 replay.run_replay 的区别：
- 按股票流式重建情绪（不做 O(日期×事件) 的逐日筛选，不用巨大的 pct_map）
- 只加载最终会交易的股票用于撮合，内存峰值低
- 适合全市场 5000+ 只
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Callable, Dict, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.factors.sentiment import classify_cycle
from src.utils import get_limit_pct

logger = logging.getLogger(__name__)


def add_flags(df: pd.DataFrame, code: str,
              names: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    """加涨停/跌停/炸板/连板标记（向量化）。names: code→名称（ST/退市判定）。"""
    df = df.copy()
    lim = get_limit_pct(code, name=(names or {}).get(code, ""))
    lim_pct = lim * 100.0
    df["prev_close"] = df["close"].shift(1)
    df["limit_up_price"] = (df["prev_close"] * (1 + lim)).round(2)
    df["limit_down_price"] = (df["prev_close"] * (1 - lim)).round(2)
    df["is_lu"] = (df["pct_chg"] >= lim_pct - 0.5) & (df["close"] >= df["high"] - 0.005)
    df["is_dt"] = (df["pct_chg"] <= -lim_pct + 0.5) & (df["close"] <= df["low"] + 0.005)
    df["touched_lu"] = df["high"] >= df["limit_up_price"] - 0.005
    lu = df["is_lu"].astype(int)
    grp = (lu == 0).cumsum()
    df["board_count"] = lu.groupby(grp).cumsum().astype(int)
    return df


def run_full_market(
    codes,
    load_fn: Callable[[str], Optional[pd.DataFrame]],
    config: Optional[Dict] = None,
    top_k: int = 3,
    min_board: int = 2,
    max_hold_days: int = 3,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.10,
    initial_capital: Optional[float] = None,
    exclude_codes: Optional[set] = None,
    min_rows: int = 120,
    block_limit_up_buy: bool = True,
    progress: Optional[Callable] = None,
) -> Optional[Dict]:
    from src.backtest.engine import BacktestEngine

    cfg = config or CONFIG
    cal = set()
    zt = defaultdict(int)
    dtc = defaultdict(int)
    zb = defaultdict(int)
    maxb = defaultdict(int)
    prem_sum = defaultdict(float)
    prem_cnt = defaultdict(int)
    bench_sum = defaultdict(float)
    bench_cnt = defaultdict(int)
    lu_frames = []
    n_ok = 0

    excl = exclude_codes or set()
    for i, code in enumerate(codes, 1):
        if code not in excl:
            df = load_fn(code)
            if df is not None:
                df = standardize_daily(df)
                if not df.empty and len(df) >= min_rows:
                    df = add_flags(df, code)
                    cal |= set(df["date"])

                    # 等权买入持有基准（流式累加）
                    first = float(df["close"].iloc[0]) if len(df) else 0.0
                    if first > 0:
                        tmp = pd.DataFrame({"date": df["date"].values, "norm": (df["close"] / first).values})
                        g = tmp.groupby("date")["norm"].agg(["sum", "count"])
                        for d, r in g.iterrows():
                            bench_sum[d] += float(r["sum"])
                            bench_cnt[d] += int(r["count"])

                    lu = df[df["is_lu"]]
                    if not lu.empty:
                        for d, v in lu.groupby("date").size().items():
                            zt[d] += int(v)
                        for d, v in lu.groupby("date")["board_count"].max().items():
                            maxb[d] = max(maxb[d], int(v))
                        part = lu[["date", "board_count", "pct_chg"]].copy()
                        part["code"] = code
                        lu_frames.append(part)

                    dt = df[df["is_dt"]]
                    if not dt.empty:
                        for d, v in dt.groupby("date").size().items():
                            dtc[d] += int(v)

                    zbdf = df[df["touched_lu"] & (~df["is_lu"])]
                    if not zbdf.empty:
                        for d, v in zbdf.groupby("date").size().items():
                            zb[d] += int(v)

                    sub = df[df["is_lu"].shift(1, fill_value=False)]
                    if not sub.empty:
                        for d, v in sub.groupby("date")["pct_chg"].sum().items():
                            prem_sum[d] += float(v)
                        for d, v in sub.groupby("date").size().items():
                            prem_cnt[d] += int(v)

                    n_ok += 1
        if progress and i % 500 == 0:
            progress(i, len(codes), n_ok)

    if not cal:
        return None

    # 情绪序列
    cal = sorted(cal)
    rows = []
    for d in cal:
        z = zt.get(d, 0)
        dd = dtc.get(d, 0)
        zbb = zb.get(d, 0)
        mb = maxb.get(d, 0)
        total = z + zbb
        zr = zbb / total if total else 0.0
        pc = prem_cnt.get(d, 0)
        prem = (prem_sum[d] / pc / 100.0) if pc else None
        metrics = {
            "zt_count": z, "dt_count": dd, "zhaban_count": zbb,
            "zhaban_rate": round(zr, 4), "max_board": mb,
            "limit_up_down_ratio": round(z / max(dd, 1), 4),
            "prev_zt_premium": None if prem is None else round(prem, 4),
        }
        rows.append({"date": d, **metrics, "cycle": classify_cycle(metrics, cfg)})
    sentiment = pd.DataFrame(rows)

    benchmark = pd.Series(
        {d: (bench_sum[d] / bench_cnt[d] if bench_cnt[d] else np.nan) for d in cal}
    ).sort_index()

    # 买点信号（向量化）
    lu_all = pd.concat(lu_frames, ignore_index=True) if lu_frames else pd.DataFrame(
        columns=["date", "code", "board_count", "pct_chg"])
    signals = pd.DataFrame(columns=["date", "code", "action"])
    top = pd.DataFrame()
    if not lu_all.empty:
        cycle_map = dict(zip(sentiment["date"], sentiment["cycle"]))
        ev = lu_all[lu_all["board_count"] >= min_board].copy()
        ev["cycle"] = ev["date"].map(cycle_map)
        ev = ev[ev["cycle"] != "retreat"]
        ev = ev.sort_values(["date", "board_count", "pct_chg"], ascending=[True, False, False])
        top = ev.groupby("date").head(top_k).copy()
        next_day = {cal[i]: cal[i + 1] for i in range(len(cal) - 1)}
        top["next_date"] = top["date"].map(next_day)
        top = top.dropna(subset=["next_date"])
        signals = top[["next_date", "code"]].rename(columns={"next_date": "date"})
        signals["action"] = "buy"
        signals = signals.drop_duplicates(["date", "code"]).reset_index(drop=True)

    # 只加载会交易的股票
    traded = sorted(set(signals["code"])) if not signals.empty else []
    daily_map = {}
    for c in traded:
        df = load_fn(c)
        if df is not None and not df.empty:
            daily_map[c] = standardize_daily(df)

    engine = BacktestEngine(cfg)
    result = engine.run(
        price_data=daily_map, signals=signals,
        daily_cycle=sentiment[["date", "cycle"]], initial_capital=initial_capital,
        max_hold_days=max_hold_days, stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct, use_auto_exit=True,
        block_limit_up_buy=block_limit_up_buy,
    )
    return {
        "result": result, "sentiment": sentiment, "signals": signals,
        "n_stocks": n_ok, "n_traded": len(daily_map), "benchmark": benchmark,
    }
