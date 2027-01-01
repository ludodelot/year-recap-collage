#!/bin/bash
# Checks what this computer needs to make a recap. Read-only.
ok=0; todo=0
pass() { printf 'ok    %s\n' "$1"; ok=$((ok + 1)); }
need() { printf 'todo  %s\n' "$1"; todo=$((todo + 1)); }
note() { printf 'note  %s\n' "$1"; }
here="$(cd "$(dirname "$0")/.." && pwd)"
py="$here/.venv/bin/python"

for tool in ffmpeg ffprobe; do
  if command -v "$tool" >/dev/null 2>&1; then pass "$tool"; else need "install ffmpeg (macOS: brew install ffmpeg)"; fi
done

if [ ! -x "$py" ]; then
  need "create the environment: python3 -m venv \"$here/.venv\" && \"$here/.venv/bin/pip\" install -r \"$here/requirements.txt\""
elif "$py" -c 'import cv2, numpy, PIL' >/dev/null 2>&1; then
  pass "Python packages"
  if "$py" -c 'import pillow_heif' >/dev/null 2>&1; then pass "HEIC photos from iPhone"; else need "HEIC support: \"$here/.venv/bin/pip\" install pillow-heif"; fi
else
  need "install the packages: \"$here/.venv/bin/pip\" install -r \"$here/requirements.txt\""
fi

if [ "$(uname -s)" = "Darwin" ]; then
  if command -v swiftc >/dev/null 2>&1; then pass "Apple Vision (faces, silhouettes, near-duplicates)"; else need "xcode-select --install, for face detection and the person cut-out"; fi
else
  note "without macOS there is no person cut-out and no reliable face search: only the photos you list are used"
fi

printf '\n%s ready, %s to do\n' "$ok" "$todo"
[ "$todo" -eq 0 ]
