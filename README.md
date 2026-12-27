**English** | [Русский](README.ru.md)

![AURORA GATEWAY](docs/assets/banner.svg)

# Aurora Gateway

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)
![Tests](https://img.shields.io/badge/tests-122_passing-brightgreen.svg)
[![Telegram: @aurora_devbot](https://img.shields.io/badge/Telegram-@aurora__devbot-2CA5E0)](https://t.me/aurora_devbot)

Open-source Telegram gateway bot: development-request intake (B2B),
an admin panel with ticket cards and live dialog, and a real-time GPU
node telemetry showcase. A template for your own service bot:
failover-egress, incoming-file handling with quotas, RU/EN
localization, strict typing and a full test suite.

**Stack:** Python 3.12 · aiogram 3 · aiohttp · aiosqlite (WAL) ·
pydantic v2 + pydantic-settings · structlog.

Read this in Russian: [README.ru.md](README.ru.md)

## Features

### For users

- **Captcha gate** — a one-time "I'm not a robot" confirmation before
  the first message; commands and buttons pass without it.
- **Main menu:** submit a request (primary CTA), "Services & Pricing",
  "My Requests", "Cases & R&D Lab" (GPU node status, stack, connected
  project showcase, GitHub), commands, language switch.
- **RU/EN language** — detected from the Telegram client on first
  entry, switchable via button, persisted in the DB.
- **GPU node status:** ONLINE on a fresh heartbeat (temperatures,
  memory, model, generation speed, context, uptime) or SLEEP MODE with
  the last recorded snapshot when the node has been silent longer than
  `HEARTBEAT_TTL`.
- **Requests:** B2B categories (business Telegram bot, bot migration &
  modernization, parsing & data collection, AI assistant and other);
  the "Bug / feedback" form on the project showcase screen also creates
  a ticket (category `project`). Daily ticket limit (default 5, reset
  at 00:00 MSK). Ticket numbers are not shown to users.
- **"My Requests"** — list of your own tickets with statuses (🆕 new /
  🔧 in progress / ⏳ waiting / ❌ rejected) and a card for any of
  them; other users' tickets are inaccessible (ownership check).
- **Anti-spam:** rate limit of ~20 events/min per chat — both messages
  and button presses count.
- **Incoming files:** documents, photos, videos, video notes, voice
  messages, audio, animations. 5 MB cap per file, 20 MB/day quota per
  user (day boundaries — MSK), 7-day retention. On rejection the user
  is offered to send the file by email (address set in `.env`).
- **Dialog with admin:** reply to a ticket card or a live two-way
  conversation via the "Dialog with author" button.

### For administrators

- **"🛠 Admin panel"** — first-row button in the main menu, visible
  only in the admin chat; opens the ticket list.
- Every ticket card is delivered to the admin chat: category, author,
  language, text.
- **Reply to card** — the message goes to the ticket author.
- **"Dialog with author"** — live two-way conversation (one active
  dialog at a time); closed with the `/dialog_stop` command.
- **Ticket statuses** via buttons: 🔧 In progress / ⏳ Waiting /
  ❌ Reject.
- **"🗑 Delete ticket"** (on the card and in the view) — two-step
  confirmation ("✅ Yes, delete" / "❌ Cancel"); deletion is
  irreversible, closes the active dialog with the author and frees the
  user's daily ticket limit.
- **"All tickets"** (button on the card) and the `/tickets` command —
  list of the latest 20 tickets; tap opens the ticket view.
- **`/id`** (available to everyone) — show your own chat id and status
  ("admin chat" / "not admin chat"): self-diagnosis when the admin
  button is missing or `ADMIN_CHAT_ID` is set incorrectly.
- All admin callbacks and commands are only available from the admin
  chat (`ADMIN_CHAT_ID`).

### Telemetry node (GPU)

- `scripts/node_heartbeat.py` — telemetry sender: a systemd user timer
  collects GPU readings every 60 seconds (`rocm-smi` via a ROCm
  container), the local inference server `/health` and node uptime,
  then makes `POST /heartbeat` with the `X-Node-Token` header.
- The node token is read from a separate env file with 600 permissions
  and never logged; the receiver address and other parameters come from
  environment variables (`AURORA_HEARTBEAT_URL`, `AURORA_NODE_ID`,
  `AURORA_STRATA_URL`, etc.).
- `POST /notify` — push notification (levels `info` / `warn` /
  `critical`); when Telegram API delivery fails, the endpoint returns
  503 with a machine-readable reason so a failover controller can retry.

## Architecture

The core runs as a **single asyncio process**: Telegram long-polling
and the local HTTP API live in one event loop.

```
            api.telegram.org
            ▲                 │
            │ long-polling    │ updates
            │ (or PROXY_URL) ▼
┌───────────┴──────────────────────────────────┐
│ server · systemd unit aurora.service         │
│ (dedicated user, sandbox-hardening)          │
│  ┌────────────────────────────────────────┐  │
│  │ processes: asyncio — one event loop    │  │
│  │  • aiogram Dispatcher (handlers/admin) │  │
│  │  • aiohttp web: 127.0.0.1:8085         │  │
│  │      POST /heartbeat · POST /notify    │  │
│  │      GET  /health                      │  │
│  │  • retention-loop (cleanup of old      │  │
│  │    incoming files every 24 h)          │  │
│  │  • SQLite (WAL): data/aurora.db        │  │
│  └────────────────────────────────────────┘  │
└───────────▲──────────────────────────────────┘
            │ POST /heartbeat (X-Node-Token)
            │ access to 8085 via SSH tunnel
┌───────────┴──────────────────┐
│ GPU node (optional)          │
│ scripts/node_heartbeat.py    │
│ (systemd user-timer, 60 s)   │
└──────────────────────────────┘
```

- The HTTP API binds strictly to `127.0.0.1:8085`; the port is never
  exposed.
- Production runs as a **native systemd service** `aurora.service`
  (not Docker): `Restart=always`, `RestartSec=5`, sandbox-hardening.
  The `Dockerfile` in the repository is a dev↔prod parity artifact,
  not the launch method.
- If the polling task dies on its own, the process exits cleanly and
  systemd restarts it — the HTTP server never stays "alive" with a
  dead Telegram intake.
- Logs are JSON lines to stdout (journald); level via `LOG_LEVEL`.

**Data** — SQLite (aiosqlite, WAL), tables (`src/aurora_gateway/db.py`):
`users` (language, captcha verification), `tickets` (tickets with
statuses `new` / `in_progress` / `waiting` / `rejected`), `admin_map`
(admin replies → authors), `node_state` (latest heartbeat),
`incoming_files` (quota and retention of incoming files),
`admin_dialog` (the single active admin↔user dialog).

## Repository structure

```
aurora-gateway-oss/
├── pyproject.toml             # metadata, deps, ruff/mypy/pytest config
├── Dockerfile                 # env parity (prod — native systemd)
├── .env.example               # .env template (no real values)
├── LICENSE                    # MIT license
├── README.md                  # русская документация
├── deploy/
│   └── aurora.service         # systemd unit: sandbox-hardening, Restart=always
├── scripts/
│   └── node_heartbeat.py      # GPU-node telemetry sender (60 s timer)
├── src/aurora_gateway/
│   ├── main.py                # entrypoint: polling + HTTP API in one loop
│   ├── config.py              # Settings (pydantic-settings), GPU spec strings
│   ├── db.py                  # SQLite (WAL): schema and data access
│   ├── models.py              # pydantic API contracts (Heartbeat/Notify/Health)
│   ├── locales.py             # all user-facing strings, RU/EN
│   ├── logging_config.py      # structlog → JSON lines to stdout
│   ├── downloader.py          # chunked file download with hard cap and retries
│   ├── incoming_files.py      # file limits: cap, quota, whitelist, retention
│   ├── bot/
│   │   ├── handlers.py        # user screens: captcha, menu, tickets, status
│   │   ├── admin.py           # admin: cards, statuses, list, dialog
│   │   ├── keyboards.py       # inline keyboards and callback-data constants
│   │   └── middleware.py      # rate-limit, captcha, dialog-relay, file-guard
│   └── web/
│       └── api.py             # loopback HTTP API: /heartbeat /notify /health
└── tests/                     # pytest suite (see "Tests" below)
```

## Configuration

All settings are provided via `.env` (copy `.env.example`). Empty
variable values are treated as "not set" and replaced by field
defaults. Real values are never published in the README.

| Variable           | Purpose                                              | Example / default                        |
|--------------------|------------------------------------------------------|------------------------------------------|
| `BOT_TOKEN`        | bot token from BotFather                             | required; the service won't start without it |
| `ADMIN_CHAT_ID`    | owner chat id (admin chat for ticket cards)          | `0` = not set; check in the bot: `/id`   |
| `NODE_TOKEN`       | shared node secret (`X-Node-Token` for /heartbeat, /notify) | generate: `openssl rand -hex 32` |
| `PORT`             | HTTP API port (loopback only)                        | `8085`                                   |
| `HEARTBEAT_TTL`    | heartbeat freshness threshold, sec (ONLINE vs SLEEP) | `120`                                    |
| `DB_PATH`          | path to SQLite                                       | `data/aurora.db`                         |
| `SUPPORT_EMAIL`    | fallback email when file intake is rejected          | set in `.env`                            |
| `PROXY_URL`        | egress proxy for Telegram API traffic (optional)     | `http://host:port` or `socks5://host:port` |
| `TG_API_MIRROR_BASE` | Telegram Files API mirror base (used with `PROXY_URL`) | `https://tg-api.example.com`        |

Additionally overridable via environment: `RATE_LIMIT_PER_MIN` (20),
`TICKETS_PER_DAY` (5), `MAX_INCOMING_BYTES` (5 MB),
`INCOMING_QUOTA_PER_DAY` (20 MB), `INCOMING_RETENTION_DAYS` (7),
`LOG_LEVEL` (INFO).

## Local run (dev) and checks

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env && chmod 600 .env   # fill in real values
python -m aurora_gateway.main            # or console script: aurora-gateway
```

Quality gates (run before every commit):

```bash
ruff check src tests scripts  # lint (line-length 100, rules E/F/I/UP/B/ASYNC)
mypy src                      # strict typing
pytest                        # test suite
```

## Deploying to a server

Back up `.env` and unit files before any changes:

```bash
cp /opt/aurora/.env /opt/aurora/.env.bak-$(date +%F)
cp /etc/systemd/system/aurora.service /etc/systemd/system/aurora.service.bak-$(date +%F)
```

Procedure:

1. Sync the code to the server (secrets, runtime data and local
   artifacts — venv, git history, caches — must not be overwritten):

   ```bash
   rsync -az \
     --exclude .env --exclude data/ \
     --exclude .venv/ --exclude .git/ --exclude build/ \
     --exclude __pycache__/ --exclude '*.egg-info/' \
     --exclude .pytest_cache/ --exclude .mypy_cache/ --exclude .ruff_cache/ \
     ./ <host>:/opt/aurora/
   ```

2. Set the service user ownership:

   ```bash
   ssh <host> 'chown -R aurora:aurora /opt/aurora'
   ```

3. Reinstall the package into the service venv:

   ```bash
   ssh <host> 'cd /opt/aurora && .venv/bin/pip install . --no-deps'
   ```

4. Restart the service and verify startup:

   ```bash
   ssh <host> 'systemctl restart aurora.service && journalctl -u aurora.service -n 20'
   # the logs should show: http_listening and aurora_started
   ```

> ⚠️ The package is installed **non**-editable: without step 3 the
> service keeps running the old installed code instead of the freshly
> synced one. Do not combine steps 3–4 into a single ssh command with a
> shared timeout: if pip hangs, the restart never runs while the sync
> already happened — the service stays on the old code.

## Working around Telegram blocks

On some hosting providers the DNS resolvers are poisoned:
`api.telegram.org` resolves to a dead IP, so long-polling never starts
or hangs on timeouts. A working host-level trick is to pin the current
working `api.telegram.org` IP in the server's `/etc/hosts`. The address
comes from verified sources and is updated as IPs change; concrete IPs
must never live in code or `.env`.

The fallback channel is `PROXY_URL` in `.env` (`http://host:port` or
`socks5://host:port`). With `PROXY_URL` set, the bot session is built
through `ProxyConnector` (the `aiohttp-socks` dependency), and all
Telegram API traffic — polling, message sending, incoming-file
downloads — goes through the proxy channel (failover-egress). An empty
`PROXY_URL=` is equivalent to "not set": a direct connection is used.

Extra code-level resilience: `/notify` returns 503 with a
machine-readable reason (`telegram_api_error`, `admin_blocked_bot`,
`delivery_failed`) on Telegram API errors so an external failover
controller can retry delivery; a dead polling task crashes the process,
and systemd (`Restart=always`) brings the service back up.

## Security

- Secrets (`BOT_TOKEN`, `ADMIN_CHAT_ID`, `NODE_TOKEN`) live only in
  `.env` with 600 permissions; `.env` is gitignored and excluded from
  the rsync deploy.
- The HTTP API listens on `127.0.0.1` only — port 8085 is never
  published; node access to the endpoints goes through an SSH tunnel.
- `POST /heartbeat` and `POST /notify` are authenticated with the
  `X-Node-Token` header; comparison is constant-time
  (`hmac.compare_digest`). Without `NODE_TOKEN` configured, the
  endpoints answer 503.
- Ownership checks in handlers: "My Requests" only returns the
  caller's tickets; all admin callbacks and commands verify the event
  came from the admin chat.
- Incoming files: type whitelist, per-file cap and daily quota are
  checked before download (from metadata) and re-checked on the stream
  (if the declared size lied); the retention loop deletes files older
  than the configured age.
- systemd unit with sandbox-hardening: `NoNewPrivileges`,
  `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, writes only to
  the service data directory, `MemoryMax=160M`.
- The node token is stored in a separate env file (mode 600) and never
  reaches the logs.

## Tests

Run: `pytest` (testpaths — `tests/`; the repository holds 122 tests,
all green together with `ruff check` and `mypy src`).

| File                         | What it covers                                                      |
|------------------------------|----------------------------------------------------------------------|
| `test_smoke.py`              | RU/EN locale parity, pydantic models, GPU status renderer, DB layer |
| `test_navigation.py`         | "Back" button on every sub-screen; Back resets FSM                  |
| `test_admin_panel.py`        | "Admin panel" button in menu (admin only), callback parity, `/id`   |
| `test_admin_tickets.py`      | ticket list/view, `/tickets`, admin guards, idempotent edit         |
| `test_admin_dialog.py`       | admin↔user dialog lifecycle, relay middleware                       |
| `test_ticket_daily_limit.py` | daily ticket limit across MSK day boundaries                         |
| `test_incoming_files.py`     | cap, quota, type whitelist for incoming files                       |
| `test_config.py`             | empty env values fall back to defaults                              |
| `test_proxy_notify.py`       | `PROXY_URL` wiring into the bot session, `/notify` delivery reliability |
| `test_reliability.py`        | structlog JSON logs, polling-task crash detection                   |

## License

MIT — see [LICENSE](LICENSE).
---

## Aurora · Dev & R&D Ecosystem

Part of an integrated open-source stack for local LLM inference, hardware telemetry, and resilient self-hosted infrastructure by [@stopcrim007-dot](https://github.com/stopcrim007-dot):

- **[VegaPulse](https://github.com/stopcrim007-dot/VegaPulse)** — Custom C++20/HIP inference engine for dual AMD `gfx906` (`TP=2`, `PP=2`, DFlash-2 @ `45.19 tok/s`).
- **[strata-qwen4-gfx906-ubuntu26-guide](https://github.com/stopcrim007-dot/strata-qwen4-gfx906-ubuntu26-guide)** — Official Strata Manager runbook (PR #279) & benchmarks for `Qwen4-35B-A3B` on dual MI50 (`131K–1M` context).
- **[strata-gfx906-ubuntu26-guide](https://github.com/stopcrim007-dot/strata-gfx906-ubuntu26-guide)** — Baseline runbook for `Qwen3.8-Flash-Next` (`IQ3_XXS`, DFlash2) on `gfx906` + Ubuntu 26.04.
- **[pulsedash](https://github.com/stopcrim007-dot/pulsedash)** — Real-time operational telemetry dashboard (`TTFT`, HBM2 load, active agent logs) for local LLM nodes.
- **[aurora-gateway-oss](https://github.com/stopcrim007-dot/aurora-gateway-oss)** — Hardened async Python Telegram gateway with live GPU heartbeat showcase and failover egress.
- **[auto-vps-vpn](https://github.com/stopcrim007-dot/auto-vps-vpn)** — One-command dual-stack `VLESS+REALITY` + `Hysteria 2` deployment CLI with Cloudflare Tunnel failover.

**Live Station Telemetry & R&D Inquiries:** [@aurora_devbot](https://t.me/aurora_devbot) · `info@radarlot.ru`
