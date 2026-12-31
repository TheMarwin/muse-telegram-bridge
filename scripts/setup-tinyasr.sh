#!/usr/bin/env bash
# Install Telegram TinyASR locally: build the Rust library + tiny CLI,
# download one INT4 language pack (~30 MB) and the Silero VAD model.
# Usage: setup-tinyasr.sh [pack]     e.g. setup-tinyasr.sh en-fa
# Packs: https://huggingface.co/TelegramMessenger/TinyASR/tree/main/models
set -euo pipefail

PACK="${1:-en-fa}"
ROOT="$HOME/workspace/models/tinyasr"
SRC="$ROOT/src-repo"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
HF="https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models"

mkdir -p "$ROOT/bin" "$ROOT/models"

if [[ ! -d "$SRC/.git" ]]; then
  git clone --depth 1 https://github.com/dkaraush/tinyasr.git "$SRC"
fi

if [[ ! -x "$ROOT/bin/tinyasr-cli" ]]; then
  (cd "$SRC" && cargo build --release --features c-api)
  cc -O2 -I"$SRC/include" "$REPO_DIR/native/tinyasr-cli.c" \
     "$SRC/target/release/libtinyasr.a" -lm -lpthread -ldl \
     -o "$ROOT/bin/tinyasr-cli"
fi

download() {  # download <remote-file> <local-file>
  if [[ ! -f "$2" ]]; then
    curl -fL "$HF/$1" -o "$2.gz"
    gunzip -f "$2.gz"
  fi
}
download "$PACK.tzf.gz" "$ROOT/models/$PACK.tzf"
download "silero_vad.onnx.gz" "$ROOT/models/silero_vad.onnx"

echo "TinyASR ready: pack=$PACK in $ROOT"
echo "Set tinyasr_pack and tinyasr_languages in config.json to match."
