# scripts/legacy —— 分步零件（非日常）

这些脚本是**分步执行**用的零件，主脚本 `run_review_ths.py` 已内置等价能力；
只有在排障或补数据时才需要单独跑。

## ⚠️ 必须在**仓库根目录**执行

脚本内部使用相对路径（`data/cache`、`_rv_data.json`、`output/`），
所以从根目录运行、把路径当参数传给 python：

```powershell
# ✅ 正确（在仓库根目录）
py scripts/legacy/run_review_fetch.py 20261125
py scripts/legacy/run_review_bars.py
py scripts/legacy/run_review_index.py
py scripts/legacy/run_review_quick.py 20261125

# ❌ 错误（cd 进 scripts/legacy 再跑，相对路径会找错地方）
```

## 各脚本

| 脚本 | 作用 | 何时用 |
|---|---|---|
| `run_review_fetch.py` | 抓近 30 个交易日涨停/炸板/跌停池 + 概念（东财 `push2ex`） | 同花顺池异常时的备用通道 |
| `run_review_bars.py` | 补被复盘个股日线（腾讯前复权，断点续传，**有 WAF 限流**） | 偏离值/位置计算缺日线时 |
| `run_review_index.py` | 取 5 个板块基准指数日线（000002/399107/399102/000688/899050） | 偏离值判据必需；**取不到就 N/A，禁止用别的指数替代** |
| `run_review_quick.py` | 东财 clist 被拦时的快速复盘通道 | `run_review_ths.py` 出问题时兜底 |

> 已被**删除**的历史版本（`run_review.py` / `run_review_report.py` / `run_review_brief.py` /
> `run_review_daily.py`）可从 git 历史取回：`git show <commit>:run_review_report.py`。
