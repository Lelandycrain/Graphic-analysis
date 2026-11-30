# -*- coding: utf-8 -*-
"""事后归因（post-trade attribution）：止损统计、回撤归因、集中度、信号-成交、IC。

对应开发计划「阶段 6」，目标是把"亏损从哪来"变成可复算的数字，而不是复盘时的感觉。
本模块**全部为纯函数**（DataFrame / list 进 → dict / str 出），不读文件、不联网。
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd


def _as_ts(x: Any) -> pd.Timestamp:
    return pd.to_datetime(x)


def _parse_dates(values: Any) -> pd.Series:
    """稳健日期解析：先按 `%Y%m%d`（20261127），失败再走通用解析。

    原因：`pd.to_datetime("20261127")` 会被当成**纳秒时间戳**（→ 1970-01-01），
    这正是复盘里「最大回撤 1970-01-01」的来源。
    """
    s = pd.Series(values).astype(str)
    d = pd.to_datetime(s, format="%Y%m%d", errors="coerce")
    miss = d.isna()
    if bool(miss.any()):
        d = d.copy()
        d[miss] = pd.to_datetime(s[miss], errors="coerce")
    return d


def _closed_df(closed: Optional[Any]) -> pd.DataFrame:
    if closed is None:
        return pd.DataFrame()
    df = closed.copy() if isinstance(closed, pd.DataFrame) else pd.DataFrame(list(closed))
    if df.empty:
        return df
    if "date" in df.columns:
        df["date"] = _parse_dates(df["date"])
    for c in ("pnl", "shares", "price", "cost", "fee"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


# ---------------------------------------------------------------- 止损质量
def stop_loss_stats(closed: Optional[Any], reason: str = "止损") -> Dict[str, Any]:
    """止损单统计：笔数、平均亏损、最差一笔、止损占比。

    用途：止损设得过紧 → 笔数多、平均亏损小但总磨损大；
          设得过松 → 笔数少但单笔亏损大。
    """
    df = _closed_df(closed)
    out = {"n_closed": int(len(df)), "n_stop": 0, "stop_share": 0.0,
           "avg_pnl": 0.0, "avg_pnl_pct": 0.0, "worst": 0.0, "total_pnl": 0.0}
    if df.empty or "pnl" not in df.columns:
        return out
    out["total_pnl"] = round(float(df["pnl"].fillna(0).sum()), 2)
    out["avg_pnl"] = round(float(df["pnl"].fillna(0).mean()), 2)
    if "reason" in df.columns:
        st = df[df["reason"].astype(str).str.contains(reason, na=False)]
    else:
        st = df.iloc[0:0]
    out["n_stop"] = int(len(st))
    out["stop_share"] = round(len(st) / len(df), 4) if len(df) else 0.0
    if len(st):
        out["worst"] = round(float(st["pnl"].min()), 2)
        if {"pnl", "cost", "shares"}.issubset(st.columns):
            base = (st["cost"].fillna(0) * st["shares"].fillna(0)).replace(0, np.nan)
            pct = (st["pnl"] / base).dropna()
            out["avg_pnl_pct"] = round(float(pct.mean()), 6) if len(pct) else 0.0
    return out


# ---------------------------------------------------------------- 回撤
def drawdown_window(equity_curve: pd.DataFrame) -> Dict[str, Any]:
    """最大回撤区间：峰值日 / 谷底日 / 深度 / 是否收复 / 持续天数。"""
    out = {"depth": 0.0, "peak_date": None, "trough_date": None,
           "recovered": False, "days": 0}
    if equity_curve is None or equity_curve.empty or "equity" not in equity_curve.columns:
        return out
    eq = equity_curve.copy()
    eq["date"] = _parse_dates(eq["date"])
    eq = eq.sort_values("date").reset_index(drop=True)
    eq["equity"] = pd.to_numeric(eq["equity"], errors="coerce")
    run_max = eq["equity"].cummax()
    dd = eq["equity"] / run_max - 1.0
    i_tr = int(dd.idxmin())
    out["depth"] = round(float(dd.iloc[i_tr]), 6)
    out["trough_date"] = str(eq.loc[i_tr, "date"].date())
    peak_val = float(run_max.iloc[i_tr])
    before = eq.loc[:i_tr]
    pk = before[before["equity"] >= peak_val - 1e-9]
    if len(pk):
        out["peak_date"] = str(pk.iloc[-1]["date"].date())
        out["days"] = int(i_tr - pk.index[-1])
    after = eq.loc[i_tr:]
    rec = after[after["equity"] >= peak_val - 1e-9]
    out["recovered"] = bool(len(rec))
    return out


def drawdown_attribution(equity_curve: pd.DataFrame, trades: pd.DataFrame,
                         top: int = 5) -> Dict[str, Any]:
    """把回撤区间内的亏损归因到个股（按已实现 pnl 汇总）。"""
    win = drawdown_window(equity_curve)
    out = {"window": win, "by_code": [], "total_pnl": 0.0}
    if trades is None or trades.empty or "pnl" not in trades.columns:
        return out
    tr = trades.copy()
    tr["date"] = _parse_dates(tr["date"])
    if win["peak_date"] and win["trough_date"]:
        tr = tr[(tr["date"] > _as_ts(win["peak_date"]))
                & (tr["date"] <= _as_ts(win["trough_date"]))]
    tr["pnl"] = pd.to_numeric(tr["pnl"], errors="coerce").fillna(0.0)
    if tr.empty:
        return out
    g = tr.groupby(tr["code"].astype(str).str.zfill(6))["pnl"].sum().sort_values()
    out["total_pnl"] = round(float(g.sum()), 2)
    out["by_code"] = [{"code": c, "pnl": round(float(v), 2)} for c, v in g.head(top).items()]
    return out



# ---------------------------------------------------------------- 集中度
def concentration(positions: Sequence[Mapping[str, Any]], equity: float) -> Dict[str, Any]:
    """集中度：单票最大占比、前 3 占比、HHI（越低越分散）。"""
    out = {"n": 0, "max_weight": 0.0, "top3_weight": 0.0, "hhi": 0.0}
    if not positions or not equity or equity <= 0:
        return out
    vals: List[float] = []
    for p in positions:
        mv = float(p.get("market_value")
                   or (float(p.get("shares") or 0) * float(p.get("price") or 0)))
        vals.append(max(mv, 0.0) / float(equity))
    vals = sorted(vals, reverse=True)
    out["n"] = len(vals)
    out["max_weight"] = round(vals[0], 4)
    out["top3_weight"] = round(sum(vals[:3]), 4)
    out["hhi"] = round(sum(v * v for v in vals), 4)
    return out


# ---------------------------------------------------------------- 信号-成交
def signal_fill_rate(signals: pd.DataFrame, trades: pd.DataFrame,
                     same_day: bool = True) -> Dict[str, Any]:
    """信号到成交的转化率（buy 信号 vs 实际 buy 成交）。

    same_day=True 只统计同一天成交（严格口径，反映"当天没买到"的真实损耗）。
    """
    out = {"n_buy_signals": 0, "n_filled": 0, "fill_rate": 0.0, "n_sell_signals": 0}
    if signals is None or signals.empty:
        return out
    sg = signals.copy()
    sg["date"] = _parse_dates(sg["date"])
    sg["code"] = sg["code"].astype(str).str.zfill(6)
    has_act = "action" in sg.columns
    act = sg["action"].astype(str).str.lower() if has_act else pd.Series(["buy"] * len(sg))
    buys = sg[act == "buy"]
    out["n_buy_signals"] = int(len(buys))
    out["n_sell_signals"] = int((act == "sell").sum())
    if trades is None or trades.empty or "action" not in trades.columns:
        return out
    tr = trades.copy()
    tr["date"] = _parse_dates(tr["date"])
    tr["code"] = tr["code"].astype(str).str.zfill(6)
    tr = tr[tr["action"].astype(str).str.lower() == "buy"]
    filled = 0
    tr_keys = set(zip(tr["date"], tr["code"]))
    tr_codes = set(tr["code"])
    for _, r in buys.iterrows():
        if same_day:
            if (r["date"], r["code"]) in tr_keys:
                filled += 1
        elif r["code"] in tr_codes:
            filled += 1
    out["n_filled"] = int(filled)
    out["fill_rate"] = round(filled / len(buys), 4) if len(buys) else 0.0
    return out


# ---------------------------------------------------------------- IC
def ic_series(factor: pd.Series, forward_return: pd.Series,
              method: str = "spearman") -> Dict[str, Any]:
    """单因子 IC（截面秩相关），返回 ic / n。"""
    df = pd.concat([pd.to_numeric(factor, errors="coerce"),
                    pd.to_numeric(forward_return, errors="coerce")], axis=1).dropna()
    if len(df) < 3:
        return {"ic": 0.0, "n": int(len(df))}
    a, b = df.iloc[:, 0], df.iloc[:, 1]
    ic = a.corr(b, method=("spearman" if method == "spearman" else "pearson"))
    return {"ic": round(float(ic), 6) if pd.notna(ic) else 0.0, "n": int(len(df))}


# ---------------------------------------------------------------- 文本
def format_report(closed=None, equity_curve=None, trades=None,
                  positions=None, equity: float = 0.0,
                  signals=None) -> str:
    """把上面几项拼成可直接贴进复盘的多行文本。"""
    lines: List[str] = []
    st = stop_loss_stats(closed)
    lines.append("止损统计：平仓 %d 笔｜止损 %d 笔（%.0f%%）｜止损均亏 %+.2f 元（%+.2f%%）｜最差 %+.2f 元"
                 % (st["n_closed"], st["n_stop"], 100 * st["stop_share"],
                    st["avg_pnl"], 100 * st["avg_pnl_pct"], st["worst"]))
    if equity_curve is not None and not equity_curve.empty:
        dw = drawdown_window(equity_curve)
        lines.append("最大回撤：%.2f%%（%s → %s，%d 个交易日，%s）"
                     % (100 * dw["depth"], dw["peak_date"], dw["trough_date"],
                        dw["days"], "已收复" if dw["recovered"] else "未收复"))
        att = drawdown_attribution(equity_curve, trades)
        if att["by_code"]:
            lines.append("回撤归因（已实现）：" + "、".join(
                "%s %+.0f" % (x["code"], x["pnl"]) for x in att["by_code"]))
    if positions:
        cc = concentration(positions, equity)
        lines.append("集中度：%d 只｜最大 %.1f%%｜前3 %.1f%%｜HHI %.3f"
                     % (cc["n"], 100 * cc["max_weight"], 100 * cc["top3_weight"], cc["hhi"]))
    if signals is not None and trades is not None:
        fr = signal_fill_rate(signals, trades)
        lines.append("信号-成交：买入信号 %d｜成交 %d｜转化率 %.0f%%"
                     % (fr["n_buy_signals"], fr["n_filled"], 100 * fr["fill_rate"]))
    return "\n".join(lines)
