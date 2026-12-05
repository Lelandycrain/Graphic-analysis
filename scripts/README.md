# scripts/ —— 可执行脚本（全部经 `run.py` 调用）

原本平铺在仓库根目录的 100+ 个脚本，已按「可执行 CLI」归类到这里。

## 怎么跑

```bash
py run.py --list                  # 列出全部命令（112 个）
py run.py review                  # ★ 一键复盘：按时段自动路由（盘前/盘中/盘后/周）
py run.py review_auto 20261127    # 等价于原来的 py run_review_auto.py 20261127
py run.py pullback_study 300
py run.py download_hist_2024_2026 300
```

`../run.py` 会集中处理三件事，**脚本本身无需任何改动**：

1. `cwd` 切到**仓库根**（脚本里到处是 `output/`、`data/cache/`、`config/config.yaml` 相对路径）；
2. `sys.path` 加入**仓库根**（能 `import src.*`）与 **`scripts/`**（脚本间互相 import）；
3. 允许省略 `run_` 前缀（`review_auto` ≡ `run_review_auto`）。

> 直接 `py scripts/run_xxx.py` 也能跑，但要求当前目录是仓库根且手工设置 `PYTHONPATH`；
> **推荐始终用 `run.py`**。

## 分类速查

| 前缀 / 名称 | 类别 | 例子 |
|---|---|---|
| `run_review_*` / `run_weekly_*` | 复盘与周报 | `review_auto`（一键）、`review_ths`（主引擎）、**`review_template`（模板复盘 A~H）**、`weekly_review` |
| `run_hithink_*` / `run_ths_*` | 同花顺数据（官方 API / 网页） | `hithink_sync`、`hithink_dump`、`ths_concepts` |
| `run_pool_*` / `run_fin_metrics` / `run_review_index` | 数据运维 | `pool_history`、`pool_history_official`、`pool_backfill`（涨跌停池逐日回补 → 情绪温度） |
| `init_db` / `migrate_*` / `backfill_limit_up_pool` / `backfill_limit_up_stat` / `run_backfill` | **数据库（建库/迁移/回补/启动补齐）** | `init_db`（建库46表）、`migrate_legacy`（旧缓存→库）、`migrate_dump_10y`（官方10年日K）、`backfill_limit_up_pool`（涨停池官方回补）、`backfill_limit_up_stat`（涨停统计按池表回填空列）、`run_backfill`（启动补 pending/missing） |
| `net_check.ps1` / `net_proxy.ps1` / `proxy_on.bat` / `proxy_off.bat` / `git_push.ps1` / `push.bat` / `proxy_watchdog*.ps1` / `install_proxy_watchdog.ps1` | **网络/推送（自检 + 代理开关 + 看门狗）** | Clash 退出后 Windows 系统代理常「卡住」(ProxyEnable=1 但端口无监听) → 连网页/AI 都断网（`ECONNREFUSED 127.0.0.1:7897`）；**`net_check.ps1` 一键自检**（系统代理/端口/环境变量/VS Code 设置/Clash 进程 + 结论）；`proxy_off.bat` 恢复直连（并清空 ProxyServer 残留）、`proxy_on.bat` 开启；`push.bat` 直连优先、失败再走代理；**`install_proxy_watchdog.ps1`** 装看门狗（启动文件夹 + 隐藏循环，每 2 分钟自检，自动关掉卡住的系统代理，`-Uninstall` 卸载）。注意：客户端（VS Code/浏览器）会缓存代理，改完需 **Reload Window 或重启** |
| `run_*_study*` / `run_*_once` | 研究检验（F1~F12 等） | `pullback_study`、`walkforward`、`theme_verify` |
| `download_*` / `warm_*` / `rebuild_*` | 批量下载与缓存重建 | `download_hist_2024_2026` |
| `check_*` / `build_apk` / `gen_web_features` / `make_icons` / `audit_config_usage` / `sync_revision_index` | 工程工具 | `check_doc_conventions`（文档自检） |
| `legacy/` | 已归档、仅作参考 | 早期 `run_review_bars/fetch/quick/index` |

## 新增脚本的规矩

1. 放本目录，命名 `run_<动词>_<对象>.py`；
2. 用 `py run.py <名>` 自测（**不要**假设 cwd 是根，虽然 `run.py` 会切）；
3. 若要在手机端一键运行，去 `../src/web/features.py` 加一行 + `../src/web/tasks.py` 的 `KINDS` 加一项，
   然后 `py scripts/gen_web_features.py` 重新生成清单；
4. 顶部写清：用法、产物路径、口径出处（文档章节）。

## 提交守卫（pre-commit）

仓库带一个钩子，**禁止把临时/运行态文件提交进仓库**（根目录 `_*`、`tmp_*`、
`output/`、`data/cache/`、`dist/`、`.tools/`、`android/build/`、`__pycache__`、`*.pyc`、
`cloudflared.exe`、`.hithink_key`）。

**每个克隆启用一次**：

```bash
git config core.hooksPath .githooks
```

规则与提示文案在 `check_staged_paths.py`；CI 还会用 `--all` 再兜一遍。

> 为什么需要：`.gitignore` 只阻止**提交**，不阻止**产生**。
> 调试时的命令输出（`> _x.txt`、`2> _x.err`）请写到 `%TEMP%`（如 `$env:TEMP\ga\`），
> 不要写进仓库——历史上根目录曾因此堆到 332 个文件。
