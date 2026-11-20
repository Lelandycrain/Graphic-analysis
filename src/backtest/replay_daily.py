"""日线策略回测：趋势动量 / 超跌反转（流式，复用全市场缓存）。

信号在 T 日收盘生成，T+1 收盘买入（避免未来函数）；含 T+1、涨跌停、费用、滑点。
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Callable, Dict, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily

logger = logging.getLogger(__name__)


def add_indicators_basic(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    close = df["close"]
    for p in (5, 10, 20, 60):
        df[f"ma{p}"] = close.rolling(p).mean()
    df["pct_chg_5d"] = close / close.shift(5) - 1.0
    df["pct_chg_10d"] = close / close.shift(10) - 1.0
    df["pct_chg_20d"] = close / close.shift(20) - 1.0
    df["vol_ma5"] = df["volume"].rolling(5).mean()
    df["vol_ratio"] = df["volume"] / df["vol_ma5"].shift(1)
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta).clip(lower=0).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    df["rsi14"] = 100 - 100 / (1 + rs)
    return df


def signal_momentum(df: pd.DataFrame) -> pd.Series:
    """趋势动量：均线多头 + 5日涨幅适中 + 放量 + 流动性。"""
    c = (
        (df["close"] > df["ma20"])
        & (df["ma5"] > df["ma10"]) & (df["ma10"] > df["ma20"])
        & (df["pct_chg_5d"].between(0.08, 0.25))
        & (df["pct_chg_20d"] <= 0.60)
        & (df["vol_ratio"] >= 1.2)
        & (df["amount"] >= 1.5e8)
    )
    return df["pct_chg_5d"].where(c)


def signal_reversal(df: pd.DataFrame) -> pd.Series:
    """超跌反转：5日大跌 + 当日反弹收红 + 处于均线下方 + RSI 低位。"""
    c = (
        (df["pct_chg_5d"] <= -0.15)
        & (df["pct_chg"] > 0)
        & (df["close"] > df["open"])
        & (df["close"] < df["ma20"])
        & (df["rsi14"] < 35)
        & (df["amount"] >= 1.5e8)
    )
    return (-df["pct_chg_5d"]).where(c)


def run_multi_strategy(
    codes,
    load_fn: Callable[[str], Optional[pd.DataFrame]],
    strategies: Dict[str, Callable[[pd.DataFrame], pd.Series]],
    config: Optional[Dict] = None,
    top_k: int = 3,
    max_hold_days: int = 5,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.10,
    initial_capital: Optional[float] = None,
    exclude_codes: Optional[set] = None,
    min_rows: int = 120,
    block_limit_up_buy: bool = True,
    progress: Optional[Callable] = None,
) -> Dict:
    from src.backtest.engine import BacktestEngine

    cfg = config or CONFIG
    excl = exclude_codes or set()
    cal = set()
    bench_sum = defaultdict(float)
    bench_cnt = defaultdict(int)
    parts: Dict[str, list] = {name: [] for name in strategies}
    n_ok = 0

    for i, code in enumerate(codes, 1):
        if code not in excl:
            df = load_fn(code)
            if df is not None:
                df = standardize_daily(df)
                if not df.empty and len(df) >= min_rows:
                    df = add_indicators_basic(df)
                    cal |= set(df["date"])
                    first = float(df["close"].iloc[0])
                    if first > 0:
                        tmp = pd.DataFrame({"date": df["date"].values,
                                            "norm": (df["close"] / first).values})
                        g = tmp.groupby("date")["norm"].agg(["sum", "count"])
                        for d, r in g.iterrows():
                            bench_sum[d] += float(r["sum"])
                            bench_cnt[d] += int(r["count"])
                    for name, fn in strategies.items():
                        score = fn(df)
                        mask = score.notna()
                        if mask.any():
                            part = pd.DataFrame({
                                "date": df.loc[mask, "date"].values,
                                "score": score[mask].values,
                            })
                            part["code"] = code
                            parts[name].append(part)
                    n_ok += 1
        if progress and i % 500 == 0:
            progress(i, len(codes), n_ok)

    if not cal:
        return {}
    cal = sorted(cal)
    next_day = {cal[i]: cal[i + 1] for i in range(len(cal) - 1)}
    benchmark = pd.Series({d: (bench_sum[d] / bench_cnt[d] if bench_cnt[d] else np.nan)
                           for d in cal}).sort_index()

    all_signals: Dict[str, pd.DataFrame] = {}
    traded = set()
    for name, frames in parts.items():
        if frames:
            ev = pd.concat(frames, ignore_index=True)
            ev = ev.sort_values(["date", "score"], ascending=[True, False])
            top = ev.groupby("date").head(top_k).copy()
            top["next_date"] = top["date"].map(next_day)
            top = top.dropna(subset=["next_date"])
            sig = top[["next_date", "code"]].rename(columns={"next_date": "date"})
            sig["action"] = "buy"
            sig = sig.drop_duplicates(["date", "code"]).reset_index(drop=True)
        else:
            sig = pd.DataFrame(columns=["date", "code", "action"])
        all_signals[name] = sig
        traded |= set(sig["code"])

    daily_map = {}
    for c in traded:
        df = load_fn(c)
        if df is not None and not df.empty:
            daily_map[c] = standardize_daily(df)

    results = {}
    for name, sig in all_signals.items():
        eng = BacktestEngine(cfg)
        res = eng.run(
            price_data=daily_map, signals=sig, daily_cycle=None,
            initial_capital=initial_capital, max_hold_days=max_hold_days,
            stop_loss_pct=stop_loss_pct, take_profit_pct=take_profit_pct,
            use_auto_exit=True, block_limit_up_buy=block_limit_up_buy,
        )
        results[name] = {"result": res, "signals": sig, "n_signals": len(sig)}

    return {"strategies": results, "benchmark": benchmark, "n_stocks": n_ok,
            "n_traded": len(daily_map)}
