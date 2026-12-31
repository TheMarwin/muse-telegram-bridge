#!/usr/bin/env python3
"""Long-polling Telegram layer.


Deterministic commands and buttons are answered here without calling a model.
Ordinary chat messages are queued durably for a Muse worker, which is woken
by a hook that watches the queue file. Only allowlisted private chats are
accepted. The bot token is never handled directly; telegram.api() uses
Muse's credential surrogate exchange.
"""


import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
from telegram import api, download_file, load_allowlist


BASE = Path(__file__).resolve().parent.parent
ALLOWLIST = BASE / "allowlist.json"
STATE = BASE / "state.json"
QUEUE = BASE / "queue.jsonl"
HEARTBEAT = BASE / "heartbeat.json"
LOG = BASE / "poller.log"
MEDIA_DIR = BASE / "media"
STATUS_DONE = BASE / "status-done"
ROUTING = BASE / "routing.json"
CONFIG = BASE / "config.json"


def load_config():
    """Owner/assistant display names, set during install (config.json)."""
    defaults = {"owner_name": "دوست من", "assistant_name": "Muse"}
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        return {**defaults, **{k: v for k, v in data.items() if v}}
    except Exception:
        return defaults


_cfg = load_config()
OWNER = _cfg["owner_name"]
ASSISTANT = _cfg["assistant_name"]


running = True
STARTED_AT = time.time()




def log(message):
    stamp = datetime.now(timezone.utc).isoformat()
    line = f"{stamp} {message}\n"
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line)
    print(line, end="", flush=True)




def atomic_write_json(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)




def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    allow = load_allowlist()
    return {"next_offset": allow.get("next_offset")}




def save_state(state):
    atomic_write_json(STATE, state)




def heartbeat(status="polling"):
    atomic_write_json(
        HEARTBEAT,
        {"status": status, "pid": os.getpid(), "at": time.time()},
    )




def allowed_ids():
    return {
        str(chat["chat_id"])
        for chat in load_allowlist().get("allowed_chats", [])
        if "chat_id" in chat
    }




def queue_contains(update_id):
    if not QUEUE.exists():
        return False
    with QUEUE.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                if json.loads(line).get("update_id") == update_id:
                    return True
            except json.JSONDecodeError:
                continue
    return False




def enqueue(entry):
    if queue_contains(entry["update_id"]):
        return False
    with QUEUE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return True




def pending_count():
    if not QUEUE.exists():
        return 0
    count = 0
    with QUEUE.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                if json.loads(line).get("status") == "pending":
                    count += 1
            except json.JSONDecodeError:
                continue
    return count




PANEL_KEYBOARD = {
    "inline_keyboard": [
        [
            {"text": "🏓 پینگ", "callback_data": "ping"},
            {"text": "📊 وضعیت", "callback_data": "status"},
            {"text": "📈 یوزج", "callback_data": "usage"},
        ],
        [
            {"text": "🎨 ساخت عکس", "callback_data": "image"},
            {"text": "🎙️ ویس و صدا", "callback_data": "voice"},
            {"text": "🧠 حافظه", "callback_data": "memory"},
        ],
        [
            {"text": "❓ راهنما", "callback_data": "help"},
            {"text": "🎛️ پنل اصلی", "callback_data": "panel"},
        ],
    ]
}


BOT_COMMANDS = [
    {"command": "panel", "description": "🎛️ پنل دستورات بات"},
    {"command": "usage", "description": "📈 یوزج و آمار استفاده از بات"},
    {"command": "ping", "description": "🏓 تست سرعت و زنده بودن بات"},
    {"command": "status", "description": "📊 وضعیت اتصال و صف پیام‌ها"},
    {"command": "image", "description": "🎨 ساخت عکس؛ مثال: /image یک گربه فضانورد"},
    {"command": "help", "description": "❓ راهنمای کامل"},
    {"command": "start", "description": "👋 شروع و نمایش پنل"},
    {"command": "muse1", "description": "🟣 فعال‌کردن مدل ۱ (این بات)"},
    {"command": "muse2", "description": "🔵 فعال‌کردن مدل ۲ (بات دوم)"},
    {"command": "all", "description": "🌐 فعال‌کردن همه‌ی مدل‌های گروه"},
]




def send(chat_id, text, keyboard=False):
    payload = {"chat_id": chat_id, "text": text}
    if keyboard:
        payload["reply_markup"] = PANEL_KEYBOARD
    return api("sendMessage", payload, timeout=15)




def panel_text():
    return (
        f"🎛️ **پنل {ASSISTANT}**\n"
        "━━━━━━━━━━━━━━\n"
        f"⏳ در صف پاسخ: {pending_count()}  •  ⏱️ آپتایم: {_fa_duration(time.time() - STARTED_AT)}\n\n"
        "💬 هرچی خواستی مستقیم بنویس؛ مثل چت اصلی خودمون.\n"
        "🖼️ عکس بفرست تا ببینم یا ویرایشش کنم.\n"
        "🎙️ ویس بفرست تا پیاده‌اش کنم و جواب بدم.\n\n"
        "دکمه‌ها همون پیام رو آپدیت می‌کنن، اسپم نمی‌شن 👇"
    )


def help_text():
    return (
        f"❓ **راهنمای {ASSISTANT}**\n"
        "━━━━━━━━━━━━━━\n"
        "💬 **چت عادی:** مستقیم بنویس، مثلاً «برنامه‌ی فردام چیه؟» یا «یه متن برای کانالم بنویس»\n"
        "🖼️ **عکس:** بفرست و بگو چی می‌خوای؛ توضیح، ویرایش یا ساخت نسخه‌ی جدید\n"
        "🎨 **ساخت عکس:** بنویس `/image یک گربه‌ی فضانورد روی ماه`\n"
        "🎙️ **ویس:** ویس بفرست، متنش رو درمیارم و جواب می‌دم\n"
        "🔊 **جواب صوتی:** بنویس «ویس بده» تا صوتی جواب بدم\n"
        "✍️ **فرمت‌بندی:** بولد، لینک و کد خودکار تمیز نمایش داده می‌شن\n\n"
        "🔒 کارهای حساس (خرید، انتشار، پیام به بقیه، حذف) از تلگرام انجام نمی‌شن؛ "
        "اونا رو توی چت اصلی Muse تأیید می‌کنی."
    )


def image_text():
    return (
        "🎨 **ساخت عکس**\n"
        "━━━━━━━━━━━━━━\n"
        "کافیه بنویسی چی می‌خوای، مثلاً:\n"
        "`/image یک جغد قهوه‌ای با چشم‌های زرد بزرگ، سبک سینمایی`\n\n"
        "یا بدون دستور هم بگو «یه عکس از ... بساز».\n"
        "عکس خودت رو هم بفرستی می‌تونم ویرایشش کنم."
    )


def voice_text():
    return (
        "🎙️ **ویس و صدا**\n"
        "━━━━━━━━━━━━━━\n"
        "• ویس بفرست؛ محلی و بدون آپلود به متن تبدیلش می‌کنم و جواب می‌دم.\n"
        "• اگه جواب صوتی می‌خوای بنویس «ویس بده».\n"
        "• صدای فارسیم Piper ـه و مدل ویس‌شناسیم TinyASR تلگرام."
    )


def memory_text():
    return (
        f"🧠 **حافظه‌ی {ASSISTANT}**\n"
        "━━━━━━━━━━━━━━\n"
        f"من همون {ASSISTANT} چت اصلی‌ام و تو رو می‌شناسم: پروژه‌هات، "
        "ترجیح‌هات و کارهای بازت رو یادمه.\n\n"
        "امتحانش کن: بپرس «پروژه‌هام چیان؟» یا «امروز چه مکمل‌هایی باید بخورم؟»"
    )




def _fa_duration(seconds):
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} روز")
    if hours:
        parts.append(f"{hours} ساعت")
    if minutes:
        parts.append(f"{minutes} دقیقه")
    if not parts:
        parts.append(f"{secs} ثانیه")
    return " و ".join(parts[:2])




def usage_text():
    total = processed = pending = 0
    kinds = {}
    today = 0
    last_at = None
    day_start = datetime.now().astimezone().replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()
    if QUEUE.exists():
        with QUEUE.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                total += 1
                if entry.get("status") == "processed":
                    processed += 1
                elif entry.get("status") == "pending":
                    pending += 1
                kind = entry.get("kind") or "text"
                kinds[kind] = kinds.get(kind, 0) + 1
                received = entry.get("received_at") or 0
                if received >= day_start:
                    today += 1
                if received and (last_at is None or received > last_at):
                    last_at = received
    media_count = 0
    media_bytes = 0
    if MEDIA_DIR.exists():
        for item in MEDIA_DIR.iterdir():
            if item.is_file():
                media_count += 1
                media_bytes += item.stat().st_size
    last_line = "—"
    if last_at:
        last_line = datetime.fromtimestamp(last_at).astimezone().strftime("%H:%M")
    weekly_line = "نامشخص"
    try:
        out = subprocess.run(
            ["subscription-status", "status"],
            capture_output=True, text=True, timeout=10,
        ).stdout
        m = re.search(r"Usage:\s*([0-9]+(?:\.[0-9]+)?)%", out)
        r = re.search(r"resets\s+(.+)", out)
        if m:
            weekly_line = f"{m.group(1)}٪ از سهمیه‌ی هفتگی رایگان"
            if r:
                weekly_line += f" • ریست: {r.group(1).strip()}"
    except Exception:
        pass
    return (
        "📈 یوزج بات\n"
        "━━━━━━━━━━━━━━\n"
        f"💬 پیام‌های مدل (کل): {total}\n"
        f"✅ پاسخ‌داده‌شده: {processed}\n"
        f"⏳ در صف: {pending}\n"
        f"📅 پیام‌های امروز: {today}\n"
        f"✍️ متن: {kinds.get('text', 0)}  •  🖼️ عکس: {kinds.get('photo', 0)}"
        f"  •  🎙️ ویس: {kinds.get('voice', 0)}"
        f"  •  🎨 ساخت عکس: {kinds.get('image_request', 0)}\n"
        f"🗂️ فایل رسانه‌ای: {media_count} فایل ({media_bytes / 1048576:.1f} مگابایت)\n"
        f"🕐 آخرین پیام: {last_line}\n"
        f"⏱️ آپتایم لایه‌ی بات: {_fa_duration(time.time() - STARTED_AT)}\n"
        f"📊 سهمیه‌ی Muse: {weekly_line}\n"
        "━━━━━━━━━━━━━━\n"
        "دستورهای فوری مثل /ping و /panel و /usage مدل مصرف نمی‌کنن."
    )




STATUS_STAGES = {
    "text": [
        "🔎 در حال بررسی پیامت...",
        "🧠 در حال فکر کردن...",
        "✍️ در حال نوشتن جواب...",
    ],
    "photo": [
        "📥 در حال دانلود عکس...",
        "👀 در حال بازبینی عکس...",
        "🧠 در حال تحلیل عکس...",
        "✍️ در حال نوشتن جواب...",
    ],
    "voice": [
        "📥 در حال دانلود ویس...",
        "🎙️ در حال پیاده‌کردن ویس...",
        "🧠 در حال فکر کردن...",
        "✍️ در حال نوشتن جواب...",
    ],
    "image_request": [
        "🎨 در حال ساخت عکس...",
        "🖌️ در حال کشیدن جزئیات...",
        "✨ تقریباً آماده‌ست...",
    ],
}




def edit_status(chat_id, message_id, text):
    try:
        api(
            "editMessageText",
            {"chat_id": chat_id, "message_id": message_id, "text": text},
            timeout=15,
        )
    except Exception:
        pass




def _status_finished(update_id):
    if (STATUS_DONE / str(update_id)).exists():
        return True
    if QUEUE.exists():
        for line in QUEUE.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("update_id") == update_id:
                return item.get("status") != "pending"
    return False




def _status_thread(update_id, chat_id, message_id, stages):
    for stage in stages[1:]:
        time.sleep(3.5)
        if _status_finished(update_id):
            return
        edit_status(chat_id, message_id, stage)




def load_routing():
    try:
        data = json.loads(ROUTING.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    return {"self": data.get("self", "muse1"), "active": data.get("active", "muse1")}




def save_routing(active):
    data = load_routing()
    data["active"] = active
    atomic_write_json(ROUTING, data)




def routing_active_for_me():
    routing = load_routing()
    return routing["active"] in (routing["self"], "all")




def register_group(chat_id, title):
    data = load_allowlist()
    groups = data.setdefault("allowed_groups", [])
    if str(chat_id) not in {str(g.get("chat_id")) for g in groups}:
        groups.append({"chat_id": int(chat_id), "label": title or "telegram group"})
        atomic_write_json(ALLOWLIST, data)
        log(f"registered group chat={chat_id}")




def handle_command(chat_id, command, edit_message_id=None):
    def show(text):
        # Button clicks update the same panel message instead of
        # sending a new one each time.
        if edit_message_id:
            result = api(
                "editMessageText",
                {
                    "chat_id": chat_id,
                    "message_id": edit_message_id,
                    "text": text,
                    "reply_markup": PANEL_KEYBOARD,
                },
                timeout=15,
            )
            if result.get("ok"):
                return
            if "not modified" in str(result.get("description", "")).lower():
                return
        send(chat_id, text, keyboard=True)

    if command in ("/panel", "panel", "/commands", "commands"):
        show(panel_text())
    elif command in ("/usage", "usage"):
        show(usage_text())
    elif command in ("/help", "help"):
        show(help_text())
    elif command in ("image",):
        show(image_text())
    elif command in ("voice",):
        show(voice_text())
    elif command in ("memory",):
        show(memory_text())
    elif command in ("/start",):
        show(
            f"سلام {OWNER} 👋\n"
            f"من {ASSISTANT}‌ام، همون Muse خودت؛ این ربات فقط برای خودت قفله.\n\n"
            + panel_text()
        )
    elif command in ("/ping", "ping"):
        show(
            "🏓 پونگ! لایه‌ی پایتون زنده‌ست.\n"
            f"🕐 {datetime.now().astimezone().strftime('%H:%M:%S')}"
        )
    elif command in ("/status", "status"):
        show(
            "📊 **وضعیت ربات**\n"
            "━━━━━━━━━━━━━━\n"
            "• اتصال تلگرام: فعال ✅\n"
            "• اکانت مجاز: فقط خودت 🔒\n"
            f"• در صف پاسخ: {pending_count()}\n"
            f"• آپتایم: {_fa_duration(time.time() - STARTED_AT)}\n"
            "• ویس‌شناسی: TinyASR (محلی)\n"
            "• صدای فارسی: Piper (محلی)"
        )
    else:
        show("این دستور رو نمی‌شناسم. /panel رو بزن.")




def handle_update(update):
    allowed = allowed_ids()


    callback = update.get("callback_query")
    if callback:
        message = callback.get("message", {})
        chat_id = str(message.get("chat", {}).get("id"))
        from_id = str(callback.get("from", {}).get("id"))
        group_ids = {
            str(g.get("chat_id"))
            for g in load_allowlist().get("allowed_groups", [])
        }
        if from_id not in allowed or (chat_id not in allowed and chat_id not in group_ids):
            log(f"ignored callback update={update.get('update_id')}")
            return
        if chat_id in group_ids and not routing_active_for_me():
            return
        api(
            "answerCallbackQuery",
            {"callback_query_id": callback["id"]},
            timeout=15,
        )
        handle_command(chat_id, callback.get("data", ""), edit_message_id=message.get("message_id"))
        log(f"handled callback update={update.get('update_id')} data={callback.get('data')}")
        return


    message = update.get("message")
    if not message:
        return
    chat = message.get("chat", {})
    sender = message.get("from", {})
    chat_id = str(chat.get("id"))
    from_id = str(sender.get("id"))
    is_group = chat.get("type") in ("group", "supergroup")
    if from_id not in allowed:
        log(f"ignored message update={update.get('update_id')}")
        return
    if not is_group and chat_id not in allowed:
        log(f"ignored message update={update.get('update_id')}")
        return


    text = (message.get("text") or message.get("caption") or "").strip()


    # Model routing commands work in the shared group (and privately).
    first = text.split()[0].split("@")[0].lower() if text else ""
    if first in ("/muse1", "/muse2", "/all"):
        active = first[1:]
        save_routing(active)
        if is_group:
            register_group(chat_id, chat.get("title"))
        routing = load_routing()
        if active == routing["self"]:
            label = {"muse1": "مدل ۱ 🟣", "muse2": "مدل ۲ 🔵"}[active]
            send(chat_id, f"✅ {label} فعال شد {OWNER}.")
        elif active == "all":
            send(chat_id, f"🌐 همه‌ی مدل‌ها فعال شدن {OWNER}. 🟣 مدل ۱ اینجاست.")
        log(f"routing set active={active} update={update.get('update_id')}")
        return


    if is_group:
        register_group(chat_id, chat.get("title"))
        if not routing_active_for_me():
            log(f"inactive for group message update={update.get('update_id')}")
            return


    # Deterministic commands, except /image which needs the model.
    if text:
        command = text.split()[0].split("@")[0].lower()
        if command.startswith("/") and command != "/image":
            started = time.time()
            handle_command(chat_id, command)
            log(
                f"handled command update={update.get('update_id')} "
                f"command={command} elapsed_ms={int((time.time()-started)*1000)}"
            )
            return


    kind = "text"
    media_path = None
    media_meta = {}


    photo = None
    if message.get("photo"):
        photo = message["photo"][-1]  # largest size
    elif (message.get("document") or {}).get("mime_type", "").startswith("image/"):
        photo = message["document"]


    voice = message.get("voice") or message.get("audio")


    if photo:
        kind = "photo"
    elif voice:
        kind = "voice"
    elif text.lower().startswith("/image"):
        kind = "image_request"


    placeholder_id = None
    if photo or voice or text:
        try:
            sent = send(chat_id, STATUS_STAGES[kind][0])
            if sent.get("ok"):
                placeholder_id = sent["result"]["message_id"]
        except Exception as exc:
            log(f"status failed update={update['update_id']}: {exc}")


    if photo:
        kind = "photo"
        dest = MEDIA_DIR / f"{update['update_id']}-photo.jpg"
        result = download_file(photo["file_id"], dest)
        if not result.get("ok"):
            log(f"photo download failed update={update['update_id']}: {result.get('description')}")
            if placeholder_id:
                edit_status(chat_id, placeholder_id, "⚠️ دانلود عکس ناموفق بود؛ یه بار دیگه بفرست.")
            else:
                send(chat_id, "عکست رسید ولی دانلودش ناموفق بود؛ یه بار دیگه بفرست.")
            return
        media_path = str(dest)
        media_meta = {"width": photo.get("width"), "height": photo.get("height")}
        if not text:
            text = "کاربر یک عکس فرستاد. عکس را ببین و درباره‌اش پاسخ بده."
    elif voice:
        kind = "voice"
        suffix = ".oga" if message.get("voice") else ".mp3"
        dest = MEDIA_DIR / f"{update['update_id']}-voice{suffix}"
        result = download_file(voice["file_id"], dest)
        if not result.get("ok"):
            log(f"voice download failed update={update['update_id']}: {result.get('description')}")
            if placeholder_id:
                edit_status(chat_id, placeholder_id, "⚠️ دانلود ویس ناموفق بود؛ یه بار دیگه بفرست.")
            else:
                send(chat_id, "ویست رسید ولی دانلودش ناموفق بود؛ یه بار دیگه بفرست.")
            return
        media_path = str(dest)
        media_meta = {
            "duration": voice.get("duration"),
            "mime_type": voice.get("mime_type"),
        }
        if not text:
            text = "کاربر یک پیام صوتی فرستاد. آن را گوش بده یا پیاده کن و به محتوایش پاسخ بده."
    elif not text:
        send(chat_id, "این نوع پیام رو فعلاً پشتیبانی نمی‌کنم؛ متن، عکس یا ویس بفرست.")
        return


    if kind == "image_request":
        text = text[len("/image"):].strip() or "یک عکس زیبا بساز"
    entry = {
        "update_id": update["update_id"],
        "message_id": message.get("message_id"),
        "chat_id": int(chat_id),
        "user_id": int(from_id),
        "username": sender.get("username"),
        "kind": kind,
        "text": text,
        "media_path": media_path,
        "media_meta": media_meta,
        "telegram_date": message.get("date"),
        "received_at": time.time(),
        "status": "pending",
        "placeholder_message_id": placeholder_id,
        "target_model": load_routing()["active"],
    }
    if enqueue(entry):
        log(f"queued {kind} update={update['update_id']}")
        if placeholder_id:
            threading.Thread(
                target=_status_thread,
                args=(update["update_id"], chat_id, placeholder_id, STATUS_STAGES[kind]),
                daemon=True,
            ).start()




def stop(signum, frame):
    global running
    running = False




def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    state = load_state()
    offset = state.get("next_offset")
    log(f"poller starting offset={offset}")
    try:
        result = api("setMyCommands", {"commands": BOT_COMMANDS}, timeout=15)
        log(f"setMyCommands ok={result.get('ok')}")
    except Exception as exc:
        log(f"setMyCommands error {type(exc).__name__}: {exc}")
    backoff = 1
    while running:
        heartbeat()
        payload = {"timeout": 25, "limit": 100}
        if offset is not None:
            payload["offset"] = offset
        try:
            result = api("getUpdates", payload, timeout=35)
        except Exception as exc:  # network, proxy, or credential exchange
            log(f"getUpdates error {type(exc).__name__}: {exc}")
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)
            continue
        if not result.get("ok"):
            log(f"getUpdates not ok: {result.get('description')}")
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)
            continue
        backoff = 1
        for update in result.get("result", []):
            try:
                handle_update(update)
            except Exception as exc:
                log(f"handle update={update.get('update_id')} error {type(exc).__name__}: {exc}")
            offset = update["update_id"] + 1
            state["next_offset"] = offset
            save_state(state)
        heartbeat()
    heartbeat("stopped")
    log("poller stopped")




if __name__ == "__main__":
    main()
