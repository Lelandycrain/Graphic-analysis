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

**仍拿不到（官方明确「端内专用 / 未开放外部接入」，`code=2003`）**：
- **资金流向**（`/api/a-share/capital-flow/*`）
- **高频动向**（`/api/a-share/high-frequency/*`）
- **筹码形态**、**成交额预测**、**指数主力资金分时**
- **资讯事件库**（`/api/news/events/search`）
- 分钟 K、tick、Level-2、港股/美股行情、宏观数据、新闻公告与研报原文、基金申赎交易

> 对我们的影响：`I6/资金面` 的「板块/概念资金流」仍得靠抓取或客户端；`X2` 的分时/五档仍不可用。
> 但这些能力**在同花顺 AI 客户端里可用**（<https://lumi.10jqka.com.cn/?channel=Hithink-API>）。

## 三、本项目怎么接（已完成的骨架）

新增客户端：`src/data/hithink.py`（**只取数、不改变现有 pipeline**）

```python
from src.data import hithink as H
H.enabled(); H.ping()                        # 是否配 Key / 连通性（不带 Key 也返回业务码）

# 基础
H.ticker_search("贵州茅台"); H.tickers_list("a-share"); H.all_a_share_codes()
H.trading_days("20260101", "20261127")

# 行情（个股 / 指数；指数必须传 thscodes）
H.snapshot(["600519", "000001"]); H.history("600519", "20260101", "20261127")
H.history_batch(["600519", "000001"], "20260101", "20261127")
H.index_snapshot(["000001.SH", "399001.SZ", "399006.SZ"])
H.index_history("000001.SH", "20260101", "20261127"); H.index_history_batch([...], s, e)

# 特色数据（我们最缺的部分）
H.limit_up_pool("20261127")          # 连板/封单/首封/涨停原因
H.limit_break_pool("20261127")       # 炸板：open_times/first_seal_time/turnover ⭐
H.limit_down_pool("20261127")
H.limit_up_ladder()                  # 连板天梯（30 日 × 6 板位）
H.limit_up_statistics("20261127")    # 封板率/晋级率/精确连板（X1 一 call 搞定）⭐
H.dragon_tiger("20261127", "org")    # 龙虎榜（all/org/hot_money，一年内历史）
H.hot_stock_list("day", 50); H.hot_stock_history("20261127"); H.skyrocket_list()
H.anomaly_analysis_stock([...200 只以内分批...])   # 个股异动原因 ⭐
H.abnormal_monitor("current")        # 严重异动/重点监控名单 ⭐ 对应 12.2
H.auction_snapshot([...], "final"); H.auction_opportunities("20261127")  # X2/X6

# 板块（替代 5657 只逐股反查）
H.index_catalog("cn_concept")        # tag: cn_concept/industry/region/tszs
H.index_constituents("886042.TI")    # 单个指数成分（参数名就是 thscode）
H.sector_memberships([...100 只/批...])   # 个股 → 概念/行业/地域 ⭐⭐

# 财务 / 估值 / 资讯
H.financials("income", "600519", limit=4)          # 或 start+end（互斥）
H.financials_batch("balance", [...], limit=2)
H.financial_indicators("600519", "2025-1")         # 必填 report
H.valuations([...])                                # pe_ttm/pb_mrq/ps_ttm/pcf_ttm
H.news_flash(21103, "0"); H.news_anomaly_analysis("20261117", "20261127")

# 全市场 Parquet（5 分钟有效，勿落盘/勿打印）
H.dump_url("daily-k"); H.dump_meta("daily-k-10d")
```

统一错误：`HithinkUnavailable`（无 Key）/ `HithinkError(code, message, request_id)`（业务错误）。

探针脚本：`py run_hithink_probe.py 20261127` → 写 `output/hithink_probe.txt`
（逐项打印 OK/ERR 与返回字段名；**不打印 Key、不打印预签名 URL**）。

## 三·附、官方文档逐条核对（v7.01，已验证）

本地存档：`docs/同花顺金融数据 API 文档/llms-full.txt`（14,683 行，全文聚合）+ `llms.txt`（索引）。
线上同址：<https://fuyao.aicubes.cn/llms-full.txt>（已验证 HTTP 200，与本地一致）。

**旧版客户端凭记忆写的 5 处契约错误，本轮已改并加测试锁定**：

| # | 旧写法（错） | 官方文档 | 现状 |
|---|---|---|---|
| 1 | `index_constituents(index_code=...)` | 参数名是 **`thscode`**，且**不接受逗号**（单指数） | 已改，`tests/test_hithink_contract.py` 锁定 |
| 2 | `financial_indicators(code, limit=N)` | 必填 **`report`**（如 `2025-1`），返回 `abilities[]`，`value` 是**字符串** | 已改 |
| 3 | `hot_stock_list(date)` 走分页 | 只有 `period`(day/hour) + `limit`(1~100)，**无日期、无分页**；历史用 `hot-stock-list-history?date=yyyy-MM-dd` | 已改 |
| 4 | `dragon_tiger(date)` 走 `_paged` | `date=yyyy-MM-dd` + `board_type`(all/org/hot_money)，返回 `data.stock_items`，**非分页** | 已改 |
| 5 | `index_list()` 无参 | 需 **`tag`**：`cn_concept` / `industry` / `region` / `tszs` | 已改（`index_catalog(tag)`） |

本轮额外修正（同样来自文档）：

| 项 | 正确契约 |
|---|---|
| 资讯详情 `/api/news/article/detail` | 必填 `client_type`(WEB/WEB_ENCRYPTED/PC/PC_LIST) + `encoded_seq` |
| 日期范围异动解读 `/api/news/anomaly/analysis` | 用 **`begin_date`/`end_date`（yyyy-MM-dd 字符串）**，不是毫秒 |
| 快讯 `/api/news/flash/list` | `tag_id` 是 **int**、`seq` 是 **str**（首屏传 `"0"`） |
| 涨停统计 `?date=` | **yyyy-MM-dd**（不是 `date_ms`），范围一年 |
| 三表财务 | `limit`（1~20）与 `start`+`end` **互斥**，同时给 → `1004` |
| dump 下载链接 | 官方文档**未给出响应字段名** → 客户端按 `presigned_url/download_url/url/signed_url` 兜底，`dump_meta()` 可查真实键名 |

**限流**：不限制累计调用次数，但 `HTTP 429` 或 `code=4001` 要**降并发 + 退避**（客户端已做 2 次退避重试）。

**第二种接法（无需 API Key）：CLI + 同花顺账号 OAuth**

```powershell
npm install -g @hithink-tech/hithink-finance-cli
hithink-finance auth login --method oauth      # 浏览器授权，用你的同花顺账号
hithink-finance market snapshot --thscodes 600519.SH --format json
```
适合“只想本机取数、不想管理 Key”的场景；但**本项目代码走 REST + Key**（可复现、无浏览器依赖）。

## 四、迁移顺序（按“收益/风险”排，逐批切换）

| 批次 | 内容 | 为什么先做 | 验收 |
|---|---|---|---|
| **B1** | 涨停池 / 炸板池 / 跌停池 / 连板天梯 | 直接替代抓取，且补上炸板明细 | 同一日与现有抓取结果**对账**：涨停家数、连板分布一致；炸板家数为新数据 |
| **B2** | 全市场日 K（Market Dumps）+ 复权因子 | 解决“缓存缺口/除权跳变/覆盖率”三座大山 | `daily-k-10d` 增量入库后，随机 20 只与现有 pkl 收盘价差 <0.01；复权后前复权序列连续 |
| **B3** | 概念/行业目录 + 成分 | **替代 5657 只逐股反查**，从 1 小时降到秒级 | 机器人/华为/AIDC 等 5 个概念成分与现有 `ths_stock_concepts.json` 交集 ≥95% |
| **B4** | 龙虎榜 / 热股榜 / 估值 / 财务 / 集合竞价 / 异动原因 | 补 A10、C1、C3、X2 的空缺 | 字段归一后写入 `data/cache/`，报告台账新增 `hithink` 源 |

**切换方式（关键设计）**：官方 API 与网页抓取**同属 `ths` 源**（优先级规则不变：THS > EM > 其他），
所以**不新增源名**，而是在取数点做「官方优先、抓取兜底」：

```python
try:
    rows = H.limit_up_pool(date)          # 官方
except (H.HithinkUnavailable, H.HithinkError):
    rows = ths_pool(date)                 # 抓取（现有实现）
SP.record("涨停池", "ths")
```

`source_priority.FIELDS` 里把「仅官方 API 可取」的项单独登记（`涨停统计 / 连板天梯 /
严重异动监控 / 集合竞价 / 热榜 / 异动原因`），一旦配了 Key 就能直接 `record`。
`炸板明细 / 跌停明细` 的首选**已从 em 改回 ths**（官方有明细），未配 Key 时如实降级并写理由。
> 未验证前**不改任何现有取数逻辑**：`hithink.py` 目前是可选用客户端，不影响任何报告。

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

## 九、B1 对账结果（2026-11-27 实测，已跑通）

```powershell
py run_hithink_reconcile.py 20261127   # → output/hithink_reconcile_20261127.txt
```

| 指标 | 本项目抓取 | 官方 `limit-up/down/break-pool` | 差 | 结论 |
|---|---|---|---|---|
| 涨停（明细条数） | 413 | **423** | +10 | 见下方「ST 口径」 |
| 涨停（统计口径） | 413 | **413** | **0** | ✅ 一致 |
| 炸板 | 41 | **41** | **0** | ✅ 完全一致 |
| 跌停 | 0 | **0** | **0** | ✅ 完全一致 |
| 封板率 | 0.9097 | **0.9097** | **0.0000** | ✅ 完全一致 |
| 涨停基数(zt_history) | 454 | **454** | **0** | ✅ 完全一致 |
| 连板家数(≥2板) | 38 → **29** | 29（`page_boards`）/ 30（含 *ST） | 0 | ⚠️ **我们原先算错，已修**（v7.03） |
| 最高板 | 7 → **6** | 6（克来机电） | 0 | ⚠️ 同上，已修 |

**① 涨停 +10 只全部解释清楚**（官方池明细比统计多 10 只）：

| 类型 | 只数 | 例子 |
|---|---|---|
| ST / *ST | **9** | *ST皇庭、*ST南置、ST金鸿顺… |
| 尾盘集合竞价封板（15:00） | 1 | 合锻智能（首封 15:00） |

→ **我们抓取口径 = 官方「涨停统计」口径（不含 ST、不含 15:00 尾盘竞价新封）**，
即与同花顺 App 显示的 413 一致；官方**池明细**额外含 ST。
**处理**：不改抓取口径（保持与 App/统计一致），但在报告里注明「池明细口径含 9 只 ST + 1 只尾盘封板」，
避免有人拿 423 来质疑 413。

**② 代码集合一致率**：Jaccard **97.6%**（413/423），本地 413 只**全部**在官方池内（仅本地有 0 只）。

**③ 新拿到的独有数据**（此前完全没有）：
- 炸板个股明细（含 `open_times` 开板次数、`first_seal_time`、`turnover`）——11-27 炸板最狠：
  新里程 开板 5 次、瑞玛精密 开板 5 次、西子洁能 4 次、威星智能 4 次；
- `page_boards` 档位晋级率：二板 43%、三板 38%、四板 75%、五板以上 50%；
- `exact_boards` 精确连板家数：6板×1、4板×3、3板×3、2板×22；
- 连板天梯近 30 个交易日；
- **严重异动/重点监控名单**：当前 4 只（可直接与 12.2 我们自算的偏离值交叉验证）。

**结论**：B1 通过 —— 池子口径（家数/封板率/代码集合）与官方一致，可以进入 **B2**（全市场 Parquet dump 建库）。

## 十、下一步（B2 起）

B1 已完成，剩下的按收益/风险推进：

| 批次 | 内容 | 命令/入口 | 验收 |
|---|---|---|---|
| **B2** | 全市场日 K + 复权事件（Parquet dump → 本地 DuckDB） | `H.dump_meta("daily-k")` → 下载 → `duckdb` | 随机 20 只与现有 pkl 收盘价差 <0.01；复权后序列连续 |
| **B3** | 概念/行业/地域（官方目录 + 成分 + 逐股反查） | `H.index_catalog()` / `H.sector_memberships()` | 与现有 `ths_stock_concepts.json` 交集 ≥95%（官方 390 概念 / 320 行业 / 33 地域） |
| **B4** | 龙虎榜 / 热榜 / 估值 / 财务 / 集合竞价 / 异动原因 / 严重异动监控 | 对应 `H.*()` | 字段归一后写 `data/cache/`，报告台账 `record()` 标 ths |

**已完成的前置步骤（供复现）**：

```powershell
# 1) 配 Key（二选一，不要写进代码、不要发给别人）
[Environment]::SetEnvironmentVariable('HITHINK_FINANCE_API_KEY','<你的Key>','User')   # A 需重开终端
Set-Content -LiteralPath '.hithink_key' -Value '<你的Key>' -NoNewline -Encoding utf8   # B 立即生效

# 2) 探针（38 项：OK / 无权限(2003) / ERR 分开统计）
py run_hithink_probe.py 20261127          # → output/hithink_probe.txt

# 3) B1 对账
py run_hithink_reconcile.py 20261127      # → output/hithink_reconcile_20261127.txt

# 4) 连板口径重算（已并入 run_pool_history.py，历史一次性执行）
py rebuild_pool_lianban.py --check
```

**探针实测（2026-11-29，本机）**：**通过 34 / 37，无权限 0，失败 3**。
3 个失败中 2 个当场修掉（交易日历 item 是字符串、ETF 快照参数名是 `thscode` 单数），
剩 1 个是官方上游问题（`news/anomaly/analysis` 返回 `5003 Data source unavailable`），非本项目代码问题。

**能力清单实测规模**：概念 390｜行业 320｜地域 33｜白酒概念成分 205｜涨停池 423｜
炸板 41｜连板天梯 30 个交易日｜龙虎榜（含机构榜/游资榜）｜热榜 30 条｜
集合竞价机会 50 条｜严重异动/重点监控 4 只（当前）｜快讯 20 条。

**方式二（不想管 Key）：CLI OAuth** —— 见「三·附」末尾，适合手工取数；代码接入仍需 Key。

> 结论引用需注明：数据时间、复权口径、报告期；本服务是**数据源**，不构成投资建议。

