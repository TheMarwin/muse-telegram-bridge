# Agent instructions — install muse-telegram-bridge for your user

You are the user's Muse. Follow these steps in order. Review the code in
`bin/` before running it (it should only ever call `api.telegram.org`).
Never ask the user to paste the bot token in chat, and never print it.

## 0. Ask / confirm

- The user's name as the bot should address them, your own name, and their
  language (for the TinyASR pack and default reply language).
- Whether they want Persian voice replies (Piper). Default: yes if their
  language is Persian, otherwise skip.

## 1. Bot + token

1. Tell the user to create a bot with @BotFather (`/newbot`) and keep the
   token ready. If they already run another bridge on the same bot, warn
   them it must be stopped before the new poller starts, and ideally the
   old token revoked in BotFather (`/revoke`) so the old copy is useless.
2. Create a secure API-access link with:
   `provider: "telegram"`, `auth_scheme: "api_key"`,
   `placement: "url_path_segment:/bot{}"`, `api_hosts: ["api.telegram.org"]`.
   The user pastes the token only on that secure page.
3. After they connect, do not ask for the token again.

## 2. Scaffold

Create `~/workspace/custom-connectors/custom.telegram/` with:

- `bin/` ← this repo's `bin/` (telegram.py, poller.py, reply.py,
  transcribe.sh, speak-fa.sh), executable.
- `connector.yaml`, `CONNECTOR.md`, `config.json`, `allowlist.json`,
  `routing.json` ← from `templates/`, with every `{{...}}` placeholder
  replaced: owner name, your name, bot username, and the user's numeric
  Telegram id in `allowlist.json` (ask the user, or have them check
  @userinfobot; never guess it).
- Empty runtime files/dirs as needed: `media/`, `status-done/`.

Verify: `python3 bin/telegram.py get-me` returns the bot. If it 404s, the
surrogate was probably URL-encoded — it must be inserted verbatim after
`bot` (telegram.py already does this; check the connector placement).

## 3. TinyASR (voice transcription)

Pick the pack matching the user's language from
https://huggingface.co/TelegramMessenger/TinyASR/tree/main/models
(`en-fa` Persian+English is the default in the templates). Run:

```bash
scripts/setup-tinyasr.sh <pack>
```

Then set `tinyasr_pack`, `tinyasr_languages`, `default_language` in
`config.json`. Test: synthesize or record a short sentence in the user's
language and run `bin/transcribe.sh <file> <lang>`; compare honestly.

## 4. Piper (optional Persian voice replies)

Run `scripts/setup-piper-fa.sh`, then test:
`echo 'سلام' | bin/speak-fa.sh` should print an `.ogg` path.

## 5. Hook

Create hook `telegram-chat-queue`, poll interval 5 s, script =
`hooks/telegram-chat-queue.sh`, prompt = `hooks/worker-prompt.md` with
placeholders replaced. Dry-run, then enable. The prompt's memory rule
(read USER.md + MEMORY.md before answering) is intentional — keep it.

## 6. Poller

Stop any older bridge/poller for this bot first — exactly one poller per
token, or Telegram returns `Conflict: terminated by other getUpdates`.
Start `bin/poller.py` as a background process, verify `heartbeat.json` is
fresh and `poller.log` shows `setMyCommands ok=True`. Note the restart
command in your AGENTS.md so you can revive it after a VM restart.

## 7. Verify with the user

Ask them to test: `/ping` (sub-second), `/panel` buttons (same message
edits in place), an ordinary message, a photo, and a voice note. Report
measured results honestly; don't claim tests you didn't run.

## Safety rules that must survive install

- Token only in the secure connector; never in files, chat, logs or args.
- Allowlist contains only the owner's numeric id (plus groups they
  personally register). Everyone else is ignored completely.
- Consequential actions requested via Telegram need confirmation in the
  main Muse chat.
- Voice replies only on explicit request.
