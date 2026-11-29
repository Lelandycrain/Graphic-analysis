# 手机 APP 使用说明（方案 A：本机当服务器）

> 定位：**工程文档**（不是口径依据）。核心逻辑仍在 Python 端，手机只是客户端。

## 一、手机上怎么用

1. 电脑上启动后端（数据缓存都在这台机器上）：
   ```powershell
   py app_server.py                 # 默认 0.0.0.0:8000，启动会打印手机访问地址
   py app_server.py --port 8100     # 换端口
   $env:APP_TOKEN="你的口令"; py app_server.py   # 需要口令时（手机页面填同一个）
   ```
2. 手机连**同一个 Wi-Fi**，浏览器打开启动时打印的地址（形如 `http://192.168.1.11:8000/`）。
3. **装成 App（三种任选）**
   - **PWA**：浏览器菜单 →「添加到主屏幕」→ 全屏打开（零安装成本，推荐）；
   - **本机直下 APK**：手机打开 `http://192.168.1.11:8000/app.apk`（本机 `dist/` 里的 APK，**私有仓库也不受影响**）；
   - **GitHub Release**：`https://github.com/Lelandycrain/Graphic-analysis/releases`（**仓库若转私有，此处需登录才能下载**）。

> APK 首次打开填服务器地址；**长按网页**（或菜单键）可随时修改。
> 版本 1.1 起已补 `uses-sdk(21/28)`，修复部分安装器报「安装失败(-2) 安装文件错误」。
> 若仍失败：用浏览器下载（不要经第三方待办的附件转存），并确认「允许安装未知来源应用」。

## 二、APK 说明

| 项 | 值 |
|---|---|
| 文件名 | **`dist/Graphic analysis.apk`**（CI 同名上传到 Release） |
| 桌面显示名 | **Graphic analysis**（`android:label`） |
| 包名 | `com.leland.reviewapp` |
| 大小 | 约 12.8 KB（WebView 壳，不含任何业务逻辑） |
| 权限 | `INTERNET`、`ACCESS_NETWORK_STATE` |
| 明文 HTTP | 已开（`usesCleartextTraffic=true`），因为局域网是 http |
| 签名 | debug keystore（`android/build/debug.keystore`，口令 android） |
| 修改服务器 | 首次启动弹窗填写；之后**长按页面**或按菜单键修改 |

安装：手机传 APK → 允许「安装未知来源应用」→ 安装。

## 三、本地重新构建 APK（无需 Gradle）

```powershell
# 前置：Android SDK（build-tools 28.0.3 + platforms/android-28）、JDK 9+（脚本会自动找 JAVA_HOME）
$env:JAVA_HOME="D:\...\jdk-17"      # 任一 JDK 17 解压目录
py scripts/build_apk.py             # → dist/ReviewApp-debug.apk
```
脚本做的事：`aapt` 生成 R.java → `javac --release 8` → `d8/dx`（直接 `java -cp lib/d8.jar`，绕开旧 .bat 在 JDK9+ 的 `-Djava.ext.dirs` 崩溃）→ `aapt package` → `zipalign` → `keytool` + `apksigner`。

## 四、CI（GitHub Actions）

`.github/workflows/build.yml`：
- **每次 push**：跑 `pytest` + `scripts/check_doc_conventions.py`；
- **打 `v*` tag**：额外构建 APK，并把 `ReviewApp-debug.apk` 作为 Release 资产上传。

> 说明：方案 A 下 **Python 改动不需要重装 APK**（手机每次都是访问服务器，即时生效）；只有壳/前端变了才需要重打 APK。

## 五、常见问题

| 现象 | 处理 |
|---|---|
| 手机打不开页面 | 确认同一 Wi-Fi；Windows 防火墙放行 Python（专用网络）；用启动时打印的 IP，不要用 127.0.0.1 |
| 页面能开但点按钮无反应 | 看页面顶部「已连接」是否显示；若提示 token，填 `APP_TOKEN` 相同的值 |
| 任务一直 running | 复盘本身要 5~7 分钟（`review_fast` 约 1~2 分钟）；看 `output/review_auto.log` |
| 想在外网用 | 用 Tailscale（推荐）或 cloudflared/ngrok 把 `8000` 暴露出去；本机仍需开机 |
