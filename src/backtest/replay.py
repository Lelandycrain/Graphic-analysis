"""回测回放：从真实日 K 重建涨停/连板/情绪，并生成买点信号。

历史涨停池接口只覆盖最近数周，因此回测用日 K 自行识别涨停（收盘封板）与连板。
"""
from __future__ import annotations

import bisect
import logging
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.factors.sentiment import (
    attach_temperature,
    classify_cycle,
    classify_cycle_temperature,
)
from src.utils import get_limit_pct

logger = logging.getLogger(__name__)


def build_stock_panel(daily_map: Dict[str, pd.DataFrame],
                      names: Optional[Dict[str, str]] = None) -> Dict[str, pd.DataFrame]:
    """为每只股票计算涨停/跌停/炸板/连板标记。"""
    panel: Dict[str, pd.DataFrame] = {}
    for code, raw in daily_map.items():
        df = standardize_daily(raw)
        if df is None or len(df) < 2:
            continue
        df = df.copy()
        lim = get_limit_pct(code, name=(names or {}).get(code, ""))
        lim_pct = lim * 100.0
        df["prev_close"] = df["close"].shift(1)
        df["limit_up_price"] = (df["prev_close"] * (1 + lim)).round(2)
        df["limit_down_price"] = (df["prev_close"] * (1 - lim)).round(2)
        # 收盘涨停：涨幅接近上限且收在最高
        df["is_lu"] = (df["pct_chg"] >= lim_pct - 0.5) & (df["close"] >= df["high"] - 0.005)
        # 收盘跌停
        df["is_dt"] = (df["pct_chg"] <= -lim_pct + 0.5) & (df["close"] <= df["low"] + 0.005)
        # 触板（盘中到过涨停价）但未封住 -> 炸板
        df["touched_lu"] = df["high"] >= df["limit_up_price"] - 0.005
        # 连板数（连续涨停天数）
        lu = df["is_lu"].to_numpy()
        bc = np.zeros(len(lu), dtype=int)
        run = 0
        for i, v in enumerate(lu):
            run = run + 1 if v else 0
            bc[i] = run
        df["board_count"] = bc
        panel[code] = df.reset_index(drop=True)
    return panel


def trading_calendar(panel: Dict[str, pd.DataFrame]) -> List[pd.Timestamp]:
    dates = set()
    for df in panel.values():
        dates |= set(pd.to_datetime(df["date"]))
    return sorted(dates)


def aggregate_sentiment(
    panel: Dict[str, pd.DataFrame],
    config: Optional[Dict] = None,
    cycle_mode: str = "temperature",
) -> pd.DataFrame:
    """按交易日聚合情绪指标并划分周期。

    cycle_mode:
        "temperature"（默认）: 60 日分位数温度 T / ΔT，自适应牛熊（F1）
        "legacy"             : 原来的固定阈值规则（保留做对照）

    返回列含：date, 情绪指标, breadth（上涨占比）, damian_ratio（跌超7%占比）,
    cycle_legacy, temperature, temperature_delta, p_*（分位）, cycle
    """
    cfg = config or CONFIG
    cal = trading_calendar(panel)

    # 收集涨停/跌停/炸板事件
    lu_frames, dt_frames, zb_frames = [], [], []
    pct_map: Dict[str, Dict[pd.Timestamp, float]] = {}
    for code, df in panel.items():
        d = df.set_index("date")
        pct_map[code] = d["pct_chg"].to_dict()
        lu = d[d["is_lu"]][["board_count", "pct_chg"]].copy()
        lu["code"] = code
        lu_frames.append(lu.reset_index())
        dtf = d[d["is_dt"]][["pct_chg"]].copy()
        dtf["code"] = code
        dt_frames.append(dtf.reset_index())
        zb = d[(d["touched_lu"]) & (~d["is_lu"])][["pct_chg"]].copy()
        zb["code"] = code
        zb_frames.append(zb.reset_index())

    lu_all = pd.concat(lu_frames, ignore_index=True) if lu_frames else pd.DataFrame(columns=["date", "code", "board_count", "pct_chg"])
    dt_all = pd.concat(dt_frames, ignore_index=True) if dt_frames else pd.DataFrame(columns=["date", "code", "pct_chg"])
    zb_all = pd.concat(zb_frames, ignore_index=True) if zb_frames else pd.DataFrame(columns=["date", "code", "pct_chg"])

    # 市场宽度 / 大面占比（F1 指标）：按日聚合，内存友好（bincount）
    n_days = len(cal)
    day_pos = {d: i for i, d in enumerate(cal)}
    day_total = np.zeros(n_days)
    day_up = np.zeros(n_days)
    day_damian = np.zeros(n_days)
    for pm in pct_map.values():
        if not pm:
            continue
        pairs = [(day_pos[d], v) for d, v in pm.items() if d in day_pos and v == v]
        if not pairs:
            continue
        idx = np.fromiter((p[0] for p in pairs), dtype=np.int64, count=len(pairs))
        vals = np.fromiter((float(p[1]) for p in pairs), dtype=float, count=len(pairs))
        day_total += np.bincount(idx, minlength=n_days)
        day_up += np.bincount(idx[vals > 0], minlength=n_days)
        day_damian += np.bincount(idx[vals <= -7.0], minlength=n_days)

    rows = []
    for i, d in enumerate(cal):
        lu_d = lu_all[lu_all["date"] == d]
        dt_d = dt_all[dt_all["date"] == d]
        zb_d = zb_all[zb_all["date"] == d]
        zt_count = len(lu_d)
        dt_count = len(dt_d)
        zb_count = len(zb_d)
        max_board = int(lu_d["board_count"].max()) if zt_count else 0
        total_touch = zt_count + zb_count
        zhaban_rate = (zb_count / total_touch) if total_touch else 0.0

        # 昨日涨停今日溢价
        premium = float("nan")
        if i > 0:
            prev_d = cal[i - 1]
            prev_codes = lu_all[lu_all["date"] == prev_d]["code"].tolist()
            vals = []
            for c in prev_codes:
                v = pct_map.get(c, {}).get(d)
                if v is not None and not pd.isna(v):
                    vals.append(float(v) / 100.0)
            if vals:
                premium = float(np.mean(vals))

        metrics = {
            "zt_count": zt_count, "dt_count": dt_count, "zhaban_count": zb_count,
            "zhaban_rate": round(zhaban_rate, 4), "max_board": max_board,
            "limit_up_down_ratio": round(zt_count / max(dt_count, 1), 4),
            "prev_zt_premium": None if pd.isna(premium) else round(premium, 4),
            "breadth": (round(float(day_up[i] / day_total[i]), 4)
                        if day_total[i] > 0 else None),
            "damian_ratio": (round(float(day_damian[i] / day_total[i]), 4)
                             if day_total[i] > 0 else None),
        }
        rows.append({
            "date": d, **metrics,
            "cycle": classify_cycle(metrics, cfg),
        })
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["cycle_legacy"] = out["cycle"]
    if str(cycle_mode).lower() == "temperature":
        out = attach_temperature(out, cfg)
        out["cycle"] = [classify_cycle_temperature(r, cfg) for _, r in out.iterrows()]
    return out


def build_cycle_frame(sentiment: pd.DataFrame, column: str = "cycle") -> pd.DataFrame:
    """抽出 date + cycle，供回测引擎按情绪阶段限制仓位。"""
    if sentiment is None or sentiment.empty or column not in sentiment.columns:
        return pd.DataFrame(columns=["date", "cycle"])
    return sentiment[["date", column]].rename(columns={column: "cycle"}).copy()


def _prepare_replay(
    daily_map: Dict[str, pd.DataFrame],
    config: Optional[Dict] = None,
    top_k: int = 3,
    min_board: int = 1,
    cycle_mode: str = "temperature",
    signal_mode: str = "limitup",
    state_by_date: Optional[pd.Series] = None,
    entry_gap: Optional[tuple] = None,
    state_gate: bool = True,
) -> Optional[Dict]:
    """重建情绪 -> 生成买点（只做一次，供多个执行版本复用）。

    signal_mode:
        "limitup" : 原口径（T 日涨停池 top-k，T+1 买入）
        "entry"   : F2 四型买点 × 情绪状态（尾盘收盘价成交）
    """
    cfg = config or CONFIG
    panel = build_stock_panel(daily_map)
    if not panel:
        return None
    sentiment = aggregate_sentiment(panel, cfg, cycle_mode=cycle_mode)
    if str(signal_mode).lower() == "entry":
        from src.strategy.entry_scan import scan_entries

        signals = scan_entries(daily_map, state_by_date=state_by_date,
                               top_k=top_k, gap_range=entry_gap, state_gate=state_gate)
    else:
        signals = generate_buy_signals(panel, sentiment, cfg, top_k=top_k, min_board=min_board)
    cycle_frame = build_cycle_frame(sentiment)
    n_stocks = len(panel)
    panel_rows = {k: len(v) for k, v in panel.items()}
    del panel  # 释放中间结构，降低全市场回测内存峰值
    return {
        "sentiment": sentiment,
        "signals": signals,
        "cycle_frame": cycle_frame,
        "panel_rows": panel_rows,
        "n_stocks": n_stocks,
    }


def run_replay(
    daily_map: Dict[str, pd.DataFrame],
    config: Optional[Dict] = None,
    top_k: int = 3,
    min_board: int = 1,
    max_hold_days: int = 5,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.10,
    initial_capital: Optional[float] = None,
    cycle_mode: str = "temperature",
    block_limit_up_buy: bool = True,
    stop_mode: str = "fixed",
    atr_k: float = 2.0,
    tp_r: float = 2.0,
    time_stop_days: int = 0,
    cap_series: Optional[pd.DataFrame] = None,
    signal_mode: str = "limitup",
    state_by_date: Optional[pd.Series] = None,
    entry_gap: Optional[tuple] = None,
    state_gate: bool = True,
):
    """完整回放：重建情绪 -> 生成买点 -> 引擎回测。

    block_limit_up_buy=True（默认）表示"收盘封涨停按买不进处理"，
    这是贴近实盘的可成交假设（F8）；设为 False 即 v1 报告的乐观口径。
    stop_mode="atr" 时启用波动率自适应止损与 R 倍数止盈（F3）。
    cap_series 可用外部情绪仓位（如 THS 992/404）覆盖 cycle_cap。
    signal_mode="entry" 时用 F2 四型买点替换涨停池 top-k。
    """
    from src.backtest.engine import BacktestEngine

    cfg = config or CONFIG
    prep = _prepare_replay(daily_map, cfg, top_k=top_k, min_board=min_board,
                           cycle_mode=cycle_mode, signal_mode=signal_mode,
                           state_by_date=state_by_date, entry_gap=entry_gap,
                           state_gate=state_gate)
    if prep is None:
        return None

    engine = BacktestEngine(cfg)
    result = engine.run(
        price_data=daily_map,
        signals=prep["signals"],
        daily_cycle=prep["cycle_frame"],
        initial_capital=initial_capital,
        max_hold_days=max_hold_days,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        stop_mode=stop_mode,
        atr_k=atr_k,
        tp_r=tp_r,
        time_stop_days=time_stop_days,
        use_auto_exit=True,
        block_limit_up_buy=block_limit_up_buy,
        cap_series=cap_series,
    )
    return {
        "result": result,
        "sentiment": prep["sentiment"],
        "signals": prep["signals"],
        "panel_rows": prep["panel_rows"],
        "n_stocks": prep["n_stocks"],
        "cycle_mode": cycle_mode,
        "block_limit_up_buy": block_limit_up_buy,
    }


def equal_weight_benchmark(daily_map: Dict[str, pd.DataFrame]) -> Dict[str, object]:
    """同池等权买入持有（不再平衡），用作超额收益基准。

    与 `replay_daily.run_multi_strategy` 的口径一致：每只票按首日收盘归一，逐日取等权均值。
    """
    frames = []
    for raw in daily_map.values():
        d = standardize_daily(raw)
        if d is None or len(d) < 2:
            continue
        first = float(d["close"].iloc[0])
        if first <= 0:
            continue
        frames.append((d["date"].to_numpy(), (d["close"] / first).to_numpy()))
    if not frames:
        return {}

    all_dates = sorted({d for dates, _ in frames for d in dates})
    pos = {d: i for i, d in enumerate(all_dates)}
    n = len(all_dates)
    sums = np.zeros(n)
    cnts = np.zeros(n)
    for dates, norms in frames:
        idx = np.fromiter((pos[d] for d in dates), dtype=np.int64, count=len(dates))
        sums += np.bincount(idx, weights=norms, minlength=n)
        cnts += np.bincount(idx, minlength=n)
    mean = np.divide(sums, cnts, out=np.full(n, np.nan), where=cnts > 0)
    valid = np.where(~np.isnan(mean))[0]
    if valid.size < 2:
        return {}
    a, b = int(valid[0]), int(valid[-1])
    return {
        "total_return": float(mean[b] / mean[a] - 1.0),
        "start": all_dates[a],
        "end": all_dates[b],
        "n_stocks": len(frames),
    }


def run_replay_compare(
    daily_map: Dict[str, pd.DataFrame],
    config: Optional[Dict] = None,
    top_k: int = 3,
    min_board: int = 1,
    max_hold_days: int = 5,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.10,
    initial_capital: Optional[float] = None,
    cycle_mode: str = "temperature",
    stop_mode: str = "fixed",
    atr_k: float = 2.0,
    tp_r: float = 2.0,
    time_stop_days: int = 0,
    cap_series: Optional[pd.DataFrame] = None,
    signal_mode: str = "limitup",
    state_by_date: Optional[pd.Series] = None,
    entry_gap: Optional[tuple] = None,
    state_gate: bool = True,
) -> Optional[Dict]:
    """同一批信号，分别按乐观/可成交执行，量化"执行偏差成本"（F8）。

    optimistic: 允许在收盘封涨停价买入（v1 口径）
    executable: 收盘封涨停视为买不进（贴近实盘）
    execution_gap = executable.total_return − optimistic.total_return
    """
    from src.backtest.engine import BacktestEngine

    cfg = config or CONFIG
    prep = _prepare_replay(daily_map, cfg, top_k=top_k, min_board=min_board,
                           cycle_mode=cycle_mode, signal_mode=signal_mode,
                           state_by_date=state_by_date, entry_gap=entry_gap,
                           state_gate=state_gate)
    if prep is None:
        return None

    variants: Dict[str, object] = {}
    for name, block in (("optimistic", False), ("executable", True)):
        engine = BacktestEngine(cfg)
        variants[name] = engine.run(
            price_data=daily_map,
            signals=prep["signals"],
            daily_cycle=prep["cycle_frame"],
            initial_capital=initial_capital,
            max_hold_days=max_hold_days,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            stop_mode=stop_mode,
            atr_k=atr_k,
            tp_r=tp_r,
            time_stop_days=time_stop_days,
            use_auto_exit=True,
            block_limit_up_buy=block,
            cap_series=cap_series,
        )

    opt = float(variants["optimistic"].metrics.get("total_return", 0.0))
    exc = float(variants["executable"].metrics.get("total_return", 0.0))
    bench = equal_weight_benchmark(daily_map)
    bench_ret = float(bench["total_return"]) if bench else None
    excess = {}
    if bench_ret is not None:
        excess = {"optimistic": opt - bench_ret, "executable": exc - bench_ret}
    return {
        "variants": variants,
        "execution_gap": exc - opt,
        "benchmark": bench,
        "excess": excess,
        "sentiment": prep["sentiment"],
        "signals": prep["signals"],
        "panel_rows": prep["panel_rows"],
        "n_stocks": prep["n_stocks"],
        "cycle_mode": cycle_mode,
    }


def generate_buy_signals(
    panel: Dict[str, pd.DataFrame],
    sentiment: pd.DataFrame,
    config: Optional[Dict] = None,
    top_k: int = 3,
    min_board: int = 1,
    require_cycle_ok: bool = True,
    allowed_cycles: Optional[List[str]] = None,
) -> pd.DataFrame:
    """每日选取最强的 top_k 只涨停股，次日买入（T+1 执行）。

    allowed_cycles: 仅在指定情绪阶段才开仓（None 表示只用 require_cycle_ok 排除退潮）。
    """
    cfg = config or CONFIG
    cal = trading_calendar(panel)
    date_to_idx = {d: i for i, d in enumerate(cal)}
    cycle_map = dict(zip(pd.to_datetime(sentiment["date"]), sentiment["cycle"]))

    rows = []
    for code, df in panel.items():
        lu = df[df["is_lu"]]
        for _, r in lu.iterrows():
            rows.append((pd.Timestamp(r["date"]), code, int(r["board_count"]), float(r["pct_chg"])))
    events = pd.DataFrame(rows, columns=["date", "code", "board_count", "pct_chg"])
    if events.empty:
        return pd.DataFrame(columns=["date", "code", "action"])

    signals = []
    for d, grp in events.groupby("date"):
        i = date_to_idx.get(d)
        if i is None or i + 1 >= len(cal):
            continue
        cycle = cycle_map.get(d, "fermentation")
        if allowed_cycles is not None:
            if cycle not in allowed_cycles:
                continue
        elif require_cycle_ok and cycle == "retreat":
            continue
        g = grp[grp["board_count"] >= min_board]
        if g.empty:
            continue
        g = g.sort_values(["board_count", "pct_chg"], ascending=[False, False]).head(top_k)
        next_d = cal[i + 1]
        for code in g["code"]:
            signals.append({"date": next_d, "code": code, "action": "buy"})

    if not signals:
        return pd.DataFrame(columns=["date", "code", "action"])
    out = pd.DataFrame(signals).drop_duplicates(subset=["date", "code"])
    return out.sort_values("date").reset_index(drop=True)


def run_replay(
    daily_map: Dict[str, pd.DataFrame],
    config: Optional[Dict] = None,
    top_k: int = 3,
    min_board: int = 1,
    max_hold_days: int = 5,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.10,
    initial_capital: Optional[float] = None,
):
    """完整回放：重建情绪 -> 生成买点 -> 引擎回测。"""
    from src.backtest.engine import BacktestEngine

    cfg = config or CONFIG
    panel = build_stock_panel(daily_map)
    if not panel:
        return None
    sentiment = aggregate_sentiment(panel, cfg)
    signals = generate_buy_signals(panel, sentiment, cfg, top_k=top_k, min_board=min_board)
    cycle_frame = build_cycle_frame(sentiment)
    del panel  # 释放中间结构，降低全市场回测内存峰值

    engine = BacktestEngine(cfg)
    result = engine.run(
        price_data=daily_map,
        signals=signals,
        daily_cycle=cycle_frame,
        initial_capital=initial_capital,
        max_hold_days=max_hold_days,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        use_auto_exit=True,
    )
    return {
        "result": result,
        "sentiment": sentiment,
        "signals": signals,
        "panel_rows": {k: len(v) for k, v in panel.items()},
        "n_stocks": len(panel),
    }
