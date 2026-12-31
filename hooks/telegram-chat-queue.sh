#!/usr/bin/env bash
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"


BASE="$HOME/workspace/custom-connectors/custom.telegram"
QUEUE="$BASE/queue.jsonl"
HISTORY="$BASE/history.jsonl"
HEARTBEAT="$BASE/heartbeat.json"
STATE_FILE="$HATCH_HOOK_STATE_DIR/telegram-hook-state.json"
PAYLOAD_FILE="$HATCH_HOOK_STATE_DIR/telegram-payload.json"
mkdir -p "$HATCH_HOOK_STATE_DIR"


read -r PENDING OLDEST HEARTBEAT_AGE SIGNATURE <<<"$(python3 - "$QUEUE" "$HISTORY" "$HEARTBEAT" "$PAYLOAD_FILE" <<'PY'
import json, sys, time
from pathlib import Path
queue, history, heartbeat, payload_file = map(Path, sys.argv[1:5])
pending = []
if queue.exists():
    for line in queue.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except Exception:
            continue
        if item.get("status") == "pending":
            pending.append({k: item.get(k) for k in
                ("update_id", "chat_id", "username", "kind", "text", "media_path", "received_at", "target_model")})
recent = []
if history.exists():
    lines = history.read_text(encoding="utf-8").splitlines()[-6:]
    for line in lines:
        try:
            item = json.loads(line)
        except Exception:
            continue
        recent.append({k: item.get(k) for k in ("username", "text", "reply_text")})
oldest = pending[0]["update_id"] if pending else 0
age = 999999
if heartbeat.exists():
    try:
        age = int(time.time() - float(json.loads(heartbeat.read_text(encoding="utf-8"))["at"]))
    except Exception:
        pass
payload_file.write_text(json.dumps(
    {"pending": len(pending), "messages": pending, "recent_history": recent},
    ensure_ascii=False), encoding="utf-8")
print(len(pending), oldest, age, f"{len(pending)}-{oldest}")
PY
)"


NOW="$(date +%s)"
LAST_SIGNATURE=""
LAST_WAKE=0
LAST_RESTART_WAKE=0
if [[ -f "$STATE_FILE" ]]; then
  read -r LAST_SIGNATURE LAST_WAKE LAST_RESTART_WAKE <<<"$(python3 - "$STATE_FILE" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    d = {}
print(d.get("signature", ""), int(d.get("last_wake", 0)), int(d.get("last_restart_wake", 0)))
PY
)"
fi


save_state() {
  if [[ "$HATCH_HOOK_DRY_RUN" != "1" ]]; then
    python3 - "$STATE_FILE" "$1" "$2" "$3" <<'PY'
import json, sys
path, signature, last_wake, last_restart = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
with open(path, "w", encoding="utf-8") as fh:
    json.dump({"signature": signature, "last_wake": last_wake, "last_restart_wake": last_restart}, fh)
PY
  fi
}


if [[ "$PENDING" -gt 0 ]]; then
  if [[ "$SIGNATURE" != "$LAST_SIGNATURE" || $((NOW - LAST_WAKE)) -ge 600 ]]; then
    save_state "$SIGNATURE" "$NOW" "$LAST_RESTART_WAKE"
    wake "telegram messages pending" "$(cat "$PAYLOAD_FILE")"
  else
    silent "telegram messages pending but wake throttled" "{\"pending\": $PENDING}"
  fi
elif [[ "$HEARTBEAT_AGE" -gt 120 && $((NOW - LAST_RESTART_WAKE)) -ge 600 ]]; then
  save_state "$SIGNATURE" "$LAST_WAKE" "$NOW"
  wake "telegram poller heartbeat stale" "{\"heartbeat_age_secs\": $HEARTBEAT_AGE}"
else
  silent "no telegram work" "{\"pending\": 0, \"heartbeat_age_secs\": $HEARTBEAT_AGE}"
fi
