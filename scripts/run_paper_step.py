# -*- coding: utf-8 -*-
"""纸面账户每日一步：盯市 → 盘中风控离场 →（可选）按联合排序建仓 → 落盘。

用法：
    py run_paper_step.py                 # 用最近交易日
    py run_paper_step.py 20261201        # 指定日期
    py run_paper_step.py 20261201 --enter  # 允许按「联合排序」开新仓（默认只做盯市+离场）
    py run_paper_step.py --reset          # 清空账本，按初始资金重来

口径（与 0.x 一致，不另立规则）：
    * 成交价 / 涨跌停 / 一字板 / 最低佣金 → `paper_broker`（与回测同一套判定）
    * T+1 / 库存股 / 持仓上限 → `position_book`
    * 离场（浮亏 -10%、单日 -20% 停机、连亏暂停、净值回撤） → `risk/in_trade.evaluate`
    * 建仓排序 → `signal/joint_rank`（13.2 反向分 × G4 回踩）
状态文件：`data/cache/paper/{state.json, equity.csv, trades.csv}`（由 `paper/store` 维护）
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys

import pandas as pd

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from src.config import CONFIG
from src.data.review_bars import ensure_bars, load_bars
from src.paper import store
from src.paper.paper_broker import PaperBroker
from src.risk import in_trade as IT
from src.signal.joint_rank import joint_rank


def _bar(df: pd.DataFrame, date: str):
    d = df.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d[d["date"] <= pd.Timestamp(date)]
    if d.empty:
        return None, None
    row = d.iloc[-1]
    prev = float(d["close"].iloc[-2]) if len(d) >= 2 else None
    return row, prev


def _today(date: str) -> str:
    if date:
        return date
    for back in range(0, 8):
        d = (pd.Timestamp.today() - pd.Timedelta(days=back)).strftime("%Y%m%d")
        try:
            import requests
            u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
                 "?page=1&limit=1&field=199112&filter=HS,GEM2STAR&date=%s" % d)
            js = requests.get(u, headers={"User-Agent": "Mozilla/5.0",
                                          "Referer": "https://data.10jqka.com.cn/"},
                              timeout=8).json() or {}
            if int(((js.get("data") or {}).get("page") or {}).get("total") or 0) > 0:
                return d
        except Exception:  # noqa: BLE001
            continue
    return pd.Timestamp.today().strftime("%Y%m%d")


def main() -> None:
    args = sys.argv[1:]
    reset = "--reset" in args
    enter = "--enter" in args
    date = next((a for a in args if a.isdigit() and len(a) == 8), "")
    date = _today(date)
    base = os.path.join("data", "cache", "paper")
    if reset and os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)
    cash0 = float((CONFIG.get("position") or {}).get("total_capital", 1_000_000))
    os.makedirs("output", exist_ok=True)
    book, created = store.load_book(base, cash=cash0)
    br = PaperBroker(book=book)
    out = io.open("output/paper_step_%s.txt" % date, "w", encoding="utf-8")

    def w(s=""):
        out.write(str(s) + "\n")
        out.flush()

    w("# 纸面账户 %s（%s）" % (date, "新建" if created else "续跑"))
    held = list(book.lots.keys())
    if held:
        ensure_bars(held, date)
    prices, risk_pos, tr_rows = {}, [], []
    # ---- 1) 盯市 + 离场 ----
    for code in held:
        df = load_bars(code)
        row, prev = _bar(df, date) if df is not None and not df.empty else (None, None)
        if row is None or prev is None:
            w("  %s：无行情（停牌/缺数据）→ 跳过" % code)
            continue
        prices[code] = float(row["close"])
        avg = book.avg_cost(code)
        risk_pos.append({"code": code, "cost": avg, "price": prices[code],
                         "stop_pct": float((CONFIG.get("risk", {}).get("in_trade", {})
                                           .get("float_loss_stop", 0.10)))})
    eq = book.equity(prices)
    peak = max(eq, max([float(x.get("equity", eq)) for x in
                        (store.load_equity(base).to_dict("records") or [{"equity": eq}])]))
    day_ret = None
    hist = store.load_equity(base)
    if not hist.empty and "equity" in hist.columns:
        prev_eq = float(hist.sort_values("date")["equity"].iloc[-1])
        if prev_eq > 0:
            day_ret = eq / prev_eq - 1.0
    closed_pnls = [float(x.get("pnl") or 0.0) for x in (book.closed or [])]
    verdict = IT.evaluate(positions=risk_pos, equity=eq, peak_equity=peak,
                          day_return=day_ret, closed_pnls=closed_pnls, config=CONFIG)
    w("  权益 %.2f（现金 %.2f）｜持仓 %d 只｜日收益 %s"
      % (eq, book.cash, len(held), "N/A" if day_ret is None else "%.2f%%" % (100 * day_ret)))
    w("  风控：block_open=%s reduce=%s %s" % (verdict["block_open"], verdict["reduce"],
                                            "；".join(verdict["notes"]) or ""))
    for ex in verdict["exits"]:
        code = ex["code"]
        df = load_bars(code)
        row, prev = _bar(df, date) if df is not None and not df.empty else (None, None)
        if row is None or prev is None:
            continue
        r = br.sell(code, date, row, prev, reason=ex["rule"])
        w("  离场 %s：%s → %s" % (code, ex["reason"], "成交" if r.get("ok") else r.get("reason")))
        if r.get("ok"):
            tr_rows.append({"date": date, "code": code, "action": "sell",
                            "price": r["price"], "shares": r["shares"], "fee": r["fee"],
                            "pnl": r["pnl"], "reason": ex["rule"]})
    # ---- 2) 建仓（可选，默认关） ----
    if enter and not verdict["block_open"]:
        codes = []
        try:
            from src.data import compat as _compat
            hist_pool = _compat.load_pool_history_list("ths")
            for it in hist_pool:
                if str(it.get("date")) == date:
                    codes = [str(c).zfill(6) for c in (it.get("zt_codes") or [])]
                    break
        except Exception:  # noqa: BLE001
            codes = []
        if not codes:
            w("  建仓：无当日涨停池（先跑 run_pool_history.py）→ 跳过")
        else:
            ensure_bars(codes, date)
            bars = {c: load_bars(c) for c in codes}
            bars = {c: d for c, d in bars.items() if d is not None and not d.empty}
            ranked = joint_rank(bars, config=CONFIG, top_n=8)
            max_pos = int(book.max_positions)
            bought = 0
            for r in ranked:
                if book.n_positions() >= max_pos:
                    break
                code = r["code"]
                if code in book.lots:
                    continue
                df = bars.get(code)
                row, prev = _bar(df, date)
                if row is None or prev is None:
                    continue
                budget = eq * float((CONFIG.get("position") or {}).get("max_single_position", 0.30))
                res = br.buy(code, date, row, prev, target_value=min(budget, book.cash),
                             reason="joint_rank#%d" % r.get("rank", 0))
                if res.get("ok"):
                    bought += 1
                    tr_rows.append({"date": date, "code": code, "action": "buy",
                                    "price": res["price"], "shares": res["shares"],
                                    "fee": res["fee"], "pnl": 0.0,
                                    "reason": "joint_rank#%d" % r.get("rank", 0)})
                    w("  建仓 %s #%d（反向 %.0f｜回踩 %s）" % (
                        code, r.get("rank", 0), r["strong_used"], r["pullback"]))
                else:
                    w("  未成交 %s：%s" % (code, res.get("reason")))
            w("  建仓合计 %d 只（候选 %d 只，联合排序 Top8）" % (bought, len(ranked)))
    # ---- 3) 落盘 ----
    store.save_book(book, base)
    store.append_equity({"date": date, "cash": round(book.cash, 2),
                         "market_value": round(book.market_value(prices), 2),
                         "equity": round(eq, 2), "n_positions": book.n_positions()}, base)
    store.append_trades(tr_rows, base)
    w("  已保存：data/cache/paper/（state.json / equity.csv / trades.csv）")
    out.close()
    print("done -> output/paper_step_%s.txt" % date)


if __name__ == "__main__":
    main()
