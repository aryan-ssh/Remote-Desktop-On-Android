package app.remotescreen;

import android.app.Activity;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.TextUtils;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/** Full-screen viewer: hosts the web client served by the computer. */
public class ViewerActivity extends Activity {
    private WebView web;
    private String url;
    private SharedPreferences prefs;

    /** Exposed to the page as window.RemoteScreenApp (only toggles rotation). */
    public class Bridge {
        @JavascriptInterface
        public void rotate() {
            runOnUiThread(() -> {
                prefs.edit().putBoolean("landscape", !prefs.getBoolean("landscape", true)).apply();
                applyOrientation();
            });
        }
    }

    private void applyOrientation() {
        setRequestedOrientation(prefs.getBoolean("landscape", true)
                ? ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                : ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT);
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (Build.VERSION.SDK_INT >= 28) {  // draw under the camera notch too
            WindowManager.LayoutParams lp = getWindow().getAttributes();
            lp.layoutInDisplayCutoutMode = Build.VERSION.SDK_INT >= 30
                    ? WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                    : WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            getWindow().setAttributes(lp);
        }
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        prefs = getSharedPreferences("remote-screen", MODE_PRIVATE);
        applyOrientation();

        url = getIntent().getStringExtra("url");
        Uri data = getIntent().getData();
        if (url == null && data != null) {  // opened from the QR code link
            url = data.toString();
            MainActivity.remember(prefs, data);
        }
        if (url == null) { finish(); return; }

        web = new WebView(this);
        web.setBackgroundColor(Color.BLACK);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setUserAgentString(s.getUserAgentString() + " RemoteScreenApp/1.0");
        web.addJavascriptInterface(new Bridge(), "RemoteScreenApp");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                return false;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) view.loadDataWithBaseURL(null, errorPage(err.getDescription()),
                        "text/html", "utf-8", null);
            }
        });
        setContentView(web);
        web.loadUrl(url);
        hideBars();
    }

    private String errorPage(CharSequence why) {
        String u = TextUtils.htmlEncode(url);
        String hint = MainActivity.isHttps(Uri.parse(url))
                ? "Check that the computer is awake with Internet access on. The link changes each time it is turned on."
                : "Check that Remote Screen is running on it and that you're on the same Wi-Fi.";
        return "<!DOCTYPE html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                + "<style>*{box-sizing:border-box}body{margin:0;min-height:100vh;display:flex;align-items:center;"
                + "justify-content:center;background:#0b0b0c;color:#ededef;font:14px/1.45 system-ui,sans-serif;"
                + "-webkit-font-smoothing:antialiased}main{width:min(340px,86vw);text-align:center}"
                + ".dot{width:10px;height:10px;border-radius:50%;background:#ff6a3d;margin:0 auto 22px;"
                + "box-shadow:0 0 0 6px rgba(255,106,61,.12)}h1{font-size:19px;font-weight:600;letter-spacing:-.02em;margin:0 0 8px}"
                + "p{color:#a1a1a8;margin:0 0 6px}code{display:block;margin:14px 0 24px;font:12px ui-monospace,monospace;"
                + "color:#63636b;word-break:break-all}button{width:100%;height:48px;border-radius:12px;border:0;"
                + "font:600 15px system-ui,sans-serif;margin-top:8px}.p{background:#ededef;color:#000}"
                + ".s{background:#121214;color:#a1a1a8;border:1px solid rgba(255,255,255,.12)}</style></head><body><main>"
                + "<div class=dot></div><h1>Can't reach the computer</h1>"
                + "<p>" + hint + "</p>"
                + "<code>" + u + " &middot; " + TextUtils.htmlEncode(String.valueOf(why)) + "</code>"
                + "<button class=p onclick=\"location.href='" + u + "'\">Try again</button>"
                + "<button class=s onclick='history.back()'>Back</button></main></body></html>";
    }

    @SuppressWarnings("deprecation")
    private void hideBars() {
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController c = getWindow().getInsetsController();
            if (c != null) {
                c.hide(WindowInsets.Type.systemBars());
                c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            }
        } else {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideBars();
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (web != null) web.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) web.onResume();
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        finish();
    }

    @Override
    protected void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
