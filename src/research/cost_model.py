"""F7 成本模型：把"确定的负 alpha"算到分。

三个来源：
1. 费率（佣金双边 + 印花税单边 + 滑点双边）
2. 最低佣金（5 元）——小单的非线性成本
3. 冲击成本（下单额 / 当日成交额）
"""

from __future__ import annotations

DEFAULT_COMMISSION = 0.00025   # 单边万 2.5
DEFAULT_STAMP = 0.0005         # 卖出千 0.5
DEFAULT_SLIPPAGE = 0.001       # 单边千 1
DEFAULT_MIN_FEE = 5.0          # 券商最低佣金（元）


def roundtrip_cost(commission_rate: float = DEFAULT_COMMISSION,
                   stamp_duty: float = DEFAULT_STAMP,
                   slippage: float = DEFAULT_SLIPPAGE) -> float:
    """往返费率（不含最低佣金与冲击成本）。默认 = 0.30%。"""
    return 2.0 * float(commission_rate) + float(stamp_duty) + 2.0 * float(slippage)


def effective_commission(order_value: float,
                         commission_rate: float = DEFAULT_COMMISSION,
                         min_fee: float = DEFAULT_MIN_FEE) -> float:
    """单边佣金（元），不低于最低佣金。"""
    if order_value <= 0:
        return 0.0
    return max(float(order_value) * float(commission_rate), float(min_fee))


def roundtrip_cost_with_min(order_value: float,
                            commission_rate: float = DEFAULT_COMMISSION,
                            stamp_duty: float = DEFAULT_STAMP,
                            slippage: float = DEFAULT_SLIPPAGE,
                            min_fee: float = DEFAULT_MIN_FEE) -> float:
    """往返成本占下单金额的比例（含最低佣金）。

    例：1 万元 → 约 0.35%；10 万元 → 约 0.30%。
    """
    order_value = float(order_value)
    if order_value <= 0:
        return 0.0
    fees = (2.0 * effective_commission(order_value, commission_rate, min_fee)
            + float(stamp_duty) * order_value
            + 2.0 * float(slippage) * order_value)
    return fees / order_value


def impact_bp(order_value: float, daily_amount: float,
              coef: float = 10.0, exponent: float = 0.5) -> float:
    """冲击成本（基点）：coef × (下单额/成交额)^exponent。

    经验：占比 0.25% → 0.5bp；1% → 1bp；4% → 2bp（偏保守，A 股小单可忽略）。
    """
    if order_value <= 0 or daily_amount <= 0:
        return 0.0
    ratio = float(order_value) / float(daily_amount)
    return float(coef) * (ratio ** float(exponent))


def impact_fraction(order_value: float, daily_amount: float,
                    coef: float = 10.0, exponent: float = 0.5) -> float:
    return impact_bp(order_value, daily_amount, coef, exponent) / 1e4


def total_cost(order_value: float, daily_amount: float = 0.0,
               commission_rate: float = DEFAULT_COMMISSION,
               stamp_duty: float = DEFAULT_STAMP,
               slippage: float = DEFAULT_SLIPPAGE,
               min_fee: float = DEFAULT_MIN_FEE,
               coef: float = 10.0) -> float:
    """往返总成本（比例）：费率 + 最低佣金 + 冲击。"""
    base = roundtrip_cost_with_min(order_value, commission_rate, stamp_duty,
                                   slippage, min_fee)
    return base + impact_fraction(order_value, daily_amount, coef)


def cost_share(gross_return: float, cost_fraction: float) -> float:
    """成本吃掉毛收益的比例（>1 表示必然亏损）。"""
    gross = float(gross_return)
    if gross <= 0:
        return 1.0
    return float(cost_fraction) / gross


def net_return(gross_return: float, cost_fraction: float) -> float:
    return float(gross_return) - float(cost_fraction)


def annual_friction_rate(n_trades_per_year: float, position_frac: float,
                         cost_fraction: float) -> float:
    """年摩擦率（占权益）：N × 平均仓位 × 单笔往返成本。"""
    return float(n_trades_per_year) * float(position_frac) * float(cost_fraction)


def turnover_multiple(traded_value: float, equity: float) -> float:
    """换手倍数：累计成交额 / 平均权益。"""
    if equity <= 0:
        return 0.0
    return float(traded_value) / float(equity)


def max_yearly_trades(gross_per_trade: float, cost_fraction: float,
                      position_frac: float, budget_share: float = 0.3) -> float:
    """在"年摩擦 ≤ budget_share × 年毛收益"约束下，每年最多做多少笔。

    N×w×c ≤ budget_share × N×w×g  →  c ≤ budget_share×g，与 N 无关；
    因此该预算约束真正限制的是**单笔毛收益下限**，此处返回可行/不可行。
    """
    gross = float(gross_per_trade) * float(position_frac)
    cost = float(cost_fraction) * float(position_frac)
    if cost <= 0:
        return float("inf")
    return float(budget_share) * gross / cost
