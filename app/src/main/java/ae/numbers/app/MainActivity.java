package ae.numbers.app;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Insets;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.FrameLayout;
import android.window.OnBackInvokedDispatcher;
import android.webkit.JavascriptInterface;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import android.Manifest;
import android.content.pm.PackageManager;
import android.os.Build;
import android.util.Base64;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

public class MainActivity extends Activity {
    // The page runs on this made-up https origin so its local storage (favorites, last data) persists.
    private static final String BASE = "https://uae-numbers.local/";
    private WebView web;
    private FrameLayout root;
    private boolean loaded = false;
    private String pendingSearch = null;
    private Accounts accounts;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        accounts = new Accounts(this, new Accounts.Page() {
            @Override
            public void auth(JSONObject message) {
                web.evaluateJavascript("window.__auth&&window.__auth(" + message + ")", null);
            }

            @Override
            public void token(int id, String token) {
                web.evaluateJavascript("window.__token&&window.__token(" + id + "," + (token == null ? "null" : JSONObject.quote(token)) + ")", null);
            }
        });
        root = new FrameLayout(this);
        root.addView(web, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(root);
        if (Build.VERSION.SDK_INT >= 30) {
            // Draw behind the status and navigation bars (required on Android 15+) and keep the page clear of them and of the keyboard.
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets b = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(b.left, b.top, b.right, b.bottom);
                return WindowInsets.CONSUMED;
            });
        }
        if (Build.VERSION.SDK_INT >= 33) {
            // Back gesture: close an open panel in the page first, otherwise leave the app.
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, () ->
                    web.evaluateJavascript("window.goBack?window.goBack():false", v -> {
                        if (!"true".equals(v)) moveTaskToBack(true);
                    }));
        }
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        web.addJavascriptInterface(new NativeUI(), "NativeUI");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (u.toString().startsWith(BASE)) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                } catch (Exception ignored) { }
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                loaded = true;
                runPendingSearch();
            }
        });
        web.loadDataWithBaseURL(BASE, readAsset("index.html"), "text/html", "utf-8", null);
        takeSearch(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        takeSearch(intent);
        if (loaded) runPendingSearch();
    }

    /** A tapped alert notification carries the alert's search so the app opens on the matching numbers. */
    private void takeSearch(Intent intent) {
        if (intent != null && intent.hasExtra(AlertJob.EXTRA_SEARCH)) pendingSearch = intent.getStringExtra(AlertJob.EXTRA_SEARCH);
    }

    private void runPendingSearch() {
        if (pendingSearch == null) return;
        String js = "window.openSearch&&window.openSearch(" + JSONObject.quote(pendingSearch) + ")";
        pendingSearch = null;
        web.evaluateJavascript(js, null);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (loaded) web.evaluateJavascript("window.refresh&&window.refresh(true)", null);
    }

    @Override
    public void onBackPressed() {
        web.evaluateJavascript("window.goBack?window.goBack():false", v -> {
            if (!"true".equals(v)) MainActivity.super.onBackPressed();
        });
    }

    /** Lets the page match the phone's status and navigation bars to the chosen light or dark theme. */
    private class NativeUI {
        @JavascriptInterface
        public String version() {
            try {
                return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
            } catch (Exception e) {
                return "";
            }
        }

        // Accounts: the answers come back through window.__auth and window.__token.
        @JavascriptInterface
        public boolean canSignIn() {
            return accounts.enabled();
        }

        @JavascriptInterface
        public void authState() {
            runOnUiThread(accounts::state);
        }

        @JavascriptInterface
        public void signIn(String provider) {
            runOnUiThread(() -> accounts.signIn(provider));
        }

        @JavascriptInterface
        public void signOut() {
            runOnUiThread(accounts::signOut);
        }

        @JavascriptInterface
        public void reauth() {
            runOnUiThread(accounts::reauth);
        }

        @JavascriptInterface
        public void deleteUser() {
            runOnUiThread(accounts::deleteUser);
        }

        @JavascriptInterface
        public void getToken(int id) {
            runOnUiThread(() -> accounts.token(id));
        }

        /** Saves the alert rules (JSON array) for the background check and schedules or cancels it. */
        @JavascriptInterface
        public void saveAlerts(String rulesJson) {
            AlertJob.saveRules(MainActivity.this, rulesJson);
        }

        @JavascriptInterface
        public void setLang(String lang) {
            getSharedPreferences("alerts", MODE_PRIVATE).edit().putString("lang", lang).apply();
        }

        @JavascriptInterface
        public void askNotify() {
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                runOnUiThread(() -> requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 7));
            }
        }

        @JavascriptInterface
        public boolean canNotify() {
            return Build.VERSION.SDK_INT < 33 || checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
        }

        /** Shares a PNG (base64) made by the page, with a short text, through the phone's share menu. */
        @JavascriptInterface
        public void shareImage(String base64Png, String text, String name) {
            try {
                File dir = new File(getCacheDir(), "share");
                dir.mkdirs();
                String safe = name.replaceAll("[^0-9A-Za-z_-]", "") + ".png";
                try (FileOutputStream out = new FileOutputStream(new File(dir, safe))) {
                    out.write(Base64.decode(base64Png, Base64.DEFAULT));
                }
                Uri uri = Uri.parse("content://" + ShareProvider.AUTHORITY + "/" + safe);
                Intent send = new Intent(Intent.ACTION_SEND);
                send.setType("image/png");
                send.putExtra(Intent.EXTRA_STREAM, uri);
                if (text != null && !text.isEmpty()) send.putExtra(Intent.EXTRA_TEXT, text);
                send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                Intent chooser = Intent.createChooser(send, null);
                chooser.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                runOnUiThread(() -> startActivity(chooser));
            } catch (Exception ignored) { }
        }

        @JavascriptInterface
        public void setBars(String cssColor, boolean dark) {
            runOnUiThread(() -> {
                int c = parse(cssColor, dark ? Color.BLACK : Color.WHITE);
                root.setBackgroundColor(c);
                getWindow().getDecorView().setBackgroundColor(c);
                if (Build.VERSION.SDK_INT >= 30) {
                    int light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                    WindowInsetsController wic = getWindow().getInsetsController();
                    if (wic != null) wic.setSystemBarsAppearance(dark ? 0 : light, light);
                    return;
                }
                getWindow().setStatusBarColor(c);
                getWindow().setNavigationBarColor(c);
                int f = getWindow().getDecorView().getSystemUiVisibility();
                int light = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
                getWindow().getDecorView().setSystemUiVisibility(dark ? (f & ~light) : (f | light));
            });
        }
    }

    private static int parse(String css, int fallback) {
        try {
            String[] p = css.replaceAll("[^0-9,]", "").split(",");
            return Color.rgb(Integer.parseInt(p[0]), Integer.parseInt(p[1]), Integer.parseInt(p[2]));
        } catch (Exception e) {
            return fallback;
        }
    }

    private String readAsset(String name) {
        try (InputStream in = getAssets().open(name)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            return out.toString(StandardCharsets.UTF_8.name());
        } catch (Exception e) {
            return "<p>Could not open the app page.</p>";
        }
    }
}
