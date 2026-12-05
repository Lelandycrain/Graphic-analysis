# src/ —— 库代码（只被 import，不直接运行）

按「数据 → 因子 → 策略 → 回测/研究 → 风控 → 信号 → 纸面 → 输出 → 手机端」分层。
所有可执行脚本都在 `scripts/`，这里只放**可复用逻辑**，便于单测与复用。

| 目录 | 职责 | 入口示例 |
|---|---|---|
| `data/` | 数据源与清洗 + **MySQL 数据层**（库优先；取不到按 `source_priority` 降级） | `fetcher.py`、`review_bars.py`、`ths_pool*.py`、`hithink/`（包，113函数/116端点）、`cleaner.py`；**库层**：`db.py`（连接）、`repo.py`（`get_data` 库优先+状态机）、`store.py`（`upsert_df`）、`dispatch.py`（降级门面）、`bootstrap.py`（启动补齐）、`compat.py`（报告兼容）、`ondemand.py`（按需表）、`schema.sql`（46表） |
| `factors/` | 因子与规则（M/I/C/X 四层）：情绪温度、板块强度、龙头、排雷、偏离值、首板分档、产业链、概念热度、强势分 | `sentiment.py`、`risk_filter.py`、`status.py`、`chain_heat.py`、`strong_score.py` |
| `strategy/` | 交易规则与策略：出入场、仓位、账户隔离、交易制度校验（涨跌停/整手/价格笼子） | `trading_rules.py`、`exit_plan.py`、`portfolio.py`、`accounts.py` |
| `backtest/` | 回测引擎与指标（T+1、涨跌停、费用、滑点、开板回封） | `engine.py`、`metrics.py`、`walkforward.py` |
| `research/` | 研究工具：成本模型、流动性/容量、因子 IC | `cost_model.py`、`liquidity.py`、`factor_ic.py` |
| `risk/` | 盘中风控 + 事后归因 | `in_trade.py`、`post_attribution.py` |
| `signal/` | 信号合成与联合排序 | `combiner.py`、`joint_rank.py` |
| `paper/` | 纸面账户：持仓账本、撮合、持久化 | `position_book.py`、`paper_broker.py`、`store.py` |
| `output/` | 日报/报告输出 | `signal_report.py` |
| `web/` | 手机端后端任务层 + 功能清单 | `tasks.py`、`features.py` |

## 约定

- **不在这里写 `if __name__ == "__main__"` 的业务入口**（放 `scripts/`）；
- 纯函数优先（数据进 → 结果出），便于 `tests/` 直接覆盖；
- 阈值一律读 `config/config.yaml`（经 `src/config.py` 的 `CONFIG`），**不要在代码里写死**；
  只存在于代码的默认值需在文档 §0.5 登记。

## 相关文档

- 模块 ↔ 文档 ↔ 任务对照：[../docs/任务模块映射表.md](../docs/任务模块映射表.md)
- 口径与阈值：[../docs/A股短线交易知识问答.md](../docs/A股短线交易知识问答.md)
