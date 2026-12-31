#!/usr/bin/env bash
set -euo pipefail
# Usage: echo 'متن فارسی' | speak-fa.sh
# Synthesizes Persian speech locally with Piper, converts to OGG/Opus
# suitable for Telegram sendVoice, and prints only the .ogg path.
BASE="$HOME/workspace/custom-connectors/custom.telegram"
MEDIA_DIR="$BASE/media"
MODEL="$HOME/workspace/models/piper-fa/fa_IR-amir-medium.onnx"
PIPER="$BASE/tts-venv/bin/piper"


TEXT="$(cat)"
if [[ -z "${TEXT//[[:space:]]/}" ]]; then
  echo "speak-fa.sh: empty text on stdin" >&2
  exit 2
fi
if [[ ! -x "$PIPER" || ! -f "$MODEL" || ! -f "$MODEL.json" ]]; then
  echo "speak-fa.sh: Piper or Persian voice model is not installed" >&2
  exit 2
fi


mkdir -p "$MEDIA_DIR"
STAMP="$(date +%Y%m%d%H%M%S)-$$-$RANDOM"
WAV="$MEDIA_DIR/speak-fa-$STAMP.wav"
OGG="$MEDIA_DIR/speak-fa-$STAMP.ogg"
trap 'rm -f "$WAV"' EXIT


printf '%s\n' "$TEXT" | "$PIPER" --model "$MODEL" --config "$MODEL.json" --output-file "$WAV" >/dev/null 2>&1
ffmpeg -y -v error -i "$WAV" -c:a libopus -b:a 32k -ar 48000 -ac 1 "$OGG"
printf '%s\n' "$OGG"
