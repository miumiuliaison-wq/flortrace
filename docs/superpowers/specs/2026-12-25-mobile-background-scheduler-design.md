# Mobile Background Keep-Alive, Random-Window Auto Scheduler, and UI Optimization Design

Date: 2026-12-25
Version target: `2.4.0`

## Intent & Scope
Extend **flortrace** (Android mobile client) with:
1. **Background keep-alive**: switching to background or turning off the screen keeps the local Python service, scheduler, and active run alive online.
2. **Automatic random-window scheduled running**: users set a time window, active weekdays, and weekly target; each eligible day picks and persists a single random trigger time within the window and runs automatically while preserving 401/error safety stops.
3. **Mobile UI logic optimization**: move operational controls, live progress, keep-alive status, and auto-schedule controls above the fold on Home, and replace flat text inputs with structured controls in Settings.

Desktop `gui.py` remains backward-compatible without feature expansion.

## Approach Chosen (Approach A)
Single-process Android Foreground Service (`FlortraceKeepAliveService`) + Python local scheduler daemon thread + WebView JS bridge (`FlortraceAndroid`) + restructured mobile Web UI.
- Rejected Approach B (separate `:service` Python process + exact alarms) because p4a's `webview` bootstrap does not natively support dual-process Python services, doubles RAM usage (~40–60 MB extra), and adds Android 12+ exact-alarm permission friction.

## Architecture Summary
- **Config (`src/bumo/config.py`)**: adds `auto_enabled` (default `False`), `keep_alive` (default `True`), `schedule_days` (default `[0..6]`), plus validation for `time_window`, `schedule_days`, `per_week`, and booleans in `apply_form`.
- **Engine (`src/bumo/engine.py`)**: tracks thread-safe run progress (`active`, `phase`, `sent`, `total`, `percent`, `target_km`, `eta_s`, `source`) and last run result; `submit_run` supports `source` (`manual` / `auto`) and completion callback while retaining `_run_lock` mutual exclusion and 401/error non-retry safety.
- **Scheduler (`src/bumo/scheduler.py`)**: adds daily persisted random trigger planning (`state["schedule_plan"]`), weekday/window/quota/auth/route evaluation (`evaluate_scheduled`), and next-run label formatting while keeping legacy `evaluate()` / `tick()` compatible.
- **Server (`src/bumo/server.py`)**: restores a background scheduler daemon thread in `Runtime` (disabled in `map_only` mode; legacy `state.json["auto_enabled"]` is still cleared safely so upgrades never surprise-run). Adds `/api/schedule`, `/api/keepalive`, and enriches `/api/status` and `/api/toggle`.
- **Android Shell (`scripts/prepare_android_shell.py`, `android/buildozer.spec`)**:
  - Adds `FlortraceKeepAliveService.java` (Foreground Service with dynamic notification & progress bar, `PARTIAL_WAKE_LOCK` + `WifiLock` only during active runs, periodic `AlarmManager` Doze wakeup during auto standby) and `FlortraceWakeReceiver.java`.
  - Patches `AndroidManifest.tmpl.xml` (`singleTask`, service & receiver registration) and `PythonActivity.java` (JS bridge `FlortraceAndroid`, safe Activity recreation without duplicate Python threads, back-key `moveTaskToBack`, conditional `onDestroy` process preservation).
- **Mobile UI (`src/bumo/assets/web/{index.html,app.js,style.css,shell.js}`)**:
  - Home: compact hero → Run Control Center (status pills, live progress bar, alerts, primary actions) → Auto-Schedule & Keep-Alive card → Weekly petal progress → Running calendar.
  - Settings: dedicated Schedule & Background Keep-Alive section (time pickers, weekday chips, toggles, Android notification/battery-optimization checklist) → Account → Run Params → collapsed Advanced/Map groups.
