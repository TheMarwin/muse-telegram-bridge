# Install

The easy path: give [AGENT-INSTRUCTIONS.md](AGENT-INSTRUCTIONS.md) to your
Muse and let it do the work. You only do two things yourself — create the
bot and paste its token into a secure link.

## 1. Create your bot (you)

1. In Telegram, open **@BotFather** → `/newbot` → pick a name and username.
2. Keep the token BotFather gives you. **Never paste it in chat** — you
   will enter it only in Muse's secure connector page in step 2.
3. Optional: `/setprivacy` → Disable, if you want the bot to see ordinary
   group messages (commands work either way).

## 2. Connect the token (you + Muse)

Ask Muse to create a custom connector with:

```json
{
  "provider": "telegram",
  "auth_scheme": "api_key",
  "placement": "url_path_segment:/bot{}",
  "api_hosts": ["api.telegram.org"]
}
```

Open the secure link Muse gives you and paste the BotFather token there.
The token is stored in Muse's secure vault; the bridge code only ever sees
a surrogate.

## 3. Scaffold the connector (Muse)

Copy this repo's `bin/` into `~/workspace/custom-connectors/custom.telegram/bin/`
and the files in `templates/` into
`~/workspace/custom-connectors/custom.telegram/`, then fill in:

- `config.json` — your name, your Muse's name, bot username, language,
  TinyASR pack (see step 4).
- `allowlist.json` — your numeric Telegram user id (ask @userinfobot if
  you don't know it). This is the only account the bot answers.
- `CONNECTOR.md` — replace the `{{...}}` placeholders.

Verify access (harmless read):

```bash
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py get-me
```

## 4. Voice transcription — TinyASR (Muse)

Pick the language pack for your language from
<https://huggingface.co/TelegramMessenger/TinyASR/tree/main/models>
(e.g. `en-fa` for Persian+English, `en-ru-uk`, `fr-de`, `ar`, `tr-az`…),
then:

```bash
scripts/setup-tinyasr.sh en-fa
```

This builds the TinyASR Rust library, compiles the small CLI in `native/`,
and downloads the ~30 MB pack plus Silero VAD into
`~/workspace/models/tinyasr/`. Set `tinyasr_pack`, `tinyasr_languages` and
`default_language` in `config.json` to match. Needs `git`, `cargo`, a C
compiler, `curl` and `ffmpeg`.

## 5. Persian voice replies — Piper (optional, Muse)

```bash
scripts/setup-piper-fa.sh
```

Installs Piper into a venv and downloads the `fa_IR-amir-medium` voice
(~61 MB). Voice replies are sent only when you explicitly ask for one.

## 6. Hook + poller (Muse)

1. Create a hook `telegram-chat-queue`, polling every **5 seconds**, with
   the script in `hooks/telegram-chat-queue.sh` and the worker prompt in
   `hooks/worker-prompt.md` (placeholders filled in). Dry-run it, then
   enable it.
2. Start the poller as a background process:

   ```bash
   python3 ~/workspace/custom-connectors/custom.telegram/bin/poller.py
   ```

   Exactly one poller per bot token — if you had an older bridge, stop it
   first. After a VM restart, start the poller again (the hook also
   restarts it when the heartbeat goes stale).

## 7. Test

- `/ping` → answers in well under a second, no model involved.
- `/panel` → tap the buttons; the same message updates in place.
- Send an ordinary message → staged "Thinking…" becomes the answer.
- Send a photo → your Muse sees it.
- Send a voice note → transcribed locally with TinyASR, answered in text.
- Ask "ویس بده" / "voice reply" → Persian voice reply via Piper.
- Message the bot from another account → silence. That's the allowlist.
