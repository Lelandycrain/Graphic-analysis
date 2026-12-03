package com.leland.reviewapp;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.Toast;

/**
 * 薄壳：全屏 WebView 加载本机 Python 后端（app_server.py）的移动网页。
 *
 * v1.2（v7.03）改进：
 *   1. **加载进度条**：不再"白屏等不知道在干嘛"；
 *   2. **连不上时给明确排查清单**（后端没起 / 不同 Wi-Fi / IP 变了），而不是系统错误页；
 *   3. 错误对话框带「重试」「改地址」，可反复试。
 *
 * 地址存 SharedPreferences，首次启动或**长按页面 / 菜单键**可改。
 */
public class MainActivity extends Activity {

    private WebView web;
    private ProgressBar bar;
    private SharedPreferences sp;
    private AlertDialog offlineDialog;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        sp = getSharedPreferences("app", MODE_PRIVATE);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);

        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setIndeterminate(true);
        bar.setVisibility(View.GONE);
        root.addView(bar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 6));

        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(true);
        s.setBuiltInZoomControls(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        // 允许 http（Android 9+ 还需要 manifest 的 usesCleartextTraffic）
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView v, String url, Bitmap favicon) {
                bar.setVisibility(View.VISIBLE);
                if (offlineDialog != null && offlineDialog.isShowing()) {
                    offlineDialog.dismiss();
                }
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                bar.setVisibility(View.GONE);
            }

            /** API < 23：主文档失败走这里（API 23+ 也仍会为主动作回调一次） */
            @Override
            @SuppressWarnings("deprecation")
            public void onReceivedError(WebView v, int code, String desc, String failingUrl) {
                bar.setVisibility(View.GONE);
                showOffline(desc);
            }

            /** API >= 23：只有主文档失败才提示（子资源失败不打扰） */
            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (Build.VERSION.SDK_INT >= 23 && req != null && req.isForMainFrame()) {
                    bar.setVisibility(View.GONE);
                    showOffline(err == null ? "" : String.valueOf(err.getDescription()));
                }
            }
        });

        web.setOnLongClickListener(new View.OnLongClickListener() {
            @Override
            public boolean onLongClick(View v) {
                editUrl();
                return true;
            }
        });

        root.addView(web, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);

        String url = sp.getString("url", "");
        if (url == null || url.trim().isEmpty()) {
            editUrl();
        } else {
            web.loadUrl(url);
        }
    }


    /** 连不上：给出可执行的排查清单 + 重试 / 改地址 */
    private void showOffline(String detail) {
        if (offlineDialog != null && offlineDialog.isShowing()) {
            return;
        }
        String current = sp.getString("url", "");
        String msg = "当前地址：" + (current == null || current.isEmpty() ? "（未设置）" : current)
                + "\n\n请依次检查：\n"
                + "① 电脑上是否已运行  py app_server.py  （或双击 run_server.bat 选「内网」）\n"
                + "② 手机与电脑是否连同一个 Wi-Fi（不要用移动网络 / 访客网络）\n"
                + "③ 电脑 IP 是否变了（建议给电脑设固定 IP，或点「改地址」）\n"
                + "④ Windows 防火墙是否放行 Python（专用网络）\n"
                + (detail == null || detail.isEmpty() ? "" : "\n错误：" + detail);
        offlineDialog = new AlertDialog.Builder(this)
                .setTitle("连不上服务器")
                .setMessage(msg)
                .setPositiveButton("重试", (d, w) -> {
                    if (web != null) {
                        web.reload();
                    }
                })
                .setNeutralButton("改地址", (d, w) -> editUrl())
                .setNegativeButton("关闭", null)
                .show();
    }

    /** 修改 / 首次填写服务器地址（长按网页或菜单键可再次修改） */
    private void editUrl() {
        final EditText et = new EditText(this);
        et.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        et.setHint("http://192.168.1.11:8000/");
        et.setText(sp.getString("url", "http://192.168.1.11:8000/"));
        new AlertDialog.Builder(this)
                .setTitle("服务器地址")
                .setMessage("电脑上先运行：py app_server.py（启动时会打印「手机访问」地址）")
                .setView(et)
                .setPositiveButton("打开", (d, w) -> {
                    String u = et.getText().toString().trim();
                    if (u.isEmpty()) {
                        return;
                    }
                    if (!u.startsWith("http")) {
                        u = "http://" + u;
                    }
                    if (!u.endsWith("/")) {
                        u = u + "/";
                    }
                    sp.edit().putString("url", u).apply();
                    if (web != null) {
                        web.loadUrl(u);
                    }
                    Toast.makeText(this, "已保存：" + u, Toast.LENGTH_SHORT).show();
                })
                .setNegativeButton("取消", null)
                .show();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && web != null && web.canGoBack()) {
            web.goBack();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_MENU) {
            editUrl();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }
}
