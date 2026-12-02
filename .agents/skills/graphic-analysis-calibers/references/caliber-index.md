# 口径路由总表

> 定位：**索引**。本表只回答「这个问题归谁管、去哪读、一句话结论是什么」。数字的权威定义不在这里。
> 约定：`见 X.Y` = `docs/A股短线交易知识问答.md` 第 X.Y 节；`config:` = `config/config.yaml` 的键路径。

## 1. 十四类口径

| # | 口径类别 | 权威出处 | 代码落点 | 一句话结论 |
|---|---|---|---|---|
| 1 | 数据源优先级 | `src/data/source_priority.py`（唯一） | `FIELDS` / `record()` / `violations()` | THS ＞ EM ＞ 新浪/腾讯/baostock；非首选必须写理由 |
| 2 | 偏离值公式 | `docs/官方依据/README.md` §2.1 | `risk_filter.compute_window_deviation` | 区间涨跌幅相减、含复利；默认 `interval` |
| 3 | 异常/严重异动阈值 | 官方依据 §2.2~2.3、§三 | `risk_filter.severe_thresholds / abnormal_counts` | 10 日 +100% / 30 日 +200%（北交所 +150% / +300%） |
| 4 | 预警区与红线 | 见 12.3 | `classify_deviation_level`、`run_red_line_check.py` | 只按 10/30 日占阈值比例分档，3 日不参与 |
| 5 | 涨跌停与无涨跌幅 | 官方依据 §2.7、二之八 | `utils.get_limit_pct` | 10/20/30%；ST 与主板同为 10%（2025 版 5% 已废） |
| 6 | T+1 / 申报 / 价格笼子 | 官方依据 二之七 | `trading_rules.py` | 整手 100（科创 200 起、北交所 1 股递增）；笼子 102/98、北 105/95 |
| 7 | 成本与容量 | 见 1.7 X5/X6、`交易执行清单` §6 | `research/cost_model.py`、`tradability.capacity` | 往返名义 0.102% / 温和 0.302%；参与率 1% |
| 8 | 买点与可成交 | 见 9.3、X6 | `tradability.max_entry_premium` | 打板最大入场溢价 2.27%（毛 2.37% − 成本 0.102%） |
| 9 | 止损/持有/止盈 | 见 1.5.2 S5、X3 | `strategy/exit_plan.py: MEASURED` | 打板 −3% / 3 日；低吸 −5% / 5 日；不设固定止盈 |
| 10 | 仓位与风险预算 | 见 14.1、X4 | `config: position` / `risk_budget` | 单票 ≤30%、单笔风险 ≤1%、同时 ≤4 只 |
| 11 | 盘中/持仓风控 | 见 14.4、任务映射表 §6 | `src/risk/in_trade.py` | 浮亏 −10% 离场、单日 −20% 停机、连亏 3 笔停 1 日 |
| 12 | 情绪温度 T/ΔT | 见 7 章、§16.6 | `src/factors/pool_temp.py: temperature` | 60 日滚动分位；权重 25/20/20/15/10/10 |
| 13 | 连板/最高板 | `docs/复盘脚本说明.md` 四·附 | `pool_temp.recompute_lianban` | 逐日连续计数；禁用 `high_days` 尾数 |
| 14 | 命名/编号/撞名 | 见 §0.3 | 附录 A/E | 同名不同义必须带命名空间 |

## 2. 按「文件类型」找口径

| 文件 | 里面有什么 | 不要拿它当 |
|---|---|---|
| `docs/官方依据/README.md` | 三所规则原文条号 + 判据对照 + 已实现/未实现 | ❌ 参数表（参数在 config） |
| `docs/A股短线交易知识问答.md` §0 | 文档分工、阈值登记表 ⑤、参数登记表 ⑥、撞名表 | ❌ 唯一完整修订史（那在 `修订记录.md`） |
| `config/config.yaml` | 全部阈值与参数（含注释里的实测依据） | ❌ 规则解释（解释在主文档） |
| `src/data/source_priority.py` | 字段级数据源 prefer/allow/need_reason | ❌ 报告台账（台账是运行期 `ledger()`） |
| `docs/交易执行清单.md` | 一页版可执行数字（已精简，带依据列） | ❌ 新增数字的入口 |
| `docs/功能清单.md` | 34 项功能 + 入口 + 命令（自动生成） | ❌ 手改对象 |
| `docs/复盘脚本说明.md` | 数据流、每步产物、连板/官方池口径 | ❌ 阈值依据 |
| `docs/产物说明.md` | `output/` 前缀约定、生命周期 | ❌ 目录规范（结论是不建子目录） |
| `docs/任务模块映射表.md` | 65 项任务 ↔ 模块 ↔ 状态 | ❌ 交易规则 |

## 3. 一句话判定链（排雷）

```
check_severe_deviation(code, bars, index)
  ├─ is_price_limited() 为 False → level="excluded"（无涨跌幅限制，不纳入）
  ├─ dev3/10/30 = compute_window_deviation(method=interval)
  ├─ abnormal_counts(board) → 10 日内同向次数 ≥ N → 亦构成严重异动
  ├─ classify_deviation_level(dev10, dev30) → GREEN/YELLOW/ORANGE/RED
  └─ triggered / block_open → 报告「禁开仓/禁隔夜」
```

## 4. 报告里几个固定字样的含义

| 字样 | 含义 | 出处 |
|---|---|---|
| `降级（已注明理由）` | 非首选数据源，且已登记 reason | `source_priority.format_ledger` |
| `违规（§0.5 ⑦-1）` | 非首选且无理由 / 源不在 allow | `source_priority.violations` |
| `excluded` | 无涨跌幅限制，不计算偏离 | 官方依据 §2.5 |
| `N/A` | 该口径下确实取不到（不是 0） | 复盘脚本说明 |
| `—` | 数值缺失（如换手率官方池不给） | v7.12 审计 P5 |
| `[双方]/[仅官方]/[仅我们]` | 官方监控名单 vs 自算偏离的并集对照 | 复盘脚本说明 四·附二 |
