"""9.2 散户最优模式回测：主线龙头 + 情绪上升期 + 分歧低吸 / 弱转强。

日线代理（T 日收盘出信号、尾盘买入）：
- 龙头：昨日为连板股（board>=2，越高越强）
- 分歧：今日断板（不再涨停）
- 弱转强：今日收红且收在开盘价上方、放量
- 分歧低吸：今日回踩但守住 MA5、缩量
- 情绪上升期：市场周期属于 repair/fermentation/climax 才开仓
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

logger = logging.getLogger(__name__)


def run_leader_model(
    codes,
    load_fn: Callable[[str], Optional[pd.DataFrame]],
    config: Optional[Dict] = None,
    top_k: int = 3,
    max_hold_days: int = 4,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.10,
    initial_capital: Optional[float] = None,
    exclude_codes: Optional[set] = None,
    min_rows: int = 120,
    allowed_cycles=("repair", "fermentation", "climax"),
    progress: Optional[Callable] = None,
) -> Optional[Dict]:
    from src.backtest.engine import BacktestEngine
    from src.backtest.replay_daily import add_indicators_basic
    from src.backtest.replay_full import add_flags

    cfg = config or CONFIG
    excl = exclude_codes or set()
    cal = set()
    zt = defaultdict(int)
    dtc = defaultdict(int)
    zb = defaultdict(int)
    maxb = defaultdict(int)
    prem_sum = defaultdict(float)
    prem_cnt = defaultdict(int)
    bench_sum = defaultdict(float)
    bench_cnt = defaultdict(int)
    parts = []
    n_ok = 0

    for i, code in enumerate(codes, 1):
        if code not in excl:
            df = load_fn(code)
            if df is not None:
                df = standardize_daily(df)
                if not df.empty and len(df) >= min_rows:
                    df = add_indicators_basic(df)
                    df = add_flags(df, code)
                    cal |= set(df["date"])

                    first = float(df["close"].iloc[0])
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
                    dtd = df[df["is_dt"]]
                    if not dtd.empty:
                        for d, v in dtd.groupby("date").size().items():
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

                    # 龙头分歧信号
                    prev_lu = df["is_lu"].shift(1, fill_value=False)
                    prev_board = df["board_count"].shift(1, fill_value=0).fillna(0)
                    base = prev_lu & (prev_board >= 2) & (~df["is_lu"])
                    w2s = base & (df["pct_chg"] > 0) & (df["close"] > df["open"]) & (df["vol_ratio"] >= 1.2)
                    lowsuck = base & (df["pct_chg"] < 0) & (df["close"] >= df["ma5"] * 0.99) & (df["vol_ratio"] <= 1.0)
                    mask = w2s | lowsuck
                    if mask.any():
                        part = pd.DataFrame({
                            "date": df.loc[mask, "date"].values,
                            "score": prev_board[mask].values,
                            "vol_ratio": df.loc[mask, "vol_ratio"].values,
                        })
                        part["code"] = code
                        parts.append(part)
                    n_ok += 1
        if progress and i % 500 == 0:
            progress(i, len(codes), n_ok)

    if not cal:
        return None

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
        metrics = {"zt_count": z, "dt_count": dd, "zhaban_count": zbb, "zhaban_rate": round(zr, 4),
                   "max_board": mb, "limit_up_down_ratio": round(z / max(dd, 1), 4),
                   "prev_zt_premium": None if prem is None else round(prem, 4)}
        rows.append({"date": d, **metrics, "cycle": classify_cycle(metrics, cfg)})
    sentiment = pd.DataFrame(rows)
    cycle_map = dict(zip(sentiment["date"], sentiment["cycle"]))
    benchmark = pd.Series({d: (bench_sum[d] / bench_cnt[d] if bench_cnt[d] else np.nan)
                           for d in cal}).sort_index()

    signals = pd.DataFrame(columns=["date", "code", "action"])
    if parts:
        ev = pd.concat(parts, ignore_index=True)
        ev["cycle"] = ev["date"].map(cycle_map)
        ev = ev[ev["cycle"].isin(allowed_cycles)]
        ev = ev.sort_values(["date", "score", "vol_ratio"], ascending=[True, False, False])
        top = ev.groupby("date").head(top_k).copy()
        signals = top[["date", "code"]].copy()
        signals["action"] = "buy"
        signals = signals.drop_duplicates(["date", "code"]).reset_index(drop=True)

    traded = set(signals["code"]) if not signals.empty else set()
    daily_map = {}
    for c in traded:
        df = load_fn(c)
        if df is not None and not df.empty:
            daily_map[c] = standardize_daily(df)

    engine = BacktestEngine(cfg)
    result = engine.run(
        price_data=daily_map, signals=signals, daily_cycle=sentiment[["date", "cycle"]],
        initial_capital=initial_capital, max_hold_days=max_hold_days,
        stop_loss_pct=stop_loss_pct, take_profit_pct=take_profit_pct,
        use_auto_exit=True, block_limit_up_buy=False,
    )
    return {"result": result, "sentiment": sentiment, "signals": signals,
            "benchmark": benchmark, "n_stocks": n_ok, "n_traded": len(daily_map)}
