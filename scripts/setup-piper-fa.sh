#!/usr/bin/env bash
# Optional: local Persian text-to-speech with Piper (fa_IR-amir-medium).
# Installs piper-tts into a venv inside the connector folder and
# downloads the voice model (~61 MB) to ~/workspace/models/piper-fa/.
set -euo pipefail

BASE="$HOME/workspace/custom-connectors/custom.telegram"
MODEL_DIR="$HOME/workspace/models/piper-fa"
VOICE="fa_IR-amir-medium"
HF="https://huggingface.co/rhasspy/piper-voices/resolve/main/fa/fa_IR/amir/medium"

mkdir -p "$MODEL_DIR"
if [[ ! -x "$BASE/tts-venv/bin/piper" ]]; then
  python3 -m venv "$BASE/tts-venv"
  "$BASE/tts-venv/bin/pip" install --quiet piper-tts
fi
for f in "$VOICE.onnx" "$VOICE.onnx.json"; do
  [[ -f "$MODEL_DIR/$f" ]] || curl -fL "$HF/$f" -o "$MODEL_DIR/$f"
done
echo "Piper Persian voice ready in $MODEL_DIR"
