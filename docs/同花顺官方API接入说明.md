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

新增客户端：`src/data/hithink/`（**只取数、不改变现有 pipeline**）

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
> 未验证前**不改任何现有取数逻辑**：`hithink/` 目前是可选用客户端，不影响任何报告。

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

## 八、B1 对账结果（2026-11-27 实测，已跑通）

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

## 九、B2 / B3 实测结果（2026-11-29）

### B2-lite：近 10 日增量 dump（已完成）

```powershell
py run_hithink_dump.py --kind daily-k-10d --check
py run_hithink_dump.py --kind adjustment-factors --check
```

| 项 | 结果 |
|---|---|
| 文件 | `data/cache/hithink_dumps/daily-k-10d.parquet`（**0.99 MB**） |
| 规模 | **55,736 行 ｜ 5,578 只 ｜ 10 个交易日（20261116~20261127）**，每日 5,570~5,578 行 |
| 列 | `thscode, currency, interval, adjusted(=none 未复权), date_ms, open/high/low/close_price, volume, turnover` |
| 复权事件 | `adjustment-factors.parquet`（0.28 MB，**57,903 条 / 5,444 只**，最早 1991 年） |

**对账方式（重要）**：dump 是**未复权**、本地 pkl 是**前复权**，不能直接比价格；
改用「相邻两日收盘价之比」比较（比值不受复权基准影响，除权日才会露馅）。

**结果：抽样 20 只，19 只逐日完全一致；1 只异常 → 查明是「我们本地 pkl 错了」**：

| 日期 | dump（未复权） | 本地 pkl |
|---|---|---|
| 20261126 | 14.76 | 14.76 ✅ |
| **20261127** | **16.24（+10.03%，涨停）** | **15.54（+5.28%）** ❌ |

两个**独立官方来源**裁决：`prices/historical(adjust=none)` → close **16.24**；
`limit-up-pool` 11-27 含 000029 深深房A，`last_price=16.24`、`price_change_ratio_pct=10.0271`、**首板 13:28**。
→ **本地 pkl 的 11-27 那根 K 是错的**（不是 dump 的问题）。
已写入 `data/cache/hithink_dumps/pkl_suspect.json` 记档，**不自动改 pkl**（口径不同，硬覆盖会造成混用）。

> 教训：`data/cache/bulk_hist/*.pkl` 的**最新一根 K 不可盲信**，官方 dump/API 为准。
> 彻底解法是 B2-full：用 dump（价）+ adjustment-factors（复权事件）重建全库。

### B3：官方板块映射（已完成）

```powershell
py run_hithink_sectors.py            # 全量 5,584 只；--resume 可续跑
```

| 项 | 结果 |
|---|---|
| 目录 | 概念 **390**｜行业 **320**｜地域 **33**｜**特色 105**（昨日成交前十/昨日资金前十/沪股通成交前十…） |
| 覆盖 | **5,584 / 5,584 只，0 失败批次**，耗时 **≈6 分钟**（对比 F10 逐股反查：**1.9 小时**） |
| 产物 | `data/cache/hithink_sectors.json`（6.2 MB） |

**与本地抓取对比（关键结论）**：

| 维度 | 本地（F10 抓取） | 官方 API | 判定 |
|---|---|---|---|
| **概念** | 387 个 | 390 个，名称交集 **384 = 99.2%** | ✅ **可替代** |
| **地域** | 31 个省级 | 33 个，但口径更细（`深圳` / `广东(除深圳)` 分开） | ⚠️ 需映射后再替代 |
| **行业** | **三级**（h1/h2/h3，338 个三级） | **每股只返回 1 个**，粒度混（有时一级、有时二级），抽样吻合仅 34% | ❌ **不能替代**，继续用本地三级做产业链 |

实例：002579 本地 `电子/元件/印制电路板`，官方只给 `元件`；
002548 本地 `农林牧渔/饲料/畜禽饲料`，官方给 `农产品加工`。
→ **产业链传导（I5）需要三级粒度**，因此行业仍用本地 `ths_stock_concepts.json`，
官方 industry 只作交叉校验；**概念/地域/成分股**可切官方。

### 结论与剩余

- ✅ B2-lite（10 日增量）通；✅ B3（概念/地域/成分）通；并抓出 1 处本地缓存错误
- ⏳ B2-full（十年全量，~945 万行）尚未跑：建议等「每日增量」稳定几天后再一次性回补
- ⏳ 严重异动名单（当前 4 只）尚未与 12.2 自算偏离值做交叉验证

### B4：已落地（v7.05）

| 项 | 做法 | 实测 |
|---|---|---|
| **产业链成分切官方** | `run_chain_fetch.py --source hithink`：概念目录 → `index_constituents`（**全量，无 5 页截断**） | 46 个标签 → 解析 31 个 / **17 个概念板块**；人形机器人 **1,243**（旧抓取 1,241、更早 5 页截断只有 76）；写入 `chain_members.json`（source=hithink） |
| **X7 严重异动** | `src/factors/risk_monitor.py`：官方名单 ∪ 自算（双向），报告两侧并列 | 官方 4 只（卡莱特/华东重机/北纬科技/奥精医疗）；自算：卡莱特 涨·越线 105.8%、奥精医疗 **跌·贴线 94.5%**（旧实现漏掉向下异动） |
| **最新 K 校正** | `run_hithink_sync.py`：dump 找不一致 → 官方前复权序列替换最近 10 日（改写前备份） | 5,223 只全检：一致 5,170、被标记 50（其中 **收盘真错 16 只**，其余为除权日口径差） |

## 十、B2-full：十年全量 dump（已完成，v7.09）

```powershell
py run_hithink_dump.py --kind daily-k --check              # 首次：下载 + 体检
py run_hithink_dump.py --kind daily-k --check --no-download # 之后：复用本地文件（别重复下 174MB）
```

| 项 | 实测 |
|---|---|
| 文件 | `data/cache/hithink_dumps/daily-k.parquet`（**174.52 MB**，gitignore） |
| 规模 | **10,423,457 行 ｜ 5,581 只 ｜ 2,428 个交易日（2016-11-29 ~ 2026-11-27）** |
| 每日行数 | 中位 4,434（早期上市少）｜最少 2,555 ｜最多 5,578 |
| 列 | `thscode, currency, interval, adjusted(=none), date_ms, open/high/low/close_price, volume, turnover` |
| 对账 | 抽样 40 只、按「相邻日收盘价比」比本地 pkl：**最差差 0.000000**（阈值 0.01）✅ |
| 耗时 | 下载约 13 分钟（~183MB，≈0.23MB/s）；`--no-download` 复用后体检 **< 2 分钟** |

**性能修正**：十年全量有 1000 万行，原来 `compare_with_local` 直接对**全表**做 `pivot_table`
（吃内存、跑几分钟）。现改为**先按 `date_ms` 过滤最近 12 个交易日再透视**，全量也能快速完成。

**这套 dump 能做什么**：
- 替代 `data/cache/bulk_hist/*.pkl` 的自建缓存（含 2016 年以来完整历史，天然带 `turnover` 成交额）；
- 配合 `adjustment-factors.parquet`（57,903 条）自行计算前/后复权；
- 需要 SQL 时 `pip install duckdb` 后直接把 parquet 当表查（本机暂未安装，非必需）。

> 注：dump 是**未复权**价；前复权请叠加 `adjustment-factors` 事件流，不要与 pkl 混用口径。


B1/B2-lite/B3 已完成，剩余：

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


## 十一、文档版本管理：**保留本地快照 + 在线校验**（v7.14）

**结论：不要删本地快照，也不要“只读在线”**，两者配合用。

| 为什么留快照 | 说明 |
|---|---|
| 契约测试基线 | `tests/test_hithink_contract.py` 锁的是文档里的**路径与参数名**，必须有稳定基线可对照 |
| 离线可用 | 断网/限流时仍能查契约；本环境对官方域偶发超时 |
| **能 diff** | 只有“快照 vs 在线”两份才能算出「今天新增/删除了哪些接口」；直接看在线看不出变化 |
| 可追溯 | 代码改动与文档版本可对应（附录E／修订记录能写“基于 xx 版文档”） |

**校验脚本（已加入仓库）**：

```powershell
py scripts/check_api_docs.py            # 只检查；有更新时返回码 1
py scripts/check_api_docs.py --update   # 用在线覆盖本地快照（更新后必须跑契约测试）
py scripts/check_api_docs.py --offline  # 不联网，只看本地快照 sha/大小
```

**实测（2026-11-29）**：本地与在线**完全一致** —— `llms.txt` 30,779 B、`llms-full.txt` 569,929 B，
sha256 相同，接口数均为 **128**（新增 0 / 删除 0）。

**发现更新时的标准流程（4 步）**：

1. `py scripts/check_api_docs.py --update` → 更新快照（脚本会打印新增/删除的接口路径）；
2. `py -m pytest tests/test_hithink_contract.py` → 看哪些契约被打破；
3. 按差异改 `src/data/hithink/`（**只改受影响的函数**，不要整体重写）；
4. `py run_hithink_probe.py <交易日>` → 用真实响应确认字段名没变；最后更新附录D 修订记录。

> 频率建议：**每月一次**，或官方发布公告后。与「每周一次 `--with-sectors`」分开，都不要塞进每日链路。


## 十二、资讯：官方快讯 vs 现有「红字」抓取（v7.15 实测对比）

```powershell
py run_news_flash.py 20261127            # 抓 → 入库 → 交叉 → 出报告
py run_news_flash.py 20261127 --pages 6 --hours 12 --tags 21103,21105
```

| 项 | 实现 |
|---|---|
| 抓取 | `news/flash/list`，`seq` 游标翻页（`seq=0` 最新 → 用**本页末条 seq** 翻更早，实测 0 重复） |
| 入库 | `data/cache/news_flash/news_flash_<date>.jsonl`（按 `id` 去重、**增量追加**） |
| 重要性（自建） | 官方**无** `color/level` 字段 → 用 **当日涨停原因** 拆出的催化词组匹配标题/摘要，得分 = `词长 + min(该词出现次数,5)` 累加 |

---

## 涨跌停池回补与情绪温度收盘口径（v7.30）

### 为什么需要回补

`limit-up-statistics`（聚合序列）与 `special-data/*-pool`（明细池）是**两个不同端点**；
若 `pool_history_official.json` 在**盘中**生成，最后一日会是残缺快照：

| 2026-12-01 | 涨停 | 炸板 | 炸板率 | T | ΔT | 阶段 |
|---|---|---|---|---|---|---|
| `limit-up-statistics`（**10:23 盘中快照**） | 55 | 9 | 14.06% | 68.2 | **+7.3** | fermentation |
| `special-data/*-pool`（**收盘后**） | 71 | 37 | 34.26% | 55.6 | **−8.0** | **divergence** |

→ **ΔT 符号相反、阶段判定被翻转**。盘中数据不能当收盘用。

### 命令

```powershell
py scripts/run_pool_backfill.py --days 80            # 抓池 + 算溢价 + 算 T/ΔT
py scripts/run_pool_backfill.py --days 80 --rebuild  # 只用本地缓存重算（零网络）
py scripts/run_pool_backfill.py --days 80 --no-premium
py scripts/run_pool_backfill.py --days 80 --force     # 重抓已有日期
```

| 参数 | 作用 |
|---|---|
| `--days N` | 回补 N 个交易日（默认 80 = 窗口 60 + ΔT 缓冲） |
| `--rebuild` | 不请求池子，只用 `data/cache/limit_pool/*.json` 重算 CSV |
| `--include-today` | 允许把当日（未收盘）纳入；**默认剔除** |

### 产物

| 文件 | 内容 |
|---|---|
| `data/cache/limit_pool/{YYYYMMDD}.json` | 每日三个池原始明细（断点续传，已存在则跳过） |
| `data/cache/sentiment_history.csv` | 每日聚合 + `prev_zt_premium` + `p_*` 分位 + `temperature` / `temperature_delta` / `stage` |

### 口径与边界（必须知道）

- **溢价**：取前一日涨停名单，用 `prices/historical-batch`（10 只/次、`adjust=none`）算当日收盘涨跌幅均值——
  只对**有昨日涨停**的交易日成立（首日为空）。
- **T / ΔT**：直接调用 `src.factors.sentiment.attach_temperature`，窗口 60、`min_periods=20`、ΔT 用 3 日，
  权重取 `config: sentiment.temperature.weights`（`damian_ratio` 无数据会自动剔除并重新归一）。
- **未收盘剔除**：当日 `炸板=0 且 跌停=0 而 涨停>0` 视为上游未就绪 → `zhaban_rate` 记 **缺失**（不是 0）。
  这一点很关键：0 在「炸板率」上是**最优分位**，会把 T 抬高。
- **两个端点家数不同**：`pool` 含北交所与 ST（12-01：71），`statistics` 口径更窄（55）。两者不可混用同一序列。
- **历史深度**：`statistics` 只保留近一年（更早返回 `code=1003`）；`pool` 按交易日可取，本次实测回溯到 2026-08-05 正常。

### 复盘里的取值优先级（`scripts/legacy/run_review_ths.py`）

```
① data/cache/sentiment_history.csv（收盘回补，推荐）
② data/cache/pool_history_official.json（statistics 序列）
③ data/cache/pool_history_ths.json（网页抓取序列）
```

报告里 `X1 温度` 行的来源标记会显示「官方池」/「官方」/「抓取」。

---

## 附录：两个官方端点的实测差异（79 个交易日全样本）

对比区间 **2026-08-05 ~ 2026-12-01**（`statistics` 与 `pool` 均有数据的 79 天）。

### 结论一：炸板家数在 78/79 天**完全一致**，唯一例外是盘中快照

| 交易日 | statistics 涨停/炸板 | pool 涨停/炸板/跌停 | 涨停差 | 炸板差 |
|---|---|---|---|---|
| 2026-11-16 | 32 / 16 | 33 / 16 / 63 | +1 | 0 |
| 2026-11-17 | 36 / 20 | 36 / 20 / 77 | 0 | 0 |
| 2026-11-18 | 40 / 24 | 42 / 24 / 44 | +2 | 0 |
| 2026-11-19 | 23 / 24 | 26 / 24 / 72 | +3 | 0 |
| 2026-11-20 | 28 / 7 | 30 / 7 / 61 | +2 | 0 |
| 2026-11-23 | 145 / 23 | 150 / 23 / 7 | +5 | 0 |
| 2026-11-24 | 55 / 68 | 64 / 68 / 4 | +9 | 0 |
| 2026-11-25 | 51 / 30 | 57 / 30 / 44 | +6 | 0 |
| 2026-11-26 | 65 / 29 | 68 / 29 / 7 | +3 | 0 |
| 2026-11-27 | 413 / 41 | 423 / 41 / 0 | +10 | 0 |
| 2026-11-30 | 221 / 34 | 228 / 34 / 0 | +7 | 0 |
| **2026-12-01** | **55 / 9** | **71 / 37 / 18** | **+16** | **+28** |

→ **炸板家数只有 12-01 一天不同**，其余 78 天逐个相等。
说明 12-01 的 `statistics` 记录**不是口径差异，而是盘中残缺快照**（文件时间 10:23）。
**盘中数据不能当收盘用**——这就是 `run_pool_history_official.py` 加 15:05 守卫的原因。

### 结论二：涨停家数 **pool 恒 ≥ statistics**（中位 +2，最大 +16）

| 统计量 | 值 |
|---|---|
| 涨停家数完全一致的交易日 | 15 / 79 |
| 不一致的交易日 | 64 / 79 |
| 差异绝对值中位数 | **+2** |
| 差异绝对值最大 | **+16**（12-01，含盘中因素） |
| 方向 | **pool 从不小于 statistics** |

→ 稳定差异来自**样本范围**：`limit-up-pool` 明确「后端固定取全部连板与
`main, chinext, ssestar, north` 四类板块」，含**北交所**；`limit-up-statistics` 口径更窄。
两者**不可混用同一序列**，跨源比较时必须声明来源。

### 结论三：对 T/ΔT 的实际影响

`statistics` 与 `pool` 的**炸板率**在正常日几乎相同 → T 差异通常 < 2 分；
但一旦 `statistics` 记到盘中残缺（如 12-01），炸板率从 34.26% 变 14.06%，
T 从 55.6 变 68.2、**ΔT 由 −8.0 变 +7.3（符号相反）**，阶段从 `divergence` 翻成 `fermentation`。

**操作结论**：
1. 日常复盘 T/ΔT 用 `sentiment_history.csv`（`pool` 收盘回补，优先级最高）；
2. `pool_history_official.json` 只作**历史回填**（`pool` 更早日期获取成本高时才用）；
3. 任何跨源比较必须注明是 `statistics` 还是 `pool`。

| 去噪 | 内置停用词（国企/业绩/回购/中标/减持…），可扩充 `news_flash.STOPWORDS` |
| 复盘集成 | `run_review_ths` 的「新闻面」段读取当日缓存并输出命中（缺缓存会提示先跑） |
| 流水线 | `run_review_auto` 默认第 **2c** 步（约 30 秒），`--skip-news` 可关 |

**实测（2026-11-27 口径）**：

```
① 快讯：tags=[21103, 21105] ｜ 抓到 171 条（11-28 08:18 ~ 11-29 22:27）
   入库：news_flash_20261127.jsonl（新增 171，累计 171）
② 涨停池 423 只（有原因 422 条）→ 催化词 772 个
   Top10：人形机器人×38、半导体设备×35、算力租赁×34、存储芯片×28、CPO×23、
          华为昇腾×18、先进封装×17、算力×15、机器人×15、商业航天×14
③ 交叉：官方快讯 171 条 × 催化词 772 个 → **命中 30 条**
   · 算力×15、人工智能×2｜模型推理等环节需求提升 月内10余家上市公司披露算力订单
   · 液冷×6、数据中心×8｜美的集团：正与美国头部客户联合开发干冷器集装箱解决方案
   · 具身智能×4、人形机器人×38｜深圳市机器人开放创新中心揭牌
   · 人形机器人×38｜优必选发布全新一代人形机器人 Walker S3
```

⚠️ **两个必须知道的限制**：

1. **官方快讯不能回溯**：游标只能翻到最近约两天（本次抓 171 条覆盖 11-28~11-29），
   **无法补历史某一天的快讯**；因此它是“**日更归档**”，不是历史库。
2. `tag_id` 目录官方未给：实测 `21103`/`21105` 有数据、`21104`/`21001` 为 0 条。

`run_news_red.py`（红字：THS `color=2` + 财联社 `level=A`）**保持不变**——官方没有重要度字段，替代不了它。


**结论：两条完全不同的流，互补，不能互相替代。**

| 维度 | 现有 `run_news_red.py`（抓取） | 官方 `news/flash/list` |
|---|---|---|
| 来源 | 同花顺 **7×24 网页接口**（`tapp/news/push/stock`）+ **财联社电报**（`v1/roll/get_roll_list`，需 sign） | 同花顺官方快讯（**单源**） |
| **重要度** | ✅ 有：THS `color=2`（红字）、财联社 `level=A`（红字要闻） | ❌ **没有**：返回字段无 `color/level/importance`，无法筛"红色" |
| 覆盖 | 两家；**254 条里有 87 条来自财联社** | 只 THS；实测 40 条**与红字报告标题重合 0 条** |
| 内容性质 | 市场异动/板块/涨停相关为主 | 全局 7×24：国际政治/社会为主（实测**含市场关键词仅 2%**） |
| 稳定性 | 私有接口 + 财联社 sign（`md5(sha1(urlencode))`），易断 | 官方 REST + Key，`code/request_id` 可追溯 |
| 结构化 | 标题+时间+链接（正文需再抓网页） | 标题/摘要/栏目 tags/**毫秒时间戳**/encoded_url；正文走 `article/detail` |
| 历史回溯 | 只能翻到最近若干页 | 同样游标（`seq`）翻页，**无按日查询** |
| 需要 Key | 否 | 是 |

**官方接口的实测用法（含一个坑）**：

```python
items = H.news_flash(21103, "0")        # 20 条/次，seq 游标翻页
d = H.news_detail_by_url(items[0]["encoded_url"])   # ✅ 正文 HTML
# ⚠️ encoded_seq 必须取 encoded_url 的「文件名主体」：
#    .../20261129/683d16369137264068f.shtml → "683d16369137264068f"
#    传列表里的 seq / id 会 code=1002 Invalid parameter format
```

**tag_id 目录文档未给**：实测 `21103`/`21105` 有数据、`21104`/`21001` 返回 0 条 → 接入前需自行摸清栏目 id。

**建议分工**：
- **「红字/要闻」继续用 `run_news_red.py`**（官方没有重要度字段，替代不了）；
- **官方 `flash/list` 用于“全量快讯入库”**（毫秒时间戳 + 栏目 tags 便于按板块聚合），重要性需自建规则（关键词 / 与我们涨停原因交叉）；
- 若要做“个股消息面”，官方 `news/stock/timeline-list` 更合适（待接）。

## 十三、官方快讯入库 + 涨停原因交叉（v7.16）

```powershell
py run_news_flash.py 20261127            # 抓 → 入库 → 交叉 → 出报告
py run_news_flash.py 20261127 --pages 6 --hours 12 --tags 21103,21105
```

| 项 | 实现 |
|---|---|
| 抓取 | `news/flash/list`，`seq` 游标翻页（`seq=0` 最新 → 用**本页末条 seq** 翻更早，实测 0 重复） |
| 入库 | `data/cache/news_flash/news_flash_<date>.jsonl`（按 `id` 去重、**增量追加**） |
| 重要性（自建） | 官方**无** `color/level` 字段 → 用**当日涨停原因**拆出的催化词组匹配标题/摘要；得分 = `词长 + min(该词出现次数,5)` 累加 |
| 去噪 | 内置停用词（国企/业绩/回购/中标/减持…），可扩充 `news_flash.STOPWORDS` |
| 复盘集成 | `run_review_ths` 的「新闻面」段读取当日缓存并输出命中（缺缓存会提示先跑） |
| 流水线 | `run_review_auto` 默认第 **2c** 步（约 30 秒），`--skip-news` 可关 |

**实测（2026-11-27 口径）**：

```
① 快讯：tags=[21103, 21105] ｜ 抓到 171 条（11-28 08:18 ~ 11-29 22:27）
   入库：news_flash_20261127.jsonl（新增 171，累计 171）
② 涨停池 423 只（有原因 422 条）→ 催化词 772 个
   Top10：人形机器人×38、半导体设备×35、算力租赁×34、存储芯片×28、CPO×23、
          华为昇腾×18、先进封装×17、算力×15、机器人×15、商业航天×14
③ 交叉：官方快讯 171 条 × 催化词 772 个 → **命中 30 条**
   · 算力×15、人工智能×2｜模型推理等环节需求提升 月内10余家上市公司披露算力订单
   · 液冷×6、数据中心×8｜美的集团：正与美国头部客户联合开发干冷器集装箱解决方案
   · 具身智能×4、人形机器人×38｜深圳市机器人开放创新中心揭牌
   · 人形机器人×38｜优必选发布全新一代人形机器人 Walker S3
```

⚠️ **两个必须知道的限制**：

1. **官方快讯不能回溯**：游标只能翻到最近约两天（本次 171 条覆盖 11-28~11-29），
   **无法补历史某一天的快讯** → 它是“**日更归档**”，不是历史库。
2. `tag_id` 目录官方未给：实测 `21103`/`21105` 有数据、`21104`/`21001` 为 0 条。

`run_news_red.py`（红字：THS `color=2` + 财联社 `level=A`）**保持不变**——官方没有重要度字段，替代不了它。

## 十四、📰 把「快讯命中」贴到候选票行（v7.17）

候选票（C6 明细前 10 + 逐股明细全部）每行末尾会带 **📰 + 命中的快讯标题**：

```
603960 克来机电 连板 （6连板｜6板｜近20日6次涨停）｜…｜汽车·底盘与发动机系统｜封单 0.47亿｜换手 —｜首封 13:10
        ｜人形机器人+工业机器人+电子控制板卡｜📰 优必选发布全新一代人形机器人Walker S3
```

| 项 | 说明 |
|---|---|
| 匹配粒度 | **按股票**：每只票用**自己的**涨停原因词去匹配快讯（不是全局新闻榜） |
| 精度控制 | `min_len=4`（3 字泛词 `机器人`/`算力` 不参与）+ `title_only=True`（只匹配标题） + **IDF 降权** `share_soft=0.30`（词覆盖 >30% 涨停时 score 打折，**不剔除**） |
| 打分 | 命中词 `长度 + min(词在今日涨停中出现的次数,5)` 累加；同分按时间 |
| 每票条数 | 默认 1 条（`max_per=1`） |
| 落点 | `run_review_ths`：C6 明细前 10 行 + 逐股明细全部 + 一行汇总「N/M 只有命中」 |

**精度实测（2026-11-27，171 条快讯 × 423 只涨停）**：

| 参数 | 命中只数 | 占比 | 备注 |
|---|---|---|---|
| `min_len=2, title_only=False` | 156 | 37% | 过宽（摘要+2 字词） |
| `min_len=3, title_only=True` | 66 | 16% | 仍有 `机器人` 级误配 |
| **`min_len=4, title_only=True`（现行）** | **45** | **11%** | 3 字泛词自动排除，主线词（人形机器人/算力租赁/半导体设备）保留 |
| `min_len=4` + `max_share=0.06`（严格 IDF） | 7 | 2% | **太狠**：把主线词一起杀掉，故默认不启用 |

**为什么 IDF 只降权不剔除**：当日 `人形机器人` 覆盖 9.0%、`半导体设备` 8.3%、`算力租赁` 8.0% ——
这些恰恰是**当日主线**；按“占比高=噪声”硬剔除会把主线新闻一起删掉。
所以实现为 `score × share_soft/share`（覆盖越高打折越多），并用 `min_len=4` 解决真正的噪声（3 字泛词）。

> ⚠️ 仍是**关键词级匹配**：📰 只是“线索”，不是因果证明（原因是“机器人”的票会被贴到机器人新闻上）。
> 要用于决策前，请回溯该条新闻的时间与标的（`encoded_url` 已随快讯入库在 jsonl 里）。
