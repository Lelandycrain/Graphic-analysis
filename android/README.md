# android/ —— 安卓薄壳（WebView，约 17KB）

不做业务逻辑：全屏 WebView 加载本机 `app_server.py` 托管的网页（与 `../web/` 同一套文件）。

## 文件

| 文件 | 说明 |
|---|---|
| `AndroidManifest.xml` | `INTERNET` / `usesCleartextTraffic`（局域网 http）/ `minSdk 21`、`targetSdk 28` |
| `src/com/leland/reviewapp/MainActivity.java` | WebView 壳：地址存 SharedPreferences、长按/菜单键改地址、**加载进度条**、`onReceivedError` → 「连不上」4 步排查对话框（重试 / 改地址） |
| `res/drawable/ic_launcher.png` | 图标（复用 PWA 图标） |
| `res/values/strings.xml` | 应用名 |

> **v7.36 起无需重新打包**：新增的「复盘报告 · 图文版」入口在 `../web/` 里，APK 仍是同一个 WebView 壳，
> 手机刷新（或等 Service Worker 更新到 `reviewapp-v6`）即可看到。只有改 **Java/资源** 才需要重打 APK。

## 构建（不需要 Gradle）

```bash
py scripts/build_apk.py            # → dist/Graphic analysis.apk
```

前置：Android SDK（`build-tools;28.0.3` + `platforms;android-28`）、JDK 9+（`JAVA_HOME`）。

构建链：`aapt`(R.java) → `javac --release 8` → `d8` → `aapt package` → `zipalign` → `apksigner`。

## 注意事项

- **改 `web/` 不需要重装 APK**（手机每次访问服务器，刷新即生效）；只有改 **Java/资源** 才要重打；
- `aapt add` 会把**绝对路径**写进入口名 → 必须用 `zipfile` 以 `arcname="classes.dex"` 追加（`build_apk.py` 已处理）；
- 装不上时先看 `apksigner verify -v` 与 `aapt dump badging`（应有 `sdkVersion:'21'`）。

## 使用说明

见 [../docs/手机APP使用说明.md](../docs/手机APP使用说明.md)；外网访问见 [../docs/外网部署.md](../docs/外网部署.md)。
