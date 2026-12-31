# muse-telegram-bridge

Chat with your own [Muse](https://muse.ai) from Telegram — through a
private bot that only answers you. Text, photos, voice notes, image
generation, and optional Persian voice replies, all with your Muse's real
memory of you.

فارسی: [README.md](README.md)

## Why

Muse has no native Telegram channel. Earlier bridges stored the bot token in
a config file on disk and woke the model for everything, so even `/ping`
waited on a model round-trip. This bridge fixes that:

- **Instant fixed commands** — `/ping`, `/panel`, `/status`, `/usage` are
  answered by a small Python layer with no model call. Measured `/ping`
  round-trip: **~240 ms**.
- **Token never touches disk** — the bot token lives only in Muse's secure
  connector store. Code sees a surrogate that Muse swaps for the real token
  only on requests to `api.telegram.org` — the only host this code calls.
- **Allowlist-only** — the bot ignores everyone except your numeric
  Telegram user id, re-checked again before every reply is sent.
- **Real formatting** — Markdown (`**bold**`, links, `code`) renders
  properly in Telegram, with an automatic plain-text fallback.
- **Panel that edits itself** — button taps update the same panel message
  instead of spamming new ones.
- **It knows you** — the worker reads your `USER.md`/`MEMORY.md` before
  answering, so it's the same Muse as your main chat, not a stranger.
- **Light local voice** — voice notes are transcribed on-device with
  Telegram's [TinyASR](https://huggingface.co/TelegramMessenger/TinyASR)
  (~30 MB language pack, ~0.5 s per short voice note) instead of a
  ~460 MB Whisper model. Optional Persian speech replies via
  [Piper](https://github.com/rhasspy/piper).

## Architecture (three layers)

1. **`bin/poller.py`** — an always-on Python process long-polling Telegram.
   Answers fixed commands/buttons itself, downloads media, and queues
   ordinary messages durably in `queue.jsonl`. A staged "Thinking…" message
   is edited into the final answer.
2. **A 5-second hook** — wakes a Muse worker only when messages are
   pending (or the poller heartbeat goes stale, in which case it restarts
   the poller). Idle polling costs no model usage.
3. **The worker** — your Muse, answering from the wake payload with your
   memory, sending every reply in one call to `bin/reply.py`, which
   re-checks the allowlist and marks entries processed only after Telegram
   confirms delivery.

## Install

- Humans: [INSTALL.md](INSTALL.md)
- Your Muse: point it at [AGENT-INSTRUCTIONS.md](AGENT-INSTRUCTIONS.md) and
  say "install this for me". It will ask you to create the bot in BotFather
  and paste the token into a secure connector link — never into chat.

## Security notes

- The token is stored only in Muse's secure connection
  (`provider: telegram`, placement `url_path_segment:/bot{}`,
  host `api.telegram.org`). Nothing in this repo contains a token.
- All network calls go to `api.telegram.org` only; the host is hard-coded
  and checked. Voice transcription and speech synthesis run fully locally.
- Consequential actions requested over Telegram (spending, publishing,
  messaging others, deletions, account changes) require confirmation in
  the Muse main chat by design.

## Licences

Third-party components keep their own licences and are downloaded at
install time, never committed here:

- [TinyASR](https://github.com/dkaraush/tinyasr) by Telegram — Apache-2.0
- [Piper](https://github.com/rhasspy/piper) — MIT; voice models from
  [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- Silero VAD — MIT
