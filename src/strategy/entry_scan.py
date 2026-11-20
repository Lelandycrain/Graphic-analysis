"""F2 入场扫描：把四型买点 × 情绪状态 × 节点 转成回测可用的买点信号。

与 run_entry_types.py 的测量口径一致：
    尾盘买入假设（用当日收盘数据判定，收盘价成交）
    打板默认排除（收盘买不进）
"""
from __future__ import annotations

from typing import Dict, Optional

import pandas as pd

from src.data.cleaner import standardize_daily
from src.factors.technical import add_indicators
from src.factors.ths_proxy import DABAN_P20, DABAN_P60
from src.strategy.entry_rules import TYPE_STATE_ALLOW
from src.utils import get_limit_pct

TYPE_SCORE = {"弱转强": 3.0, "低吸": 2.0, "半路": 1.0}


def state_from_992(panel: pd.DataFrame) -> pd.Series:
    """把 883992 当日涨幅映射成 冷/中/热（真实阈值）。"""
    if "883992" not in panel.columns:
        return pd.Series(dtype=object)
    d = panel.copy()
    d["date"] = pd.to_datetime(d["date"])
    x = pd.to_numeric(d["883992"], errors="coerce")
    state = pd.Series("中", index=d.index, dtype=object)
    state[x < DABAN_P20] = "冷"
    state[x > DABAN_P60] = "热"
    return pd.Series(state.values, index=pd.to_datetime(d["date"]))


def scan_leaders(
    daily_map: Dict[str, pd.DataFrame],
    sector_map: Optional[Dict[str, str]] = None,
    top_k: int = 3,
    min_score: float = 40.0,
    min_amount: float = 1e8,
    pos_window: int = 20,
) -> pd.DataFrame:
    """F5 龙头池信号：t 日涨停池按 `leader_gate` 选股，**t+1 收盘买入**（可执行）。

    - 地位/卡位：板块内连板排名（sec_rank）、身位差（gap_to_top）
    - 位置：20 日涨幅在当日涨停池内的分位（pos_pct）
    - 否决：跟风中位板、身位差≥4、位置>80% 分位
    """
    from src.strategy.leader_gate import leader_gate

    rows = []
    all_dates = set()
    for code, raw in daily_map.items():
        d = add_indicators(standardize_daily(raw))
        if d is None or len(d) < 60:
            continue
        all_dates |= set(pd.to_datetime(d["date"]))
        lim = get_limit_pct(code) * 100.0
        is_lu = (d["pct_chg"] >= lim - 0.5) & (d["close"] >= d["high"] - 0.005)
        if not is_lu.any():
            continue
        lu = is_lu.astype(int)
        board = lu.groupby((lu == 0).cumsum()).cumsum()
        ret20 = d["close"] / d["close"].shift(pos_window) - 1.0
        sub = pd.DataFrame({
            "date": pd.to_datetime(d["date"]), "code": code,
            "board": board, "ret20": ret20, "amount": d["amount"], "is_lu": is_lu,
        })
        sub = sub[sub["is_lu"] & (sub["amount"] >= min_amount)]
        if not sub.empty:
            rows.append(sub)

    if not rows:
        return pd.DataFrame(columns=["date", "code", "action", "type", "score"])
    pool = pd.concat(rows, ignore_index=True)
    pool["sector"] = pool["code"].map(lambda c: (sector_map or {}).get(c, "未知"))
    pool["max_board"] = pool.groupby("date")["board"].transform("max")
    pool["gap_to_top"] = pool["max_board"] - pool["board"]
    pool["sec_rank"] = pool.groupby(["date", "sector"])["board"].rank(
        ascending=False, method="min")
    pool["pos_pct"] = pool.groupby("date")["ret20"].rank(pct=True)

    allow, scores = [], []
    for _, r in pool.iterrows():
        g = leader_gate(r, pos_pct=float(r["pos_pct"]))
        allow.append(bool(g["allow"]) and float(g["score"]) >= min_score)
        scores.append(float(g["score"]))
    pool["allow_score"] = allow
    pool["score"] = scores

    sel = pool[pool["allow_score"]]
    if sel.empty:
        return pd.DataFrame(columns=["date", "code", "action", "type", "score"])
    sel = (sel.sort_values(["date", "score"], ascending=[True, False])
           .groupby("date").head(top_k))

    cal = sorted(all_dates)
    next_day = {cal[i]: cal[i + 1] for i in range(len(cal) - 1)}
    sel = sel.assign(next_date=sel["date"].map(next_day)).dropna(subset=["next_date"])
    out = sel[["next_date", "code", "score"]].rename(columns={"next_date": "date"})
    out["action"] = "buy"
    out["type"] = "leader"
    return out[["date", "code", "action", "type", "score"]].reset_index(drop=True)


def _market_ret5(daily_map: Dict[str, pd.DataFrame]) -> pd.Series:
    """等权市场 5 日收益（作为大盘节点代理）。"""
    parts = []
    for raw in daily_map.values():
        d = standardize_daily(raw)
        if not d.empty:
            parts.append(d[["date", "pct_chg"]])
    if not parts:
        return pd.Series(dtype=float)
    allp = pd.concat(parts, ignore_index=True)
    daily = allp.groupby("date")["pct_chg"].mean() / 100.0
    nav = (1.0 + daily).cumprod()
    return nav / nav.shift(5) - 1.0


def scan_entries(
    daily_map: Dict[str, pd.DataFrame],
    state_by_date: Optional[pd.Series] = None,
    top_k: int = 3,
    min_amount: float = 1e8,
    market_filter: bool = True,
    gap_range: Optional[tuple] = None,
    state_gate: bool = True,
    leader_veto: bool = False,
    max_pos_pct: float = 0.80,
    max_board: int = 2,
) -> pd.DataFrame:
    """输出信号表 date/code/action/type/state/score（收盘价成交）。

    gap_range=(lo, hi)：仅对"弱转强"限制竞价高开幅度（如 (0.03, 0.05)）。
    state_gate=False：不使用"类型×状态"矩阵（用于检验 OOS 切片）。
    leader_veto=True：叠加 F5 否决层——位置分位 > max_pos_pct 或已连板 ≥ max_board 的信号剔除。
    """
    market = _market_ret5(daily_map) if market_filter else pd.Series(dtype=float)
    rows = []
    pos_rows = []
    for code, raw in daily_map.items():
        d = add_indicators(standardize_daily(raw))
        if d is None or len(d) < 40:
            continue
        lim = get_limit_pct(code) * 100.0
        pct = d["pct_chg"] / 100.0
        vr = d["volume_ratio"]
        is_lu = (d["pct_chg"] >= lim - 0.5) & (d["close"] >= d["high"] - 0.005)
        yizi = is_lu & ((d["high"] - d["low"]).abs() < 1e-9)

        if leader_veto:
            lu_int = is_lu.astype(int)
            board = lu_int.groupby((lu_int == 0).cumsum()).cumsum()
            ret20 = d["close"] / d["close"].shift(20) - 1.0
            pos_rows.append(pd.DataFrame({
                "date": pd.to_datetime(d["date"]), "code": code,
                "ret20": ret20, "board": board,
            }))

        typ = pd.Series(None, index=d.index, dtype=object)
        typ[(pct >= 0.03) & (pct <= 0.07) & (vr >= 1.5) & (d["close"] > d["ma5"])] = "半路"
        typ[(d["low"] <= d["ma5"] * 1.01) & (d["close"] >= d["ma5"] * 0.99)
            & (d["close"] > d["ma20"]) & (vr < 0.9)] = "低吸"
        typ[(d["open"] >= d["close"].shift(1) * 1.015) & (d["close"] > d["open"]) & (pct > 0.02)] = "弱转强"
        typ[is_lu & ~yizi] = "打板"

        sub = pd.DataFrame({"date": d["date"], "code": code, "type": typ,
                            "pct": pct, "amount": d["amount"],
                            "gap": d["open"] / d["close"].shift(1) - 1.0})
        sub = sub[sub["type"].notna() & (sub["amount"] >= min_amount)]
        if not sub.empty:
            rows.append(sub)

    if not rows:
        return pd.DataFrame(columns=["date", "code", "action", "type", "state", "score"])
    long = pd.concat(rows, ignore_index=True)
    long["date"] = pd.to_datetime(long["date"])

    if leader_veto and pos_rows:
        pos = pd.concat(pos_rows, ignore_index=True)
        pos["pos_pct"] = pos.groupby("date")["ret20"].rank(pct=True)
        long = long.merge(pos[["date", "code", "pos_pct", "board"]], on=["date", "code"], how="left")
        long = long[(long["pos_pct"].isna()) | (long["pos_pct"] <= max_pos_pct)]
        long = long[long["board"].fillna(0.0) < max_board]
        long = long.drop(columns=["pos_pct", "board"])

    if state_by_date is not None and not state_by_date.empty:
        long["state"] = long["date"].map(state_by_date).fillna("中")
    else:
        long["state"] = "中"

    def _allow(r) -> bool:
        if r["type"] == "打板":
            return False
        if not state_gate:
            return True
        allowed, _ = TYPE_STATE_ALLOW.get(r["type"], {}).get(r["state"], (False, 0.0))
        return bool(allowed)

    long = long[long.apply(_allow, axis=1)]
    if gap_range is not None:
        lo, hi = float(gap_range[0]), float(gap_range[1])
        # 只保留"弱转强 + 高开区间"——OOS 唯一存活的切片
        long = long[(long["type"] == "弱转强") & long["gap"].between(lo, hi)]
    if market_filter and not market.empty:
        m = long["date"].map(market)
        long = long[(m.isna()) | (m > -0.02)]

    # 排序：先按类型优先级，再"同类型内选涨幅较低者"（避免又变成追强）
    long["score"] = long["type"].map(TYPE_SCORE).fillna(0) - long["pct"] * 5.0
    long = long.sort_values(["date", "score"], ascending=[True, False])
    top = long.groupby("date").head(top_k).copy()
    top["action"] = "buy"
    return top[["date", "code", "action", "type", "state", "score"]].reset_index(drop=True)
