"""短线（持股 1~5 天）A 股量化交易模型。

模块划分：
- src.data      数据层（akshare 为主，tushare 龙虎榜交叉校验）
- src.factors   因子层（技术面/情绪面/龙头/板块强度/排雷）
- src.strategy  策略层（情绪周期/选股/入场出场/仓位）
- src.backtest  回测层（T+1、涨跌停、手续费、滑点）
- src.output    输出层（每日信号、复盘、可视化）
"""

__version__ = "0.1.0"
