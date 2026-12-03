package com.leland.reviewapp;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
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


    /** 连不上：给出可执行的排查清单 + 重试 / 改地址（v1.5 起改为自绘卡片） */
    private void showOffline(String detail) {
        if (offlineDialog != null && offlineDialog.isShowing()) {
            return;
        }
        String current = sp.getString("url", "");
        String addr = (current == null || current.isEmpty()) ? "（未设置）" : current;

        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(20), dp(18), dp(20), dp(16));
        box.setBackground(rounded(Color.WHITE, 18));

        // 标题
        LinearLayout head = new LinearLayout(this);
        head.setOrientation(LinearLayout.HORIZONTAL);
        head.setGravity(Gravity.CENTER_VERTICAL);
        View dot = new View(this);
        dot.setBackground(rounded(0xFFD92B2B, 6));
        LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(dp(8), dp(8));
        dlp.rightMargin = dp(8);
        head.addView(dot, dlp);
        head.addView(tv("连不上服务器", 18f, 0xFF152034, true));
        box.addView(head);

        // 当前地址
        TextView sub = tv("当前地址：" + addr, 12.5f, 0xFF5B6675, false);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        slp.topMargin = dp(8);
        box.addView(sub, slp);

        // 排查清单
        TextView list = tv("请依次检查：\n"
                + "① 电脑上是否已运行 py app_server.py（或双击 run_server.bat 选「内网」）\n"
                + "② 手机与电脑是否连同一个 Wi-Fi（不要用移动网络 / 访客网络）\n"
                + "③ 电脑 IP 是否变了（建议设固定 IP，或点「改地址」）\n"
                + "④ Windows 防火墙是否放行 Python（专用网络）",
                12.5f, 0xFF5B6675, false);
        list.setLineSpacing(dp(3), 1f);
        LinearLayout.LayoutParams llp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        llp.topMargin = dp(10);
        box.addView(list, llp);

        // 错误详情（有才显示）
        if (detail != null && !detail.isEmpty()) {
            TextView err = tv(detail, 11.5f, 0xFF9E1F1F, false);
            err.setPadding(dp(10), dp(8), dp(10), dp(8));
            GradientDrawable eb = rounded(0xFFFDECEC, 10);
            eb.setStroke(dp(1), 0xFFF3CFCF);
            err.setBackground(eb);
            LinearLayout.LayoutParams elp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            elp.topMargin = dp(10);
            box.addView(err, elp);
        }

        // 按钮行：重试（实心）/ 改地址 / 关闭
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.END);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        rlp.topMargin = dp(16);

        Button retry = new Button(this);
        retry.setText("重试");
        retry.setAllCaps(false);
        retry.setTextSize(14f);
        retry.setTextColor(Color.WHITE);
        retry.setTypeface(retry.getTypeface(), Typeface.BOLD);
        GradientDrawable rb = rounded(0xFF1F4E79, 12);
        retry.setBackground(rb);
        row.addView(retry, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1.2f));

        Button edit = new Button(this);
        edit.setText("改地址");
        edit.setAllCaps(false);
        edit.setTextSize(14f);
        edit.setTextColor(0xFF1F4E79);
        GradientDrawable eb2 = rounded(0xFFF2F5FA, 12);
        eb2.setStroke(dp(1), 0xFFE2E8F2);
        edit.setBackground(eb2);
        LinearLayout.LayoutParams elp2 = new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        elp2.leftMargin = dp(8);
        row.addView(edit, elp2);

        Button close = new Button(this);
        close.setText("关闭");
        close.setAllCaps(false);
        close.setTextSize(14f);
        close.setTextColor(0xFF5B6675);
        close.setBackground(rounded(0x00000000, 12));
        LinearLayout.LayoutParams clp2 = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        clp2.leftMargin = dp(4);
        row.addView(close, clp2);

        box.addView(row, rlp);

        final AlertDialog dlg = new AlertDialog.Builder(this).setView(box).create();
        dlg.show();
        Window win = dlg.getWindow();
        if (win != null) {
            win.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            WindowManager.LayoutParams wp = win.getAttributes();
            wp.width = (int) (getResources().getDisplayMetrics().widthPixels * 0.92f);
            win.setAttributes(wp);
        }
        retry.setOnClickListener(v -> {
            dlg.dismiss();
            if (web != null) {
                web.reload();
            }
        });
        edit.setOnClickListener(v -> {
            dlg.dismiss();
            editUrl();
        });
        close.setOnClickListener(v -> dlg.dismiss());
        offlineDialog = dlg;
    }

    /** 修改 / 首次填写服务器地址（长按网页或菜单键可再次修改） */
    private void editUrl() {
        // ---- v1.4：自绘卡片式对话框（原来的系统 AlertDialog 是黑底直角，太糙） ----
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(20), dp(18), dp(20), dp(16));
        box.setBackground(rounded(Color.WHITE, 18));

        box.addView(tv("服务器地址", 18f, 0xFF152034, true));

        TextView sub = tv("电脑上先运行 run_server.bat 选「内网」；\n"
                + "外网请填隧道打印的 https://xxx.trycloudflare.com", 12.5f, 0xFF5B6675, false);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        slp.topMargin = dp(6);
        box.addView(sub, slp);

        final EditText et = new EditText(this);
        et.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        et.setSingleLine(true);
        et.setTextSize(16f);
        et.setTextColor(0xFF152034);
        et.setHint("http://192.168.1.11:8000/");
        et.setHintTextColor(0xFF9AA6B8);
        et.setPadding(dp(12), dp(10), dp(12), dp(10));
        GradientDrawable eb = rounded(0xFFF7F9FC, 12);
        eb.setStroke(dp(1), 0xFFE2E8F2);
        et.setBackground(eb);
        et.setText(sp.getString("url", "http://192.168.1.11:8000/"));
        et.setSelection(et.getText().length());
        LinearLayout.LayoutParams elp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        elp.topMargin = dp(12);
        box.addView(et, elp);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.END);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        rlp.topMargin = dp(16);

        Button cancel = new Button(this);
        cancel.setText("取消");
        cancel.setAllCaps(false);
        cancel.setTextSize(14f);
        cancel.setTextColor(0xFF5B6675);
        GradientDrawable cb = rounded(0xFFF2F5FA, 12);
        cb.setStroke(dp(1), 0xFFE2E8F2);
        cancel.setBackground(cb);
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        clp.rightMargin = dp(8);
        row.addView(cancel, clp);

        Button ok = new Button(this);
        ok.setText("打开");
        ok.setAllCaps(false);
        ok.setTextSize(14f);
        ok.setTextColor(Color.WHITE);
        ok.setTypeface(ok.getTypeface(), Typeface.BOLD);
        ok.setBackground(rounded(0xFF1F4E79, 12));
        row.addView(ok, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1.3f));

        box.addView(row, rlp);

        final AlertDialog dlg = new AlertDialog.Builder(this).setView(box).create();
        dlg.show();
        Window win = dlg.getWindow();
        if (win != null) {
            win.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            WindowManager.LayoutParams wp = win.getAttributes();
            wp.width = (int) (getResources().getDisplayMetrics().widthPixels * 0.92f);
            win.setAttributes(wp);
        }

        cancel.setOnClickListener(v -> dlg.dismiss());
        ok.setOnClickListener(v -> {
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
            dlg.dismiss();
        });
    }

    // ---------------- 小工具（自绘控件用） ----------------
    private int dp(float v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    private GradientDrawable rounded(int color, float radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    private TextView tv(String text, float sp, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(sp);
        t.setTextColor(color);
        if (bold) {
            t.setTypeface(t.getTypeface(), Typeface.BOLD);
        }
        return t;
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
