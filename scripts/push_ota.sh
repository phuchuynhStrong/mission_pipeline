#!/usr/bin/env bash
# Build an arm64 Android release APK for Pactory and push it to the Hub for OTA install.
#
# Usage:
#   PACTORY_HUB_URL=https://hub.example.com PACTORY_HUB_TOKEN=... ./scripts/push_ota.sh "Compact Inbox UI"
#   ./scripts/push_ota.sh --no-bump --hub-url https://hub.example.com --token ... --notes "Fix layout"
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MOBILE_DIR="$ROOT_DIR/mobile"
PUBSPEC="$MOBILE_DIR/pubspec.yaml"

HUB_URL="${PACTORY_HUB_URL:-${HUB_URL:-}}"
HUB_TOKEN="${PACTORY_HUB_TOKEN:-${INBOX_TOKEN:-}}"
NOTES=""
EXPLICIT_VERSION=""
NO_BUMP=0
UNIVERSAL=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --hub-url)   HUB_URL="$2"; shift 2 ;;
    --token)     HUB_TOKEN="$2"; shift 2 ;;
    --notes)     NOTES="$2"; shift 2 ;;
    --version)   EXPLICIT_VERSION="$2"; shift 2 ;;
    --no-bump)   NO_BUMP=1; shift ;;
    --universal) UNIVERSAL=1; shift ;;
    -h|--help)
      sed -n '2,8p' "$0"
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

if [[ -z "$HUB_URL" ]]; then
  echo "Error: Set PACTORY_HUB_URL (or pass --hub-url https://...)" >&2
  exit 1
fi
HUB_URL="${HUB_URL%/}"

if [[ -z "$HUB_TOKEN" ]]; then
  TOKEN_FILE="${PIPELINE_HOME:-$HOME/.claude/pipeline}/inbox-token"
  if [[ -f "$TOKEN_FILE" ]]; then
    HUB_TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
  fi
fi
if [[ -z "$HUB_TOKEN" ]]; then
  echo "Error: Set PACTORY_HUB_TOKEN / INBOX_TOKEN (or pass --token ...)" >&2
  exit 1
fi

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
elif [[ "$NO_BUMP" -eq 1 ]]; then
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

echo "Building Android release APK..."
if [[ "$UNIVERSAL" -eq 1 ]]; then
  (cd "$MOBILE_DIR" && flutter build apk --release)
else
  (cd "$MOBILE_DIR" && flutter build apk --release --target-platform android-arm64)
fi

APK_PATH="$MOBILE_DIR/build/app/outputs/flutter-apk/app-release.apk"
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
