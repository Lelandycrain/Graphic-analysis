"""玩法2 代理回测（市场级）：龙头断板 → 低位首板补涨。

逻辑（T 日收盘判定、尾盘买入）：
- 龙头：昨日全市场最高连板股（市场总龙头/高度龙）
- 龙头断板：该股今日不再涨停
- 低位补涨：今日首板（board==1）、20日涨幅低（低位）、成交额达标
- 仅在情绪修复/发酵/高潮期开仓
注：这是"市场级"代理（非严格"同题材"），同题材版需板块成分数据。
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


def run_node2_market(
    codes,
    load_fn: Callable[[str], Optional[pd.DataFrame]],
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
    leader_code = {}          # date -> highest-board code (prev-day leader source)
    leader_board = {}         # date -> highest board count
    lu_set = defaultdict(set)  # date -> set(limit-up codes)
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
                        for d, c in zip(lu["date"].values, [code] * len(lu)):
                            lu_set[d].add(c)
                        # 每日最高板（用于次日判断断板）
                        idx = lu.groupby("date")["board_count"].idxmax()
                        for d, ridx in idx.items():
                            bc = int(lu.loc[ridx, "board_count"])
                            if d not in leader_code or bc > leader_board.get(d, 0):
                                leader_code[d] = code
                                leader_board[d] = bc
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

                    # 低位首板候选
                    cand = df[
                        df["is_lu"] & (df["board_count"] == 1)
                        & (df["pct_chg_20d"] <= low_position_max)
                        & (df["amount"] >= min_amount)
                    ]
                    if not cand.empty:
                        part = pd.DataFrame({
                            "date": cand["date"].values,
                            "code": code,
                            "pct_chg_20d": cand["pct_chg_20d"].values,
                            "amount": cand["amount"].values,
                        })
                        cand_frames.append(part)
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

    # 龙头断板日：前一日最高板股在当日不再涨停
    duanban = set()
    for i in range(1, len(cal)):
        prev, d = cal[i - 1], cal[i]
        lc = leader_code.get(prev)
        if lc is not None and lc not in lu_set.get(d, set()):
            duanban.add(d)

    signals = pd.DataFrame(columns=["date", "code", "action"])
    if cand_frames and duanban:
        cand = pd.concat(cand_frames, ignore_index=True)
        cand = cand[cand["date"].isin(duanban)]
        cand["cycle"] = cand["date"].map(cycle_map)
        cand = cand[cand["cycle"].isin(allowed_cycles)]
        cand = cand.sort_values(["date", "pct_chg_20d"], ascending=[True, True])
        top = cand.groupby("date").head(top_k).copy()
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
            "n_duanban": len(duanban)}
