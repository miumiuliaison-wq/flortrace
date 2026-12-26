"""Stage and patch p4a WebView startup & Android background keep-alive shell.

Run inside WSL before buildozer. Cached bootstrap/dist copies are updated as well.
The upstream checkout remains unchanged; patches and assets live in this project.
"""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

ACTIVITY = Path("src/main/java/org/kivy/android/PythonActivity.java")
SERVICE = Path("src/main/java/org/kivy/android/FlortraceKeepAliveService.java")
RECEIVER = Path("src/main/java/org/kivy/android/FlortraceWakeReceiver.java")
MANIFEST = Path("templates/AndroidManifest.tmpl.xml")
P4A_BUILD_PY = Path("pythonforandroid/build.py")

LOADER = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>flortrace</title><link rel="stylesheet" href="_loading_style.css"></head><body><main><img src="flortrace-startup.jpg" alt="蓝色花卉"><h1>flortrace</h1><p role="status">正在准备，请稍候…</p></main></body></html>"""
STYLE = """html,body{margin:0;height:100%;overflow:hidden;background:#080b12;color:#f4f7fb;font-family:serif}main{height:100%;position:relative;isolation:isolate;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;box-sizing:border-box;padding:0 24px max(48px,env(safe-area-inset-bottom))}img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:-2}main::after{content:"";position:absolute;inset:55% 0 0;background:linear-gradient(transparent,#080b12b3);z-index:-1}h1{font-size:32px;font-weight:400;letter-spacing:.04em;margin:12px 0 0}p{font:14px sans-serif;color:#c7d3e8;margin:12px 0}"""

KEEPALIVE_SERVICE_JAVA = r'''package org.kivy.android;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

/**
 * Same-process foreground keep-alive service for flortrace.
 * Polls the local Python server directly so background status, notifications,
 * run WakeLock, and Doze wake alarms continue working even while WebView is paused.
 */
public class FlortraceKeepAliveService extends Service {
    private static final String TAG = "FlortraceKeepAlive";
    private static final String CHANNEL_STATUS = "flortrace_keepalive";
    private static final String CHANNEL_ALERT = "flortrace_alerts";
    private static final int NOTIF_ID = 2401;
    private static final int ALERT_NOTIF_ID = 2402;
    private static final int WAKE_REQ_CODE = 2403;
    private static final int[] LOCAL_PORTS = new int[]{5000, 8000, 8080};

    public static final String ACTION_SYNC = "org.kivy.android.FLORTRACE_SYNC";
    public static final String ACTION_WAKE = "org.kivy.android.FLORTRACE_WAKE";
    public static final String ACTION_STOP = "org.kivy.android.FLORTRACE_STOP";

    private static volatile boolean sActive = false;
    private static volatile String sLastTitle = "flortrace · 后台在线";
    private static volatile String sLastText = "本地服务运行中";
    private static volatile int sLastPercent = -1;

    private ScheduledExecutorService mExecutor;
    private ScheduledFuture<?> mNextPoll;
    private PowerManager.WakeLock mRunWakeLock;
    private WifiManager.WifiLock mWifiLock;
    private String mLastAlertText = "";

    public static boolean isActive() {
        return sActive;
    }

    public static void sync(Context context) {
        dispatch(context, ACTION_SYNC);
    }

    public static void wake(Context context) {
        dispatch(context, ACTION_WAKE);
    }

    public static void stop(Context context) {
        try {
            Intent intent = new Intent(context, FlortraceKeepAliveService.class);
            intent.setAction(ACTION_STOP);
            context.stopService(intent);
        } catch (RuntimeException error) {
            Log.w(TAG, "stopService failed", error);
        }
        sActive = false;
    }

    private static void dispatch(Context context, String action) {
        try {
            Intent intent = new Intent(context, FlortraceKeepAliveService.class);
            intent.setAction(action);
            if (Build.VERSION.SDK_INT >= 26) {
                context.startForegroundService(intent);
            } else {
                context.startService(intent);
            }
        } catch (RuntimeException error) {
            Log.w(TAG, "startForegroundService failed for " + action, error);
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        ensureChannels();
        mExecutor = Executors.newSingleThreadScheduledExecutor();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : ACTION_SYNC;
        if (ACTION_STOP.equals(action)) {
            stopSelfSafely();
            return START_NOT_STICKY;
        }
        promoteForeground(sLastTitle, sLastText, sLastPercent);
        sActive = true;
        final boolean wakeNow = ACTION_WAKE.equals(action);
        schedulePoll(0L, wakeNow);
        return START_STICKY;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onTaskRemoved(Intent rootIntent) {
        if (sActive) {
            schedulePoll(1000L, false);
        }
        super.onTaskRemoved(rootIntent);
    }

    @Override
    public void onDestroy() {
        sActive = false;
        cancelWakeAlarm();
        releaseLocks();
        if (mNextPoll != null) {
            mNextPoll.cancel(true);
            mNextPoll = null;
        }
        if (mExecutor != null) {
            mExecutor.shutdownNow();
            mExecutor = null;
        }
        super.onDestroy();
    }

    private synchronized void schedulePoll(long delayMs, final boolean wake) {
        if (mExecutor == null || mExecutor.isShutdown()) {
            return;
        }
        if (mNextPoll != null) {
            mNextPoll.cancel(false);
        }
        mNextPoll = mExecutor.schedule(new Runnable() {
            @Override
            public void run() {
                pollServer(wake);
            }
        }, Math.max(0L, delayMs), TimeUnit.MILLISECONDS);
    }

    private void pollServer(boolean wake) {
        JSONObject payload = fetchKeepAlive(wake);
        if (payload == null) {
            if (sActive) {
                schedulePoll(15000L, false);
            }
            return;
        }
        boolean keepService = payload.optBoolean("keep_service", false);
        if (!keepService) {
            stopSelfSafely();
            return;
        }
        boolean needWakeLock = payload.optBoolean("need_wakelock", false);
        boolean running = payload.optBoolean("running", false);
        String title = payload.optString("title", "flortrace · 后台在线");
        String text = payload.optString("text", "本地服务运行中");
        int percent = payload.optInt("progress_percent", -1);
        boolean alert = payload.optBoolean("alert", false);
        String alertText = payload.optString("alert_text", "");
        int nextWakeS = payload.optInt("next_wake_s", 0);

        sLastTitle = title;
        sLastText = text;
        sLastPercent = percent;

        updateLocks(needWakeLock);
        updateNotification(title, text, percent);
        if (alert && alertText.length() > 0) {
            if (!alertText.equals(mLastAlertText)) {
                mLastAlertText = alertText;
                postAlertNotification(title, alertText);
            }
        } else {
            mLastAlertText = "";
        }

        if (nextWakeS > 0) {
            scheduleWakeAlarm(nextWakeS);
        } else {
            cancelWakeAlarm();
        }
        schedulePoll(running ? 5000L : 20000L, false);
    }

    private JSONObject fetchKeepAlive(boolean wake) {
        String query = wake ? "/api/keepalive?wake=1" : "/api/keepalive";
        for (int port : LOCAL_PORTS) {
            HttpURLConnection conn = null;
            try {
                URL url = new URL("http://127.0.0.1:" + port + query);
                conn = (HttpURLConnection) url.openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(2000);
                conn.setReadTimeout(3000);
                if (conn.getResponseCode() != 200) {
                    continue;
                }
                BufferedReader reader = new BufferedReader(
                        new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8));
                StringBuilder sb = new StringBuilder();
                String line;
                while ((line = reader.readLine()) != null) {
                    sb.append(line);
                }
                reader.close();
                return new JSONObject(sb.toString());
            } catch (Exception ignored) {
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
        }
        return null;
    }

    private synchronized void updateLocks(boolean acquire) {
        if (acquire) {
            try {
                if (mRunWakeLock == null) {
                    PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
                    if (pm != null) {
                        mRunWakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "flortrace:run_wakelock");
                        mRunWakeLock.setReferenceCounted(false);
                    }
                }
                if (mRunWakeLock != null && !mRunWakeLock.isHeld()) {
                    mRunWakeLock.acquire(2L * 60L * 60L * 1000L);
                }
            } catch (RuntimeException error) {
                Log.w(TAG, "WakeLock acquire failed", error);
            }
            try {
                if (mWifiLock == null) {
                    WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
                    if (wm != null) {
                        mWifiLock = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "flortrace:wifi_lock");
                        mWifiLock.setReferenceCounted(false);
                    }
                }
                if (mWifiLock != null && !mWifiLock.isHeld()) {
                    mWifiLock.acquire();
                }
            } catch (RuntimeException error) {
                Log.w(TAG, "WifiLock acquire failed", error);
            }
        } else {
            releaseLocks();
        }
    }

    private synchronized void releaseLocks() {
        try {
            if (mRunWakeLock != null && mRunWakeLock.isHeld()) {
                mRunWakeLock.release();
            }
        } catch (RuntimeException ignored) {
        }
        try {
            if (mWifiLock != null && mWifiLock.isHeld()) {
                mWifiLock.release();
            }
        } catch (RuntimeException ignored) {
        }
    }

    private void scheduleWakeAlarm(int delaySeconds) {
        try {
            AlarmManager am = (AlarmManager) getSystemService(Context.ALARM_SERVICE);
            if (am == null) return;
            PendingIntent pi = wakePendingIntent();
            long triggerAt = SystemClock.elapsedRealtime() + Math.max(15, delaySeconds) * 1000L;
            if (Build.VERSION.SDK_INT >= 23) {
                am.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, triggerAt, pi);
            } else {
                am.set(AlarmManager.ELAPSED_REALTIME_WAKEUP, triggerAt, pi);
            }
        } catch (RuntimeException error) {
            Log.w(TAG, "scheduleWakeAlarm failed", error);
        }
    }

    private void cancelWakeAlarm() {
        try {
            AlarmManager am = (AlarmManager) getSystemService(Context.ALARM_SERVICE);
            if (am != null) {
                am.cancel(wakePendingIntent());
            }
        } catch (RuntimeException ignored) {
        }
    }

    private PendingIntent wakePendingIntent() {
        Intent intent = new Intent(this, FlortraceWakeReceiver.class);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 23) {
            flags |= PendingIntent.FLAG_IMMUTABLE;
        }
        return PendingIntent.getBroadcast(this, WAKE_REQ_CODE, intent, flags);
    }

    private void stopSelfSafely() {
        sActive = false;
        cancelWakeAlarm();
        releaseLocks();
        try {
            stopForeground(true);
        } catch (RuntimeException ignored) {
        }
        stopSelf();
    }

    private void ensureChannels() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;
        NotificationChannel statusChannel = new NotificationChannel(
                CHANNEL_STATUS, "后台运行状态", NotificationManager.IMPORTANCE_LOW);
        statusChannel.setDescription("保持 flortrace 切后台在线与定时待机状态");
        statusChannel.setShowBadge(false);
        nm.createNotificationChannel(statusChannel);

        NotificationChannel alertChannel = new NotificationChannel(
                CHANNEL_ALERT, "定时跑步提醒", NotificationManager.IMPORTANCE_DEFAULT);
        alertChannel.setDescription("登录失效或自动定时异常提醒");
        nm.createNotificationChannel(alertChannel);
    }

    private Notification buildNotification(String channelId, String title, String text, int percent, boolean ongoing) {
        Intent openIntent = new Intent(this, PythonActivity.class);
        openIntent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 23) {
            flags |= PendingIntent.FLAG_IMMUTABLE;
        }
        PendingIntent contentIntent = PendingIntent.getActivity(this, 0, openIntent, flags);
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, channelId)
                : new Notification.Builder(this);
        int iconId = getApplicationInfo().icon;
        builder.setSmallIcon(iconId != 0 ? iconId : android.R.drawable.stat_notify_sync)
                .setContentTitle(title)
                .setContentText(text)
                .setContentIntent(contentIntent)
                .setOngoing(ongoing)
                .setOnlyAlertOnce(ongoing);
        if (ongoing && percent >= 0 && percent <= 100) {
            builder.setProgress(100, percent, false);
        }
        return builder.build();
    }

    private void promoteForeground(String title, String text, int percent) {
        Notification notification = buildNotification(CHANNEL_STATUS, title, text, percent, true);
        if (Build.VERSION.SDK_INT >= 29) {
            try {
                startForeground(NOTIF_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
                return;
            } catch (RuntimeException error) {
                Log.w(TAG, "startForeground with dataSync failed, falling back", error);
            }
        }
        startForeground(NOTIF_ID, notification);
    }

    private void updateNotification(String title, String text, int percent) {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm != null) {
            nm.notify(NOTIF_ID, buildNotification(CHANNEL_STATUS, title, text, percent, true));
        }
    }

    private void postAlertNotification(String title, String text) {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm != null) {
            nm.notify(ALERT_NOTIF_ID, buildNotification(CHANNEL_ALERT, title, text, -1, false));
        }
    }
}
'''

WAKE_RECEIVER_JAVA = r'''package org.kivy.android;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.PowerManager;

/**
 * Receives Doze-tolerant AlarmManager pulses and pokes FlortraceKeepAliveService
 * so the Python scheduler evaluates right on time.
 */
public class FlortraceWakeReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        PowerManager.WakeLock pulse = null;
        try {
            PowerManager pm = (PowerManager) context.getSystemService(Context.POWER_SERVICE);
            if (pm != null) {
                pulse = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "flortrace:wake_pulse");
                pulse.setReferenceCounted(false);
                pulse.acquire(8000L);
            }
        } catch (RuntimeException ignored) {
        }
        try {
            FlortraceKeepAliveService.wake(context);
        } finally {
            if (pulse != null && pulse.isHeld()) {
                try {
                    pulse.release();
                } catch (RuntimeException ignored) {
                }
            }
        }
    }
}
'''


def patch_build_py(text: str) -> str:
    """Ensure dual-arch builds clear p4a's build venv so ensurepip does not corrupt upgraded pip."""
    anchor = "        shprint(host_python, '-m', 'venv', 'venv')"
    assert text.count(anchor) == 1, "Unsupported p4a build.py venv template"
    return text.replace(anchor, "        shprint(host_python, '-m', 'venv', '--clear', 'venv')")


def patch_manifest(text: str) -> str:
    anchor = """                  {% if args.activity_launch_mode %}
                  android:launchMode="{{ args.activity_launch_mode }}"
                  {% endif %}"""
    assert text.count(anchor) == 1, "Unsupported p4a manifest launchMode template"
    text = text.replace(anchor, """                  {% if args.activity_launch_mode %}
                  android:launchMode="{{ args.activity_launch_mode }}"
                  {% else %}
                  android:launchMode="singleTask"
                  {% endif %}""")

    anchor = "        {% if service %}"
    assert text.count(anchor) == 1, "Unsupported p4a manifest service anchor"
    text = text.replace(anchor, """        <service android:name="org.kivy.android.FlortraceKeepAliveService"
                 android:exported="false"
                 android:stopWithTask="false"
                 android:foregroundServiceType="dataSync" />
        <receiver android:name="org.kivy.android.FlortraceWakeReceiver"
                  android:exported="false" />

        {% if service %}""")
    return text


def patch_activity(text: str) -> str:
    anchor = '            PythonActivity.nativeSetenv("ANDROID_PRIVATE", mFilesDirectory);'
    assert text.count(anchor) == 1, "Unsupported p4a environment template"
    text = text.replace(anchor, anchor + '''
            // Non-unique device metadata only. Installation GUID lives in private Python data.
            PythonActivity.nativeSetenv("FLORTRACE_DEVICE_NAME",
                android.os.Build.MANUFACTURER + "(" + android.os.Build.MODEL + ")");
            PythonActivity.nativeSetenv("FLORTRACE_SYS_VERSION", android.os.Build.VERSION.RELEASE);
''')
    anchor = "    private static final String TAG = \"PythonActivity\";"
    assert text.count(anchor) == 1
    text = text.replace(anchor, anchor + """
    private long mFloralShownAt = 0;
    private boolean mFloralPageReady = false;
    private boolean mFloralReleased = false;
    private android.widget.FrameLayout mFloralOverlay;
    private String mPendingGeoOrigin = null;
    private android.webkit.GeolocationPermissions.Callback mPendingGeoCallback = null;

    private android.webkit.WebChromeClient createFlortraceChromeClient() {
        return new android.webkit.WebChromeClient() {
            @Override
            public void onGeolocationPermissionsShowPrompt(
                    final String origin,
                    final android.webkit.GeolocationPermissions.Callback callback) {
                if (origin == null || !origin.startsWith("http://127.0.0.1:")) {
                    callback.invoke(origin, false, false);
                    return;
                }
                if (checkCurrentPermission("android.permission.ACCESS_FINE_LOCATION")
                        || checkCurrentPermission("android.permission.ACCESS_COARSE_LOCATION")) {
                    callback.invoke(origin, true, false);
                    return;
                }
                mPendingGeoOrigin = origin;
                mPendingGeoCallback = callback;
                requestPermissionsWithRequestCode(
                    new String[]{
                        "android.permission.ACCESS_FINE_LOCATION",
                        "android.permission.ACCESS_COARSE_LOCATION"
                    }, 2402);
            }
        };
    }

    private final class FlortraceBridge {
        @android.webkit.JavascriptInterface
        public boolean isAndroid() {
            return true;
        }

        @android.webkit.JavascriptInterface
        public String getEnvironment() {
            try {
                org.json.JSONObject info = new org.json.JSONObject();
                info.put("is_android", true);
                info.put("sdk_int", android.os.Build.VERSION.SDK_INT);
                info.put("service_active", FlortraceKeepAliveService.isActive());
                android.app.NotificationManager nm =
                    (android.app.NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
                boolean notifOk = nm == null || android.os.Build.VERSION.SDK_INT < 24 || nm.areNotificationsEnabled();
                if (android.os.Build.VERSION.SDK_INT >= 33) {
                    notifOk = notifOk && checkCurrentPermission("android.permission.POST_NOTIFICATIONS");
                }
                info.put("notifications_enabled", notifOk);
                boolean batteryOk = true;
                if (android.os.Build.VERSION.SDK_INT >= 23) {
                    PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
                    batteryOk = pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());
                }
                info.put("ignoring_battery_optimizations", batteryOk);
                return info.toString();
            } catch (Exception error) {
                return "{\\"is_android\\":true}";
            }
        }

        @android.webkit.JavascriptInterface
        public void syncKeepAlive() {
            FlortraceKeepAliveService.sync(PythonActivity.this);
        }

        @android.webkit.JavascriptInterface
        public void stopKeepAlive() {
            FlortraceKeepAliveService.stop(PythonActivity.this);
        }

        @android.webkit.JavascriptInterface
        public void requestNotificationPermission() {
            runOnUiThread(new Runnable() {
                @Override public void run() {
                    if (android.os.Build.VERSION.SDK_INT >= 33
                            && !checkCurrentPermission("android.permission.POST_NOTIFICATIONS")) {
                        requestPermissionsWithRequestCode(
                            new String[]{"android.permission.POST_NOTIFICATIONS"}, 2401);
                        return;
                    }
                    try {
                        Intent intent = new Intent();
                        if (android.os.Build.VERSION.SDK_INT >= 26) {
                            intent.setAction(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS);
                            intent.putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, getPackageName());
                        } else {
                            intent.setAction(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                            intent.setData(Uri.parse("package:" + getPackageName()));
                        }
                        startActivity(intent);
                    } catch (RuntimeException ignored) {
                    }
                }
            });
        }

        @android.webkit.JavascriptInterface
        public void requestIgnoreBatteryOptimizations() {
            runOnUiThread(new Runnable() {
                @Override public void run() {
                    if (android.os.Build.VERSION.SDK_INT < 23) return;
                    try {
                        Intent intent = new Intent(
                            android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                            Uri.parse("package:" + getPackageName()));
                        startActivity(intent);
                    } catch (RuntimeException error) {
                        try {
                            startActivity(new Intent(
                                android.provider.Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
                        } catch (RuntimeException ignored) {
                        }
                    }
                }
            });
        }

        @android.webkit.JavascriptInterface
        public void moveToBackground() {
            runOnUiThread(new Runnable() {
                @Override public void run() {
                    FlortraceKeepAliveService.sync(PythonActivity.this);
                    moveTaskToBack(true);
                }
            });
        }
    }

    private void attachRunningWebView() {
        PythonActivity.initialize();
        mWebView = new WebView(PythonActivity.mActivity);
        mWebView.setBackgroundColor(android.graphics.Color.rgb(244, 247, 251));
        mWebView.getSettings().setJavaScriptEnabled(true);
        mWebView.getSettings().setDomStorageEnabled(true);
        mWebView.getSettings().setGeolocationEnabled(true);
        mWebView.setWebChromeClient(createFlortraceChromeClient());
        mWebView.addJavascriptInterface(new FlortraceBridge(), "FlortraceAndroid");
        mWebView.setLayoutParams(new LayoutParams(LayoutParams.FILL_PARENT, LayoutParams.FILL_PARENT));
        mWebView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                Uri u = Uri.parse(url);
                if (mOpenExternalLinksInBrowser) {
                    if (!(u.getScheme().equals("file") || u.getHost().equals("127.0.0.1"))) {
                        startActivity(new Intent(Intent.ACTION_VIEW, u));
                        return true;
                    }
                }
                return false;
            }
            @Override
            public void onPageFinished(WebView view, String url) {
                CookieManager.getInstance().flush();
                if (url.startsWith("http://127.0.0.1:")) {
                    FlortraceKeepAliveService.sync(PythonActivity.this);
                }
            }
        });
        mLayout = new AbsoluteLayout(PythonActivity.mActivity);
        mLayout.setBackgroundColor(android.graphics.Color.rgb(244, 247, 251));
        mLayout.addView(mWebView);
        setContentView(mLayout);
        mFloralReleased = true;
        int paper = android.graphics.Color.rgb(244, 247, 251);
        getWindow().setStatusBarColor(paper);
        getWindow().setNavigationBarColor(paper);
        int flags = android.view.View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
        if (android.os.Build.VERSION.SDK_INT >= 26) {
            flags |= android.view.View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        }
        getWindow().getDecorView().setSystemUiVisibility(flags);
        mWebView.loadUrl("http://127.0.0.1:5000/");
    }
""")
    anchor = "        super.onCreate(savedInstanceState);"
    assert text.count(anchor) == 1, "Unsupported p4a onCreate template"
    text = text.replace(anchor, anchor + """
        // flortrace: dark botanical startup, then a light readable application bar.
        getWindow().setStatusBarColor(android.graphics.Color.rgb(8, 11, 18));
        getWindow().setNavigationBarColor(android.graphics.Color.rgb(8, 11, 18));
        getWindow().getDecorView().setSystemUiVisibility(
            android.view.View.SYSTEM_UI_FLAG_LAYOUT_STABLE
            | android.view.View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
            | android.view.View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
            | android.view.View.SYSTEM_UI_FLAG_FULLSCREEN
            | android.view.View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
            | android.view.View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        if (android.os.Build.VERSION.SDK_INT >= 28) {
            android.view.WindowManager.LayoutParams attributes = getWindow().getAttributes();
            attributes.layoutInDisplayCutoutMode = android.view.WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            getWindow().setAttributes(attributes);
        }
""")
    anchor = """        this.mActivity = this;
        this.showLoadingScreen();
        new UnpackFilesTask().execute(getAppRoot());"""
    assert text.count(anchor) == 1, "Unsupported p4a startup anchor"
    text = text.replace(anchor, """        this.mActivity = this;
        if (PythonActivity.mPythonThread != null && PythonActivity.mPythonThread.isAlive()) {
            attachRunningWebView();
            return;
        }
        this.showLoadingScreen();
        new UnpackFilesTask().execute(getAppRoot());""")

    anchor = "            mWebView.getSettings().setDomStorageEnabled(true);"
    assert text.count(anchor) == 1, "Unsupported p4a WebView settings anchor"
    text = text.replace(anchor, anchor + """
            mWebView.getSettings().setGeolocationEnabled(true);
            mWebView.setWebChromeClient(createFlortraceChromeClient());
            mWebView.addJavascriptInterface(new FlortraceBridge(), "FlortraceAndroid");""")

    anchor = "        if (havePermissionsCallback) {"
    assert text.count(anchor) == 1, "Unsupported p4a onRequestPermissionsResult anchor"
    text = text.replace(anchor, """        if (requestCode == 2402 && mPendingGeoCallback != null) {
            boolean granted = false;
            if (grantResults != null) {
                for (int r : grantResults) {
                    if (r == PackageManager.PERMISSION_GRANTED) {
                        granted = true;
                        break;
                    }
                }
            }
            mPendingGeoCallback.invoke(mPendingGeoOrigin, granted, false);
            mPendingGeoOrigin = null;
            mPendingGeoCallback = null;
        }
        if (havePermissionsCallback) {""")

    anchor = "                            CookieManager.getInstance().flush();"
    assert text.count(anchor) == 1, "Unsupported p4a WebView callback"
    text = text.replace(anchor, anchor + """
                            if (url.startsWith("http://127.0.0.1:")) {
                                FlortraceKeepAliveService.sync(PythonActivity.this);
                                if (!mFloralReleased) {
                                    view.postVisualStateCallback(0, new WebView.VisualStateCallback() {
                                        @Override public void onComplete(long requestId) {
                                            mFloralPageReady = true;
                                            removeLoadingScreen();
                                        }
                                    });
                                    getWindow().getDecorView().postDelayed(new Runnable() {
                                        @Override public void run() {
                                            if (!mFloralReleased) {
                                                mFloralPageReady = true;
                                                if (mFloralShownAt == 0) {
                                                    mFloralShownAt = SystemClock.elapsedRealtime() - 2000L;
                                                }
                                                removeLoadingScreen();
                                            }
                                        }
                                    }, 600L);
                                }
                            }
""")

    anchor = """        // make sure all child threads (python_thread) are stopped
        android.os.Process.killProcess(android.os.Process.myPid());"""
    assert text.count(anchor) == 1, "Unsupported p4a onDestroy anchor"
    text = text.replace(anchor, """        // Preserve the same-process Python server & scheduler while background keep-alive is active.
        if (!FlortraceKeepAliveService.isActive()) {
            android.os.Process.killProcess(android.os.Process.myPid());
        }""")

    anchor = """            // If there's no web page history, bubble up to the default
            // system behavior (probably exit the activity)
            if (SystemClock.elapsedRealtime() - lastBackClick > 2000) {"""
    assert text.count(anchor) == 1, "Unsupported p4a back button anchor"
    text = text.replace(anchor, """            if (FlortraceKeepAliveService.isActive()) {
                Toast.makeText(this, "flortrace 已转入后台保持在线", Toast.LENGTH_SHORT).show();
                moveTaskToBack(true);
                return true;
            }
            // If there's no web page history, bubble up to the default
            // system behavior (probably exit the activity)
            if (SystemClock.elapsedRealtime() - lastBackClick > 2000) {""")

    anchor = "mImageView.setScaleType(ImageView.ScaleType.FIT_CENTER);"
    assert text.count(anchor) == 1
    text = text.replace(anchor, "mImageView.setScaleType(ImageView.ScaleType.CENTER_CROP);")
    for anchor in ["            mWebView = new WebView(PythonActivity.mActivity);", "            mLayout = new AbsoluteLayout(PythonActivity.mActivity);"]:
        assert text.count(anchor) == 1, "Unsupported p4a loading view template"
        target = "mWebView" if "mWebView =" in anchor else "mLayout"
        text = text.replace(anchor, anchor + "\n            " + target + ".setBackgroundColor(android.graphics.Color.rgb(8, 11, 18));")
    anchor = "            mLayout.addView(mWebView);"
    assert text.count(anchor) == 1
    text = text.replace(anchor, anchor + """
            // Keep the original floral image over the WebView while it prepares.
            if (mFloralOverlay != null) {
                if (mFloralOverlay.getParent() != null) {
                    ((ViewGroup)mFloralOverlay.getParent()).removeView(mFloralOverlay);
                }
                mLayout.addView(mFloralOverlay);
            }
""")
    anchor = "            mImageView.setImageBitmap(bitmap);"
    assert text.count(anchor) == 1
    text = text.replace(anchor, anchor + """
            mImageView.getViewTreeObserver().addOnDrawListener(
                new android.view.ViewTreeObserver.OnDrawListener() {
                    @Override public void onDraw() {
                        if (mFloralShownAt == 0) {
                            mFloralShownAt = SystemClock.elapsedRealtime();
                            Log.i(TAG, "flortrace floral shown " + mFloralShownAt);
                        }
                    }
                });
""")
    anchor = """                        if (PythonActivity.mImageView != null
                                && PythonActivity.mImageView.getParent() != null) {"""
    assert text.count(anchor) == 1
    text = text.replace(anchor, """                        if (!mFloralPageReady || mFloralReleased || mFloralShownAt == 0) return;
                        long remaining = 2000L - (SystemClock.elapsedRealtime() - mFloralShownAt);
                        if (remaining > 0) {
                            getWindow().getDecorView().postDelayed(new Runnable() {
                                @Override public void run() { removeLoadingScreen(); }
                            }, remaining);
                            return;
                        }
                        mFloralReleased = true;
                        Log.i(TAG, "flortrace floral released " + SystemClock.elapsedRealtime());
                        int paper = android.graphics.Color.rgb(244, 247, 251);
                        getWindow().setStatusBarColor(paper);
                        getWindow().setNavigationBarColor(paper);
                        int flags = android.view.View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
                        if (android.os.Build.VERSION.SDK_INT >= 26) {
                            flags |= android.view.View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
                        }
                        getWindow().getDecorView().setSystemUiVisibility(flags);
                        mWebView.setBackgroundColor(paper);
""" + anchor)
    anchor = """        if (mLayout == null) {
            setContentView(mImageView);
        } else if (PythonActivity.mImageView.getParent() == null) {
            mLayout.addView(mImageView);
        }"""
    assert text.count(anchor) == 1
    text = text.replace(anchor, """        if (mFloralOverlay == null) {
            float density = getResources().getDisplayMetrics().density;
            mFloralOverlay = new android.widget.FrameLayout(this);
            mFloralOverlay.setBackgroundColor(Color.rgb(8, 11, 18));
            mFloralOverlay.setClickable(true);
            mFloralOverlay.addView(mImageView, new android.widget.FrameLayout.LayoutParams(-1, -1));
            android.view.View shade = new android.view.View(this);
            shade.setBackground(new android.graphics.drawable.GradientDrawable(
                android.graphics.drawable.GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{0x00080b12, 0x00080b12, 0xd9080b12}));
            mFloralOverlay.addView(shade, new android.widget.FrameLayout.LayoutParams(-1, -1));
            android.widget.LinearLayout brand = new android.widget.LinearLayout(this);
            brand.setOrientation(android.widget.LinearLayout.VERTICAL);
            brand.setGravity(android.view.Gravity.CENTER_HORIZONTAL);
            brand.setPadding((int)(24*density), 0, (int)(24*density), (int)(56*density));
            android.widget.TextView title = new android.widget.TextView(this);
            title.setText("flortrace"); title.setTextSize(42); title.setTextColor(Color.rgb(244, 247, 251));
            title.setLetterSpacing(0.025f);
            try { title.setTypeface(android.graphics.Typeface.createFromAsset(getAssets(), "flortrace-title.ttf")); }
            catch (RuntimeException error) { title.setTypeface(android.graphics.Typeface.SERIF); }
            brand.addView(title);
            android.widget.TextView caption = new android.widget.TextView(this);
            caption.setText("循路而行，记录每一次完成。"); caption.setTextSize(12);
            caption.setTextColor(Color.rgb(225, 233, 248)); caption.setPadding(0, (int)(6*density), 0, (int)(20*density));
            brand.addView(caption);
            android.widget.ProgressBar progress = new android.widget.ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
            progress.setIndeterminate(true);
            progress.setIndeterminateTintList(android.content.res.ColorStateList.valueOf(Color.rgb(157, 185, 246)));
            brand.addView(progress, new android.widget.LinearLayout.LayoutParams((int)(112*density), (int)(3*density)));
            android.widget.TextView status = new android.widget.TextView(this);
            status.setText("正在准备，请稍候…"); status.setTextSize(13); status.setTextColor(Color.rgb(199, 211, 232));
            status.setPadding(0, (int)(14*density), 0, 0); status.setAccessibilityLiveRegion(android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE);
            brand.addView(status);
            android.widget.FrameLayout.LayoutParams position = new android.widget.FrameLayout.LayoutParams(-1, -2, android.view.Gravity.BOTTOM);
            mFloralOverlay.addView(brand, position);
            if (mFloralShownAt == 0) {
                mFloralShownAt = SystemClock.elapsedRealtime();
            }
        }
        if (mLayout == null) {
            setContentView(mFloralOverlay);
        } else if (mFloralOverlay.getParent() == null) {
            mLayout.addView(mFloralOverlay);
        }""")
    anchor = """                        if (PythonActivity.mImageView != null
                                && PythonActivity.mImageView.getParent() != null) {
                            ((ViewGroup) PythonActivity.mImageView.getParent())
                                    .removeView(PythonActivity.mImageView);
                            PythonActivity.mImageView = null;
                        }"""
    assert text.count(anchor) == 1
    text = text.replace(anchor, """                        if (mFloralOverlay != null && mFloralOverlay.getParent() != null) {
                            ((ViewGroup)mFloralOverlay.getParent()).removeView(mFloralOverlay);
                        }
                        mFloralOverlay = null;
                        PythonActivity.mImageView = null;""")
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream", type=Path, default=Path.home()/".cache/flortrace-android/p4a-upstream")
    parser.add_argument("--work", type=Path, default=Path.home()/".cache/flortrace-android")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    fork = args.work / "p4a-flortrace"
    if not fork.exists():
        shutil.copytree(args.upstream, fork, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "*.egg-info"))
    relative = Path("pythonforandroid/bootstraps/webview/build")
    source = args.upstream / relative / ACTIVITY
    text = source.read_text(encoding="utf-8")
    patched = patch_activity(text)
    manifest_src = args.upstream / relative / MANIFEST
    manifest_text = manifest_src.read_text(encoding="utf-8")
    patched_manifest = patch_manifest(manifest_text)
    build_py_src = args.upstream / P4A_BUILD_PY
    if build_py_src.is_file():
        patched_build_py = patch_build_py(build_py_src.read_text(encoding="utf-8"))
        (fork / P4A_BUILD_PY).write_text(patched_build_py, encoding="utf-8")
    destinations = [fork / relative]
    platform = args.work / ".buildozer/android/platform"
    destinations += list(platform.glob("build-*/build/bootstrap_builds/webview"))
    destinations += list(platform.glob("build-*/dists/bumo"))
    startup = project / "src/bumo/assets/web/flowers/startup.jpg"
    for target in destinations:
        (target / ACTIVITY).parent.mkdir(parents=True, exist_ok=True)
        (target / ACTIVITY).write_text(patched, encoding="utf-8")
        (target / SERVICE).write_text(KEEPALIVE_SERVICE_JAVA, encoding="utf-8")
        (target / RECEIVER).write_text(WAKE_RECEIVER_JAVA, encoding="utf-8")
        (target / MANIFEST).parent.mkdir(parents=True, exist_ok=True)
        (target / MANIFEST).write_text(patched_manifest, encoding="utf-8")
        for assets in [target / "webview_includes"] + ([target / "src/main/assets"] if (target / "src/main/assets").exists() else []):
            assets.mkdir(parents=True, exist_ok=True)
            (assets / "_load.html").write_text(LOADER, encoding="utf-8")
            (assets / "_loading_style.css").write_text(STYLE, encoding="utf-8")
            shutil.copy2(startup, assets / "flortrace-startup.jpg")
            shutil.copy2(project / "src/bumo/assets/web/fonts/BodoniModa-Regular.ttf", assets / "flortrace-title.ttf")
    evidence = {
        "upstream_activity_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "patched_activity_sha256": hashlib.sha256(patched.encode()).hexdigest(),
        "patched_manifest_sha256": hashlib.sha256(patched_manifest.encode()).hexdigest(),
        "keepalive_service_sha256": hashlib.sha256(KEEPALIVE_SERVICE_JAVA.encode()).hexdigest(),
        "wake_receiver_sha256": hashlib.sha256(WAKE_RECEIVER_JAVA.encode()).hexdigest(),
        "targets": [str(p) for p in destinations],
    }
    (args.work / "shell-patch.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps(evidence))


if __name__ == "__main__":
    main()
