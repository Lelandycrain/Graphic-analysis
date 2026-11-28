package com.leland.reviewapp;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.view.KeyEvent;
import android.view.View;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.Toast;

/**
 * 极薄壳：全屏 WebView 加载本机 Python 后端（app_server.py）的移动网页。
 * 服务器地址保存在 SharedPreferences，首次启动/长按屏幕可修改。
 */
public class MainActivity extends Activity {

    private WebView web;
    private SharedPreferences sp;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        sp = getSharedPreferences("app", MODE_PRIVATE);

        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(true);
        s.setBuiltInZoomControls(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        // 允许 http（Android 9+ 需要 manifest 的 usesCleartextTraffic）
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        web.setWebViewClient(new WebViewClient());
        web.setOnLongClickListener(new View.OnLongClickListener() {
            @Override
            public boolean onLongClick(View v) {
                editUrl();
                return true;
            }
        });

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.addView(web, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.MATCH_PARENT));
        setContentView(root);

        String url = sp.getString("url", "");
        if (url == null || url.trim().isEmpty()) {
            editUrl();
        } else {
            web.loadUrl(url);
        }
    }

    /** 修改 / 首次填写服务器地址（长按网页可再次修改） */
    private void editUrl() {
        final EditText et = new EditText(this);
        et.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        et.setHint("http://192.168.1.11:8000/");
        et.setText(sp.getString("url", "http://192.168.1.11:8000/"));
        new AlertDialog.Builder(this)
                .setTitle("服务器地址")
                .setMessage("电脑上先运行：py app_server.py")
                .setView(et)
                .setPositiveButton("打开", (d, w) -> {
                    String u = et.getText().toString().trim();
                    if (!u.startsWith("http")) u = "http://" + u;
                    if (!u.endsWith("/")) u = u + "/";
                    sp.edit().putString("url", u).apply();
                    if (web != null) web.loadUrl(u);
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
