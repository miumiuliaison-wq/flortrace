"""Stage and patch p4a WebView startup from a known upstream template.

Run inside WSL before buildozer. Cached bootstrap/dist copies are updated as well.
The upstream checkout remains unchanged; patches and assets live in this project.
"""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

ACTIVITY = Path("src/main/java/org/kivy/android/PythonActivity.java")
LOADER = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>flortrace</title><link rel="stylesheet" href="_loading_style.css"></head><body><main><img src="flortrace-startup.jpg" alt="蓝色花卉"><h1>flortrace</h1><p role="status">正在准备，请稍候…</p></main></body></html>"""
STYLE = """html,body{margin:0;height:100%;overflow:hidden;background:#080b12;color:#f4f7fb;font-family:serif}main{height:100%;position:relative;isolation:isolate;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;box-sizing:border-box;padding:0 24px max(48px,env(safe-area-inset-bottom))}img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:-2}main::after{content:"";position:absolute;inset:55% 0 0;background:linear-gradient(transparent,#080b12b3);z-index:-1}h1{font-size:32px;font-weight:400;letter-spacing:.04em;margin:12px 0 0}p{font:14px sans-serif;color:#c7d3e8;margin:12px 0}"""


def patch_activity(text):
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
    anchor = "                            CookieManager.getInstance().flush();"
    assert text.count(anchor) == 1, "Unsupported p4a WebView callback"
    text = text.replace(anchor, anchor + """
                            if (url.startsWith("http://127.0.0.1:") && !mFloralReleased) {
                                view.postVisualStateCallback(0, new WebView.VisualStateCallback() {
                                    @Override public void onComplete(long requestId) {
                                        mFloralPageReady = true;
                                        removeLoadingScreen();
                                    }
                                });
                            }
""")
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
    text = source.read_text()
    patched = patch_activity(text)
    destinations = [fork / relative]
    platform = args.work / ".buildozer/android/platform"
    destinations += list(platform.glob("build-*/build/bootstrap_builds/webview"))
    destinations += list(platform.glob("build-*/dists/bumo"))
    startup = project / "src/bumo/assets/web/flowers/startup.jpg"
    for target in destinations:
        (target / ACTIVITY).parent.mkdir(parents=True, exist_ok=True)
        (target / ACTIVITY).write_text(patched)
        for assets in [target / "webview_includes"] + ([target / "src/main/assets"] if (target / "src/main/assets").exists() else []):
            assets.mkdir(parents=True, exist_ok=True)
            (assets / "_load.html").write_text(LOADER)
            (assets / "_loading_style.css").write_text(STYLE)
            shutil.copy2(startup, assets / "flortrace-startup.jpg")
            shutil.copy2(project / "src/bumo/assets/web/fonts/BodoniModa-Regular.ttf", assets / "flortrace-title.ttf")
    evidence = {"upstream_activity_sha256": hashlib.sha256(text.encode()).hexdigest(), "patched_activity_sha256": hashlib.sha256(patched.encode()).hexdigest(), "targets": [str(p) for p in destinations]}
    (args.work / "shell-patch.json").write_text(json.dumps(evidence, indent=2))
    print(json.dumps(evidence))


if __name__ == "__main__":
    main()
