# -*- coding: utf-8 -*-
"""盘中/持仓风控（in-trade risk）：止损、停机、连亏、流动性与负面消息。

对应开发计划「阶段 6」，三条口径按**用户确认**落地：
    1. **单日权益 −20% 停机**（计划书口径）与**净值回撤 15%/25% 减半/停机**
       （`src/strategy/portfolio.drawdown_scale`，原有口径）**并存**：
       前者管"当天不能再做"，后者管"整体降杠杆"，两者取更严的执行。
    2. **连亏 3 笔暂停 1 个交易日**（主文档 14.4-4）纳入本模块。
    3. **持仓上限 4 只含库存股**（`PositionBook.count_inventory=True`）。

本模块全部为**纯函数**（数据进 → 判定出），不读文件、不下单，便于单测与在报告里复用。
所有阈值取自 `config.risk.in_trade`，缺省值见 `src/config.py` 或下方 `DEFAULTS`。
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

DEFAULTS: Dict[str, Any] = {
    "float_loss_stop": 0.10,        # 单票浮亏 -10% → 强制离场（计划书）
    "daily_halt": -0.20,            # 单日权益 -20% → 当日停机
    "consecutive_loss": {"n": 3, "pause_days": 1},
    "participation_cap": 0.01,      # 单笔 ≤ 当日成交额 1%（doc 1.7 X6）
    "negative_keywords": ["立案", "问询", "关注函", "减持", "违规", "处罚",
                          "退市", "冻结", "质押爆仓", "业绩预亏", "商誉减值"],
}


def _cfg(config: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """取 `risk.in_trade` 配置，与 DEFAULTS 逐键补齐（不修改入参）。"""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    if not config:
        return out
    src = (config.get("risk") or {}).get("in_trade") or {}
    for k, v in src.items():
        out[k] = v
    return out


# ---------------------------------------------------------------- 单票
def unrealized_pct(cost: float, price: float) -> float:
    """浮动盈亏（比例）。cost<=0 返回 0。"""
    if not cost or cost <= 0:
        return 0.0
    return float(price) / float(cost) - 1.0


def stop_hit(cost: float, price: float, stop_pct: float) -> bool:
    """持仓止损：`price/cost-1 <= -stop_pct`。"""
    return unrealized_pct(cost, price) <= -abs(float(stop_pct) or 0.0)


def float_loss_exit(cost: float, price: float,
                    config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """计划书的"浮亏 −10% 强制离场"（与入场止损独立：这是最后一道线）。"""
    lim = float(_cfg(config)["float_loss_stop"])
    pnl = unrealized_pct(cost, price)
    hit = pnl <= -lim
    return {"hit": bool(hit), "pnl": round(pnl, 6), "limit": lim,
            "reason": ("浮亏 %.2f%% 触发底线 %.0f%%" % (100 * pnl, 100 * lim)) if hit else ""}


# ---------------------------------------------------------------- 账户
def daily_halt(day_return: float,
               config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """单日权益跌幅达到阈值 → 当日停机（不再开新仓）。"""
    lim = float(_cfg(config)["daily_halt"])
    hit = float(day_return) <= lim
    return {"hit": bool(hit), "day_return": round(float(day_return), 6), "limit": lim,
            "reason": ("单日 %.2f%% ≤ %.0f%%，当日停止开仓" % (100 * day_return, 100 * lim))
                      if hit else ""}


def consecutive_loss(closed_pnls: Sequence[float],
                     config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """连亏 N 笔 → 暂停 M 个交易日（只看最靠后的连续亏损，非累计）。"""
    cfg = _cfg(config)["consecutive_loss"] or {}
    n = int(cfg.get("n", 3))
    pause_days = int(cfg.get("pause_days", 1))
    streak = 0
    for pnl in reversed(list(closed_pnls or [])):
        if float(pnl) < 0:
            streak += 1
        else:
            break
    hit = streak >= n
    return {"hit": bool(hit), "streak": streak, "n": n,
            "pause_days": pause_days if hit else 0,
            "reason": ("连续亏损 %d 笔 ≥ %d，暂停 %d 个交易日" % (streak, n, pause_days))
                      if hit else ""}


def drawdown_state(equity: float, peak: float,
                   halve_at: float = 0.15, halt_at: float = 0.25) -> Dict[str, Any]:
    """净值回撤口径（与 `portfolio.drawdown_scale` 同口径，便于报告展示）。"""
    dd = (float(equity) / float(peak) - 1.0) if peak and peak > 0 else 0.0
    if dd <= -abs(halt_at):
        state = "halt"
    elif dd <= -abs(halve_at):
        state = "halve"
    else:
        state = "normal"
    return {"drawdown": round(dd, 6), "state": state,
            "halve_at": -abs(halve_at), "halt_at": -abs(halt_at)}


# ---------------------------------------------------------------- 流动性
def liquidity_check(order_value: float, daily_amount: float,
                    config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """单笔下单额 / 当日成交额 ≤ 参与率上限（doc 1.7 X6：1%）。"""
    cap = float(_cfg(config)["participation_cap"])
    if daily_amount is None or daily_amount <= 0:
        return {"ok": False, "participation": None, "cap": cap,
                "reason": "缺当日成交额（无法判断可成交性）"}
    frac = float(order_value) / float(daily_amount)
    ok = frac <= cap
    return {"ok": bool(ok), "participation": round(frac, 6), "cap": cap,
            "reason": "" if ok else ("参与率 %.2f%% > 上限 %.2f%%" % (100 * frac, 100 * cap))}


# ---------------------------------------------------------------- 负面消息
def negative_news(texts: Iterable[str],
                  config: Optional[Mapping[str, Any]] = None,
                  code: str = "", name: str = "") -> List[Dict[str, Any]]:
    """按关键词扫描负面消息（只做提示，不自动否决）。"""
    kws = list(_cfg(config)["negative_keywords"])
    hits: List[Dict[str, Any]] = []
    for t in texts or []:
        s = str(t or "")
        if not s:
            continue
        if code and code not in s and (not name or name not in s):
            continue          # 传了 code/name 就只看该股相关
        found = [k for k in kws if k in s]
        if found:
            hits.append({"text": s[:120], "keywords": found})
    return hits



# ---------------------------------------------------------------- 汇总
def evaluate(
    *,
    positions: Optional[Sequence[Mapping[str, Any]]] = None,
    equity: Optional[float] = None,
    peak_equity: Optional[float] = None,
    day_return: Optional[float] = None,
    closed_pnls: Optional[Sequence[float]] = None,
    config: Optional[Mapping[str, Any]] = None,
    halve_at: float = 0.15,
    halt_at: float = 0.25,
) -> Dict[str, Any]:
    """一次性给出所有盘中风控结论（报告/纸面交易循环都用这一个入口）。

    positions: [{code, cost, price, stop_pct?, order_value?, daily_amount?}, ...]
    返回 {block_open, reduce, exits[], notes[], drawdown, daily, streak}
    """
    cfg = _cfg(config)
    notes: List[str] = []
    exits: List[Dict[str, Any]] = []
    block_open = False
    reduce = False

    # 1) 单日停机
    daily = daily_halt(day_return, config) if day_return is not None else {"hit": False}
    if daily.get("hit"):
        block_open = True
        notes.append(daily["reason"])

    # 2) 净值回撤（与 portfolio.drawdown_scale 同口径，取更严者执行）
    dd = (drawdown_state(equity, peak_equity, halve_at, halt_at)
          if (equity is not None and peak_equity) else {"state": "normal", "drawdown": 0.0})
    if dd["state"] == "halt":
        block_open = True
        notes.append("净值回撤 %.1f%% ≤ %.0f%%，停止开新仓"
                     % (100 * dd["drawdown"], 100 * halt_at))
    elif dd["state"] == "halve":
        reduce = True
        notes.append("净值回撤 %.1f%% ≤ %.0f%%，新仓减半"
                     % (100 * dd["drawdown"], 100 * halve_at))

    # 3) 连亏暂停
    streak = (consecutive_loss(closed_pnls, config) if closed_pnls is not None
              else {"hit": False, "streak": 0})
    if streak.get("hit"):
        block_open = True
        notes.append(streak["reason"])

    # 4) 逐票：浮亏底线 + 止损 + 流动性
    for p in positions or []:
        code = str(p.get("code", "")).zfill(6)
        cost = float(p.get("cost") or 0.0)
        price = float(p.get("price") or 0.0)
        fl = float_loss_exit(cost, price, config)
        if fl["hit"]:
            exits.append({"code": code, "rule": "float_loss", "reason": fl["reason"]})
            continue
        stop_pct = float(p.get("stop_pct") or cfg["float_loss_stop"])
        if cost > 0 and stop_hit(cost, price, stop_pct):
            exits.append({"code": code, "rule": "stop",
                          "reason": "触及止损 %.1f%%" % (100 * stop_pct)})
        if p.get("order_value") is not None and p.get("daily_amount") is not None:
            lq = liquidity_check(float(p["order_value"]), float(p["daily_amount"]), config)
            if not lq["ok"]:
                notes.append("%s 流动性：%s" % (code, lq["reason"]))

    return {"block_open": bool(block_open), "reduce": bool(reduce),
            "exits": exits, "notes": notes, "drawdown": dd, "daily": daily,
            "streak": streak}
