#!/usr/bin/env bash
set -euo pipefail
# Usage: transcribe.sh <audio-file> [language]
# Prints the transcript text to stdout.
# Engine: Telegram TinyASR (INT4 language pack from config.json), fully local.
INPUT="${1:?audio file required}"
BASE="$(cd "$(dirname "$0")/.." && pwd)"
# Pack and languages come from config.json (set at install time).
read -r PACK DEFAULT_LANG LANGS <<<"$(python3 - "$BASE/config.json" <<'PYEOF'
import json, sys
try:
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    cfg = {}
print(cfg.get("tinyasr_pack", "en-fa"), cfg.get("default_language", "fa"),
      ",".join(cfg.get("tinyasr_languages", ["fa", "en"])))
PYEOF
)"
LANGUAGE="${2:-$DEFAULT_LANG}"
TINYASR="$HOME/workspace/models/tinyasr"
CLI="$TINYASR/bin/tinyasr-cli"
MODEL="$TINYASR/models/$PACK.tzf"
VAD="$TINYASR/models/silero_vad.onnx"

case ",$LANGS," in
  *",$LANGUAGE,"*) ;;
  *)
    echo "transcribe.sh: language '$LANGUAGE' is not in the installed TinyASR pack '$PACK' (has: $LANGS)" >&2
    exit 2
    ;;
esac
if [[ ! -x "$CLI" || ! -f "$MODEL" || ! -f "$VAD" ]]; then
  echo "transcribe.sh: TinyASR is not installed yet" >&2
  exit 2
fi
if [[ ! -f "$INPUT" ]]; then
  echo "transcribe.sh: audio file not found: $INPUT" >&2
  exit 2
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "transcribe.sh: ffmpeg is required to decode audio" >&2
  exit 2
fi

# Telegram voice is OGG/Opus; TinyASR wants mono 16 kHz float32 PCM.
if ! ffmpeg -v error -i "$INPUT" -ar 16000 -ac 1 -f f32le - 2>/dev/null \
     | "$CLI" "$MODEL" "$VAD" "$LANGUAGE"; then
  echo "transcribe.sh: TinyASR could not transcribe this audio (no speech recognized or decode failed)" >&2
  exit 1
fi
