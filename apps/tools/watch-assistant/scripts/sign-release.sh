#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  WA_KEYSTORE_PATH=/path/outside/repo/release.jks \
  WA_KEY_ALIAS=release \
  scripts/sign-release.sh <unsigned-apk> [--out <signed-apk>] [--upload <release-tag>]

Signs an unsigned Watch Assistant APK in the tailnet signing step:
  zipalign -> apksigner sign -> apksigner verify -> SHA-256 output.

Environment:
  WA_KEYSTORE_PATH        Keystore path outside this repository (required).
  WA_KEY_ALIAS            Key alias (required).
  WA_KEYSTORE_PASSWORD    Keystore password. If unset, prompted without echo.
  WA_KEY_PASSWORD         Key password. If unset, prompted without echo.
  WA_ZIPALIGN             Optional zipalign path (default: PATH or Android SDK).
  WA_APKSIGNER            Optional apksigner path (default: PATH or Android SDK).
  WA_RELEASE_REPO         Repository for --upload (default: centervil/my-apps).

Options:
  --out <signed-apk>      Output path (default: <input>-signed.apk).
  --upload <release-tag>  Upload the signed APK and .sha256 via gh release upload.
                          Not uploaded unless this option is given.

This script never creates or generates a signing key. Key generation and storage
are pending the key/credential storage design (my-environment #230). If the
keystore is missing, the script explains this and exits without signing.
EOF
}

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

if [[ $# -eq 0 ]]; then
  usage >&2
  exit 2
fi

case "${1:-}" in
  -h|--help)
    usage
    exit 0
    ;;
esac

input="$1"
shift

output=""
upload_tag=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out)
      [[ $# -ge 2 ]] || die "--out requires a path"
      output="$2"
      shift 2
      ;;
    --upload)
      [[ $# -ge 2 ]] || die "--upload requires a release tag"
      upload_tag="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "unknown argument: $1 (see --help)"
      ;;
  esac
done

[[ -f "$input" ]] || die "unsigned APK not found: $input"
[[ "$input" == *.apk ]] || die "input must be an .apk file"

keystore="${WA_KEYSTORE_PATH:-}"
key_alias="${WA_KEY_ALIAS:-}"
if [[ -z "$keystore" || -z "$key_alias" ]]; then
  die "WA_KEYSTORE_PATH and WA_KEY_ALIAS are required. 署名鍵の生成・保管配置は鍵・認証情報の保管設計 (my-environment #230) の確定待ちです。確定するまで鍵を生成・仮置きしないでください。"
fi
if [[ ! -f "$keystore" ]]; then
  die "keystore not found at WA_KEYSTORE_PATH. 署名鍵の生成・保管配置は鍵・認証情報の保管設計 (my-environment #230) の確定待ちです。確定後にリポジトリ外へ配置してください。"
fi

repo_root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel 2>/dev/null || true)"
if [[ -n "$repo_root" ]]; then
  keystore_dir="$(cd "$(dirname "$keystore")" && pwd -P)"
  keystore_abs="${keystore_dir}/$(basename "$keystore")"
  repo_real="$(cd "$repo_root" && pwd -P)"
  case "$keystore_abs" in
    "$repo_real"/*)
      die "keystore must be outside the repository (WA_KEYSTORE_PATH)"
      ;;
  esac
fi

if [[ -n "$upload_tag" && ! "$upload_tag" =~ ^watch-assistant-v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  die "--upload tag must match watch-assistant-vMAJOR.MINOR.PATCH"
fi

if [[ -z "$output" ]]; then
  base="${input##*/}"
  input_dir="${input%/*}"
  if [[ "$input_dir" == "$input" ]]; then
    input_dir="."
  fi
  if [[ "$base" == *-unsigned.apk ]]; then
    output_base="${base%-unsigned.apk}-signed.apk"
  else
    output_base="${base%.apk}-signed.apk"
  fi
  output="${input_dir}/${output_base}"
fi

[[ "$output" != "$input" ]] || die "output path must differ from input"
if [[ -e "$output" ]]; then
  die "output already exists; refusing to overwrite (choose --out)"
fi
mkdir -p "$(dirname "$output")"

prompt_secret() {
  local var="$1"
  local label="$2"
  if [[ -z "${!var:-}" ]]; then
    if [[ -t 0 ]]; then
      read -r -s -p "${label}: " "$var"
      printf '\n' >&2
      export "$var"
    else
      die "${var} is not set and stdin is not interactive"
    fi
  fi
}
prompt_secret WA_KEYSTORE_PASSWORD "Keystore password"
prompt_secret WA_KEY_PASSWORD "Key password"

find_android_tool() {
  local name="$1"
  local override="$2"
  if [[ -n "$override" ]]; then
    [[ -x "$override" ]] || die "configured tool is not executable: $name"
    printf '%s\n' "$override"
    return
  fi
  if command -v "$name" >/dev/null 2>&1; then
    command -v "$name"
    return
  fi
  local sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
  if [[ -n "$sdk" && -d "$sdk/build-tools" ]]; then
    local candidate
    candidate="$(find "$sdk/build-tools" -maxdepth 2 -type f -name "$name" | sort -V | tail -n 1)"
    if [[ -n "$candidate" && -x "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return
    fi
  fi
  die "$name not found; set ANDROID_HOME/ANDROID_SDK_ROOT or add Android build-tools to PATH"
}

zipalign="$(find_android_tool zipalign "${WA_ZIPALIGN:-}")"
apksigner="$(find_android_tool apksigner "${WA_APKSIGNER:-}")"

aligned="$(mktemp "${TMPDIR:-/tmp}/watch-assistant-aligned.XXXXXX.apk")"
cleanup() {
  rm -f "$aligned"
}
trap cleanup EXIT

"$zipalign" -f -p 4 "$input" "$aligned"
"$apksigner" sign \
  --ks "$keystore" \
  --ks-key-alias "$key_alias" \
  --ks-pass env:WA_KEYSTORE_PASSWORD \
  --key-pass env:WA_KEY_PASSWORD \
  --out "$output" \
  "$aligned"
"$apksigner" verify --verbose --print-certs "$output" >&2

if command -v sha256sum >/dev/null 2>&1; then
  digest="$(sha256sum "$output" | awk '{print $1}')"
else
  digest="$(shasum -a 256 "$output" | awk '{print $1}')"
fi
sha_file="${output}.sha256"
printf '%s  %s\n' "$digest" "$(basename "$output")" > "$sha_file"

printf 'signed: %s\n' "$output"
printf 'sha256: %s\n' "$digest"
printf 'sha256_file: %s\n' "$sha_file"

if [[ -n "$upload_tag" ]]; then
  command -v gh >/dev/null 2>&1 || die "gh CLI is required for --upload"
  gh release upload "$upload_tag" "$output" "$sha_file" \
    --repo "${WA_RELEASE_REPO:-centervil/my-apps}"
  printf 'uploaded: %s\n' "$upload_tag"
fi
