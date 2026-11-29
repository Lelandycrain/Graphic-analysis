# -*- coding: utf-8 -*-
"""不依赖 Gradle 的 APK 构建（用本机 Android SDK 的 aapt/d8/apksigner）。

用法：
    py scripts/build_apk.py            # 输出 dist/ReviewApp-debug.apk
前置：JDK8+、Android SDK（platforms/android-28 + build-tools/28.0.3）
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk")
BT = os.path.join(SDK, "build-tools", "28.0.3")
AJAR = os.path.join(SDK, "platforms", "android-28", "android.jar")
SRC = os.path.join(ROOT, "android")
BUILD = os.path.join(SRC, "build")
DIST = os.path.join(ROOT, "dist")
PKG = "com.leland.reviewapp"
APK_NAME = "Graphic analysis.apk"
EXE = ".exe" if os.name == "nt" else ""      # Windows 的 build-tools 带 .exe，Linux 不带
AAPT = os.path.join(BT, "aapt" + EXE)
ZIPALIGN = os.path.join(BT, "zipalign" + EXE)


def jtool(name: str) -> str:
    """优先用 JAVA_HOME/bin 下的 JDK 工具（本机 PATH 里没有 javac）。"""
    p = os.path.join(os.environ.get("JAVA_HOME", ""), "bin", name + ".exe")
    return p if os.path.exists(p) else name


def run(cmd, **kw):
    print("$ " + " ".join(cmd), flush=True)
    r = subprocess.run(cmd, **kw)
    if r.returncode != 0:
        raise SystemExit("失败：%s" % " ".join(cmd))


def main() -> None:
    for p, name in ((BT, "build-tools/28.0.3"), (AJAR, "platforms/android-28/android.jar")):
        if not os.path.exists(p):
            raise SystemExit("缺少 %s（需要 Android SDK）" % name)

    for d in (BUILD, DIST):
        os.makedirs(d, exist_ok=True)
    for d in ("gen", "obj", "dex"):
        p = os.path.join(BUILD, d)
        shutil.rmtree(p, ignore_errors=True)
        os.makedirs(p, exist_ok=True)

    jar = glob.glob(os.path.join(AJAR.replace("android.jar", ""), "android.jar"))[0]
    manifest = os.path.join(SRC, "AndroidManifest.xml")
    res = os.path.join(SRC, "res")

    # ① 生成 R.java
    run([AAPT, "package", "-f", "-m",
         "-J", os.path.join(BUILD, "gen"), "-M", manifest, "-S", res, "-I", jar])

    # ② 编译 Java（兼容 JDK8 与 JDK9+：9+ 用 --release 8，不能用 -bootclasspath）
    srcs = glob.glob(os.path.join(SRC, "src", "**", "*.java"), recursive=True) + \
        glob.glob(os.path.join(BUILD, "gen", "**", "*.java"), recursive=True)
    jvc = jtool("javac")
    try:
        _v = subprocess.run([jvc, "-version"], capture_output=True, text=True)
        _txt = (_v.stderr or "") + (_v.stdout or "")
        import re as _re
        _m = _re.search(r"javac\s+([\d._]+)", _txt)
        _parts = (_m.group(1) if _m else "1.8").split(".")
        _major = int(_parts[1]) if _parts[0] == "1" else int(_parts[0])
    except Exception:  # noqa: BLE001
        _major = 8
    common = [jvc, "-encoding", "UTF-8", "-d", os.path.join(BUILD, "obj"), "-classpath", jar]
    args = (common + ["--release", "8"] if _major >= 9
            else common + ["-source", "1.8", "-target", "1.8", "-bootclasspath", jar])
    print("javac major=%d" % _major, flush=True)
    run(args + srcs)

    # ③ dex：直接用 java -cp 调 d8/dx 的 jar（build-tools 的 .bat 用 -Djava.ext.dirs，
    #    在 JDK9+ 上会让 JVM 起不来）
    classes = glob.glob(os.path.join(BUILD, "obj", "**", "*.class"), recursive=True)
    libjars = os.path.join(BT, "lib")
    dex_out = os.path.join(BUILD, "dex")
    java = jtool("java")
    ok = False
    for tool_jar, main in ((os.path.join(libjars, "d8.jar"), "com.android.tools.r8.D8"),
                           (os.path.join(libjars, "dx.jar"), "com.android.dx.command.Main")):
        if not os.path.exists(tool_jar):
            continue
        if "r8" in main:
            cmd = [java, "-cp", tool_jar, main, "--lib", jar, "--output", dex_out] + classes
        else:
            cmd = [java, "-cp", tool_jar, main, "--dex",
                   "--output=" + os.path.join(dex_out, "classes.dex")] + classes
        try:
            run(cmd)
            ok = True
            break
        except SystemExit:
            print("尝试 %s 失败，换下一个 …" % os.path.basename(tool_jar), flush=True)
    if not ok:
        raise SystemExit("d8/dx 均失败，无法生成 classes.dex")

    # ④ 打包资源 + manifest（未签名）
    unsigned = os.path.join(BUILD, "unsigned.apk")
    run([AAPT, "package", "-f", "-M", manifest, "-S", res, "-I", jar, "-F", unsigned])

    # ⑤ 放入 classes.dex（必须位于 APK 根目录；aapt add 用绝对路径会把
    #    "D:/.../classes.dex" 原样写进入口名 → 安装时报「软件包似乎无效」）
    import zipfile
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(BUILD, "dex", "classes.dex"), arcname="classes.dex")

    # ⑥ 对齐
    aligned = os.path.join(BUILD, "aligned.apk")
    run([ZIPALIGN, "-f", "4", unsigned, aligned])

    # ⑦ debug 签名
    ks = os.path.join(BUILD, "debug.keystore")
    if not os.path.exists(ks):
        run([jtool("keytool"), "-genkeypair", "-v", "-keystore", ks, "-storepass", "android",
             "-keypass", "android", "-alias", "androiddebugkey", "-keyalg", "RSA",
             "-keysize", "2048", "-validity", "10000", "-dname",
             "CN=Android Debug,O=Android,C=US"])
    out = os.path.join(DIST, APK_NAME)
    # 跨平台签名：直接调 lib/apksigner.jar（Windows 的 apksigner.bat 在 Linux 不存在）
    run([jtool("java"), "-cp", os.path.join(BT, "lib", "apksigner.jar"),
         "com.android.apksigner.ApkSignerTool", "sign",
         "--ks", ks, "--ks-pass", "pass:android", "--key-pass", "pass:android",
         "--out", out, aligned])
    print("\n完成：%s（%.1f KB）" % (out, os.path.getsize(out) / 1024), flush=True)


if __name__ == "__main__":
    main()
