#!/usr/bin/env python3
"""Send Telegram replies and mark queue entries processed in one step.


Input on stdin is JSON lines, one per reply:
{"update_id": 123, "reply_text": "..."}
{"update_id": 124, "reply_text": "...", "reply_photo_path": "/path/image.png"}
{"update_id": 125, "reply_text": "...", "reply_voice_path": "/path/voice.ogg"}


With a photo or voice path, reply_text is used as the caption unless
reply_caption is also given, in which case reply_text is sent separately.


For each reply this validates the allowlist, sends the message, and only
after Telegram confirms delivery marks the queue entry processed and appends
to history.jsonl. This keeps the Muse worker to a single tool call for the
send-and-record step.
"""


import json
import os
import sys
import time
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
from telegram import api, load_allowlist, send_media


BASE = Path(__file__).resolve().parent.parent
QUEUE = BASE / "queue.jsonl"
HISTORY = BASE / "history.jsonl"
STATUS_DONE = BASE / "status-done"




def load_queue():
    if not QUEUE.exists():
        return []
    entries = []
    for line in QUEUE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entries.append(json.loads(line))
    return entries




def save_queue(entries):
    tmp = QUEUE.with_suffix(".jsonl.tmp")
    tmp.write_text(
        "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries),
        encoding="utf-8",
    )
    os.replace(tmp, QUEUE)




def main():
    replies = []
    for line in sys.stdin:
        if line.strip():
            replies.append(json.loads(line))
    if not replies:
        print(json.dumps({"ok": False, "description": "no replies on stdin"}))
        return 1


    allow_data = load_allowlist()
    allowed = {
        str(chat["chat_id"])
        for chat in allow_data.get("allowed_chats", [])
        if "chat_id" in chat
    }
    allowed_groups = {
        str(g["chat_id"]) for g in allow_data.get("allowed_groups", []) if "chat_id" in g
    }
    entries = load_queue()
    by_id = {entry["update_id"]: entry for entry in entries}
    results = []


    for reply in replies:
        update_id = reply["update_id"]
        entry = by_id.get(update_id)
        if entry is None:
            results.append({"update_id": update_id, "ok": False, "description": "not in queue"})
            continue
        if entry.get("status") != "pending":
            results.append({"update_id": update_id, "ok": False, "description": "not pending"})
            continue
        if str(entry["user_id"]) not in allowed or (
            str(entry["chat_id"]) not in allowed
            and str(entry["chat_id"]) not in allowed_groups
        ):
            results.append({"update_id": update_id, "ok": False, "description": "not allowlisted"})
            continue
        reply_text = reply.get("reply_text", "")
        # Stop the poller's status-stage edits before the final answer lands.
        try:
            STATUS_DONE.mkdir(exist_ok=True)
            (STATUS_DONE / str(update_id)).touch()
            for marker in STATUS_DONE.iterdir():
                if time.time() - marker.stat().st_mtime > 86400:
                    marker.unlink(missing_ok=True)
        except Exception:
            pass
        sent = None
        if reply.get("reply_photo_path"):
            caption = reply.get("reply_caption", reply_text)
            sent = send_media(
                "sendPhoto", "photo", entry["chat_id"], reply["reply_photo_path"], caption
            )
            if sent.get("ok") and reply.get("reply_caption") and reply_text:
                placeholder = entry.get("placeholder_message_id")
                edited = None
                if placeholder:
                    edited = api(
                        "editMessageText",
                        {"chat_id": entry["chat_id"], "message_id": placeholder, "text": reply_text},
                        timeout=15,
                    )
                if not edited or not edited.get("ok"):
                    api(
                        "sendMessage",
                        {"chat_id": entry["chat_id"], "text": reply_text},
                        timeout=15,
                    )
        elif reply.get("reply_voice_path"):
            caption = reply.get("reply_caption", reply_text)
            sent = send_media(
                "sendVoice", "voice", entry["chat_id"], reply["reply_voice_path"], caption
            )
            if sent.get("ok") and reply.get("reply_caption") and reply_text:
                placeholder = entry.get("placeholder_message_id")
                edited = None
                if placeholder:
                    edited = api(
                        "editMessageText",
                        {"chat_id": entry["chat_id"], "message_id": placeholder, "text": reply_text},
                        timeout=15,
                    )
                if not edited or not edited.get("ok"):
                    api(
                        "sendMessage",
                        {"chat_id": entry["chat_id"], "text": reply_text},
                        timeout=15,
                    )
        else:
            placeholder = entry.get("placeholder_message_id")
            sent = None
            if placeholder:
                sent = api(
                    "editMessageText",
                    {"chat_id": entry["chat_id"], "message_id": placeholder, "text": reply_text},
                    timeout=15,
                )
                if not sent.get("ok"):
                    sent = None
            if sent is None:
                sent = api(
                    "sendMessage",
                    {"chat_id": entry["chat_id"], "text": reply_text},
                    timeout=15,
                )
        if not sent.get("ok"):
            results.append(
                {"update_id": update_id, "ok": False, "description": sent.get("description")}
            )
            continue
        # Media replies leave the Thinking placeholder behind; remove it.
        # Text replies already edited it into the answer.
        placeholder = entry.get("placeholder_message_id")
        if placeholder and (reply.get("reply_photo_path") or reply.get("reply_voice_path")):
            if not (reply.get("reply_caption") and reply_text):
                try:
                    api(
                        "deleteMessage",
                        {"chat_id": entry["chat_id"], "message_id": placeholder},
                        timeout=15,
                    )
                except Exception:
                    pass
        processed_at = time.time()
        entry["status"] = "processed"
        entry["processed_at"] = processed_at
        entry["reply_text"] = reply_text
        entry["reply_photo_path"] = reply.get("reply_photo_path")
        entry["reply_voice_path"] = reply.get("reply_voice_path")
        entry["reply_message_id"] = sent["result"]["message_id"]
        with HISTORY.open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "update_id": update_id,
                        "chat_id": entry["chat_id"],
                        "user_id": entry["user_id"],
                        "username": entry.get("username"),
                        "text": entry.get("text"),
                        "reply_text": reply_text,
                        "reply_message_id": sent["result"]["message_id"],
                        "processed_at": processed_at,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        results.append(
            {"update_id": update_id, "ok": True, "message_id": sent["result"]["message_id"]}
        )


    save_queue(entries)
    ok = all(result["ok"] for result in results)
    print(json.dumps({"ok": ok, "results": results}, ensure_ascii=False))
    return 0 if ok else 1




if __name__ == "__main__":
    raise SystemExit(main())
