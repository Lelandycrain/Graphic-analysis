# -*- coding: utf-8 -*-
"""纸面账户持久化：把 `PositionBook` 存成 JSON，权益曲线追加到 CSV。

目的：让「盘中风控 `in_trade.evaluate`」与「事后归因 `post_attribution`」
在**每日复盘里读真实状态**，而不是每次都从零开始（否则只能显示 N/A）。

文件布局（默认 `data/cache/paper/`）：
    state.json    现金 / 批次 lot / 已平仓记录 / 拒单记录
    equity.csv    date,cash,market_value,equity,n_positions
    trades.csv    逐笔成交（buy/sell 各一行，便于归因）

只用标准库 + pandas，不引入新依赖；写入采用「先写临时文件再替换」，避免中途崩溃毁账本。
"""
from __future__ import annotations

import io
import json
import os
from typing import Any, Dict, Optional

import pandas as pd

from src.paper.position_book import Lot, PositionBook

DEFAULT_DIR = os.path.join("data", "cache", "paper")


def _paths(base: Optional[str] = None) -> Dict[str, str]:
    d = base or DEFAULT_DIR
    return {"dir": d, "state": os.path.join(d, "state.json"),
            "equity": os.path.join(d, "equity.csv"),
            "trades": os.path.join(d, "trades.csv")}


def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def save_book(book: PositionBook, base: Optional[str] = None) -> str:
    """把账本写成 state.json，返回文件路径。"""
    p = _paths(base)
    lots = {c: [{"code": l.code, "shares": int(l.shares), "price": float(l.price),
                 "fee": float(l.fee), "date": str(pd.Timestamp(l.date).date()),
                 "reason": l.reason} for l in ls] for c, ls in book.lots.items()}
    payload = {
        "cash": float(book.cash),
        "max_positions": int(book.max_positions),
        "count_inventory": bool(book.count_inventory),
        "lots": lots,
        "closed": book.closed,
        "rejected": book.rejected[-200:],
        "updated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    _atomic_write(p["state"], json.dumps(payload, ensure_ascii=False, default=str, indent=1))
    return p["state"]


def load_book(base: Optional[str] = None,
              cash: Optional[float] = None) -> tuple:
    """读账本；不存在则按 `cash` 新建。返回 (PositionBook, 是否新建)。"""
    p = _paths(base)
    if not os.path.exists(p["state"]):
        return PositionBook(cash=float(cash or 1_000_000.0)), True
    with io.open(p["state"], encoding="utf-8") as f:
        d = json.load(f)
    book = PositionBook(max_positions=int(d.get("max_positions", 4)),
                        count_inventory=bool(d.get("count_inventory", True)),
                        cash=float(d.get("cash", 0.0)))
    for code, ls in (d.get("lots") or {}).items():
        book.lots[code] = [Lot(code=str(x["code"]), shares=int(x["shares"]),
                               price=float(x["price"]), fee=float(x["fee"]),
                               date=pd.Timestamp(x["date"]), reason=x.get("reason", ""))
                           for x in ls]
    book.closed = list(d.get("closed") or [])
    book.rejected = list(d.get("rejected") or [])
    return book, False


def append_equity(row: Dict[str, Any], base: Optional[str] = None) -> str:
    """追加一行权益（同日重复写入会覆盖该日）。"""
    p = _paths(base)
    os.makedirs(p["dir"], exist_ok=True)
    df_new = pd.DataFrame([row])
    df_new["date"] = df_new["date"].astype(str)
    if os.path.exists(p["equity"]):
        df = pd.read_csv(p["equity"])
        df["date"] = df["date"].astype(str)          # CSV 会把 20261124 读成 int → 统一成字符串
        df = df[df["date"] != str(row["date"])]
        df = pd.concat([df, df_new], ignore_index=True)
    else:
        df = df_new
    df = df.sort_values("date").reset_index(drop=True)
    _atomic_write(p["equity"], df.to_csv(index=False))
    return p["equity"]


def append_trades(rows, base: Optional[str] = None) -> Optional[str]:
    """追加成交明细（buy/sell 混合）。"""
    if not rows:
        return None
    p = _paths(base)
    os.makedirs(p["dir"], exist_ok=True)
    df_new = pd.DataFrame(list(rows))
    if os.path.exists(p["trades"]):
        df = pd.read_csv(p["trades"])
        df = pd.concat([df, df_new], ignore_index=True)
    else:
        df = df_new
    _atomic_write(p["trades"], df.to_csv(index=False))
    return p["trades"]


def load_equity(base: Optional[str] = None) -> pd.DataFrame:
    p = _paths(base)
    if not os.path.exists(p["equity"]):
        return pd.DataFrame()
    return pd.read_csv(p["equity"])


def load_trades(base: Optional[str] = None) -> pd.DataFrame:
    p = _paths(base)
    if not os.path.exists(p["trades"]):
        return pd.DataFrame()
    return pd.read_csv(p["trades"])


def load_closed(base: Optional[str] = None):
    """已平仓记录（供 `post_attribution.stop_loss_stats` 直接吃）。"""
    book, new = load_book(base)
    return [] if new else list(book.closed)
