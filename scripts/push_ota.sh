#!/usr/bin/env bash
# Build an arm64 Android release APK for Pactory and push it to the Hub for OTA install.
#
# First time:
#   ./scripts/push_ota.sh --setup          # prompts once and saves URL + token to ~/.claude/pipeline/ota-config.json
#
# Every release after that:
#   ./scripts/push_ota.sh "Release notes"
#   ./scripts/push_ota.sh                  # bumps build number, builds arm64 APK, and uploads
#
# Options:
#   --setup             Prompt for Hub URL & dashboard token and save them (chmod 600)
#   --hub-url URL       Override Hub URL
#   --token TOKEN       Override Hub dashboard token
#   --notes TEXT        Release notes (or pass as positional argument)
#   --version X.Y.Z+N   Set explicit version+build
#   --no-bump           Keep current pubspec.yaml version/build
#   --universal         Build universal APK instead of arm64-only
#   --upload-only       Upload existing app-release.apk without rebuilding
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MOBILE_DIR="$ROOT_DIR/mobile"
PUBSPEC="$MOBILE_DIR/pubspec.yaml"
PIPELINE_DIR="${PIPELINE_HOME:-$HOME/.claude/pipeline}"
OTA_CONFIG="$PIPELINE_DIR/ota-config.json"
BRIDGE_CONFIG="$PIPELINE_DIR/bridge-config.json"

HUB_URL="${PACTORY_HUB_URL:-${HUB_URL:-}}"
HUB_TOKEN="${PACTORY_HUB_TOKEN:-${INBOX_TOKEN:-}}"
NOTES=""
EXPLICIT_VERSION=""
NO_BUMP=0
UNIVERSAL=0
UPLOAD_ONLY=0
DO_SETUP=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --setup)       DO_SETUP=1; shift ;;
    --hub-url)     HUB_URL="$2"; shift 2 ;;
    --token)       HUB_TOKEN="$2"; shift 2 ;;
    --notes)       NOTES="$2"; shift 2 ;;
    --version)     EXPLICIT_VERSION="$2"; shift 2 ;;
    --no-bump)     NO_BUMP=1; shift ;;
    --universal)   UNIVERSAL=1; shift ;;
    --upload-only) UPLOAD_ONLY=1; shift ;;
    -h|--help)
      sed -n '2,19p' "$0"
      exit 0
      ;;
    *)
      if [[ -z "$NOTES" ]]; then
        NOTES="$1"
      else
        NOTES="$NOTES $1"
      fi
      shift
      ;;
  esac
done

read_json_field() {
  local file="$1"
  local key="$2"
  [[ -f "$file" ]] || return 0
  python3 - "$file" "$key" <<'PY' 2>/dev/null || true
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as f:
    data = json.load(f)
val = data.get(sys.argv[2], "")
if isinstance(val, str):
    print(val.strip())
PY
}

save_ota_config() {
  mkdir -p "$PIPELINE_DIR"
  python3 - "$OTA_CONFIG" "$1" "$2" <<'PY'
import json, os, sys
path, url, token = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3].strip()
with open(path, "w", encoding="utf-8") as f:
    json.dump({"hub_url": url, "hub_token": token}, f, indent=2)
    f.write("\n")
os.chmod(path, 0o600)
PY
}

# Auto-load saved config (ota-config.json, then bridge-config.json for hub_url)
SAVED_URL="$(read_json_field "$OTA_CONFIG" hub_url)"
SAVED_TOKEN="$(read_json_field "$OTA_CONFIG" hub_token)"
if [[ -z "$SAVED_URL" ]]; then
  SAVED_URL="$(read_json_field "$BRIDGE_CONFIG" hub_url)"
fi

if [[ "$DO_SETUP" -eq 1 ]]; then
  DEFAULT_URL="${HUB_URL:-$SAVED_URL}"
  read -r -p "Hub URL${DEFAULT_URL:+ [$DEFAULT_URL]}: " INPUT_URL
  HUB_URL="${INPUT_URL:-$DEFAULT_URL}"
  if [[ -z "$HUB_URL" ]]; then
    echo "Error: Hub URL cannot be empty." >&2
    exit 1
  fi
  read -r -s -p "Hub dashboard token (HUB_TOKEN)${SAVED_TOKEN:+ [press Enter to keep saved]}: " INPUT_TOKEN
  echo ""
  HUB_TOKEN="${INPUT_TOKEN:-${HUB_TOKEN:-$SAVED_TOKEN}}"
  if [[ -z "$HUB_TOKEN" ]]; then
    echo "Error: Hub token cannot be empty." >&2
    exit 1
  fi
  save_ota_config "$HUB_URL" "$HUB_TOKEN"
  echo "Saved OTA config to $OTA_CONFIG (chmod 600)."
  exit 0
fi

HUB_URL="${HUB_URL:-$SAVED_URL}"
HUB_TOKEN="${HUB_TOKEN:-$SAVED_TOKEN}"

if [[ -z "$HUB_TOKEN" ]]; then
  TOKEN_FILE="$PIPELINE_DIR/inbox-token"
  if [[ -f "$TOKEN_FILE" ]]; then
    HUB_TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
  fi
fi

# Interactive one-time prompt if still missing and running in a TTY
if [[ ( -z "$HUB_URL" || -z "$HUB_TOKEN" ) && -t 0 ]]; then
  echo "OTA config not set yet. Let's save it once to $OTA_CONFIG:"
  if [[ -z "$HUB_URL" ]]; then
    read -r -p "Hub URL (e.g. https://hub.example.com): " HUB_URL
  fi
  if [[ -z "$HUB_TOKEN" ]]; then
    read -r -s -p "Hub dashboard token (HUB_TOKEN): " HUB_TOKEN
    echo ""
  fi
  if [[ -n "$HUB_URL" && -n "$HUB_TOKEN" ]]; then
    save_ota_config "$HUB_URL" "$HUB_TOKEN"
    echo "Saved to $OTA_CONFIG (chmod 600)."
  fi
fi

if [[ -z "$HUB_URL" ]]; then
  echo "Error: Hub URL not configured. Run: ./scripts/push_ota.sh --setup" >&2
  exit 1
fi
if [[ -z "$HUB_TOKEN" ]]; then
  echo "Error: Hub token not configured. Run: ./scripts/push_ota.sh --setup" >&2
  exit 1
fi
HUB_URL="${HUB_URL%/}"

CURRENT_LINE="$(grep -E '^version:[[:space:]]*' "$PUBSPEC" | head -n 1)"
CURRENT_FULL="$(echo "$CURRENT_LINE" | sed -E 's/^version:[[:space:]]*//')"
CUR_NAME="${CURRENT_FULL%%+*}"
CUR_BUILD="${CURRENT_FULL#*+}"
if [[ "$CUR_BUILD" == "$CURRENT_FULL" ]]; then
  CUR_BUILD="1"
fi

if [[ -n "$EXPLICIT_VERSION" ]]; then
  NEW_FULL="$EXPLICIT_VERSION"
  NEW_NAME="${NEW_FULL%%+*}"
  NEW_BUILD="${NEW_FULL#*+}"
elif [[ "$NO_BUMP" -eq 1 || "$UPLOAD_ONLY" -eq 1 ]]; then
  NEW_NAME="$CUR_NAME"
  NEW_BUILD="$CUR_BUILD"
  NEW_FULL="${NEW_NAME}+${NEW_BUILD}"
else
  NEW_NAME="$CUR_NAME"
  NEW_BUILD="$((CUR_BUILD + 1))"
  NEW_FULL="${NEW_NAME}+${NEW_BUILD}"
fi

if [[ "$NEW_FULL" != "$CURRENT_FULL" ]]; then
  echo "Bumping pubspec.yaml: $CURRENT_FULL -> $NEW_FULL"
  sed -i '' -E "s/^version:[[:space:]]*.*/version: ${NEW_FULL}/" "$PUBSPEC"
else
  echo "Using version: $NEW_FULL"
fi

APK_PATH="$MOBILE_DIR/build/app/outputs/flutter-apk/app-release.apk"
GIT_COMMIT="$(git -C "$ROOT_DIR" rev-parse --short=7 HEAD 2>/dev/null || true)"
DART_DEFINES=(
  "--dart-define=APP_VERSION=${NEW_NAME}"
  "--dart-define=APP_BUILD=${NEW_BUILD}"
)
if [[ -n "$GIT_COMMIT" ]]; then
  DART_DEFINES+=("--dart-define=APP_COMMIT=${GIT_COMMIT}")
fi
if [[ "$UPLOAD_ONLY" -eq 0 ]]; then
  echo "Building Android release APK (${NEW_FULL}${GIT_COMMIT:+ · $GIT_COMMIT})..."
  if [[ "$UNIVERSAL" -eq 1 ]]; then
    (cd "$MOBILE_DIR" && flutter build apk --release "${DART_DEFINES[@]}")
  else
    (cd "$MOBILE_DIR" && flutter build apk --release --target-platform android-arm64 "${DART_DEFINES[@]}")
  fi
fi

if [[ ! -f "$APK_PATH" ]]; then
  echo "Error: APK not found at $APK_PATH" >&2
  exit 1
fi

echo "Uploading $APK_PATH ($NEW_FULL) to $HUB_URL/api/mobile/release ..."
RESP="$(curl -fsS -X POST "$HUB_URL/api/mobile/release" \
  -H "X-Inbox-Token: $HUB_TOKEN" \
  -H "Content-Type: application/vnd.android.package-archive" \
  -H "X-App-Version: $NEW_NAME" \
  -H "X-App-Build: $NEW_BUILD" \
  -H "X-App-Notes: $NOTES" \
  --data-binary "@$APK_PATH")"

echo "Published OTA release:"
echo "$RESP"
