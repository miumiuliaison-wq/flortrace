#!/usr/bin/env bash
# Run inside Linux or WSL, from any checkout location.
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${BUMO_WSL_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/flortrace-android}"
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
buildozer -v android debug
mkdir -p "$PROJECT_ROOT/android/bin"
cp "$APP_DIR"/bin/*.apk "$PROJECT_ROOT/android/bin/"
