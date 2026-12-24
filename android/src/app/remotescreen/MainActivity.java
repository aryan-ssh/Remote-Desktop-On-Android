package app.remotescreen;

import android.animation.ObjectAnimator;
import android.animation.ValueAnimator;
import android.app.Activity;
import android.app.Dialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Home screen: finds computers running Remote Screen on the local network. */
public class MainActivity extends Activity {
    static final int PORT = 8765;
    // palette (matches the web UI)
    static final int BG = 0xFF0B0B0C, S1 = 0xFF121214, S2 = 0xFF18181B, LINE = 0x12FFFFFF, LINE2 = 0x1FFFFFFF,
            T1 = 0xFFEDEDEF, T2 = 0xFFA1A1A8, T3 = 0xFF63636B, ACCENT = 0xFFFF6A3D, LIVE = 0xFF3DDC84,
            DANGER = 0xFFFF8F7A;

    private LinearLayout foundCard, recentCard, recentSection;
    private TextView scanLabel;
    private View scanDot;
    private ObjectAnimator pulse;
    private final Map<String, JSONObject> found = new LinkedHashMap<>();
    private volatile boolean scanning;
    private SharedPreferences prefs;
    private Typeface medium, mono;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("remote-screen", MODE_PRIVATE);
        medium = Typeface.create("sans-serif-medium", Typeface.NORMAL);
        mono = Typeface.MONOSPACE;

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setFitsSystemWindows(true);
        scroll.setVerticalScrollBarEnabled(false);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(20), dp(36), dp(20), dp(28));
        // keep a comfortable reading width on tablets and in landscape
        android.widget.FrameLayout holder = new android.widget.FrameLayout(this);
        int screenW = getResources().getDisplayMetrics().widthPixels;
        holder.addView(col, new android.widget.FrameLayout.LayoutParams(Math.min(screenW, dp(560)),
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER_HORIZONTAL));
        scroll.addView(holder);

        // header
        ImageView mark = new ImageView(this);
        mark.setImageResource(R.drawable.ic_mark);
        col.addView(mark, new LinearLayout.LayoutParams(dp(48), dp(48)));
        TextView title = text("Remote Screen", 28, T1, medium);
        title.setLetterSpacing(-0.02f);
        title.setPadding(0, dp(22), 0, dp(4));
        col.addView(title);
        col.addView(text("See and control your computer from here.", 15, T2, null));

        // on this network
        LinearLayout head = new LinearLayout(this);
        head.setGravity(Gravity.CENTER_VERTICAL);
        head.setPadding(dp(4), dp(36), dp(2), dp(10));
        head.addView(label("On this network"), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        LinearLayout scanBtn = new LinearLayout(this);
        scanBtn.setGravity(Gravity.CENTER_VERTICAL);
        scanBtn.setPadding(dp(10), dp(6), dp(10), dp(6));
        scanBtn.setBackground(ripple(0x00000000, 0, 8));
        scanDot = new View(this);
        scanDot.setBackground(round(LIVE, 0, 3));
        LinearLayout.LayoutParams dotLp = new LinearLayout.LayoutParams(dp(6), dp(6));
        dotLp.rightMargin = dp(8);
        scanBtn.addView(scanDot, dotLp);
        scanLabel = text("Scanning", 13, T2, medium);
        scanBtn.addView(scanLabel);
        scanBtn.setOnClickListener(v -> scan());
        head.addView(scanBtn);
        col.addView(head);
        pulse = ObjectAnimator.ofFloat(scanDot, "alpha", 1f, 0.2f);
        pulse.setDuration(650);
        pulse.setRepeatMode(ValueAnimator.REVERSE);
        pulse.setRepeatCount(ValueAnimator.INFINITE);

        foundCard = card();
        col.addView(foundCard);

        // recent
        recentSection = new LinearLayout(this);
        recentSection.setOrientation(LinearLayout.VERTICAL);
        TextView recentLabel = label("Recent");
        recentLabel.setPadding(dp(4), dp(30), 0, dp(10));
        recentSection.addView(recentLabel);
        recentCard = card();
        recentSection.addView(recentCard);
        col.addView(recentSection);

        // connect by address
        TextView connect = text("Connect by address", 15, 0xFF000000, medium);
        connect.setGravity(Gravity.CENTER);
        connect.setBackground(ripple(T1, 0, 14));
        connect.setOnClickListener(v -> askAddress());
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(52));
        clp.topMargin = dp(30);
        col.addView(connect, clp);

        TextView help = text("Start Remote Screen on your computer and join the same Wi-Fi. "
                + "Or scan the QR code in its window with your camera. "
                + "Away from home? Turn on Internet access there first and use its link.", 13, T3, null);
        help.setLineSpacing(dp(3), 1f);
        help.setGravity(Gravity.CENTER);
        help.setPadding(dp(12), dp(18), dp(12), 0);
        col.addView(help);

        setContentView(scroll);
    }

    @Override
    protected void onResume() {
        super.onResume();
        renderRecent();
        scan();
    }

    @Override
    protected void onPause() {
        super.onPause();
        scanning = false;
    }

    // ------------------------------------------------------------------ discovery
    private void scan() {
        if (scanning) return;
        scanning = true;
        found.clear();
        foundCard.removeAllViews();
        foundCard.addView(message("Looking for computers…", null));
        setScanState(true);
        new Thread(() -> {
            byte[] probe = "RSCREEN_DISCOVER".getBytes(StandardCharsets.UTF_8);
            try (DatagramSocket sock = new DatagramSocket()) {
                sock.setBroadcast(true);
                sock.setSoTimeout(250);
                List<InetAddress> targets = broadcastTargets();
                long end = System.currentTimeMillis() + 3000, nextSend = 0;
                int sent = 0;
                byte[] buf = new byte[2048];
                while (scanning && System.currentTimeMillis() < end) {
                    if (sent < 3 && System.currentTimeMillis() >= nextSend) {
                        for (InetAddress t : targets) {
                            try { sock.send(new DatagramPacket(probe, probe.length, t, PORT)); } catch (Exception ignored) { }
                        }
                        sent++;
                        nextSend = System.currentTimeMillis() + 800;
                    }
                    try {
                        DatagramPacket p = new DatagramPacket(buf, buf.length);
                        sock.receive(p);
                        JSONObject o = new JSONObject(new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8));
                        if (!"remote-screen".equals(o.optString("app"))) continue;
                        o.put("host", p.getAddress().getHostAddress());
                        runOnUiThread(() -> addFound(o));
                    } catch (SocketTimeoutException ignored) {
                    } catch (Exception ignored) { }
                }
            } catch (Exception ignored) { }
            scanning = false;
            runOnUiThread(() -> {
                setScanState(false);
                if (found.isEmpty()) {
                    foundCard.removeAllViews();
                    foundCard.addView(message("No computers found",
                            "Make sure Remote Screen is running and you're on the same Wi-Fi."));
                }
            });
        }).start();
    }

    private void setScanState(boolean on) {
        scanLabel.setText(on ? "Scanning" : "Scan again");
        scanLabel.setTextColor(on ? T2 : T1);
        scanDot.setVisibility(on ? View.VISIBLE : View.GONE);
        if (on) pulse.start(); else pulse.cancel();
    }

    private static List<InetAddress> broadcastTargets() {
        List<InetAddress> out = new ArrayList<>();
        try {
            for (NetworkInterface ni : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!ni.isUp() || ni.isLoopback()) continue;
                for (InterfaceAddress ia : ni.getInterfaceAddresses()) {
                    if (ia.getBroadcast() != null && !out.contains(ia.getBroadcast())) out.add(ia.getBroadcast());
                }
            }
        } catch (Exception ignored) { }
        try { out.add(InetAddress.getByName("255.255.255.255")); } catch (Exception ignored) { }
        return out;
    }

    private void addFound(JSONObject o) {
        String key = o.optString("host") + ":" + o.optInt("port", PORT);
        if (found.containsKey(key)) return;
        if (found.isEmpty()) foundCard.removeAllViews();
        found.put(key, o);
        String name = o.optString("name", o.optString("host"));
        String os = o.optString("os");
        String sub = o.optString("host") + (o.optInt("port", PORT) != PORT ? ":" + o.optInt("port") : "")
                + (os.isEmpty() ? "" : "  ·  " + os);
        nameRecent(o.optString("host"), o.optInt("port", PORT), name);
        addRow(foundCard, row(R.drawable.ic_display, name, sub, true,
                v -> open(o.optString("host"), o.optInt("port", PORT), name, false), null));
    }

    // ------------------------------------------------------------------ recent
    private JSONArray recent() {
        try { return new JSONArray(prefs.getString("recent", "[]")); } catch (Exception e) { return new JSONArray(); }
    }

    /** The port a link points to: https links (internet access) have none, and mean 443. */
    static int portOf(Uri u) {
        return u.getPort() > 0 ? u.getPort() : isHttps(u) ? 443 : PORT;
    }

    static boolean isHttps(Uri u) {
        return "https".equalsIgnoreCase(u.getScheme());
    }

    static void remember(SharedPreferences prefs, Uri u) {
        remember(prefs, u.getHost(), portOf(u), u.getHost(), isHttps(u));
    }

    static void remember(SharedPreferences prefs, String host, int port, String name, boolean https) {
        try {
            JSONArray old = new JSONArray(prefs.getString("recent", "[]"));
            JSONArray out = new JSONArray();
            out.put(new JSONObject().put("host", host).put("port", port).put("name", name).put("https", https));
            for (int i = 0; i < old.length() && out.length() < 8; i++) {
                JSONObject o = old.getJSONObject(i);
                if (!(o.optString("host").equals(host) && o.optInt("port") == port)) out.put(o);
            }
            prefs.edit().putString("recent", out.toString()).apply();
        } catch (Exception ignored) { }
    }

    /** A computer found on the network gives its real name to a matching Recent entry. */
    private void nameRecent(String host, int port, String name) {
        try {
            JSONArray r = recent();
            boolean changed = false;
            for (int i = 0; i < r.length(); i++) {
                JSONObject o = r.getJSONObject(i);
                if (o.optString("host").equals(host) && o.optInt("port", PORT) == port && !name.equals(o.optString("name"))) {
                    o.put("name", name);
                    changed = true;
                }
            }
            if (changed) {
                prefs.edit().putString("recent", r.toString()).apply();
                renderRecent();
            }
        } catch (Exception ignored) { }
    }

    private void renderRecent() {
        recentCard.removeAllViews();
        JSONArray r = recent();
        recentSection.setVisibility(r.length() == 0 ? View.GONE : View.VISIBLE);
        for (int i = 0; i < r.length(); i++) {
            JSONObject o = r.optJSONObject(i);
            if (o == null) continue;
            String host = o.optString("host");
            int port = o.optInt("port", PORT);
            boolean https = o.optBoolean("https");
            String name = o.optString("name", host);
            final int idx = i;
            String portText = port == (https ? 443 : PORT) ? "" : ":" + port;
            String sub = name.equals(host) ? (https ? "Internet link" : portText) : host + portText;
            addRow(recentCard, row(R.drawable.ic_history, name, sub.isEmpty() ? "Hold to remove" : sub, false,
                    v -> open(host, port, name, https), v -> {
                        confirm("Remove " + name + "?", "It will no longer appear in Recent.", "Remove", () -> {
                            JSONArray cur = recent();
                            cur.remove(idx);
                            prefs.edit().putString("recent", cur.toString()).apply();
                            renderRecent();
                        });
                        return true;
                    }));
        }
    }

    // ------------------------------------------------------------------ open
    private void open(String host, int port, String name, boolean https) {
        remember(prefs, host, port, name, https);
        String h = host.contains(":") ? "[" + host + "]" : host;  // IPv6
        Intent i = new Intent(this, ViewerActivity.class);
        // no ":443", so the page keeps the origin its access key was saved under
        i.putExtra("url", (https ? "https://" : "http://") + h + (https && port == 443 ? "" : ":" + port) + "/");
        startActivity(i);
    }

    private void connectTo(String s) {
        s = s.trim();
        if (s.isEmpty()) return;
        if (s.contains("://")) {  // pasted full link (may contain the key)
            Uri u = Uri.parse(s);
            if (u.getHost() == null) return;
            remember(prefs, u);
            startActivity(new Intent(this, ViewerActivity.class).putExtra("url", s));
            return;
        }
        String host = s;
        int port = PORT;
        int c = s.lastIndexOf(':');
        if (c > 0 && s.indexOf(':') == c) {
            host = s.substring(0, c);
            try { port = Integer.parseInt(s.substring(c + 1)); } catch (NumberFormatException ignored) { }
        }
        // an internet address typed without https://
        boolean https = host.toLowerCase(java.util.Locale.ROOT).endsWith(".trycloudflare.com");
        open(host, https ? 443 : port, host, https);
    }

    // ------------------------------------------------------------------ sheets
    private Dialog sheet(LinearLayout body) {
        Dialog d = new Dialog(this);
        d.requestWindowFeature(Window.FEATURE_NO_TITLE);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(dp(22), dp(22), dp(22), dp(18));
        GradientDrawable bg = round(S1, LINE2, 22);
        body.setBackground(bg);
        LinearLayout wrap = new LinearLayout(this);
        wrap.setPadding(dp(10), 0, dp(10), dp(10));
        wrap.addView(body, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        d.setContentView(wrap);
        Window w = d.getWindow();
        if (w != null) {
            w.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            w.setLayout(Math.min(getResources().getDisplayMetrics().widthPixels, dp(560)),
                    ViewGroup.LayoutParams.WRAP_CONTENT);
            w.setGravity(Gravity.BOTTOM);
            w.setDimAmount(0.6f);
            w.setWindowAnimations(android.R.style.Animation_InputMethod);
        }
        return d;
    }

    private LinearLayout buttons(Dialog d, String okText, int okColor, int okTextColor, Runnable ok) {
        LinearLayout row = new LinearLayout(this);
        row.setPadding(0, dp(18), 0, 0);
        TextView cancel = text("Cancel", 15, T2, medium);
        cancel.setGravity(Gravity.CENTER);
        cancel.setBackground(ripple(S2, LINE2, 12));
        cancel.setOnClickListener(v -> d.dismiss());
        TextView go = text(okText, 15, okTextColor, medium);
        go.setGravity(Gravity.CENTER);
        go.setBackground(ripple(okColor, 0, 12));
        go.setOnClickListener(v -> { d.dismiss(); ok.run(); });
        LinearLayout.LayoutParams a = new LinearLayout.LayoutParams(0, dp(48), 1);
        LinearLayout.LayoutParams b = new LinearLayout.LayoutParams(0, dp(48), 1);
        b.leftMargin = dp(10);
        row.addView(cancel, a);
        row.addView(go, b);
        return row;
    }

    private void askAddress() {
        LinearLayout body = new LinearLayout(this);
        Dialog d = sheet(body);
        body.addView(text("Connect by address", 19, T1, medium));
        TextView sub = text("Enter the address from the Remote Screen window on the computer, or paste its link.", 14, T2, null);
        sub.setPadding(0, dp(6), 0, dp(16));
        body.addView(sub);
        EditText input = new EditText(this);
        input.setHint("192.168.1.20");
        input.setHintTextColor(0xFF3A3A40);
        input.setTextColor(T1);
        input.setTypeface(mono);
        input.setTextSize(17);
        input.setSingleLine();
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setImeOptions(EditorInfo.IME_ACTION_GO);
        input.setPadding(dp(16), 0, dp(16), 0);
        input.setBackground(round(S2, LINE2, 12));
        body.addView(input, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(54)));
        Runnable go = () -> connectTo(input.getText().toString());
        input.setOnEditorActionListener((v, id, ev) -> { d.dismiss(); go.run(); return true; });
        body.addView(buttons(d, "Connect", T1, 0xFF000000, go));
        if (d.getWindow() != null) d.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE);
        d.show();
        input.requestFocus();
    }

    private void confirm(String title, String message, String okText, Runnable ok) {
        LinearLayout body = new LinearLayout(this);
        Dialog d = sheet(body);
        body.addView(text(title, 19, T1, medium));
        TextView sub = text(message, 14, T2, null);
        sub.setPadding(0, dp(6), 0, 0);
        body.addView(sub);
        body.addView(buttons(d, okText, 0x24FF8F7A, DANGER, ok));
        d.show();
    }

    // ------------------------------------------------------------------ tiny UI kit
    int dp(float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics()));
    }

    TextView text(String s, float sp, int color, Typeface tf) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        if (tf != null) t.setTypeface(tf);
        t.setIncludeFontPadding(false);
        return t;
    }

    TextView label(String s) {
        TextView t = text(s.toUpperCase(), 11, T3, medium);
        t.setLetterSpacing(0.1f);
        return t;
    }

    GradientDrawable round(int fill, int stroke, float radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setCornerRadius(dp(radiusDp));
        if (stroke != 0) g.setStroke(Math.max(1, dp(0.75f)), stroke);
        return g;
    }

    Drawable ripple(int fill, int stroke, float radiusDp) {
        return new RippleDrawable(ColorStateList.valueOf(0x1FFFFFFF), round(fill, stroke, radiusDp),
                round(0xFFFFFFFF, 0, radiusDp));
    }

    LinearLayout card() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setBackground(round(S1, LINE, 18));
        c.setClipToOutline(true);
        return c;
    }

    void addRow(LinearLayout card, View row) {
        if (card.getChildCount() > 0) {
            View div = new View(this);
            div.setBackgroundColor(LINE);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Math.max(1, dp(0.75f)));
            lp.leftMargin = dp(72);
            card.addView(div, lp);
        }
        card.addView(row);
    }

    View message(String title, String sub) {
        LinearLayout m = new LinearLayout(this);
        m.setOrientation(LinearLayout.VERTICAL);
        m.setPadding(dp(18), dp(20), dp(18), dp(20));
        m.addView(text(title, 15, sub == null ? T3 : T1, sub == null ? null : medium));
        if (sub != null) {
            TextView s = text(sub, 13, T3, null);
            s.setPadding(0, dp(6), 0, 0);
            s.setLineSpacing(dp(2), 1f);
            m.addView(s);
        }
        return m;
    }

    View row(int icon, String title, String sub, boolean accentDot,
             View.OnClickListener click, View.OnLongClickListener longClick) {
        LinearLayout r = new LinearLayout(this);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPadding(dp(16), dp(14), dp(14), dp(14));
        r.setBackground(new RippleDrawable(ColorStateList.valueOf(0x14FFFFFF), null, new ColorDrawable(0xFFFFFFFF)));
        r.setOnClickListener(click);
        if (longClick != null) r.setOnLongClickListener(longClick);

        android.widget.FrameLayout tile = new android.widget.FrameLayout(this);
        tile.setBackground(round(S2, LINE, 11));
        ImageView ic = new ImageView(this);
        ic.setImageResource(icon);
        ic.setImageTintList(ColorStateList.valueOf(T2));
        android.widget.FrameLayout.LayoutParams icLp = new android.widget.FrameLayout.LayoutParams(dp(20), dp(20), Gravity.CENTER);
        tile.addView(ic, icLp);
        if (accentDot) {  // online indicator
            View dot = new View(this);
            dot.setBackground(round(LIVE, S1, 4));
            android.widget.FrameLayout.LayoutParams dLp = new android.widget.FrameLayout.LayoutParams(dp(9), dp(9), Gravity.END | Gravity.BOTTOM);
            dLp.setMargins(0, 0, dp(4), dp(4));
            tile.addView(dot, dLp);
        }
        r.addView(tile, new LinearLayout.LayoutParams(dp(42), dp(42)));

        LinearLayout t = new LinearLayout(this);
        t.setOrientation(LinearLayout.VERTICAL);
        t.setPadding(dp(14), 0, dp(8), 0);
        t.addView(text(title, 16, T1, medium));
        if (sub != null && !sub.isEmpty()) {
            TextView s = text(sub, 12.5f, T3, mono);
            s.setPadding(0, dp(5), 0, 0);
            t.addView(s);
        }
        r.addView(t, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));

        ImageView chev = new ImageView(this);
        chev.setImageResource(R.drawable.ic_chevron);
        chev.setImageTintList(ColorStateList.valueOf(T3));
        r.addView(chev, new LinearLayout.LayoutParams(dp(18), dp(18)));
        return r;
    }
}
