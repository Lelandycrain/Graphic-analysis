# 同花顺官方金融数据 API 接入说明（fuyao.aicubes.cn）

> 定位：**工程文档**（不是口径依据）。目标：用官方 API 替掉本项目里最脆弱的部分——抓网页（WAF/限流/口径漂移），
> 并补上我们一直缺的数据（炸板明细、连板天梯、集合竞价、热榜、异动原因）。
> 官方仓库：<https://github.com/Hithink-Tech-Org/Financial-API>（MIT）

## 一、它是什么

- **官方数据服务**（同花顺维护），Base URL：`https://fuyao.aicubes.cn`
- **鉴权**：HTTP Header `X-api-key: <API_KEY>`；Key 在 <https://fuyao.aicubes.cn/admin/> 申请
- **成功判断**：HTTP 200 **且** 响应体 `code == 0`（HTTP 200 不等于业务成功）
- **代码格式**：`thscode`（如 `600519.SH`、`000001.SZ`、`430047.BJ`）
- **接入形态**：REST / Python SDK / CLI / MCP / DuckDB 本地库（`marketdb`）
- **没有交易下单接口**：它是数据服务，不提供委托/成交（见第六节）

## 二、能力对照：能替掉我们哪些抓取

| 我们的需求 | 现实现 | 官方 API | 价值 |
|---|---|---|---|
| 涨停池（连板/封单/首封/原因） | THS 网页接口抓取 | `GET /api/a-share/special-data/limit-up-pool` | ✅ 更稳，字段一致 |
| **炸板池明细** | **只能拿家数**（东财拿明细） | `GET .../limit-break-pool`（开板次数/换手/成交额） | ⭐ 补上长期缺口 |
| 跌停池 | 东财 | `GET .../limit-down-pool` | ✅ 统一源 |
| **连板天梯（30 日×6 板位）** | 无 | `GET .../limit-up-ladder` | ⭐ 新能力 |
| 龙虎榜（含历史） | THS 页面（仅当日） | `GET .../dragon-tiger-list` | ⭐ 历史可查 |
| **热股/人气榜** | 无（接口不可用） | `GET .../hot-stock-list[/history]` | ⭐ 补 A10 |
| 集合竞价 | 无 | `GET /api/a-share/auction/snapshot` | ⭐ X2/X6 可用 |
| 个股异动原因 | 无 | `GET .../anomaly-analysis-stock` | ⭐ 催化归因 |
| 日 K（前/后/不复权） | 腾讯/新浪/baostock 拼 | `GET /api/a-share/prices/historical`（单只）/ `historical-batch`（≤10 只） | ✅ 单一源 |
| **全市场日 K 10 年** | 自建 pkl（易缺、易错） | **Market Dumps Parquet**（`daily-k` / `daily-k-10d` / `adjustment-factors`） | ⭐⭐ 根治数据覆盖问题 |
| 财报 / 财务指标 / 估值 | 新浪 / 腾讯 / F10 | `financials/indicators`、`valuations/snapshot` | ✅ C1/C3 更权威 |
| 概念/行业目录与成分 | **5657 只逐股反查**（慢、易封） | `catalog/ths-index-list` + `constituents/ths-stock-list` | ⭐⭐ 彻底替代反查 |
| 新股/基金/期货期权/资讯 | 部分 | 有对应域 | 按需 |

**仍拿不到（公开接入范围外）**：分钟 K、tick、Level-2、**资金流向**、高频动向、筹码形态、成交额预测 ——
这些在 README 里标为「端内专用」，API Key **不授予**该权限（需要同花顺 AI 客户端）。

> 对我们的影响：`I6/资金面` 里的「板块/概念资金流」仍得靠抓取或客户端；`X2` 的分时/五档仍不可用。

## 三、本项目怎么接（已完成的骨架）

新增客户端：`src/data/hithink.py`（**只取数、不改变现有 pipeline**）

```python
from src.data import hithink as H
H.enabled()                      # 是否配置了 Key
H.snapshot(["600519", "000001"])           # 行情快照
H.limit_up_pool("20261127")                # 涨停池（连板/封单/首封/原因）
H.limit_break_pool("20261127")             # 炸板池（含开板次数）
H.limit_up_ladder()                        # 连板天梯
H.dragon_tiger("20261127")                 # 龙虎榜（历史）
H.hot_stock_list()                         # 热股榜
H.history("600519", "20260101", "20261129")# 日 K（forward 默认）
H.index_list(); H.index_constituents("<index_code>")   # 板块目录/成分
H.dump_url("daily-k")                      # 全市场 Parquet 签名 URL（5 分钟有效）
```

统一错误：`HithinkUnavailable`（无 Key）/ `HithinkError(code, message, request_id)`（业务错误）。

探针脚本：`py run_hithink_probe.py 20261127` → 写 `output/hithink_probe.txt`
（逐项打印 OK/ERR 与返回字段名；**不打印 Key、不打印预签名 URL**）。

## 四、迁移顺序（按“收益/风险”排，逐批切换）

| 批次 | 内容 | 为什么先做 | 验收 |
|---|---|---|---|
| **B1** | 涨停池 / 炸板池 / 跌停池 / 连板天梯 | 直接替代抓取，且补上炸板明细 | 同一日与现有抓取结果**对账**：涨停家数、连板分布一致；炸板家数为新数据 |
| **B2** | 全市场日 K（Market Dumps）+ 复权因子 | 解决“缓存缺口/除权跳变/覆盖率”三座大山 | `daily-k-10d` 增量入库后，随机 20 只与现有 pkl 收盘价差 <0.01；复权后前复权序列连续 |
| **B3** | 概念/行业目录 + 成分 | **替代 5657 只逐股反查**，从 1 小时降到秒级 | 机器人/华为/AIDC 等 5 个概念成分与现有 `ths_stock_concepts.json` 交集 ≥95% |
| **B4** | 龙虎榜 / 热股榜 / 估值 / 财务 / 集合竞价 / 异动原因 | 补 A10、C1、C3、X2 的空缺 | 字段归一后写入 `data/cache/`，报告台账新增 `hithink` 源 |

**切换方式（关键设计）**：`src/data/source_priority.py` 的 `FIELDS` 增加 `"hithink"` 作为**最高优先级**，
顺序变为 `hithink > ths(抓取) > em > sina/tencent > baostock`；每个取数点先试 `H.xxx()`，
抛 `HithinkUnavailable/HithinkError` 时**自动回退**抓取并写告警（与现有台账机制一致，违规仍退出码 2）。
> 未验证前**不改优先级**：现在 `hithink.py` 只是可选客户端，不影响任何现有报告。

## 五、本地研究（可选，但强烈建议）

官方提供 **Parquet 全市场 dump** + `marketdb`（DuckDB）：

```
GET /api/dump/market-dumps/daily-k/download-url        # 10 年全市场（~945 万行，未复权）
GET /api/dump/market-dumps/daily-k-10d/download-url    # 近 10 交易日增量
GET /api/dump/market-dumps/adjustment-factors/download-url  # 复权事件
```

做法：签名 → 下载 Parquet → `duckdb` 建库 → 用 `marketdb auto-sync` 日常增量。
这比自己维护 `data/cache/bulk_hist/*.pkl` 稳得多，也天然带 `turnover`（成交额），可直接支撑 I6/X5。

## 六、“交易”边界（必须说清）

| 能力 | 是否支持 |
|---|---|
| 行情/财报/特色数据 | ✅ |
| **委托下单、撤单、查持仓** | ❌ **不提供**（README 只有数据域） |

因此量化链路是：**信号（本项目）→ 人工/券商终端执行**，两种落地方式：

1. **半自动**：`signal_report` / `run_review` 生成「明日候选 + 买点 + 仓位 + 止损」，人工下单（当前做法）；
2. **自动化（需要另接券商）**：本项目输出结构化 `orders.csv`（代码/方向/价格/数量/有效期），
   再由券商官方量化接口（如 QMT/PTrade/券商 OpenAPI，需开户权限）执行；
   **不要**用非官方破解接口下单。

## 七、Key 与合规

- Key **只放环境变量** `HITHINK_FINANCE_API_KEY`（或用户级 `hithink-finance/credentials.env`），
  **不写代码、不写日志、不进 Git**；探针输出已做脱敏。
- 预签名 URL 有效期 ~5 分钟，**不落盘、不打印**。
- 频率：按文档 `4001` 为限流 → 指数退避，最多 3 次；全市场数据走 dump，**不要逐只拉 10 年**。
- 结论引用需注明数据时间、复权口径、报告期，并标注“非投资建议”。

## 八、下一步（需要你提供什么）

1. 到 <https://fuyao.aicubes.cn/admin/> 生成 API Key；
2. 本机设置（不写入仓库）：
   ```powershell
   $env:HITHINK_FINANCE_API_KEY="<你的Key>"
   py run_hithink_probe.py 20261127
   ```
3. 把 `output/hithink_probe.txt` 的「通过 N/M」与 ERRs 发我（**不要发 Key**）；
4. 我据结果做 **B1**（涨停/炸板/跌停/连板天梯接入 + 对账），再依次 B2→B4。
