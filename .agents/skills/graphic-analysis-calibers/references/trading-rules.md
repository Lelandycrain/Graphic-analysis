# 交易规则与执行口径

> 权威：`docs/官方依据/README.md`（合规，条号见原文）、`docs/交易执行清单.md`（一页数字）、`config/config.yaml`。
> 代码：`src/strategy/trading_rules.py`、`src/utils.py`、`src/strategy/exit_plan.py`、`src/risk/in_trade.py`、`src/paper/paper_broker.py`。
> 本章数字均为速查，**定义处只有一个**：config 或主文档。

## 1. 涨跌停与「无涨跌幅限制」

| 板块 | 幅度 | 原文 |
|---|---|---|
| 沪/深主板（含 ST/*ST） | 10% | 上交所/深交所 3.3.13；ST 与普通股同为 10% |
| 创业板 / 科创板 | 20% | 深交所 3.3.x / 上交所 6.6 |
| 北交所 | 30% | 北交所 3.3.11 |

无涨跌幅限制（`get_limit_pct` 返回 `nan`）：IPO 上市后**前 5 个交易日**、退市整理期**首个交易日**、退市后重新上市**首个交易日**；北交所为上市**首日**。
代码：`utils.get_limit_pct(code, listed_days=, is_delisting_first_day=, is_relisting_first_day=)`。
⚠️ 2026 修订**已取消** ST 的 5% 条款（`config: risk.st_abnormal_3d` 废弃）；ST 的影响只剩单日买入上限、限价委托、风险揭示书、适当性。

## 2. T+1 与申报数量

| 项 | 规则 | 代码 |
|---|---|---|
| T+1 | 股票 T+1；ETF/可转债按品种 T+0（`is_fund_or_bond`） | `trading_rules.board_rules().t_plus` |
| 最小申报 / 递增 | 主板·创业板 100/100；**科创板 200 股起、1 股递增**；**北交所 100 股起、1 股递增** | `QUANTITY_RULES` |
| 单笔上限 | 主板/北交所 100 万股；创业板 限价 30 万 / 市价 15 万；科创板 限价 10 万 / 市价 5 万 | `MAX_QTY_RULES` |
| ST 单日单只买入 | 沪深 50 万股；**北交所 20 万股** | `ST_BUY_LIMIT` |
| 最小变动 | A 股 0.01 元（ETF 0.001）；价格按**四舍五入**到最小变动 | `TICK`、`round_price`（Decimal HALF_UP） |

卖出可含零股（一次性卖出）；买入必须满足最小申报与递增单位。

## 3. 价格笼子（连续竞价限价申报）

| 板块 | 买上限 | 卖下限 |
|---|---|---|
| 沪深（含创业板/科创板） | max(基准×102%, 基准+10×0.01) | min(基准×98%, 基准−10×0.01) |
| 北交所 | max(基准×105%, 基准+10×0.01) | min(基准×95%, 基准−10×0.01) |

基准价优先取对手方最优价 → 最新成交价 → 前收盘价。代码 `trading_rules.price_cage()`；`validate_order(check_cage=True)` 会一并校验。
未建模（超出日线回测范围）：盘中临停 10 分钟、集合竞价撤单时段、盘后固定价格交易、大宗交易。

## 4. 费用

| 项 | 数值 | 出处 |
|---|---|---|
| 佣金 | 万 2.5（双边） | `config: backtest.commission_rate` |
| 印花税 | 卖出单边 0.05% | `config: backtest.stamp_duty` = `rules.stamp_duty` |
| 滑点 | 0.10%（单边） | `config: backtest.slippage` |
| 往返（名义 / 温和 / 打板） | 0.102% / 0.302% / 1.702% | `docs/交易执行清单.md` §6 |
| 纸面最低佣金 | 5 元/笔（回测口径不含；复现回测传 `min_fee=0`） | `config: paper.min_fee` |
| 冲击 | 平方根模型 `impact_bp(order, ADV)` | `src/research/cost_model.py` |

## 5. 权限与可交易性

创业板（10 万+24 个月）、科创板（50 万+24 个月）、北交所（50 万+24 个月）→ `BOARD_PERMISSIONS`；`config: rules.permissions` 列出已开通板块；`is_tradable()` 返回 (bool, reasons)。

## 6. 执行清单（一页版，完整见 `docs/交易执行清单.md`）

**盘前三道闸门**：G1 状态（指数 vs MA60，±5% 内=震荡 → 只低吸不接力）、G2 情绪（`ice/retreat` → 空仓）、G3 事件（M1 `risk_off` / E `crisis` → 仓位×0.2、禁打板）。`cycle_cap = min(G1,G2,G3)`，**取最严不打折相乘**。

**选票 6 查**：① 只买当日连板最高/最先封板；② 20 日累计偏离 ≥100% 不做、≥50% 不隔夜；③ 60 日位置 ≥80% **仅风险提示**（收益侧样本外≈0，已判无效）；④ 连板 ≥3 → 仓位减半 + 不隔夜；⑤ 单笔 ≤ 成交额×1%；⑥ ST/停牌/减持任一命中 → 排除。

**买点**：只做打板（毛 +1.88%）；不追一字板（6.9% 买不进）；溢价闸门 **成交价÷昨收−1 ≤ 2.27%**（`tradability.max_entry_premium`，= 毛 2.37% − 成本 0.102%）；低吸必须叠加 C5（位置<20% + 量比<0.9）。

**卖出**（三条都与教科书相反）：固定止损（打板 −3% / 低吸 −5%，**不用 ATR**）；持有 3 个交易日（T+2 期望最高）；**不设固定 R 倍数止盈**；例外：第 3 日仍涨停可续持，止损上移到成本。完整表 `exit_plan.MEASURED`。

**仓位**：单笔风险 ≤1% 总资金（>5% 一律禁止）；单票上限 30%；同时 ≤4 只；每天 ≤1 笔；连亏 3 笔风险预算减半；成本闸门：毛收益 <1% 不做、成本占毛 ≤30%（打板放宽 90%）。
情绪仓位：`config: position.cycle_cap`（ice .20 / repair .30 / fermentation .70 / climax .80 / divergence .40 / retreat .00）；5 档 `position.bucket_cap`（1~5 = .20/.30/.50/.70/.80）。

**禁用清单**（不得用于下单）：RS 排名选板块、市场级估值/质押择时、半路买点、ATR 止损、R 倍数止盈、凯利全仓、北向/新发基金择时、产业景气打分、「高增速追高」、「位置越高必然越差」。

## 7. 盘中与持仓风控（`src/risk/in_trade.py`）

| 规则 | 数值 | config |
|---|---|---|
| 单票浮亏强制离场 | −10% | `risk.in_trade.float_loss_stop` |
| 单日权益停机 | −20% | `risk.in_trade.daily_halt` |
| 净值回撤减半 / 停手 | 15% / 25% | `portfolio.drawdown_scale(halve_at, halt_at)`（代码默认，config 无同名项） |
| 连亏暂停 | 3 笔 → 暂停 1 个交易日 | `risk.in_trade.consecutive_loss` |
| 单笔参与率 | ≤ 当日成交额 1% | `risk.in_trade.participation_cap` |
| 负面消息 | 立案/问询/关注函/减持/违规/处罚/退市/冻结/质押爆仓/业绩预亏/商誉减值 | `risk.in_trade.negative_keywords` |

单日口径与净值口径**并存，取更严**（任务映射表 §9 已确认）。

## 8. 纸面撮合口径（`src/paper/`）

一字板**买不进**；**开板回封按涨停价可成交**（`engine.run(allow_open_board_rebuy=True)` / `paper_broker.can_buy`，默认 False 保持旧口径）；一字跌停**卖不出**；最低佣金 5 元；T+1 可用量、FIFO 成本、库存股计入 4 只上限。
