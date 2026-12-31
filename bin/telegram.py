#!/usr/bin/env python3
"""Telegram Bot API helper using Muse's dynamic credential surrogate.


The bot token never appears in this file, arguments, environment, or logs.
It is inserted by Muse only on requests to api.telegram.org.
"""


import argparse
import html
import json
import re
from pathlib import Path
import sys
import urllib.error
import urllib.request


sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import (
    dynamic_credential_entry,
    ensure_allowed_url,
    read_json_response,
)


ALLOWED_HOSTS = ["api.telegram.org"]
CREDENTIAL = "custom.telegram"


try:
    import requests


    _SESSION = requests.Session()
except Exception:  # pragma: no cover - requests is present in this runtime
    requests = None
    _SESSION = None
ALLOWLIST_PATH = Path(__file__).resolve().parent.parent / "allowlist.json"




def load_allowlist():
    if not ALLOWLIST_PATH.exists():
        return {"allowed_chats": []}
    return json.loads(ALLOWLIST_PATH.read_text(encoding="utf-8"))




def allowed_chat_ids():
    data = load_allowlist()
    ids = {
        str(chat["chat_id"])
        for chat in data.get("allowed_chats", [])
        if "chat_id" in chat
    }
    ids.update(str(g["chat_id"]) for g in data.get("allowed_groups", []) if "chat_id" in g)
    return ids




class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")




def _surrogate():
    entry = dynamic_credential_entry(CREDENTIAL)
    if entry.get("placement") != {"url_path_segment": "/bot{}"}:
        raise RuntimeError(f"unexpected Telegram credential placement: {entry.get('placement')!r}")
    return str(entry["surrogate"]).strip()




def _api_url(method):
    # Telegram places the token directly after "bot" in one path segment.
    # The generic path-segment helper URL-encodes the surrogate's colon,
    # which prevents Muse's credential exchange from recognizing it here,
    # so insert the (non-secret) surrogate verbatim after validating setup.
    url = f"https://api.telegram.org/bot{_surrogate()}/{method}"
    ensure_allowed_url(url, ALLOWED_HOSTS)
    return url




def markdown_to_html(text):
    """Convert a small, safe Markdown subset to Telegram HTML.

    Everything is escaped first, so model output cannot inject arbitrary
    HTML; only bold, italic, strikethrough, code, links and headings
    written in Markdown become Telegram formatting.
    """
    placeholders = []

    def stash(value):
        placeholders.append(value)
        return f"\x00{len(placeholders) - 1}\x00"

    out = html.escape(str(text), quote=False)
    out = re.sub(
        r"```(?:[a-zA-Z0-9_-]+)?\n(.*?)```",
        lambda m: stash(f"<pre>{m.group(1).rstrip()}</pre>"),
        out, flags=re.S,
    )
    out = re.sub(r"`([^`\n]+)`", lambda m: stash(f"<code>{m.group(1)}</code>"), out)
    out = re.sub(
        r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)",
        lambda m: stash(f'<a href="{m.group(2)}">{m.group(1)}</a>'),
        out,
    )
    out = re.sub(r"^#{1,6}\s+(.+)$", r"<b>\1</b>", out, flags=re.M)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out, flags=re.S)
    out = re.sub(r"__(.+?)__", r"<b>\1</b>", out, flags=re.S)
    out = re.sub(r"~~(.+?)~~", r"<s>\1</s>", out, flags=re.S)
    out = re.sub(r"(?<!\*)\*([^\*\n]+)\*(?!\*)", r"<i>\1</i>", out)
    for i, value in enumerate(placeholders):
        out = out.replace(f"\x00{i}\x00", value)
    return out


def _api_raw(method, payload=None, timeout=35):
    url = _api_url(method)
    # Reuse HTTPS connections through the egress proxy. This cut repeated
    # Telegram calls in testing from roughly 800 ms to roughly 270 ms.
    if _SESSION is not None:
        if payload is None:
            response = _SESSION.get(url, timeout=timeout, allow_redirects=False)
        else:
            response = _SESSION.post(
                url, json=payload, timeout=timeout, allow_redirects=False
            )
        try:
            parsed = response.json()
        except ValueError:
            parsed = {"ok": False, "description": response.text[:500]}
        if response.status_code >= 400:
            parsed.setdefault("http_status", response.status_code)
        return parsed


    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(
            request, timeout=timeout
        ) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"ok": False, "description": body[:500]}
        parsed.setdefault("http_status", exc.code)
        return parsed




def api(method, payload=None, timeout=35):
    """Call the Bot API, formatting message text as Telegram HTML.

    Falls back to the original plain text if Telegram rejects the
    formatting, so a reply is never lost over markup.
    """
    if (
        method in ("sendMessage", "editMessageText")
        and isinstance(payload, dict)
        and payload.get("text")
        and "parse_mode" not in payload
    ):
        formatted = dict(payload)
        formatted["text"] = markdown_to_html(payload["text"])
        formatted["parse_mode"] = "HTML"
        result = _api_raw(method, formatted, timeout=timeout)
        if result.get("ok"):
            return result
        description = str(result.get("description", "")).lower()
        if "parse" not in description and "entit" not in description:
            return result
    return _api_raw(method, payload, timeout=timeout)


def send_media(method, field, chat_id, file_path, caption=None, timeout=60):
    """Upload a photo or voice file to an allowlisted chat."""
    if str(chat_id) not in allowed_chat_ids():
        return {"ok": False, "description": "chat is not allowlisted"}
    path = Path(file_path).expanduser()
    if not path.is_file():
        return {"ok": False, "description": f"file not found: {path}"}
    if _SESSION is None:
        return {"ok": False, "description": "requests is required for media upload"}
    def _post(data):
        with path.open("rb") as fh:
            response = _SESSION.post(
                _api_url(method),
                data=data,
                files={field: (path.name, fh)},
                timeout=timeout,
                allow_redirects=False,
            )
        try:
            parsed = response.json()
        except ValueError:
            parsed = {"ok": False, "description": response.text[:500]}
        if response.status_code >= 400:
            parsed.setdefault("http_status", response.status_code)
        return parsed

    data = {"chat_id": str(chat_id)}
    if caption:
        data["caption"] = markdown_to_html(caption)[:1024]
        data["parse_mode"] = "HTML"
    parsed = _post(data)
    if caption and not parsed.get("ok"):
        description = str(parsed.get("description", "")).lower()
        if "parse" in description or "entit" in description:
            parsed = _post({"chat_id": str(chat_id), "caption": caption[:1024]})
    return parsed




def download_file(file_id, destination, timeout=60):
    """Download a Telegram file by file_id to a local destination path."""
    info = api("getFile", {"file_id": file_id}, timeout=30)
    if not info.get("ok"):
        return info
    file_path = info["result"]["file_path"]
    url = f"https://api.telegram.org/file/bot{_surrogate()}/{file_path}"
    ensure_allowed_url(url, ALLOWED_HOSTS)
    if _SESSION is None:
        return {"ok": False, "description": "requests is required for media download"}
    dest = Path(destination).expanduser()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _SESSION.get(url, timeout=timeout, allow_redirects=False, stream=True) as response:
        if response.status_code >= 400:
            return {
                "ok": False,
                "description": response.text[:500],
                "http_status": response.status_code,
            }
        with dest.open("wb") as fh:
            for chunk in response.iter_content(chunk_size=65536):
                if chunk:
                    fh.write(chunk)
    return {
        "ok": True,
        "result": {
            "local_path": str(dest),
            "bytes": dest.stat().st_size,
            "file_path": file_path,
        },
    }




def main():
    parser = argparse.ArgumentParser(description="Telegram Bot API helper")
    sub = parser.add_subparsers(dest="command", required=True)


    sub.add_parser("get-me", help="Verify the bot token and show bot identity")


    updates = sub.add_parser("get-updates", help="Read pending bot updates")
    updates.add_argument("--offset", type=int)
    updates.add_argument("--timeout", type=int, default=0)
    updates.add_argument("--limit", type=int, default=100)
    updates.add_argument(
        "--allowed-only",
        action="store_true",
        help="Only return updates from allowlisted private chats",
    )


    sub.add_parser("allowlist", help="Show the locally allowlisted chats")


    send = sub.add_parser(
        "send-message", help="Send a text message; message text is read from stdin"
    )
    send.add_argument("--chat-id", required=True)
    send.add_argument("--reply-to-message-id", type=int)


    for name, help_text in [
        ("send-photo", "Send a photo file to an allowlisted chat"),
        ("send-voice", "Send a voice file (OGG/Opus) to an allowlisted chat"),
    ]:
        media = sub.add_parser(name, help=help_text)
        media.add_argument("--chat-id", required=True)
        media.add_argument("--file", required=True)
        media.add_argument("--caption")


    download = sub.add_parser("download-file", help="Download a Telegram file by file_id")
    download.add_argument("--file-id", required=True)
    download.add_argument("--output", required=True)


    args = parser.parse_args()


    if args.command == "get-me":
        result = api("getMe")
    elif args.command == "get-updates":
        payload = {"timeout": args.timeout, "limit": args.limit}
        if args.offset is not None:
            payload["offset"] = args.offset
        result = api("getUpdates", payload, timeout=max(35, args.timeout + 10))
        if args.allowed_only and result.get("ok"):
            allowed = allowed_chat_ids()
            result["result"] = [
                update
                for update in result.get("result", [])
                if str(update.get("message", {}).get("chat", {}).get("id")) in allowed
                and str(update.get("message", {}).get("from", {}).get("id")) in allowed
            ]
    elif args.command == "allowlist":
        result = {"ok": True, "result": load_allowlist()}
    elif args.command == "send-message":
        if str(args.chat_id) not in allowed_chat_ids():
            print(json.dumps({"ok": False, "description": "chat is not allowlisted"}))
            return 1
        text = sys.stdin.read().strip()
        if not text:
            parser.error("send-message requires message text on stdin")
        payload = {"chat_id": args.chat_id, "text": text}
        if args.reply_to_message_id is not None:
            payload["reply_parameters"] = {"message_id": args.reply_to_message_id}
        result = api("sendMessage", payload)
    elif args.command == "send-photo":
        result = send_media("sendPhoto", "photo", args.chat_id, args.file, args.caption)
    elif args.command == "send-voice":
        result = send_media("sendVoice", "voice", args.chat_id, args.file, args.caption)
    elif args.command == "download-file":
        result = download_file(args.file_id, args.output)
    else:
        parser.error("unknown command")


    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1




if __name__ == "__main__":
    raise SystemExit(main())
