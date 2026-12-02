# 数据源口径

> 唯一出处：`src/data/source_priority.py`。本章只做摘要与索引；改优先级请改那里的 `FIELDS`，不要改文档。

## 1. 总顺序

```
THS（同花顺，含官方 API 与网页） ＞ EM（东方财富） ＞ 新浪 / 腾讯 / baostock ＞ other
```

代码：`SOURCE_ORDER = ("ths","em","sina","tencent","baostock","other")`，`rank()/pick()` 按此排序。
主文档表述见 §0.5「数据源优先级」。

## 2. 字段级登记（`FIELDS`）

每个字段登记三项：`prefer`（应然首选，第 1 个）、`allow`（允许使用）、`need_reason`（非首选是否必须给理由）。

**A. 禁止降级**（THS 有等价端点）

| 字段 | 允许源 | 说明 |
|---|---|---|
| 涨停池 | ths | 官方池优先，网页池兜底 |
| 行业概念地域 | ths | F10 反查 / 官方 `ths-index-list-by-stock` |
| 板块资金流 | ths | 端内专用，无则缺失 |
| 龙虎榜 | ths | 官方 `dragon_tiger` |
| 涨停统计 / 连板天梯 / 严重异动监控 / 集合竞价 / 热榜 / 异动原因 | ths | **仅官方 API**，未配 Key 整段不可用（不做抓取降级） |

**B. 允许降级，但必须写理由**（`need_reason=True`）

| 字段 | 首选 | 允许 |
|---|---|---|
| 炸板家数 / 跌停家数 | ths | ths, em |
| 炸板明细 / 跌停明细 | ths | ths, em（配 Key 用官方，否则东财 push2ex） |
| 历史成交额 | ths | ths, em, baostock |
| 当日成交额 | ths | ths, sina（`today.js`） |
| 个股日线 | ths | ths, baostock, tencent |
| 北证成交额 | ths | ths, em, sina（`zs_899050` 404 → 东财 push2his） |
| 指数快照 | ths | ths, sina, tencent（`v6/realhead` 502 → 新浪） |
| 基准指数日线 | **tencent** | tencent, baostock（严格不替代指数本身） |
| C1 财务 | ths | ths, sina |
| C3 估值 | **tencent** | tencent, ths |
| 全 A 名称 | **sina** | sina, ths |

**C. 固定单一源**：外围指数 = tencent；ETF 行情 = tencent。

## 3. 机制（为什么不能随便换源）

- `record(field, used, reason)`：**每个取数点都必须调用**；字段未登记 → `KeyError`（强制先登记再取数）。
- `violations()`：非首选且无理由 / 源不在 `allow` → 违规，调用方应报错退出（`run_fin_metrics` 直接 `SystemExit(2)`）。
- 报告台账：`format_ledger()` 输出「首选源：…」「降级（已注明理由）：…」「⚠️ 违规（§0.5 ⑦-1）」三段。
- 结论：**换源 ≠ 换口径**。换源前先确认指数代码/字段含义不变（尤其基准指数，见 `deviation.md`）。

## 4. 同花顺官方 API（`src/data/hithink.py`）

| 项 | 约定 |
|---|---|
| Base URL | `https://fuyao.aicubes.cn`（可用 `HITHINK_BASE` 覆盖） |
| 认证 | Header `X-api-key` |
| 成功判定 | HTTP 200 **且** 响应体 `code == 0` |
| 限流 | HTTP 429 或 `code=4001` → 降并发 + 退避 |
| 代码格式 | `thscode` 带后缀：`600519.SH` / `000001.SZ` / `830799.BJ` / `886042.TI`；纯 6 位不接受 |
| 信封 | `{code, message, request_id, data:{timestamp, item|items, pagination?}}` |
| 异常 | 未配 Key → `HithinkUnavailable`（调用方回退抓取）；业务失败 → `HithinkError`（`is_permission` = 2003，`is_rate_limited` = 4001） |

**错误码**：1001 缺参 / 1002 格式错 / 1003 越界 / 1004 参数冲突 / 2001 未认证 / 2003 无权限（端内专用）/ 3001 标的不存在 / 3002 数据未就绪 / 3004 类型不支持 / 4001 限流 / 5001~5003 服务端。

**Key 读取优先级**（`api_key()`）：

1. `$HITHINK_FINANCE_API_KEY`
2. `$HITHINK_FINANCE_API_KEY_FILE` 指向的文件
3. 项目根 `.hithink_key`（已 gitignore，**当前就用这个**）
4. `~/.hithink_finance_key`
5. 兼容：`scripts/run_pool_backfill.py` 额外读 `%APPDATA%\hithink-finance\credentials.env`

## 5. 官方 API 改变了什么

- 已可替代抓取：炸板/跌停**个股明细**、指数快照与历史线、C1 财务、C3 估值、全 A 代码表。
- **端内专用（Key 无权，必须降级或不用）**：资金流向（capital-flow）、高频动向、筹码形态、成交额预测、资讯事件库（news/events/search）、指数主力资金分时。
- 序列口径坑：`limit-up-statistics` 只保留近一年（更早 `code=1003`）；`pool` 含北交所与 ST，`statistics` 口径更窄 → **不可把两者拼成同一条 T/ΔT 序列**（见 `docs/同花顺官方API接入说明.md` 附录、复盘脚本说明 四·附四）。

## 6. 一句话速查

| 问题 | 答案 |
|---|---|
| 涨停池能降级吗？ | 不能（`allow` 只有 ths） |
| 炸板家数能降级吗？ | 能，但必须写理由 |
| 基准指数能用别的指数替代吗？ | **禁止**（`scripts/legacy/run_review_index.py` 明写「换源≠换指数，取不到就 N/A」） |
| 没配 Key 会怎样？ | 涨停池走网页兜底，仅官方可取的 9 项整段缺失（报告标注） |
| 新增一个数据项要做什么？ | 先在 `FIELDS` 登记 prefer/allow/need_reason，再在取数处 `record()` |
