---
name: graphic-analysis-calibers
description: 本项目（Graphic analysis，A 股短线量化复盘）的「口径手册 + 路由」。当需要确认任何口径时使用——某数据项该用哪个数据源、偏离值/异常波动/严重异动怎么算、涨跌停与 T+1/申报/价格笼子等交易规则、某阈值或参数取值在哪、某功能对应哪个脚本与产物、命名与撞名怎么区分、成本与容量怎么算。只做定位与索引（指针 + 一句结论），不新增定义；权威出处永远是 docs/官方依据/、config/config.yaml、docs/A股短线交易知识问答.md 与源码。
---

# 本项目口径手册（路由层，不是第二真相源）

## 何时用

- 回答「这个数/这条规则/这个数据源是什么口径」之前
- 改脚本、改配置、改文档，需要先确认「谁是权威」
- 复盘报告里出现 `N/A`、`降级`、`excluded`、`ambiguous` 之类字样，需要解释依据
- 把某个功能的规则讲给他人/写进报告，需要带出处

## 30 秒规则

1. 先查 `references/caliber-index.md` 的口径路由表。
2. 数字只信三处：`docs/官方依据/`（合规）、`config/config.yaml`（参数）、`docs/A股短线交易知识问答.md`（编号/规则表述）。
3. 结论必须带出处：`见 12.2`、`config: risk.severe_deviation_10d`、`官方依据 §2.1`、`src/factors/risk_filter.py:check_severe_deviation`。
4. 查不到 → 说明「未登记」，不要凭印象补一个数字。

## 口径优先级（冲突时以谁为准）

```
docs/官方依据/原文/            ← 合规判据（异常波动/偏离值/基准指数/涨跌幅）
config/config.yaml             ← 所有阈值与参数（唯一来源）
docs/A股短线交易知识问答.md     ← 编号/规则/口径表述（§0.4 阈值表、§0.5 参数表）
26 篇《因素专项_*》             ← 每层细节与实证（与本文冲突时以主文档 + config 为准）
2.md                           ← 历史档案，只读（旧编号 S1~S5 = 现 PL0~PL5）
```

两个「唯一出处」例外：

- **数据源**：`src/data/source_priority.py`（`FIELDS` + `record()/verify()`）；主文档 §0.5 只是复述。
- **功能清单**：`docs/功能清单.md` 自动生成，唯一来源 `src/web/features.py`（`py scripts/gen_web_features.py`），**禁止手改**。

## 分类路由

| 你问的是 | 去看 |
|---|---|
| 数据用哪个源、能不能降级、为什么降级 | `references/data-source.md` |
| 偏离值 / 异常波动 / 严重异动 / 预警区 / 红线 | `references/deviation.md` |
| 涨跌停、T+1、申报数量、价格笼子、费用、止损持有仓位、禁用清单 | `references/trading-rules.md` |
| 34 项功能各自的口径、命令、产物 | `references/features-calibers.md` |
| 问财 28 项数据能力的覆盖矩阵（含数据源可用性） | `references/capability-matrix.md` |
| 以上都先过一遍的总表 | `references/caliber-index.md` |

## 五条铁律（写报告/改代码前必读）

1. **禁止复制数字**：同一参数只允许一个带标记的定义；别处引用写「数值 + 见 X.Y / config: 段名」，不再重复打标记（§0.4 规则 2）。
2. **标记只出现一次**：`[硬约束]` / `[实测校准]` / `[需回测校准]` / `[可调参数]` 的权威定义在主文档或 config；本 skill 与报告里只写「见 …」。
3. **撞名必须带命名空间**（§0.5）：
   `position.max_loss_per_trade`（0.02，组合兜底）≠ `risk_budget.max_risk_per_trade`（0.01，单笔风险）；
   `position.stop_loss_pct`（0.05，组合兜底）≠ `exit_plan.MEASURED.stop_pct`（打板 3% / 低吸 5%）；
   `config: credit.max_hold_days`（M2 信用事件的持有期）≠ `exit_plan.max_hold_days`（打板 3 日）。
4. **快照不算参数**：`pe_history.csv`、`pool_history_ths.json`、`fin_metrics.json` 只存观测值；它们的窗口/门槛才属于参数（在 config）。
5. **数据集字段先登记**：新增取数必须先加进 `source_priority.FIELDS`，否则 `record()` 直接 `KeyError`——这是刻意设计的硬闸门。

## 常见误判（报告里最容易被抓的）

| 错误 | 正确 |
|---|---|
| 用「个股涨幅」代替「偏离值」 | 偏离值 = 个股区间涨幅 − 基准指数区间涨幅（见 12.2） |
| 用 `daily`（逐日差值累加）做合规判断 | 默认 `interval`（区间相减、含复利）；`daily` 只作研究对照 |
| 把 `high_days`（"4天3板"）尾数当连板 | 连板 = 从 T 起逐交易日在涨停池的天数（`pool_temp.recompute_lianban`） |
| 把 `limit-up-statistics` 与 `pool` 混成一条序列 | 两者口径不同（pool 含北交所/ST），不可混用 |
| 换手率缺失写成 `0` 或 `-1.0` | 缺失记 `—` / `None`，不编造 |
| 用 RS 排名选方向 | 横截面无效（p=0.970），只作结构观察 |
| 用全局 `~/.claude/skills` 放项目 skill | Cline 全局只读 `~/.cline/skills` 与 `~/.agents/skills` |

## 改完自检

```powershell
py .agents/skills/graphic-analysis-calibers/scripts/check_pointers.py   # 本 skill 引用是否可解析
py scripts/check_doc_conventions.py      # 文档约定（第 0 章口径）
py scripts/gen_web_features.py --check   # 功能清单未漂移
py scripts/check_staged_paths.py --all   # 没有临时/运行态文件
```
