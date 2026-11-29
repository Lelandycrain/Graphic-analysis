# 安卓 APP 方案 B 评估（Chaquopy：手机本地跑 Python）

> 定位：**决策文档**。结论先行：**当前不做**，理由见第五节；若将来确实需要"完全离线"，按第四节的最小改造清单执行。
> 对照片区：方案 A（已实现）= 本机 Python + 手机 WebView/PWA（见 `docs/手机APP使用说明.md`）。

## 一、方案 B 是什么

把 Python 运行时装进 APK（Chaquopy 或 python-for-android），让手机**离线**执行本项目代码：

```
Kotlin Activity  ──调用──▶  Chaquopy(Python 3.11) ──▶  现有 .py（pandas/numpy/yaml/requests）
        ▲                                                        │
        └──────────── 读 output/*.txt / 结构化 JSON ◀────────────┘
```

## 二、可行性核查（逐项，均为本仓库实际依赖）

| 依赖/机制 | 在 Android 上可行性 | 说明 |
|---|---|---|
| `pandas` / `numpy` | ✅ 有 Android 轮子（Chaquopy 自带 pip，arm64 可装） | 但体积大、导入慢；低端机首次导入可达 3~8s |
| `requests` / `PyYAML` | ✅ 纯 Python，无障碍 | — |
| `baostock` | ⚠️ 未验证 | 纯 Python + socket；需实测 TLS 与长连接 |
| `matplotlib` | ⚠️ 体积大 | 当前未在复盘链路使用，可不打包 |
| **`subprocess` 调 `run_*.py`** | ❌ 不可用 | Android 无 fork/exec；必须改成**函数调用** |
| **脚本里的 `sys.argv` / `argparse`** | ❌ 不可用 | 需拆成 `def run(date, **opt)` 形式 |
| **绝对路径 / `os.getcwd()` 依赖** | ❌ 不可用 | 需改为 `Context.getFilesDir()` 下的沙箱路径 |
| **`data/cache/**` 本地缓存（数 GB）** | ❌ 装不进 APK | 必须"手机本地重新下载"或"从服务器同步增量" |
| 文件写入 `output/*.txt` | ✅ 可写沙箱 | 但不方便直接分享 |
| 网络抓取（THS/新浪/腾讯） | ✅ 可行 | 需 `usesCleartextTraffic` + UA/Referer 一致 |

**关键结论**：本项目的核心脚本是"命令行 + 文件系统 + 大数据缓存"的形态，与 Android 沙箱模型冲突；B 方案不是"打包一下"，而是**把 5 个入口脚本 + 数据层重构成库**。

## 三、量化预估（基于本仓库现状）

| 指标 | 方案 A（现状） | 方案 B（Chaquopy） |
|---|---|---|
| APK 体积 | **12.8 KB** | **约 90~150 MB**（pandas+numpy+Python 运行时） |
| 冷启动 | ~0.3s（WebView） | 5~15s（Python 初始化 + pandas 导入） |
| 复盘耗时 | 本机 CPU（约 1~7 分钟） | 手机 CPU，**预计 1.5~3 倍**（pandas 在 arm 上更慢） |
| 数据缓存 | 直接复用本机数 GB 缓存 | 需重新下载/同步，**首启就可能几十分钟** |
| 代码改动 | 0（只加服务层） | 入口脚本改造 + 路径抽象 + 缓存管理 + 打包脚本，**约 2~4 周** |
| 离线可用 | ❌（需本机开机） | ✅ |
| 维护成本 | 低（改 Python 即时生效） | 高（每次改依赖都要重打 APK、各 ABI 分别验证） |

## 四、若要做，最小改造清单（按顺序）

1. **抽库**：把 `run_review_ths / run_review_hist / run_weekly_review / run_intraday_*` 的逻辑下沉为
   `core/review.py` 等模块，提供 `def run(date: str, opts: dict) -> dict`（返回结构化结果，不打印）。
   —— 这一步对方案 A 也有收益（服务层可直接 import，不用 subprocess）。
2. **路径抽象**：新增一个**路径模块**（规划中，如 `paths`）：`CACHE_DIR = os.environ.get("APP_DATA_DIR", "data/cache")`；
   全部读写走它。Android 端设为 `context.getFilesDir()/cache`。
3. **缓存策略**：APK 只带"代码 + 配置"，缓存按需下载；至少提供"首次进入 → 提示下载 N 天日线"。
4. **Chaquopy 集成**：`build.gradle` 加 `com.chaquo.python`，`pip { install "pandas" ... }`；
   只保留 `arm64-v8a`（覆盖 95%+ 设备）以压体积。
5. **UI 复用**：Kotlin 侧只做"按钮 + 进度 + 结果列表"，展示逻辑可复用现有 `app.js` 的解析规则。
6. **CI**：`./gradlew assembleRelease`（网络与 Gradle 缓存约 6~10 分钟/次），产出按 ABI 拆分。

## 五、结论与建议

**当前选 A 不做 B**，理由：

1. **A 已满足"手机随时用"**：手机只是客户端，改 Python 立即生效、无需重装；
2. **B 的收益（离线）与成本不匹配**：本项目 90% 的时间花在"抓行情 + 本地缓存计算"，离线时**恰恰无法抓行情**，只能看历史结果；
3. **B 的体积/启动/维护代价明显更高**，且会让"数据口径单一来源"变复杂（两套缓存）；
4. 真正需要"离开电脑也能用"时，**成本更低的替代**是：
   - 把 `app_server.py` 部署到一台常开的小主机/NAS/云服务器（数据同步一次即可）；
   - 手机用 Tailscale 直连（无论在家在外都能用），仍是方案 A 的壳，**零改造**。

**触发重评的条件**（满足任意两条再考虑 B）：
- 需要在地铁/飞机等**完全无网**环境下看历史报告；
- 已有稳定的"数据同步"通道（增量包 < 50MB/天）；
- 有持续的打包/发版维护预算（每次依赖变更都要重出 APK）。
