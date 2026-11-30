# 短线（持股 1~5 天）A 股量化交易模型

基于《A 股短线交易知识问答》构建的短线量化模型，数据源 **akshare** 为主，**tushare** 做龙虎榜交叉校验。

## 功能

- **数据层**：个股/指数日线、涨停/跌停/炸板池、概念/行业板块、资金流、龙虎榜（双源）、解禁/减持
- **因子层**：技术面、情绪面（固定阈值 + 60 日分位温度）、龙头识别、板块相对强度 RS、排雷（严重异动偏离值）
- **策略层**：情绪周期、选股打分、入场/出场信号、仓位管理
- **回测层**：T+1、涨跌停、手续费/印花税/滑点、**可成交约束（封板买不进）**、**乐观/可成交双版本对比**、同池等权基准
- **输出层**：每日信号报告（含**大盘形态 P1~P8** 与 **板块阶段 PL0~PL5**）、净值曲线可视化

## 文档

| 文档 | 内容 |
|---|---|
| [docs/A股短线交易知识问答.md](docs/A股短线交易知识问答.md) | 知识底座 / 需求说明（16 章） |
| **[docs/一页结论_能做什么不能做什么.md](docs/一页结论_能做什么不能做什么.md)** | **十因素最终判定：能做什么（6 条）/ 不能做什么（8 条）/ 待验证（5 项），每条带数字与失效条件** |
| **[docs/短线收益率因素与分析框架.md](docs/短线收益率因素与分析框架.md)** | **影响因素优先级排序 + 每个因素的分析框架（指标 / 阈值 / 决策动作 / 代码落点 / 验证）** |
| [docs/节点交易模型.md](docs/节点交易模型.md) | 择时（节点）模型的拆解与可量化映射 |
| [docs/回测报告_v1.md](docs/回测报告_v1.md) | 真实日 K 回测结论与短板 |
| [docs/回测报告_v2_F1F8.md](docs/回测报告_v2_F1F8.md) | **情绪分位重标定（F1）× 可成交约束（F8）的 2×2 消融结果** |
| [docs/研究结果_v3_出场与因子.md](docs/研究结果_v3_出场与因子.md) | **F3 出场参数扫描（ATR 无效）、F4/F5 因子 IC、F10 样本外** |

## 安装

```bash
pip install -r requirements.txt
```

## 使用

```bash
# 离线自检（不需要联网，验证全流程）
python main.py demo

# 演示回测
python main.py backtest

# 联网生成信号报告（--date 省略时自动取最近交易日）
python main.py report --date 20261106 --top-n 20 --max-universe 30

# 下载回测股票池（中证1000 前 N 只，增量缓存，约 2 秒/只）
python main.py download-universe --n 150

# 全市场下载（可续传，自动跳过已下载）
python main.py download-universe --all data/cache/all_a_codes.txt --workers 8

# 日线双源质检（抽样对比 新浪 × 东财）
python main.py validate-data --all data/cache/all_a_codes.txt --n 10

# 真实日K回测（读取缓存股票池；默认同时跑"乐观/可成交"两版并输出执行偏差）
python main.py backtest-real --min-board 2 --hold 3

# 只用可成交口径 + 分位数情绪，快速验证前 300 只
python main.py backtest-real --limit 300 --sample --exec-mode executable

# 对照旧的固定阈值情绪口径
python main.py backtest-real --cycle-mode legacy --exec-mode optimistic

# 用同花顺 992/404 仓位替代情绪阶段仓位（需先 ths-download）
python main.py backtest-real --limit 300 --sample --cap-source ths --cap-mode blend

# F2 四型买点信号（替代涨停池 top3），配合 THS 仓位
python main.py backtest-real --limit 300 --sample --signal-mode entry --cap-source ths

# F2 重构版（OOS 选参）：弱转强 + 高开 3-5% + 持有 5 天 + 止盈 20%
python main.py backtest-real --limit 300 --sample --hold 5 --take-profit 0.20 ^
  --signal-mode entry --entry-gap 3,5 --entry-no-state-gate --cap-source ths

# F3 出场参数扫描：固定止损 vs ATR 止损 × R 倍数止盈（输出 output/tune_exit.csv）
python main.py tune-exit --limit 300 --sample --min-board 2 --hold 3

# F4/F5 因子检验：Rank IC + 分层收益（输出 output/factor_ic.csv / factor_layers.csv）
python main.py factor-ic --limit 300 --sample

# 因子方向体检：正向 / 反向 / 剔除（A2 动量、A5 涨停基因、A6 换手必须做）
# 输出 output/factor_sign.csv / factor_sign_summary.csv
python main.py factor-sign --limit 300 --sample --horizons 1,3,5

# F10 样本外：滚动训练/测试，训练段选出场参数、测试段评估（输出 output/walkforward.csv）
python main.py walk-forward --limit 300 --sample --min-board 2 --hold 3

# F1 验证：情绪阶段 -> 次日赚钱效应（单调性检验）
python main.py emotion-check --mode temperature

# F1 实战：同花顺 4 个读数 -> 状态/cap/打板权限（追加 output/emotion_ths.csv）
python main.py emotion-ths --daban 0.83 --zhaban -0.53 --zt 1.77 --extreme -2.5

# 同花顺代理面板复刻与预测力检验（输出 output/ths_proxy_series.csv / ths_proxy_summary.txt）
python run_ths_proxy.py

# F1 周期诊断：有没有可用周期、次日能否预测（ACF/频谱/正弦/停留/AR 样本外）
python main.py emotion-cycle --column S992_non_yizi
python main.py emotion-cycle --series output/ths_hist.csv --column 883992   # 真实指数

# 下载同花顺 883xxx 历史日线（2022 至今约 1174 天，本地缓存）
python main.py ths-download --start-year 2022

# 重下并逐年校验（v6→v2 回退；坏年份置 NaN；输出覆盖率+量级校验 output/ths_quality.json）
python main.py ths-download --start-year 2022 --repair

# 用同花顺补个股日线（只补缺口，不全市场重下；缓存 data/cache/ths_stock/）
python main.py ths-stock-fill --codes-file output/ths_real_missing_2021.txt --start-year 2021 --sleep 1.5

# 用真实同花顺指数复核门槛/分界/五分位/周期（输出 output/ths_hist_summary.txt）
python run_ths_hist.py

# 分档叠加回测：992 分位定仓位 + 404 开关 vs 满仓/半仓（输出 output/ths_overlay_summary.txt）
python run_ths_overlay.py

# F2 四型买点实测：T+1/T+3 收益 + 买点×情绪矩阵（输出 output/entry_types_summary.txt）
python run_entry_types.py

# F2 样本外验证（可传起止日期；输出 output/entry_types_oos_<start>_<end>.txt）
python run_entry_oos.py 2022-01-01 2023-12-31
python run_entry_oos.py 2019-01-01 2021-12-31

# F2 调参：固定信号集，扫仓位/出场（输出 output/entry_tune.txt）
python run_entry_tune.py

# F2 最佳配置的样本外回测（2022-2023；输出 output/entry_oos_bt.txt）
python run_entry_oos_bt.py

# F2 regime 条件化：992/404 开关 × 两个时期 + 逐年（输出 output/entry_regime.txt）
python run_entry_regime.py

# F2 全市场历史检验（1191 只等距样本，2019-2026；输出 output/entry_history.txt）
python run_entry_history.py 1200

# F3 MFE/MAE 与离场策略对比（IS/OOS；输出 output/exit_study.txt）
python run_exit_study.py

# 条件 IC：涨停池/触板池/弱转强池内部（输出 output/cond_ic_<start>_<end>.txt）
python run_cond_ic.py 2024-01-01 2026-11-06 1200

# F4 板块相对强度检验（行业等权板块；输出 output/sector_study.txt）
python run_sector_study.py 600

# F5 涨停池地位/辨识度/卡位检验（输出 output/leader_study.txt）
python run_leader_study.py 1500

# F5 龙头池策略回测（scan_leaders → T+1 买入；输出 output/leader_bt_*.txt）
python run_leader_bt.py 1000 2024-01-01 2026-11-06

# F5 否决层 A/B（entry 信号叠加 leader_veto；输出 output/leader_veto_ab.txt）
python run_leader_veto_ab.py 600

# F6 仓位/风险预算 A/B（风险定仓 / 回撤熔断 / 板块暴露；输出 output/position_study.txt）
python run_position_study.py 450

# F7 成本/换手实测（毛净收益、成本敏感性、持有期、最低佣金、冲击；输出 output/cost_study.txt）
python run_cost_study.py 443 2024-01-01 2026-11-06

# F8 可成交性实测（成交价假设、被挡样本、跳空、流动性分层、容量；输出 output/exec_study.txt）
python run_exec_study.py 440 2024-01-01 2026-11-06

# F9 排雷实测（尾部集中度、各标记收益、否决效果、板块亏损结构；输出 output/tail_study.txt）
python run_tail_study.py 400

# F10 数据与研究过程审计（数据质量、前视扫描、样本离散度、多重检验；输出 output/data_audit.txt）
python run_data_audit.py 400 150 5

# F11 季节效应实证："冬炒煤/夏炒电" 月历效应是否还在（输出 output/seasonality.txt）
py run_seasonality.py 800

# F12 主线识别：连续 ≥3 个月、月超额 >3% 的板块段（输出 output/theme_regime.txt）
py run_theme_regime.py 0.03 3 6
```

## 数据质量与双源校验

- **新浪 vs 东财**（通过 akshare 调用）实测（抽样 5~6 只、2024–2026）：成交额完全一致；日涨跌幅平均差异 <0.1%；前复权收盘价差 0.2~1.5%（复权基准不同，不影响收益率）；**成交量单位差 100 倍（新浪=股 / 东财=手）**。
- 已在 `DataFetcher` 中把东财成交量 ×100 统一为"股"。
- `python main.py validate-data` 会抽样质检并在 `output/data_validation.csv` 留明细；`backtest-real --validate 10 --strict` 可在回测前自动质检、不通过即终止。

## 回测结论

### v3：出场参数、因子 IC、样本外（详见 docs/研究结果_v3_出场与因子.md）

- **F3 出场参数 18 组全部为负**（−7.64% ~ −13.86%）；同止损下把止盈从 2R 提到 3R 更差（−7.64% → −10.76%）；ATR 止损（5~18% 自适应）反而更差 → **出场不是瓶颈**。
- **8 个日线因子在 1/3/5 日全部负 IC**：`amount_log` −0.072、`turnover_5d` −0.074、`ret_20d` −0.055（t 绝对值 7~12），即"追动量/追换手/追成交额"是负 alpha。
- **walk-forward 4 个窗口，样本外正超额仅 1/4（25%）**；训练段选参数与固定基线几乎无差异（−0.83% vs −1.00%），ATR 从未被选中。
- 结论：**入场逻辑（追涨停）本身没有优势**，下一步应重构入场（池内反向筛选 / 超跌反转），而不是继续调参。

> ⚠️ **2026-11 更正**：引擎仓位公式已修正（原公式把所有 ≥30% 的情绪仓位压成 30%）。修正后 v2/v3 的可成交收益为 **−13.73%**（原 −7.64%）、回撤 −18.65%；接入 THS 仓位（992+404）后为 **−12.44%**、回撤 **−17.42%**，超额 −26.71%。

> **F2 最终结论（2026-11）**：全市场 1191 只、2019-2026 事件级检验——**低吸/半路在三个时期全负**；**弱转强仅 2/8 年为正（2025/2026）**；**打板稳定为正但不可成交**。结论：**F2 在当前数据与执行约束下没有可部署的正期望入场**（参数、开关、样本外都试过）。

> **F4/F5 最终结论（2026-11）**：F4 行业 `RS_5` 对未来 3 日超额的 IC=**+0.0016（t=0.15）**、排名 5 日自相关 **0.001** → **RS 无预测力**，只能看结构（涨停家数/高度/断板/宽度）。F5 涨停池内**板块第 1 名 fwd3 +2.46%**（第 4 名 −6.92%），但改成 T+1 可成交后组合 **−47.16%（PF 0.78）**；把 F5 当否决层叠加到 entry 信号：回撤 −46.5%→**−34.2%**，收益 +20.8%→**−5.1%**（OOS 同向 −26.2%→−24.0% / +0.4%→−5.5%）→ **F5 只能做排序与风险档位，不能作为选股或否决的收益工具**。

> **F6 最终结论（2026-11）**：仓位层只能"缩放 + 止血"。**风险定仓 = 纯去杠杆**（收益/回撤同比例 0.86/0.87），Calmar 不变；**回撤熔断**把回撤从 −39.6% 压到 **−25.2%**，但 Sharpe −0.33→**−1.10**、交易 242→78；**板块暴露上限**零影响。决定性事实：同规则在 596 只样本 IS **+20.77%**、443 只样本 IS **−30.32%** —— **入场信号的样本不稳定度（±50pp）远大于仓位规则的效应（±5pp）**。

> **F7 最终结论（2026-11）**：本样本（440 只 / 684 信号）**毛边际仅 +0.08%（T+5）、T+1/T+3 为 −0.01%**，而往返成本 **0.30%** → **成本/毛 = 391%，成本是毛边际的 3.9 倍**。成本敏感性分水岭：×0.5（0.15%）**+6.00%** → ×1（0.30%）**−8.68%** → ×2（0.60%）**−25.50%**（每 0.15pp ≈ 15pp 收益）。**持有期是最强杠杆**：hold 2/5/10 = **−27.10% / −8.68% / +19.90%**，年摩擦 3.34%→1.74%。最低佣金只咬 8 万以下账户；冲击 <1bp 可忽略。

> **F8 最终结论（2026-11）**：**执行约束的意义完全取决于信号类型**。弱转强（涨幅 3–7%）**608/608 全部可成交**，"封板买不进"对它等于不存在；对**打板**才是致命的（v2 执行偏差 −7~−12pp）。对弱转强反而**延迟到次日开盘更优**：t 收盘 **−60.64%** → t+1 收盘 −53.72% → **t+1 开盘 −48.07%**（次日开盘中位低开 **−0.53%**，67.7% 低开/平开）。流动性分层：**L<3亿 +0.26%** 净 > XL −0.67% > XXL **−1.24%**（越冷越好）。容量上限：单笔 ≤1% 日额时，**500 万账户在 0.2 亿档需 6.25 天建仓** → 该策略资金上限约 **500~1000 万**。

> **F9 最终结论（2026-11）**：**F9 的收益只在分布尾端，不在均值**。否决组（58/596，9.7%）均值 +0.42% 与通过组 +0.59% 几乎相同，但**中位 −2.65% vs −0.71%、P5 −19.8% vs −14.1%、胜率 39.7% vs 46.1%**。有效标记：**严重异动 −11.63%（n=2）、异动预警 −9.91%（中位 −16.37%，胜率 28.6%）、换手>30% −2.73%、次新中位 −3.18%**；**被证伪**：近 3 日跌停 **+2.51%**、破 MA20×0.85 **+8.07%**（都是超跌反弹，不该否决）。**尾部并不集中**：最差 5% 交易仅占毛亏损 **11.5%**、亏损笔数 **57.5%** → 亏损是"均匀漏"（胜率+成本），不是少数灾难。**真正致命的是止损宽度与涨跌幅不匹配**：创业板/北交所止损率 **35.9%/33.3%** vs 主板 **14.3%**，最差 5 笔有 4 笔来自 20/30cm 板块。

> **F10 最终结论（2026-11）**：**数据干净，但统计功效不足**。数据质量：重复 0.0000%、涨跌幅不一致 0.00%、零成交 0.0007%、非正价 0、缺失交易日 18.4/688（停牌）。前视扫描 37 处**启发式**命中（`entry_exit.py` 4 处经查为"对已切片历史取最后一行"，属约定式安全）。**决定性证据是样本离散度**：同一策略、同一池、只换 150 只随机抽样 → 收益 **−27.98% / −10.07% / −38.95% / −32.59% / −43.94%**，**标准差 13.04%、极差 33.87pp**。**152 次试验 → Bonferroni α'=0.00033，预期假阳性 ≈7.6 个**。效应/噪声：**F7 降换手 3.61（稳健）**、F8 0.97（边缘）、**F1 0.35、F3 0.09（均在噪声内）**。

> **F11 最终结论（2026-11，`run_seasonality.py`）**：全量煤炭 33 只 / 电力 109 只、2019-2026、全A 等权（930 只等距抽样）做月历检验 —— **"冬炒煤"已无超额**：12-2 月月均超额 **+0.23%（t=0.12）**；煤炭真正的强势月在 **8 月 +7.51%（超额 +5.47%）/ 7 月 +5.27% / 9 月 +3.76%**，但 8 年样本里**没有任何一个单月显著（|t|≤1.62）**。**"夏炒电"是负超额**：6-8 月 **−1.71%（t=−1.73）**，正超额在 **3-5 月 +2.49%（t=+1.71）**，**5 月单月 +6.25%（t=+2.62）** 是唯一显著月份；6 月均值 −2.09% 但胜率 75% → 被 2026-06 单年 −20.01% 拖累。**兑现月才是硬规律**：煤 10 月超额 **−5.49%（胜率 12%）**、电 6 月 **−4.37%**。游资热度同样前移：电力涨停占比峰值 5 月 2.51% / 3 月 2.50%，煤炭 2 月 4.71% / 3 月 3.86%，均**不在**供暖季/盛夏。分两段看，电力 3 月超额 2.81%→**6.10%**、5 月 2.29%→**7.05%**、6 月 −3.02%→**−6.63%**，而煤炭 10 月 −9.42%→**+1.05%**（旧规律破裂）→ **季节只是标签，超额来自"预期发酵段"，兑现即反向**。

> **F12 主线识别（2026-11，`run_theme_regime.py`）**：全市场 5566 只、397 个行业标签、2021-01~2026-11，命中 **234 条「连续 ≥3 个月且月超额 >3%」的主线段**，覆盖 70/95 个月（74%）。**启动月高度集中在 4 月（53 条，23%）**，4-6 月合计 107 条（46%）；**结束月集中在 6 月（48 条，21%），6-8 月合计 109 条（47%）**；**10 月新启动仅 5 条（2%）** 为全年最空窗。累计超额 >50% 的强主线寿命 **3-7 个月（中位 4）**。主线更替：2021 双碳+资源（焦煤 7 个月 +237%、磷化工 6 个月 +239%、氟化工 +193%）→ 2022 稳增长与煤炭二波（房屋建设 +88%、煤炭开采 +115%）→ 2023 AI/算力（游戏 +86%、通信网络设备 +65%）→ 2024 红利（火电 3-6 月 +21%、国有大行 6-8 月 +21%）→ 2025 军工+算力硬件+贵金属（地面兵装 +56.5%、通信线缆 7 个月 +135%、贵金属 +92%）→ 2026 半导体全链（半导体设备 +144%、材料 +141%）。→ **能进口诀的是「窗口」不是「品种」：四月定主线、六至八月兑现杀、十月空窗、十一月至二月跨年。**

> **F12 验证（2026-11，`run_theme_verify.py`）**：① **参数稳健性**：3%/3 月（234 条）、3%/4 月（53 条）、5%/4 月（24 条）三组下，**4 月启动占比 23% / 25% / 38%**、**6-8 月结束占比 47% / 53% / 75%**、**10 月启动仅 2% / 2% / 4%**，窗口结论稳健；**12 月启动 9%-13%（跨年起点），但 1 月并不集中（0-9%）** → 上轮"一二月躁动"的说法要修正为"12 月建仓、1-2 月延续"。② **可交易性**（月末按上月超额选 5 个板块等权持有一个月，扣 0.30% 往返）：**追最强 −55.5%（毛 −45.6%、年化成本 3.4%、回撤 −74.8%）、只做刚启动 −55.5%、只做第 2-3 个月 −39.9%、反转抄弱 −7.1%，全部跑输全A 等权 +69.1%**；全A 只做 11-3 月年化 3.4%、只做 4-5 月 0.4%（买入持有 9.3%）→ **主线识别只能当"换方向的风险日历"，不能当轮动信号**；且 6-8 月主线结束 ≠ 市场下跌（全A 6/7/8 月月均 +2.28%/+2.10%/+2.04%）。

> **数据重下与更正（2026-11-17）**：用 `ths-download --repair` 重下 7 个指数并逐年校验（`close>0.05`、`|pct|>30% 占比≤10%`、**`日涨幅 std ≥0.5pp`**）。结果：**883992（1123 天）与 883404（1029 天）全程可用**；**883986/883988 仅 2025-01 起（451 天）**；**883987 仅 2022+2026（450 天，2023-2025 被重置到 1000、std 低至 0.0001）**。据此 **`986−992` 由 +0.05pp 修正为 +0.97pp（与复刻 +0.94pp 一致），上一轮"复刻放大"的更正作废**；987 相关派生量（打板赔率）在 2023-2025 不可用。**992/404 的阈值与结论不受影响**（P20 −0.79 / P40 +0.31 / P60 +1.34 / P80 +2.46）。

> **个股 2021 起数据能否用同花顺补齐（2026-11-17 实测）**：接口 `v6/line/hs_{code}` 可用，**价格与本地一致**（600000/688981 完全相同，300750 差 0.05%）；但**深市高频请求 502 达 60%**（15 连发仅 6 成功）。**本地 2021 起已基本完整**：清单 5577 只中"2021 不足 200 天"1577 只，其中 **988 只是 2021 年后上市（本无 2021 数据）**、587 只本地无 pkl（多为新股/退市）、**真缺口仅 1 只（000670，且该股 2021 全年无交易，THS 同样只从 2022-08 起）**。结论：**能补，但没必要全市场重下**（估 3 万次请求 ≈3.3 小时 + 60% 失败率）；只在局部缺口时用 `ths-stock-fill` 补。

### v2：执行假设与情绪重标定（详见 docs/回测报告_v2_F1F8.md）

- 300 只等距样本、2024-01~2026-11、2 板 + 持有 3 天，同一批信号跑两种执行：
  - 乐观（v1 口径，收盘买封板）：**+4.75%**
  - 可成交（封板买不进）：**−7.64%** → 执行偏差 **−12.39pp**，交易数减少约 17%
- 情绪分类从固定阈值改为 60 日分位温度：`repair` 从 379 天降到 67 天，退潮从 51 天升到 102 天；收益贡献 **+4.6 ~ +10pp**。
- 同池等权买入持有基准 **+14.26%**，最好一版超额 **−9.51pp**。
- 结论：**先修执行假设，再谈选股因子**；v1 的正收益主要来自"收盘买封板"的不可成交假设。

### v1（详见 docs/回测报告_v1.md）

- 150 只中证1000样本、2024-01~2026-11：最优配置收益 **+12.5%**、回撤 **-8.9%**、夏普 0.50、盈亏比 1.19。
- 但同池等权买入持有 **+21.0%**，**超额 -8.5%** → 当前策略**尚未跑赢基准**（风控更好，但无 alpha）。
- 主要短板：样本非全市场、缺日内数据、情绪分类器偏 repair、执行偏乐观。

## 数据源与限流

- 行情默认走**东方财富（akshare em）**；当东财 `push2` 限流时，自动**熔断并降级到新浪源**（`stock_zh_index_daily` / `stock_zh_a_daily`）。
- 涨停/跌停/炸板池走东财 `push2ex`，支持最近交易日。
- 龙虎榜：akshare（东财）+ tushare 交叉校验（未配置 token 自动降级）。
- `--max-universe` 控制候选数量，避免请求过多触发限流；`config.yaml` 的 `request_interval` 控制请求间隔。

> 注：新浪源无 `pct_chg` 列，已自动由收盘价推算。


## 配置

编辑 `config/config.yaml`：

- `tushare.token`：填入 tushare pro token 后启用龙虎榜双源交叉校验；留空则自动降级为纯 akshare
- `deviation_benchmark`：偏离值基准指数（已固定写死）
- `position.cycle_cap`：各情绪周期总仓位上限

## 目录结构

```
config/            配置
docs/              知识文档（需求说明书）
src/data/          数据层（akshare + tushare）
src/factors/       因子层
src/strategy/      策略层
src/backtest/      回测层
src/output/        输出层
tests/             测试
main.py            入口
```

## 关键口径

涨跌幅偏离值 = 个股区间涨跌幅 − 基准指数区间涨跌幅（同期）

| 板块 | 基准指数 |
|---|---|
| 沪市主板 | 000002 上证A股指数 |
| 深市主板 | 399107 深证A股指数 |
| 北交所 | 899050 北证50 |
| 创业板 | 399102 创业板综合指数 |
| 科创板 | 000688 科创50 |

严重异动：10 日偏离值 ≥ +100% 或 30 日偏离值 ≥ +200% → 停牌核查风险，禁买。

## 测试

```bash
py tests/test_core.py                    # 核心口径（板块映射 / 偏离值 / 仓位）
py tests/test_sentiment_temperature.py   # F1 情绪温度 + F8 可成交约束
py tests/test_exit_rules.py              # F3 ATR 止损 / R 倍数止盈 / 时间止损
py tests/test_research.py                # F4/F5 因子 IC 与分层
py tests/test_selection_weights.py       # 选股权重可配置与归一化
py tests/test_ths_proxy.py               # F1 同花顺代理面板（992/987/986/404）
py tests/test_cycle_model.py             # F1 周期诊断（ACF/正弦上限/停留/AR 样本外）
py tests/test_overlay.py                 # 分档叠加回测（无未来函数/成本/指标）
py tests/test_entry_rules.py             # F2 四型买点 / 盈亏比 / 入场闸门
py tests/test_leader_gate.py             # F5 地位打分 / 闸门（板块第1、身位差、位置惩罚）
py tests/test_portfolio.py               # F6 仓位/风险预算（凯利、风险定仓、熔断、板块暴露）
py tests/test_cost_model.py              # F7 成本模型（往返费率、最低佣金、冲击、年摩擦）
py tests/test_liquidity.py               # F8 可成交性（一字/封板/跌停、参与率、容量、OPEN 成交价）
py tests/test_universe.py                # 可复现抽样（同 N 同一份名单 + 缓存）
py tests/test_tail_risk.py               # F9 排雷（次新/异动/停牌/破位 + 尾部集中度）
py tests/test_data_audit.py              # F10 数据审计（脏数据/前视扫描/离散度/显著性）
py tests/test_ths_index.py               # 同花顺指数下载（v6→v2 回退 + 逐年校验）
py tests/test_ths_stock.py               # 同花顺个股补数（JSONP 解析 + 覆盖判定）
py tests/test_strong_score.py            # 13.2 强势股 11 因子评分（缺失项归一 / 分级 / 突破关键位）
py tests/test_vol_pullback.py            # G4 缩量回踩不破（量比<0.8 + 触及 MA5 + 收盘不破）
py tests/test_turn_signals.py            # 7.7 情绪拐点（emo_bottom_signal / emo_top_signal）
py tests/test_sector_scores.py           # sec_strength_score / sec_counter_score（横截面分位加权）
py tests/test_risk_events.py             # 12.1 四事件排雷（解禁/减持/质押/商誉比例 + 闸门）
py tests/test_accounts.py                # 1.6.4 三账户隔离（跨账户调拨默认拒绝）
py tests/test_first_board_grade.py       # C6 首板分档（低位/中位/高位·反包 + playbook）
py tests/test_concept_heat.py            # I2/I5 概念集中度（命中家数 / 去重并集）
py tests/test_chain_heat.py              # I5 产业链传导（涨停+炸板双口径 / 风口 / 行业兜底 / 缓存合并）
py tests/test_hithink_contract.py        # 同花顺官方 API 契约（路径/参数名离线锁定，无需 Key）
py tests/test_position_book.py           # 纸面持仓账本（T+1 可卖 / FIFO / 库存股 / 4 只上限 / ST 额度）
py tests/test_paper_broker.py            # 纸面撮合（一字板买不进 / 开板回封可成交 / 跌停卖不出 / 最低佣金）
py tests/test_in_trade.py                # 盘中风控（浮亏 -10% / 单日 -20% 停机 / 连亏暂停 / 流动性 / 负面消息）
py tests/test_post_attribution.py        # 事后归因（止损统计 / 回撤归因 / 集中度 / 信号-成交 / IC）
py tests/test_signal_combiner.py         # 信号合成（z-score / IC 加权 / 样本不足退等权 / 取前 N）
py tests/test_metrics_extra.py           # 绩效扩展（Sortino/Calmar/最大连亏/换手）+ 前视自检 + 开板回封
py tests/test_paper_store.py             # 纸面账户持久化（state 往返 / 权益同日覆盖 / 成交追加）
py tests/test_joint_rank.py               # 联合排序（13.2 反向分 × G4 回踩 / 权重 / 回踩过滤 / 缺数据）
```

## 风险提示

本模型仅用于研究与教学，不构成投资建议。实盘交易有风险，盈亏自负。
