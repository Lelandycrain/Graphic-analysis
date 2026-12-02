# tests/ —— 单元测试（pytest 兼容，也可单独 `py tests/test_x.py`）

99 个测试文件，覆盖「口径 / 因子 / 风控 / 数据合约 / 前端功能清单」。

## 怎么跑

```bash
py -m pytest tests -q                              # 全量（部分要本地缓存/联网，可能很慢）
py -m pytest tests/test_strong_score.py -q         # 单个文件
py tests/test_portfolio.py                         # 单文件直跑（自带 __main__）
```

> 全量里有若干**联网/读缓存**的用例（抓取、接口探针），在本机可能长时间阻塞；
> CI 只跑**纯逻辑子集**（见 `../.github/workflows/build.yml`）。

## 分类速查

| 类别 | 代表文件 |
|---|---|
| 核心口径 | `test_core.py`（板块映射/偏离值/仓位）、`test_risk_deviation.py`、`test_severe_abnormal.py` |
| 因子与强度 | `test_strong_score.py`、`test_sector_scores.py`、`test_concept_heat.py`、`test_chain_heat.py` |
| 交易规则 | `test_trading_rules.py`、`test_entry_rules.py`、`test_exit_rules.py` |
| 风控 / 归因 | `test_in_trade.py`、`test_post_attribution.py`、`test_risk_events.py`、`test_risk_monitor.py`、`test_evaluate_risk_st.py`（ST 名单接入） |
| 纸面账户 | `test_position_book.py`、`test_paper_broker.py`、`test_paper_store.py` |
| 回测 / 指标 | `test_portfolio.py`、`test_metrics_extra.py`、`test_liquidity.py`、`test_cost_model.py` |
| 信号 | `test_signal_combiner.py`、`test_joint_rank.py` |
| 数据合约（离线锁参数名） | `test_hithink_contract.py`（含 ipo/营业部）、`test_ths_pool_official.py`、`test_source_priority.py`、`test_name_cache.py` |
| 前端 / 功能清单 | `test_web_features.py` |

## 约定

- 新功能**先写测试**；纯函数优先，不依赖网络；
- 需要数据时用最小构造的 DataFrame（不要读 `data/cache`）；
- 断言要能说明**口径**（例如 `dev10` 用区间相减而非逐日累加）。
