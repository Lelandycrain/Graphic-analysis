# A股短线交易研究与复盘系统

把「A 股短线交易的知识体系（26 因素：宏观 M / 中观 I / 标的 C / 执行 X）」落成
**可复算的代码 + 每日复盘流水线 + 手机端**。

> **定位先说清**：这是一个**研究与复盘工具**，不是自动交易系统。
> * 没有下单接口（信号 → 人工执行）；
> * 历史回测**没有跑赢同池等权基准**（详见 [docs/一页结论_能做什么不能做什么.md](docs/一页结论_能做什么不能做什么.md)）；
> * 目前真正可用的产出是：**风险排除**（严重异动/解禁减持/流动性）、**结构性描述**（情绪/主线/产业链）、
>   以及**每天 3~7 分钟出报告**的流水线。

---

## 一、功能总览

完整清单（34 项 / 4 组，标注哪些能在手机一键跑）见 **[docs/功能清单.md](docs/功能清单.md)**，
其唯一来源是 `src/web/features.py`（App / 网页 / 文档三处共用）。

| 组 | 代表能力 |
|---|---|
| **复盘（12 项，手机可一键）** | 每日复盘（26 因素）、快速复盘、历史日、周复盘 + 周涨幅榜、盘中快照、纸面账户、红字要闻、字辈检验、补池历史、财务 C1~C4、dry-run |
| **研究 / 因子（8 项，电脑端）** | 回测引擎、样本内外、因子 IC、缩量回踩实测、首板分档、联合排序（13.2 反向分 × G4 回踩）、事后归因、成本容量 |
| **数据运维（8 项，电脑端）** | 历史 K 线下补、复盘预取、官方 K 校正、官方全量 dump、板块映射、个股三字段反查、产业链成分、基准指数 |
| **研究结论（6 项）** | 知识底座、任务映射、官方依据、脚本说明、手机 APP 说明、外网部署 |

**技术栈**：Python 3.10+（pandas / numpy / requests / pyyaml / pymysql / sqlalchemy），前端零依赖（原生 HTML/CSS/JS）；数据层用本地 MySQL（见下「数据库层」）。
数据源按 `src/data/source_priority.py` 分级：**同花顺官方 API > 同花顺网页 > 东财 > 新浪/腾讯/baostock**。

---

## 二、目录结构

```
.
├─ run.py                  ★ 统一命令入口（所有脚本经它调用）
├─ main.py                 研究/回测/因子 CLI（argparse 子命令）
├─ app_server.py           手机端后端（标准库 HTTP，零依赖）
├─ run_server.bat           ★ 统一启动入口（双击弹菜单：内网/外网/自检/打开；纯 ASCII 壳，逻辑在 scripts/run_server.py）
├─ requirements.txt
├─ config/config.yaml      唯一配置（阈值/权重/仓位，[硬约束] 见文档 §0.4）
├─ src/                    库代码（只被 import，不直接运行）→ src/README.md
│  ├─ data/                数据源与清洗
│  ├─ factors/             因子（M/I/C/X 层）
│  ├─ strategy/            规则与策略
│  ├─ backtest/            回测引擎/指标
│  ├─ research/            研究工具（成本/流动性/IC）
│  ├─ risk/                盘中风控 + 事后归因
│  ├─ signal/              信号合成 + 联合排序
│  ├─ paper/               纸面账户（持仓账本/撮合/持久化）
│  ├─ output/              日报/输出
│  └─ web/                 后端任务层 + 功能清单（tasks.py / features.py）
├─ scripts/                ★ 全部可执行脚本（复盘/数据/研究/下载）→ scripts/README.md
│  ├─ check_doc_conventions.py  文档约定自检
│  ├─ gen_web_features.py       功能清单生成（docs/功能清单.md + web/features.json）
│  ├─ build_apk.py              无 Gradle 构建 APK
│  └─ legacy/                   已归档的旧脚本
├─ web/                    前端静态（PWA / 安卓壳共用）→ web/README.md
├─ android/                安卓薄壳（WebView）→ android/README.md
├─ docs/                   全部文档 → docs/README.md（索引）
├─ .agents/skills/         项目级 Agent Skills（口径手册）→ graphic-analysis-calibers/SKILL.md
├─ tests/                  单元测试 → tests/README.md
├─ data/macro/             静态参考数据（政策/事件/渗透率历史）
└─ .github/workflows/      CI（测试 + Pages 部署 + 打 tag 出 APK）
```

> `data/cache/`、`output/`、`dist/`、`.tools/`、`cloudflared.exe` 均**不入库**（体积大或本地环境）。

### 数据库层（v7.54 新增，唯一数据层）

本地 MySQL `Graphic_analysis_data`（**46 表**，utf8mb4）统一管理取数，替代散落的 pkl/json/csv：

- `src/data/schema.sql`（46 表 DDL）｜`scripts/init_db.py` 建库建表（幂等）
- `src/data/db.py` 连接（密码走 `.db_key` 或 `DB_PASSWORD`，**不入库**）；新增依赖 `pymysql`+`sqlalchemy`
- `src/data/repo.py`：**库优先、接口兜底** 的 `get_data()`（30 个每日预取型数据项）+ 取数状态机 `t_fetch_task` + `startup_backfill()`
- `src/data/store.py`：`upsert_df`（业务唯一键幂等写入）
- `src/data/dispatch.py`：多源降级门面（按 `source_priority.FIELDS`）；`ondemand.py`：按需表取数入库（基金/期货持仓/期权等）
- `src/data/bootstrap.py`：启动补齐（`app_server.py`/`main.py` 启动时**后台**补 pending/missing，不阻塞）
- `src/data/query.py`：**库优先查询层**（纯库；报告/功能函数统一从这里读，库缺时经 repo 现场补取）
- `scripts/migrate_legacy.py`（旧缓存→库）｜`migrate_dump_10y.py`（官方10年日K）｜`backfill_limit_up_pool.py`（涨停池官方回补）
- 首次部署：`py scripts/init_db.py` 建库；`.db_key` 放 MySQL root 密码（已 gitignore）

> 口径不变：数据仍按 `src/data/source_priority.py` 分级（THS > EM > 新浪/腾讯/baostock）；库只是**缓存与唯一存取层**，取不到时按原降级链回退接口。

---

## 三、快速开始

```bash
pip install -r requirements.txt
```

### 1) 跑一次复盘（最常用）

```bash
py run.py review                    # ★ 一键：按当前时间自动选 盘前/盘中/盘后/周（周末=周复盘）
py run.py review 20261127           # 指定日期
py run.py review --phase post       # 强制某个时段：pre / intra / post / weekly
py run.py review --open             # 生成后直接打开 HTML 报告
```

### 1.5) 一键「强制取全量数据 + 出深度报告」

需要**当天/某天数据完整无缺**时（例如换机器、清库后、或怀疑某表缺失），改用这一条：

```bash
py refresh_review.py                    # 今天：①近10日全A日线 → ②强制刷新当日全部预取项 → ③深度复盘(自动打开)
py refresh_review.py 20261207           # 指定日期
py refresh_review.py 20261207 --phase post --no-open
py refresh_review.py --dry-run          # 只打印三步命令，不执行（秒回）
py refresh_review.py --no-dump          # 跳过①（平时没必要重下 dump）
py refresh_review.py --no-backfill      # 跳过②
```

三步含义见脚本头部注释；第②步等价于 `py run.py backfill --force --days 1 --segment after`，
第③步等价于 `py run.py review <日期> --phase post --deep`。

产物一律 **txt + md + html** 三份同源（`output/`）：

| 时段 | 前缀 | 说明 |
|---|---|---|
| 盘后 | `review_template_<date>` | 沿用历史命名（A~H 全量） |
| 盘中 | `review_intra_<date>` | 同一模板、盘中口径（池子家数，不用 statistics） |
| 盘前 | `review_pre_<date>` | 外围 + 竞价提示 |
| 周 | `review_weekly_<date>` | 情绪序列 5 日 + 周主线 |

传统完整复盘（26 因素明细，3~7 分钟）仍然保留：

```bash
py run.py review_auto 20261127      # → output/review_20261127_ths.txt
py run.py review_auto --dry-run     # 只看计划，不抓数据（5 秒）
py run.py review_fast 20261127      # 用本地缓存，快 1~2 分钟
```

### 2) 看有哪些命令

```bash
py run.py --list                    # 列出全部 100+ 命令
py run.py <名> -h                   # 单个命令的帮助
```

> 脚本已全部收进 `scripts/`；`run.py` 统一处理 cwd、`sys.path` 与脚本间互相 import，
> 因此 **`py run.py <名>` 等价于原来的 `py <脚本名>.py`**，且不需要关心当前目录。

### 3) 手机端（局域网）

```powershell
py app_server.py            # 或双击 run_server.bat → 选 1（内网）
# 手机连同一 Wi-Fi，打开终端打印的 http://192.168.x.x:8000/
```

也可以装成 App：浏览器「添加到主屏幕」（PWA），或下载本机 APK（`http://电脑IP:8000/app.apk`）。

手机上还能直接看**图文版报告**（网页排版，不是纯文本）：

- App / 浏览器首页 →「复盘报告 · 图文版」→ 点「一键（按时段）」或 盘前/盘中/盘后/周；
- 或直接访问 `http://电脑IP:8000/report?phase=auto`（`&date=YYYYMMDD` 指定日期，`&fresh=1` 强制重算）；
- 生成结果同时落 `output/review_*_<date>.html`，10 分钟内重复打开秒开。

### 4) 外网（不在同一 Wi-Fi）

前端托管到 **GitHub Pages**（`web/` 目录，CI 自动部署），后端用 **Cloudflare Tunnel** 出公网：

```powershell
# 双击 run_server.bat → 选 2（外网；等价 run_server.bat wan）
# → 输入 APP_TOKEN → 得到 https://xxx.trycloudflare.com
# 在 Pages 页面点右上角「未连接」→ 填隧道地址 + 口令
```

详见 **[docs/外网部署.md](docs/外网部署.md)**（含安全红线：公网模式强制 `APP_TOKEN`）。

### 5) 研究 / 回测

```bash
py main.py factor-sign --limit 300 --sample        # 因子方向体检（IC）
py main.py backtest-real --limit 300 --sample --exec-mode executable
py run.py pullback_study 300                       # 缩量回踩实测
py run.py walkforward                              # 样本内外
```

---

## 四、关键口径

**涨跌幅偏离值 = 个股区间涨跌幅 − 基准指数区间涨跌幅**（同期，含复利；交易所口径）

| 板块 | 基准指数 |
|---|---|
| 沪市主板 | 000002 上证A股指数 |
| 深市主板 | 399107 深证A股指数 |
| 创业板 | 399102 创业板综合指数 |
| 科创板 | 000688 科创50 |
| 北交所 | 899050 北证50 |

- **严重异常波动**：10 日偏离 ≥ +100%（北交所 +150%）或 30 日偏离 ≥ +200%（+300%）→ 停牌核查风险，禁开仓；
- **异常波动**：3 日偏离达板块阈值（主板 ±20% / 双创 ±30% / 北交所 ±40%）；
  10 日内 **4 次**（主板）或 **3 次**（双创、北交所）同向 → 亦构成严重异动；
- 全部阈值与条号见 [docs/A股短线交易知识问答.md](docs/A股短线交易知识问答.md) 第 12 章 + [docs/官方依据/](docs/官方依据/)。

---

## 五、文档导航

**先读这三份**（30 分钟建立全局）：

| 文档 | 作用 |
|---|---|
| [docs/一页结论_能做什么不能做什么.md](docs/一页结论_能做什么不能做什么.md) | **结论先行**：能做 6 条 / 不能做 8 条 / 待验证 5 项，每条带数字 |
| [docs/功能清单.md](docs/功能清单.md) | **34 项功能全表**（自动生成，手机端同一份） |
| [docs/任务模块映射表.md](docs/任务模块映射表.md) | 65 项任务 ↔ 模块 ↔ 实现状态（含缺口） |

完整文档索引见 **[docs/README.md](docs/README.md)**（知识底座 / 26 因素专项 / 研究结果 / 工程文档 / 官方依据）。

口径手册（项目级 Agent Skill，Cline/Codex/Cursor 通用）：
**[.agents/skills/graphic-analysis-calibers/SKILL.md](.agents/skills/graphic-analysis-calibers/SKILL.md)**

---

## 六、测试与自检

```bash
py -m pytest tests -q                            # 全量（部分需本地缓存/联网）
py -m pytest tests/test_strong_score.py -q       # 单个
py scripts/check_doc_conventions.py              # 文档约定（第 0 章口径自检）
py scripts/gen_web_features.py --check           # 功能清单未漂移
py scripts/check_staged_paths.py --all           # 仓库里没有临时/运行态文件
```

CI（`.github/workflows/build.yml`）只跑**纯逻辑子集**（不依赖 `data/cache` 与外部接口），
并额外做上面三项自检。

### 提交守卫（建议每个克隆启用一次）

```bash
git config core.hooksPath .githooks
```

之后提交时会自动拦下：根目录 `_*`、`tmp_*`、`output/`、`data/cache/`、`dist/`、
`.tools/`、`android/build/`、`__pycache__`、`*.pyc`、`cloudflared.exe`、`.hithink_key`。

> 注意：`.gitignore` 只阻止**提交**，不阻止**产生**。调试输出请写到 `%TEMP%`
> （如 `$env:TEMP\ga\x.txt`），不要写进仓库。

### 推送失败（GitHub 直连超时）

本机直连 `github.com` 可能超时（`curl -m 6 -o NUL -w '%{http_code}' https://github.com`
返回 `000`，`git push` 报 `Connection was reset`）。若本机有代理（如 `127.0.0.1:7897`）：

```powershell
git config --global http.proxy http://127.0.0.1:7897        # 全局（一劳永逸）
git -c http.proxy=http://127.0.0.1:7897 push origin main     # 或只给本次命令
```

换网络 / 关闭代理后记得撤销，否则直连也会被指向已关闭的代理：

```powershell
git config --global --unset http.proxy
```

验证同步：`git ls-remote origin refs/heads/main` 应与 `git rev-parse HEAD` 相同；
`git status -sb` 不再出现 `[ahead N]`。

---

## 七、密钥与不入库项

| 项 | 说明 |
|---|---|
| `.hithink_key` / `HITHINK_FINANCE_API_KEY` | 同花顺官方 API Key（不入库；缺省自动回退抓取） |
| `APP_TOKEN` | 手机端口令；`--public`（公网）模式下**必填**，否则拒绝启动 |
| `data/cache/` `output/` `dist/` `.tools/` `cloudflared.exe` | 运行态/构建产物，已在 `.gitignore` |

---

## 八、风险提示

本系统仅用于研究与教学，**不构成投资建议**。历史回测未跑赢基准，参数未做全样本外验证；
短线交易风险极高，实盘盈亏自负。
