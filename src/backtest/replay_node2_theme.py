"""玩法2 同题材版：某题材龙头断板 → 同题材低位首板补涨。

题材用板块成分代理（当前快照，存在前视/生存者偏差）。
- 大题材：该板块近 20 日涨停累计≥阈值 且 近 20 日最高板≥阈值
- 龙头断板：该板块前一交易日最高板股，今日不再涨停
- 低位补涨：该板块内今日首板、20日涨幅低、成交额达标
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


def run_node2_theme(
    codes,
    load_fn: Callable[[str], Optional[pd.DataFrame]],
    code2ind: Dict[str, list],
    config: Optional[Dict] = None,
    top_k: int = 3,
    max_hold_days: int = 3,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.10,
    initial_capital: Optional[float] = None,
    exclude_codes: Optional[set] = None,
    min_rows: int = 120,
    low_position_max: float = 0.10,
    min_amount: float = 1.5e8,
    allowed_cycles=("repair", "fermentation", "climax"),
    block_limit_up_buy: bool = False,
    min_theme_zt_20d: int = 15,
    min_theme_maxboard: int = 3,
    regime_filter: bool = False,
    min_zt: int = 30,
    min_maxboard: int = 4,
    min_premium: float = 0.0,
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

    ind_zt = defaultdict(int)          # (ind,date) -> limit-up count
    ind_mb = defaultdict(int)          # (ind,date) -> max board
    ind_leader = {}                    # (ind,date) -> leader code
    ind_lu = defaultdict(set)          # (ind,date) -> set(codes)
    cand_frames = []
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
                    inds = code2ind.get(code, [])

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
                        if inds:
                            idx = lu.groupby("date")["board_count"].idxmax()
                            for ind in inds:
                                for d, v in lu.groupby("date").size().items():
                                    ind_zt[(ind, d)] += int(v)
                                for d, ridx in idx.items():
                                    bc = int(lu.loc[ridx, "board_count"])
                                    if (ind, d) not in ind_mb or bc > ind_mb[(ind, d)]:
                                        ind_mb[(ind, d)] = bc
                                        ind_leader[(ind, d)] = code
                                for d in lu["date"].unique():
                                    ind_lu[(ind, d)].add(code)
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

                    cand = df[
                        df["is_lu"] & (df["board_count"] == 1)
                        & (df["pct_chg_20d"] <= low_position_max)
                        & (df["amount"] >= min_amount)
                    ]
                    if not cand.empty and inds:
                        for ind in inds:
                            cand_frames.append(pd.DataFrame({
                                "date": cand["date"].values, "code": code, "ind": ind,
                                "pct_chg_20d": cand["pct_chg_20d"].values,
                            }))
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

    # 大题材日（按板块）
    ind_dates_zt = defaultdict(dict)
    ind_dates_mb = defaultdict(dict)
    for (ind, d), v in ind_zt.items():
        ind_dates_zt[ind][d] = v
    for (ind, d), v in ind_mb.items():
        ind_dates_mb[ind][d] = v
    big_theme = set()
    for ind, dd in ind_dates_zt.items():
        ser = pd.Series(dd).reindex(cal).fillna(0)
        mbs = pd.Series(ind_dates_mb.get(ind, {})).reindex(cal).fillna(0)
        zt20 = ser.rolling(20).sum()
        mb20 = mbs.rolling(20).max()
        ok = (zt20 >= min_theme_zt_20d) & (mb20 >= min_theme_maxboard)
        for d in cal:
            if bool(ok.get(d, False)):
                big_theme.add((ind, d))

    # 断板（按板块）
    duanban = set()
    for ind in ind_dates_zt:
        for j in range(1, len(cal)):
            prev, d = cal[j - 1], cal[j]
            lc = ind_leader.get((ind, prev))
            if lc is not None and lc not in ind_lu.get((ind, d), set()):
                duanban.add((ind, d))

    signals = pd.DataFrame(columns=["date", "code", "action"])
    big_duanban = big_theme & duanban
    # regime 过滤：只在市场高活跃（涨停多、有高度、溢价正）的日子开仓
    hot_days = None
    if regime_filter:
        hot_days = set()
        for _, r in sentiment.iterrows():
            prem = r.get("prev_zt_premium")
            prem_v = 0.0 if (prem is None or pd.isna(prem)) else float(prem)
            if float(r["zt_count"]) >= min_zt and float(r["max_board"]) >= min_maxboard and prem_v > min_premium:
                hot_days.add(r["date"])
    if cand_frames and big_duanban:
        cand = pd.concat(cand_frames, ignore_index=True)
        cand = cand[[(i, d) in big_duanban for i, d in zip(cand["ind"], cand["date"])]]
        if not cand.empty:
            cand = cand.copy()
            if hot_days is not None:
                cand = cand[cand["date"].isin(hot_days)]
            cand["cycle"] = cand["date"].map(cycle_map)
            cand = cand[cand["cycle"].isin(allowed_cycles)]
            cand = cand.sort_values(["date", "pct_chg_20d"], ascending=[True, True])
            cand = cand.drop_duplicates(["date", "code"])
            top = cand.groupby("date").head(top_k).copy()
            if not top.empty:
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
        use_auto_exit=True, block_limit_up_buy=block_limit_up_buy,
    )
    return {"result": result, "sentiment": sentiment, "signals": signals,
            "benchmark": benchmark, "n_stocks": n_ok, "n_traded": len(daily_map),
            "n_big_theme": len(big_theme), "n_duanban": len(duanban)}
