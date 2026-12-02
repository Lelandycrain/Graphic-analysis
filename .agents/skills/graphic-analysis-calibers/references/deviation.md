# 偏离值 / 异常波动 / 严重异动口径

> 权威：`docs/官方依据/README.md` §2.1~2.6（原文条号）+ `config: risk.*`。
> 代码：`src/factors/risk_filter.py`、`src/factors/dev_windows.py`、`src/utils.py`。
> ⚠️ 本章不重新定义阈值，只给公式、判定链与指针。

## 1. 公式（交易所口径，`[硬约束]`）

```
偏离值累计 = (个股期末收盘 / 个股期初前收盘 − 1)×100%
           − (基准指数期末 / 基准指数期初前收盘 − 1)×100%
```

- 即「**区间涨跌幅相减**」，含复利；期初 = 窗口**前一交易日**收盘；除权除息用复权价处理。
- 原文：上交所 5.4.2(一)、深交所 5.4.3(一)、北交所 5.4.4。
- 代码：`compute_window_deviation(..., method="interval")` ← **默认**（`config: risk.deviation_method`）。
- `method="daily"`（逐日差值累加）**只作研究对照**：实测 002148 在 2026-11-24 区间 +100.09% vs 累加 +77.55%（差 22.5pct），用 daily 会漏判严重异动。
- 停牌处理：以基准指数日历为刻度，个股停牌日按前收盘前向填充（涨跌幅视为 0），与「停牌不改变偏离值」一致。
- 数据不完整（个股日线未覆盖到窗口终点）→ `data_completeness().ok=False`，**不给偏离值**，先补数。

## 2. 基准指数（`[硬约束]`，禁止替代）

| 板块 | 指数 | 代码 | 原文 |
|---|---|---|---|
| 沪市主板 | 上证 A 股指数 | `000002` | 上交所 5.4.1 |
| 深市主板 | 深证 A 股指数 | `399107` | 深交所 5.4.1 |
| 创业板 | 创业板综合指数 | `399102` | 深交所 5.4.1 |
| 科创板 | 上证科创板 50 成份指数 | `000688` | 上交所 6.12 |
| 北交所 | 北证 50 成份指数 | `899050` | 北交所 5.4.4 |

配置：`config: deviation_benchmark` / `benchmark_exchange`；代码 `utils.get_benchmark_index()`、`DEVIATION_BENCHMARK`。
取不到 → 该板块 `dev = N/A`；**换源可以，换指数不行**。

## 3. 阈值表（数字只为速查，权威在 config / 官方依据）

| 项 | 沪/深主板、创业板、科创板 | 北交所 | config 键 |
|---|---|---|---|
| 10 日累计偏离 | ≥ +100%（或 ≤ −50%） | ≥ +150%（或 ≤ −60%） | `risk.severe_deviation_10d` / `severe_drop_10d` / `severe_by_board.bse` |
| 30 日累计偏离 | ≥ +200%（或 ≤ −70%） | ≥ +300%（或 ≤ −75%） | `risk.severe_deviation_30d` / `severe_drop_30d` |
| 3 日「异常波动」 | 主板 ±20%、创业板/科创板 ±30% | ±40% | `risk.abnormal_deviation_3d` |
| 10 日内同向异常波动次数 | 主板 4 次、创业板 3 次、科创板 3 次 | 3 次 | `risk.severe_abnormal.times` |
| 换手率异常 | 3 日均换手 / 前 5 日均换手 ≥ 30 倍 **且** 3 日累计换手 ≥ 20% | 同 | `risk.turnover_abnormal` |

- 3 日异动**只提示不否决**（`info_abnormal_3d`）；10 日内累计 N 次同向 → **升级为严重异动**（一票否决）。
- ST 不再单列更低阈值（2026 修订：主板风险警示股涨跌幅 10%）；`risk.st_abnormal_3d` 已废弃，仅为兼容保留。

## 4. 预警区与动作

| 级别 | 判据（占严重异动阈值的比例） | 动作 |
|---|---|---|
| RED | ≥ 0.90 | 禁开仓 + 禁过夜 |
| ORANGE | ≥ 0.80 | 禁开仓 |
| YELLOW | ≥ 0.65 | 仓位减半 |
| GREEN | < 0.65 | 正常 |

配置：`config: risk.warning_levels`；代码 `classify_deviation_level()`（**只看 10/30 日**，3 日不参与，否则天天误报）。
`LEVEL_BLOCK = ("RED","ORANGE")` → `check_severe_deviation().block_open = True`。

## 5. 判定链与返回字段

```
check_severe_deviation(code, stock_daily, index_daily, reset_date=?, bars_since_list=?)
  ├─ is_price_limited() == False → level="excluded"（无涨跌幅限制，不纳入）
  ├─ dev3 / dev10 / dev30（interval 口径）
  ├─ abnormal_counts(board=...) → abn_up_count_10d / abn_severe
  ├─ severe_up / severe_down → triggered
  ├─ deviation_level（GREEN/YELLOW/ORANGE/RED）→ block_open
  └─ risk_limit_down_next_day_score（0~1）
```

关键返回：`level` ∈ `normal / watch / warning / severe / excluded / no_data`；`block_open`；`thresholds`；`reasons`（可直接进报告）。

次日跌停风险分权重（`config: risk.limit_down_score` + 函数内权重）：10 日 0.40 + 30 日 0.30 + 官方严重异动公告 0.10 + 龙虎榜卖 0.10 + 尾盘跳水/炸板 0.05 + 次日竞价低开 −3% 0.05（**次日数据只可用于盘前/盘中，回测严禁传入**）。

## 6. 两个容易漏的原文细节

1. **指标重新计算**：异常波动/严重异常波动指标自「公布次一交易日或复牌之日」起重新计算 → `check_severe_deviation(..., reset_date=公告日)` 截断窗口（公告日需调用方提供）。
2. **无涨跌幅限制不纳入**：上交所/深交所/北交所 5.4.5 → `is_price_limited()` 判 `False` 时返回 `level="excluded"`，报告单列「不纳入」只数。

> ✅ **已统一（v7.32）**：按上交所 3.3.13 / 深交所 3.3.13「首次公开发行上市后**前 5 个交易日**无涨跌幅限制」、北交所 3.3.12「上市首日」，`config: risk.no_price_limit.first_days` 的沪深主板已由 `1` 改为 `5`，与 `config: rules.new_listing_free_days`、`utils.get_limit_pct` 对齐。引用时仍要写「沪深主板/创业板/科创板前 5 个交易日、北交所首日」。

## 7. 红线与明日推演

| 项 | 口径 | 出处 |
|---|---|---|
| ratio10 / ratio30 | 当前 10/30 日偏离 ÷ 对应板块阈值 | `run_red_line_check.py`、`dev_windows.official_level()` |
| 红线级别 | 同第 4 节四级 | `classify_deviation_level` |
| 禁隔夜线 | 10/30 日累计偏离 ≥ 严重异动阈值的 80% | `config: status.first_board.dev_warn_ratio` |
| 明日推演 | 假设明日平收 / 涨 3% / 涨 5% 后 ratio 是否越线 | `dev_windows.rolling_forecast()` |
| 官方 ∪ 自算 | 官方 `abnormal-monitor-list` 与本项目 dev10/dev30 并列，标 `[双方]/[仅官方]/[仅我们]` | `src/factors/risk_monitor.py` |

读法三条（来自复盘脚本说明 四·附二）：

1. 「官方在期内、自算已回落」不矛盾——官方有持续期（约 10 个交易日），自算是当日窗口。
2. **向下异动也要算**（跌出来的严重异动同样禁买）。
3. 官方名单里有、但不在今日候选池的票，报告会临时补日线再算（≤10 只）。
