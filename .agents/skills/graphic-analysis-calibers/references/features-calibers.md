# 34 项功能的口径（按 `docs/功能清单.md`）

> `docs/功能清单.md` 由 `src/web/features.py` 自动生成（`py scripts/gen_web_features.py`），**禁止手改**。
> 本文件是它的「口径视图」：补上每项功能的**数据源 / 关联阈值 / 产物 / 出处**，不重复定义数字。
> 分组与条目编号：复盘 12 / 研究·因子 8 / 数据运维 8 / 研究结论 6，共 34 项（12 项手机可一键）。

## A. 复盘（12 项，手机可一键）

| 功能 | 入口 / 命令 | 数据源与口径要点 | 关联阈值 / 产物 | 出处 |
|---|---|---|---|---|
| 每日复盘 | `scripts/run_review_auto.py`<br>`py run.py run_review_auto {date}` | 涨停池=官方 THS、炸板/跌停=THS、指数=新浪、个股日线=THS 前复权、基准指数=腾讯、行业概念=THS 缓存；自动判交易日 | 26 因素 M/I/C/X；T/ΔT 读**官方序列**；产物 `output/review_<date>_ths.txt` | §15.3、§16.6、复盘脚本说明 六 |
| 快速复盘 | `--fast` | 同上但用本地缓存、跳过补数；C5 位置读 pkl → **可能少 1~2 个交易日** | 产物同上（报告内标注 `--fast`） | 复盘脚本说明 一 |
| 历史日复盘 | `scripts/run_review_hist.py`<br>`py run.py run_review_hist {date}` | THS 历史涨停池；连板=昨∩今；成交额=THS 年度线（北证用东财） | 资金流/龙虎榜/外围 ETF/新闻/T-ΔT 标 **N/A**；产物 `review_<date>_hist.txt` | 复盘脚本说明 一 |
| 本周复盘 | `scripts/run_weekly_review.py` | 周区间基准 = **区间前一交易日收盘**；读 `run_weekly_rank.py` 结果 | 产物 `weekly_review_<date>.txt` | 复盘脚本说明 六 |
| 本周涨幅榜 | `scripts/run_weekly_rank.py` | 官方区间口径全市场周涨幅 + ratio10/ratio30（含 n）+ 红线级别 | 产物 `weekly_rank_<date>.txt` | 复盘脚本说明 六、`deviation.md` §7 |
| 盘中实时 | `scripts/run_intraday_main.py` | 盘中快照：涨停池→主线筛选→实时价补今日；量能按 ρ(t) 外推 | **盘中口径 ≠ 收盘口径**，15:05 前不入库（`run_pool_history_official` 守卫）；产物 `intraday_main.txt` | 复盘脚本说明 一、四·附四 |
| 纸面账户 | `scripts/run_paper_step.py`<br>`--enter` 才建仓 | 撮合：一字板买不进 / 开板回封可成交 / 跌停卖不出 / 最低佣金 5 元 / T+1 | 风控见 `in_trade`；产物 `paper_step_<date>.txt` + `data/cache/paper/` | `trading-rules.md` §7~8 |
| 红字 / 要闻 | `scripts/run_news_red.py 24` | 同花顺红字 + 财联社电报（24h，含 sign） | 产物 `news_red_<date>_<hhmm>.txt` | 产物说明 §三 |
| 字辈检验 | `scripts/run_name_meme_check.py` | 名称梗在涨停池命中率 vs 全 A 名称占比 + 二项检验；`--scan` 全字扫描 | 产物 `name_meme_check.txt`、`all_a_names.json` | 复盘脚本说明 一 |
| 补池历史 | `scripts/run_pool_history.py --days 75` | THS 池历史；抓完**自动** `recompute_lianban`；日历优先官方 `trading-days` | 连板口径见 `caliber-index.md` §1-13；产物 `pool_history_ths.json` | 复盘脚本说明 四·附 |
| 财务 C1~C4 | `scripts/run_fin_metrics.py --date {date}` | 财务=新浪、估值=腾讯、解禁与大事=THS F10；同时写 PE/PB 快照 | 分位窗口见 `config: valuation`；产物 `fin_metrics.json`、`pe_history.csv` | 复盘脚本说明 一 |
| 计划（dry-run） | `--dry-run` | 只打印复盘计划，**不抓数据**、不写产物 | — | 功能清单 A 组 |

## 说明：本组共同的三条口径

1. **T/ΔT 只认官方序列**：`run_pool_history_official` → `sentiment_history.csv`；缺失日才回退抓取序列，且报告必须标注来源。
2. **涨停池与统计不可混用**：`pool` 含北交所/ST，`limit-up-statistics` 口径更窄（见 `data-source.md` §5）。
3. **盘中抓的数据不能当收盘口径**：15:05 前抓的 `statistics` 是残缺快照（实测 12-01：盘中 T=68.2 vs 收盘 T=55.6）。

## B. 研究 / 因子（8 项，电脑端）

| 功能 | 入口 / 命令 | 数据源与口径要点 | 关联阈值 / 产物 | 出处 |
|---|---|---|---|---|
| 回测引擎 | `src/backtest/engine.py`<br>`py main.py backtest --hold 3` | 日线、T+1、涨跌停、费用、滑点；`check_lookahead()` 前视偏差告警 | `config: backtest.*`；`allow_open_board_rebuy` 默认 **False**（旧口径） | 任务映射表 §5 |
| 样本内外 | `scripts/run_walkforward.py` | IS/OOS 切分 + 多重检验；结论门槛「效应/噪声 **>2**」 | 产物 `walkforward*.csv` | 一页结论 §7 |
| 因子 IC | `src/research/factor_ic.py`<br>`py main.py factor-sign --limit 300 --sample` | 逐因子方向与显著性；必须过「横截面 + 按天 cluster」两道检验 | 产物 `factor_*` | §13.2 |
| 回踩实测 | `scripts/run_pullback_study.py 300` | G4 缩量回踩：量比 < 0.8 且最低价触及 MA5（容差 1%） | `config: entry.vol_pullback` | 9.3 G4 |
| 首板分档 | `src/factors/status.py: first_board_grade` | 低位 / 中位 / 高位·反包（位置、20 日涨幅、20 日涨停数、历史最高板） | `config: status.first_board`；`dev_warn_ratio` 0.80 → 禁隔夜红线 | 附录 A、C6 |
| 联合排序 | `src/signal/joint_rank.py` | 13.2 **反向**强势分 × G4 回踩；权重 0.7 / 0.3 | `config: signal.joint_rank.direction = reverse` | 13.2.2、9.3 G4 |
| 事后归因 | `src/risk/post_attribution.py` | 止损统计 / 回撤归因 / 集中度 / 信号-成交匹配 / IC | 复盘 I7 段自动输出 | 任务映射表 §6 |
| 成本与容量 | `src/research/cost_model.py` | 往返费率、最低佣金 5 元、平方根冲击、容量（参与率 1%） | `config: backtest` / `paper.min_fee`；`tradability.capacity` | 1.7 X5/X6 |

> 本组共同口径：**任何结论必须能追到脚本或 `output/` 报告**，否则降级为 `[需回测校准]`（§0.4 规则 3）。

## C. 数据运维（8 项，跑一次管很多天）

| 功能 | 入口 / 命令 | 数据源与口径要点 | 产物 | 出处 |
|---|---|---|---|---|
| 下载历史 K 线 | `download_hist_2024_2026.py 300` | THS 逐股按年抓**前复权**日线，断点续传 | `{code}_THS{date}.pkl` | 复盘脚本说明 一 |
| 数据预取（补日线/指数/名称） | `scripts/run_review_prefetch.py {date}` | 涨停+炸板+跌停代码 → 补日线；刷新 5 个基准指数（腾讯）；刷全 A 名称 | `prefetch_<date>.log` | 复盘脚本说明 一 |
| 官方 K 校正 | `scripts/run_hithink_sync.py {date} --reuse` | 用官方 `daily-k-10d` 找不一致 → 官方前复权替换最近 10 日；无 Key 跳过 | `output/hithink_sync*` | 复盘脚本说明 2'（v7.05） |
| 官方全量 dump | `scripts/run_hithink_dump.py --kind daily-k --check` | `daily-k`（10 年）/ `daily-k-10d` / `adjustment-factors`（复权事件）；预签名 5 分钟有效 | `hithink_dumps/*.parquet` | 同花顺官方API说明 |
| 板块映射 | `scripts/run_hithink_sectors.py` | 5,584 只 × 概念/行业/地域；**概念可替代（交集 99.2%），行业不可替代** | `hithink_sectors.json` | §16.6、官方API说明 |
| 个股三字段反查 | `scripts/run_ths_concepts.py --workers 3` | 5,657 只 THS F10 反查（概念/地域/三级行业） | `ths_stock_concepts.json`、`ths_industry_map.json` | 复盘脚本说明 一 |
| 产业链成分 | `scripts/run_chain_fetch.py --source hithink` | `chain_map` 主题→环节→概念标签 → 成分股；THS→东财→新浪 自动降级 | `chain_members.json` | `config: chain_map` |
| 基准指数 | `scripts/legacy/run_review_index.py` | 000002 / 399107 / 399102 / 000688 / 899050，**严格不替代**：取不到就 `dev=N/A` | `data/cache/index_dev/*.csv` | 官方依据 §2.4 |

> 本组共同口径：**换数据源 ≠ 换指数/换口径**；`run_*_index` 与基准指数相关脚本尤其如此。

## D. 研究结论（6 项，文档）

| 功能 | 入口 | 里面有什么 | 不要当 |
|---|---|---|---|
| 知识底座 | `docs/A股短线交易知识问答.md` | 26 因素体系、编号/阈值口径、附录 E 代码落点、附录 F 数据口径 | ❌ 完整修订史（在 `修订记录.md`） |
| 任务模块映射 | `docs/任务模块映射表.md` | 65 项任务 ↔ 模块 ↔ 状态（✅/⚠️/❌） | ❌ 交易规则 |
| 官方依据 | `docs/官方依据/` | 三所《交易规则（2026 修订）》原文 + 判据对照（含暂缓实施条文） | ❌ 参数表 |
| 复盘脚本说明 | `docs/复盘脚本说明.md` | 数据流、每步命令、产物、连板/官方池口径、审计发现 | ❌ 阈值依据 |
| 手机 APP 说明 | `docs/手机APP使用说明.md` | 安装 / 界面 / 排查 | ❌ 后端口径 |
| 外网部署 | `docs/外网部署.md` | GitHub Pages + Cloudflare Tunnel | ❌ 内网数据口径 |

## 附：按功能找「口径」的最短路径

```
功能名  → docs/功能清单.md 找入口命令
        → 本文件对应行 看数据源/阈值指针
        → 数据源细节 → data-source.md
        → 偏离/异动   → deviation.md
        → 规则/仓位   → trading-rules.md
        → 仍不确定   → 主文档 §0.4/§0.5 + config 对应键
```

