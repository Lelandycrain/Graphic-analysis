"""1.6.4 账户隔离：底仓（长线）/ 波段（中线）/ 情绪（短线）三个账户。

[为什么要有代码]
    1.6.4 的第 3 条是"禁止割长线做短线"，此前只写在文档里、没有代码落点。
    散户爆仓的主因不是选错股，而是**短线亏损用长线仓位救**（把浮亏变永久损失）。
    本模块把这条纪律做成可执行对象：资金一次性划到三个账户，
    **跨账户调拨默认一律拒绝**（`allow_transfer=False`），每笔下单只能动自己账户的余额。

[口径]
    资金划分见 `config.yaml: accounts.split`（默认 0.60 / 0.30 / 0.10，对应 1.6.6 示例的 60/30/10 万）
    每个账户独立核算，`snapshot()` 给出各自余额与总占用率（供日报与复盘）
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional

from src.config import CONFIG

logger = logging.getLogger(__name__)

BUCKETS = ("core", "swing", "emotion")

NAMES: Dict[str, str] = {
    "core": "底仓账户（长线 ≥12M）",
    "swing": "波段账户（中线 1~6M）",
    "emotion": "情绪账户（短线 1~5D）",
}

DEFAULT_SPLIT: Dict[str, float] = {"core": 0.60, "swing": 0.30, "emotion": 0.10}


class AccountBook:
    """三账户账本：只允许账户内交易，跨账户调拨默认禁止。"""

    def __init__(self, total_capital: float,
                 split: Optional[Mapping[str, float]] = None,
                 allow_transfer: Optional[bool] = None,
                 config: Optional[Mapping[str, Any]] = None) -> None:
        cfg = dict(((config or CONFIG).get("accounts") or {}))
        sp = dict(split or cfg.get("split") or DEFAULT_SPLIT)
        self.total_capital = float(total_capital)
        self.split = {k: float(sp.get(k, 0.0)) for k in BUCKETS}
        self.allow_transfer = bool(cfg.get("allow_transfer", False) if allow_transfer is None
                                   else allow_transfer)
        self.balances: Dict[str, float] = {
            k: round(self.total_capital * self.split[k], 2) for k in BUCKETS}

    # ---------------------------------------------------------------- 基础
    def value(self, bucket: str) -> float:
        """某账户当前可用资金。"""
        return float(self.balances.get(bucket, 0.0))

    def total(self) -> float:
        return round(sum(self.balances.values()), 2)

    def split_sum(self) -> float:
        return round(sum(self.split.values()), 6)

    def check(self) -> Dict[str, Any]:
        """自检：权重和为 1、余额非负（现金合计会随成交减少，故不校验等于总资金）。"""
        problems = []
        if abs(self.split_sum() - 1.0) > 1e-6:
            problems.append(f"split 合计 {self.split_sum():.4f} ≠ 1")
        neg = [k for k, v in self.balances.items() if v < -1e-6]
        if neg:
            problems.append("负余额：" + ",".join(neg))
        return {"ok": not problems, "problems": problems,
                "split_sum": self.split_sum(), "cash_total": self.total()}


    # ---------------------------------------------------------------- 交易
    def can_trade(self, bucket: str, amount: float) -> Dict[str, Any]:
        """该账户能否动用 amount（只能动自己账户的钱）。"""
        b = str(bucket)
        if b not in BUCKETS:
            return {"allow": False, "balance": 0.0, "reason": f"未知账户 {bucket}"}
        bal = self.value(b)
        amt = float(amount)
        if amt <= 0:
            return {"allow": False, "balance": bal, "reason": "金额必须 > 0"}
        if amt > bal + 1e-6:
            return {"allow": False, "balance": bal,
                    "reason": f"{NAMES[b]}余额 {bal:.0f} < 需要的 {amt:.0f}（禁止跨账户补钱）"}
        return {"allow": True, "balance": bal, "reason": "ok"}

    def apply_fill(self, bucket: str, amount: float) -> Dict[str, Any]:
        """成交扣款（买入）。"""
        chk = self.can_trade(bucket, amount)
        if not chk["allow"]:
            return chk
        self.balances[str(bucket)] = round(self.value(bucket) - float(amount), 2)
        return {"allow": True, "balance": self.value(bucket), "reason": "已扣款"}

    def release(self, bucket: str, amount: float) -> Dict[str, Any]:
        """卖出回款（只能回自己的账户）。"""
        if str(bucket) not in BUCKETS:
            return {"allow": False, "balance": 0.0, "reason": f"未知账户 {bucket}"}
        self.balances[str(bucket)] = round(self.value(bucket) + float(amount), 2)
        return {"allow": True, "balance": self.value(bucket), "reason": "已回款"}

    # ---------------------------------------------------------------- 调拨
    def transfer(self, src: str, dst: str, amount: float) -> Dict[str, Any]:
        """跨账户调拨：**默认一律拒绝**（这是 1.6.4 第 3 条的硬规则）。"""
        if not self.allow_transfer:
            return {"allow": False,
                    "reason": "跨账户调拨被禁止（1.6.4 账户隔离）：短线亏损不得用长线仓位救",
                    "src": src, "dst": dst, "amount": float(amount)}
        chk = self.can_trade(src, amount)
        if not chk["allow"]:
            return chk
        self.balances[str(src)] = round(self.value(src) - float(amount), 2)
        self.balances[str(dst)] = round(self.value(dst) + float(amount), 2)
        return {"allow": True, "reason": "已调拨（allow_transfer=true，需人工复核）",
                "src": src, "dst": dst, "amount": float(amount)}

    # ---------------------------------------------------------------- 报表
    def snapshot(self) -> Dict[str, Any]:
        out = {"total_capital": self.total_capital, "total": self.total(),
               "allow_transfer": self.allow_transfer, "accounts": {}}
        for k in BUCKETS:
            bal = self.value(k)
            base = self.total_capital * self.split[k]
            out["accounts"][k] = {
                "name": NAMES[k],
                "balance": bal,
                "init": round(base, 2),
                "used_ratio": round(1.0 - bal / base, 4) if base > 0 else None,
            }
        return out

    def format_line(self) -> str:
        parts = [f"{k} {self.value(k):.0f}" for k in BUCKETS]
        return ("1.6.4: " + " ｜ ".join(parts)
                + f" ｜ 合计 {self.total():.0f}/{self.total_capital:.0f}"
                + ("（允许调拨）" if self.allow_transfer else "（禁止调拨）"))


def check_transfer(book: AccountBook, src: str, dst: str, amount: float) -> Dict[str, Any]:
    """只检查不执行的调拨审计（供下单前预检，不改动账本）。"""
    probe = AccountBook(book.total_capital, split=book.split,
                        allow_transfer=book.allow_transfer)
    probe.balances = dict(book.balances)
    return probe.transfer(src, dst, amount)
