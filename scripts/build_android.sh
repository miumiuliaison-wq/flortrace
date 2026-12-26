#!/usr/bin/env bash
# Run inside Linux or WSL, from any checkout location.
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${BUMO_WSL_DIR:-$HOME/flortrace-android-build}"
UPSTREAM="${P4A_SOURCE:-$APP_DIR/p4a-upstream}"
P4A_REVISION="8aba7685beea080d0e34375e6c0e2067a2dcad0a"
P4A_COMMIT="58d21141f17c889bf8585f5665921d72028f8831"

if [[ "$(uname -s)" != Linux ]]; then
  echo "Run this script inside Linux or WSL." >&2
  exit 1
fi
command -v python3 >/dev/null
command -v git >/dev/null
command -v buildozer >/dev/null
command -v javac >/dev/null
mkdir -p "$APP_DIR"
APP_DIR="$(cd "$APP_DIR" && pwd)"
if [[ "$APP_DIR" == / || "$APP_DIR" == "$HOME" || "$APP_DIR" == "$PROJECT_ROOT" ]]; then
  echo "Choose a dedicated BUMO_WSL_DIR build cache." >&2
  exit 1
fi
case "$APP_DIR" in
  */.*)
    echo "BUMO_WSL_DIR must not contain hidden dot-directories (buildozer skips dot paths): $APP_DIR" >&2
    exit 1
    ;;
esac
if [[ ! -e "$UPSTREAM" ]]; then
  git init "$UPSTREAM"
  git -C "$UPSTREAM" remote add origin https://github.com/kivy/python-for-android.git
  git -C "$UPSTREAM" fetch --depth 1 origin "$P4A_REVISION"
  git -C "$UPSTREAM" checkout --detach FETCH_HEAD
fi
HEAD_REV="$(git -C "$UPSTREAM" rev-parse HEAD)"
if [[ "$HEAD_REV" != "$P4A_REVISION" && "$HEAD_REV" != "$P4A_COMMIT" ]]; then
  echo "P4A_SOURCE must match the revision documented in DEVELOPMENT.md (got $HEAD_REV)." >&2
  exit 1
fi

# Private protocol configuration is included only when explicitly requested.
python3 "$PROJECT_ROOT/scripts/prepare_android.py" "$@"
python3 - "$PROJECT_ROOT/android/build_src" "$APP_DIR/build_src" <<'PY'
from pathlib import Path
import shutil
import sys
source, target = map(lambda value: Path(value).resolve(), sys.argv[1:])
if target.name != "build_src" or source == target or target.parent in source.parents:
    raise SystemExit("Unsafe Android staging path")
if target.exists():
    shutil.rmtree(target)
shutil.copytree(source, target)
PY
cp "$PROJECT_ROOT/android/buildozer.spec" "$APP_DIR/buildozer.spec"
python3 "$PROJECT_ROOT/scripts/prepare_android_shell.py" --upstream "$UPSTREAM" --work "$APP_DIR"
cd "$APP_DIR"
rm -f "$APP_DIR"/bin/*.apk "$PROJECT_ROOT/android/bin"/*.apk
buildozer -v android debug
mkdir -p "$PROJECT_ROOT/android/bin"
cp "$APP_DIR"/bin/*.apk "$PROJECT_ROOT/android/bin/"

# Hard verification gate: never ship an APK whose private.tar is missing main.py / bumo / web assets / vendor libs.
INCLUDE_PROTOCOL=0
for arg in "$@"; do
  if [[ "$arg" == "--include-protocol-config" ]]; then
    INCLUDE_PROTOCOL=1
  fi
done

python3 - "$PROJECT_ROOT/android/bin" "$INCLUDE_PROTOCOL" <<'PY'
import io, json, sys, tarfile, zipfile
from pathlib import Path

bin_dir = Path(sys.argv[1])
require_protocol = sys.argv[2] == "1"
apks = sorted(bin_dir.glob("*.apk"))
if len(apks) != 1:
    raise SystemExit(f"Expected exactly 1 APK in {bin_dir}, found {[p.name for p in apks]}")
apk = apks[0]
with zipfile.ZipFile(apk) as zf:
    names = set(zf.namelist())
    if "assets/private.tar" not in names:
        raise SystemExit(f"{apk.name}: missing assets/private.tar")
    with tarfile.open(fileobj=io.BytesIO(zf.read("assets/private.tar"))) as tf:
        members = {m.name.lstrip("./"): m for m in tf.getmembers()}
        required = [
            ("main.py", "main.pyc"),
            ("bumo/server.py", "bumo/server.pyc"),
            ("bumo/scheduler.py", "bumo/scheduler.pyc"),
            ("bumo/engine.py", "bumo/engine.pyc"),
            ("bumo/assets/web/index.html",),
            ("bumo/assets/web/app.js",),
            ("bumo/assets/web/map.html",),
            ("bumo/assets/web/map.js",),
            ("bumo/assets/web/vendor/lucide/lucide.min.js",),
            ("bumo/assets/web/vendor/locate/L.Control.Locate.min.js",),
        ]
        for group in required:
            if not any(item in members for item in group):
                raise SystemExit(f"{apk.name}: private.tar missing required entry {group} (only {len(members)} entries)")
        if require_protocol:
            proto = members.get("bumo/protocol.local.json")
            if proto is None:
                raise SystemExit(f"{apk.name}: missing bumo/protocol.local.json despite --include-protocol-config")
            data = json.loads(tf.extractfile(proto).read().decode("utf-8"))
            if not str(data.get("app_secret") or "").strip():
                raise SystemExit(f"{apk.name}: bumo/protocol.local.json has empty app_secret")
    dex = b"".join(zf.read(n) for n in names if n.endswith(".dex"))
    for token in (b"FlortraceKeepAliveService", b"FlortraceWakeReceiver", b"FlortraceAndroid", b"onGeolocationPermissionsShowPrompt"):
        if token not in dex:
            raise SystemExit(f"{apk.name}: DEX missing {token.decode()}")
    print(f"Verified APK {apk.name}: private.tar has {len(members)} entries, protocol_included={require_protocol}, DEX keep-alive & geolocation classes present.")
PY
