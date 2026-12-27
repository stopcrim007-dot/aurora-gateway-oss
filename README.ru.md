[English](README.md) | **Русский**

![AURORA GATEWAY](docs/assets/banner.svg)

# Aurora Gateway

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)
![Tests](https://img.shields.io/badge/tests-122_passing-brightgreen.svg)
[![Telegram: @aurora_devbot](https://img.shields.io/badge/Telegram-@aurora__devbot-2CA5E0)](https://t.me/aurora_devbot)

Open-source Telegram gateway-бот: приём заявок на разработку (B2B-intake),
админ-панель с карточками заявок и живым диалогом, витрина телеметрии
GPU-ноды в реальном времени. Шаблон для собственного сервис-бота:
failover-egress, приём входящих файлов с квотами, локализация RU/EN,
strict-типизация и полный тестовый набор.

**Стек:** Python 3.12 · aiogram 3 · aiohttp · aiosqlite (WAL) ·
pydantic v2 + pydantic-settings · structlog.

## Возможности

### Пользователям

- **Captcha-гейт** — одноразовое подтверждение «я не робот» перед первым
  сообщением; команды и кнопки проходят без него.
- **Главное меню:** заявка (главный CTA), «Услуги и цены», «Мои заявки»,
  «Кейсы и R&D-стенд» (статус GPU-ноды, стек, витрина подключённого
  проекта, GitHub), команды, смена языка.
- **Язык RU/EN** — определяется по клиенту Telegram при первом входе,
  переключается кнопкой и сохраняется в БД.
- **Статус GPU-ноды:** ONLINE при свежем heartbeat (температуры, память,
  модель, скорость генерации, контекст, uptime) или SLEEP MODE с
  последним зафиксированным снапшотом, если нода молчит дольше
  `HEARTBEAT_TTL`.
- **Заявка:** B2B-категории (telegram-бот для бизнеса, перенос и
  модернизация ботов, парсинг и сбор данных, ИИ-ассистент и другое);
  форма «Баг / отзыв» на экране витрины проекта тоже создаёт заявку
  (категория `project`). Дневной лимит заявок (по умолчанию 5, сброс в
  00:00 MSK). Номер заявки пользователю не показывается.
- **«Мои заявки»** — список своих заявок со статусами (🆕 новая / 🔧 в
  работе / ⏳ ожидает решения / ❌ отклонена) и карточка любой из них;
  чужие заявки недоступны (ownership-проверка).
- **Анти-спам:** rate-limit ~20 событий/мин на чат — учитываются и
  сообщения, и нажатия кнопок.
- **Входящие файлы:** документы, фото, видео, видеосообщения, голосовые,
  аудио, анимации. Кап 5 МБ на файл, квота 20 МБ/сутки на пользователя
  (границы дня — МСК), хранение 7 дней. При отказе предлагается отправить
  файл на почту (адрес задаётся в `.env`).
- **Диалог с админом:** ответ на карточку заявки или живая переписка
  через кнопку «Диалог с автором».

### Администратору

- **«🛠 Админ-панель»** — кнопка первой строкой главного меню, видна
  только в админ-чате; открывает список заявок.
- Карточка каждой заявки приходит в админ-чат: категория, автор, язык,
  текст.
- **Ответ на карточку** — сообщение уходит автору заявки.
- **«Диалог с автором»** — живая двухсторонняя переписка (одновременно
  один активный диалог); закрывается командой `/dialog_stop`.
- **Статусы заявки** кнопками: 🔧 В работе / ⏳ Ожидает решения /
  ❌ Отклонить.
- **«🗑 Удалить заявку»** (на карточке и в просмотре) — двухшаговое
  подтверждение («✅ Да, удалить» / «❌ Отмена»); удаление необратимо,
  закрывает активный диалог с автором и освобождает его дневной лимит
  заявок.
- **«Все заявки»** (кнопка на карточке) и команда `/tickets` — список
  последних 20 заявок; тап открывает просмотр заявки.
- **`/id`** (доступна всем) — показать собственный chat id и статус
  («админ-чат» / «не админ-чат»): самодиагностика, если кнопка админки
  не появилась или `ADMIN_CHAT_ID` указан неверно.
- Все админ-коллбэки и команды доступны только из админ-чата
  (`ADMIN_CHAT_ID`).

### Нода-телеметрия (GPU)

- `scripts/node_heartbeat.py` — отправитель телеметрии: systemd
  user-таймер раз в 60 секунд собирает показания GPU (`rocm-smi` через
  ROCm-контейнер), локальный inference-сервер `/health` и uptime ноды,
  затем делает `POST /heartbeat` с заголовком `X-Node-Token`.
- Токен ноды читается из отдельного env-файла с правами 600 и никогда не
  логируется; адрес приёмника и прочие параметры — через переменные
  окружения (`AURORA_HEARTBEAT_URL`, `AURORA_NODE_ID`,
  `AURORA_STRATA_URL` и др.).
- `POST /notify` — push-уведомление (уровни `info` / `warn` /
  `critical`); при сбое доставки Telegram API эндпоинт возвращает 503 с
  машиночитаемой причиной, чтобы failover-контроллер мог повторить
  отправку.

## Архитектура

Ядро работает как **один процесс asyncio**: Telegram long-polling и
локальный HTTP API живут в одном event loop.

```
            api.telegram.org
            ▲                 │
            │ long-polling    │ updates
            │ (или PROXY_URL) ▼
┌───────────┴──────────────────────────────────┐
│ сервер · systemd-сервис aurora.service       │
│ (отдельный пользователь, sandbox-hardening)  │
│  ┌────────────────────────────────────────┐  │
│  │ processes: asyncio — один event loop   │  │
│  │  • aiogram Dispatcher (handlers/admin) │  │
│  │  • aiohttp web: 127.0.0.1:8085         │  │
│  │      POST /heartbeat · POST /notify    │  │
│  │      GET  /health                      │  │
│  │  • retention-loop (чистка старых       │  │
│  │    входящих файлов раз в 24 ч)         │  │
│  │  • SQLite (WAL): data/aurora.db        │  │
│  └────────────────────────────────────────┘  │
└───────────▲──────────────────────────────────┘
            │ POST /heartbeat (X-Node-Token)
            │ доступ к 8085 — через SSH-туннель
┌───────────┴──────────────────┐
│ GPU-нода (опционально)       │
│ scripts/node_heartbeat.py    │
│ (systemd user-timer, 60 c)   │
└──────────────────────────────┘
```

- HTTP API привязан строго к `127.0.0.1:8085`, наружу порт не
  открывается.
- Прод — **нативный systemd-сервис** `aurora.service` (не Docker):
  `Restart=always`, `RestartSec=5`, sandbox-hardening. `Dockerfile` в
  репозитории — артефакт паритета окружений (dev ↔ prod), а не способ
  запуска.
- Если polling-таск падает сам, процесс корректно завершается и systemd
  поднимает его заново — HTTP-сервер не остаётся «живым» при мёртвом
  приёме Telegram.
- Логи — JSON-строки в stdout (journald); уровень через `LOG_LEVEL`.

**Данные** — SQLite (aiosqlite, WAL), таблицы (`src/aurora_gateway/db.py`):
`users` (язык, captcha-верификация), `tickets` (заявки со статусами
`new` / `in_progress` / `waiting` / `rejected`), `admin_map` (ответы
админа → авторы), `node_state` (последний heartbeat), `incoming_files`
(квота и retention входящих файлов), `admin_dialog` (единственный
активный диалог админ↔пользователь).

## Структура репозитория

```
aurora-gateway-oss/
├── pyproject.toml             # метаданные, зависимости, ruff/mypy/pytest
├── Dockerfile                 # паритет окружений (прод — нативный systemd)
├── .env.example               # шаблон .env (без реальных значений)
├── LICENSE                    # лицензия MIT
├── README.ru.md               # английская документация
├── deploy/
│   └── aurora.service         # systemd-юнит: sandbox-hardening, Restart=always
├── scripts/
│   └── node_heartbeat.py      # отправитель телеметрии GPU-ноды (таймер 60 c)
├── src/aurora_gateway/
│   ├── main.py                # entrypoint: polling + HTTP API в одном loop
│   ├── config.py              # Settings (pydantic-settings), строки спеков GPU
│   ├── db.py                  # SQLite (WAL): схема и доступ к данным
│   ├── models.py              # pydantic-контракты API (Heartbeat/Notify/Health)
│   ├── locales.py             # все пользовательские строки RU/EN
│   ├── logging_config.py      # structlog → JSON-строки в stdout
│   ├── downloader.py          # чанковый сброс файлов с жёстким капом и ретраями
│   ├── incoming_files.py      # лимиты файлов: кап, квота, whitelist, retention
│   ├── bot/
│   │   ├── handlers.py        # экраны пользователя: captcha, меню, заявки, статус
│   │   ├── admin.py           # админка: карточки, статусы, список, диалог
│   │   ├── keyboards.py       # inline-клавиатуры и константы callback-данных
│   │   └── middleware.py      # rate-limit, captcha, dialog-relay, file-guard
│   └── web/
│       └── api.py             # loopback HTTP API: /heartbeat /notify /health
└── tests/                     # pytest-набор (см. раздел «Тесты»)
```

## Конфигурация

Все настройки задаются через `.env` (копия `.env.example`). Пустые
значения переменных трактуются как «не задано» и заменяются дефолтами
полей. Реальные значения в README не публикуются.

| Переменная          | Назначение                                              | Пример / дефолт                         |
|---------------------|---------------------------------------------------------|-----------------------------------------|
| `BOT_TOKEN`         | токен бота от BotFather                                 | обязателен, без него сервис не стартует |
| `ADMIN_CHAT_ID`     | chat id владельца (админ-чат для карточек заявок)       | `0` = не задан; проверить в боте: `/id` |
| `NODE_TOKEN`        | общий секрет ноды (`X-Node-Token` для /heartbeat, /notify) | генерировать: `openssl rand -hex 32` |
| `PORT`              | порт HTTP API (только loopback)                         | `8085`                                  |
| `HEARTBEAT_TTL`     | порог свежести heartbeat, сек (ONLINE vs SLEEP MODE)    | `120`                                   |
| `DB_PATH`           | путь к SQLite                                           | `data/aurora.db`                        |
| `SUPPORT_EMAIL`     | почта-фолбэк при отказе приёма файла                    | задаётся в `.env`                       |
| `PROXY_URL`         | egress-прокси для трафика Telegram API (опционально)    | `http://host:port` или `socks5://host:port` |
| `TG_API_MIRROR_BASE`| база зеркала Telegram Files API (используется при `PROXY_URL`) | `https://tg-api.example.com`   |

Дополнительно переопределяются через окружение: `RATE_LIMIT_PER_MIN`
(20), `TICKETS_PER_DAY` (5), `MAX_INCOMING_BYTES` (5 МБ),
`INCOMING_QUOTA_PER_DAY` (20 МБ), `INCOMING_RETENTION_DAYS` (7),
`LOG_LEVEL` (INFO).

## Локальный запуск (dev) и проверки

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env && chmod 600 .env   # заполнить реальными значениями
python -m aurora_gateway.main            # или консольный скрипт: aurora-gateway
```

Гейты качества (запускать перед каждым коммитом):

```bash
ruff check src tests scripts  # линт (line-length 100, правила E/F/I/UP/B/ASYNC)
mypy src                      # strict-типизация
pytest                        # тестовый набор
```

## Деплой на сервер

Перед любыми правками — бэкап `.env` и юнит-файлов:

```bash
cp /opt/aurora/.env /opt/aurora/.env.bak-$(date +%F)
cp /etc/systemd/system/aurora.service /etc/systemd/system/aurora.service.bak-$(date +%F)
```

Procedure:

1. Синхронизировать код на сервер (секреты, рантайм-данные и локальные
   артефакты — venv, git-историю, кеши — перезаписывать нельзя):

   ```bash
   rsync -az \
     --exclude .env --exclude data/ \
     --exclude .venv/ --exclude .git/ --exclude build/ \
     --exclude __pycache__/ --exclude '*.egg-info/' \
     --exclude .pytest_cache/ --exclude .mypy_cache/ --exclude .ruff_cache/ \
     ./ <host>:/opt/aurora/
   ```

2. Выставить пользователя сервиса:

   ```bash
   ssh <host> 'chown -R aurora:aurora /opt/aurora'
   ```

3. Переустановить пакет в venv сервиса:

   ```bash
   ssh <host> 'cd /opt/aurora && .venv/bin/pip install . --no-deps'
   ```

4. Перезапустить сервис и проверить старт:

   ```bash
   ssh <host> 'systemctl restart aurora.service && journalctl -u aurora.service -n 20'
   # в логах должно появиться: http_listening и aurora_started
   ```

> ⚠️ Пакет устанавливается **не**-editable: без шага 3 сервис продолжит
> запускать старый установленный код, а не свежесинхронизированный.
> Шаги 3–4 не объединять в одну ssh-команду с общим таймаутом: если pip
> зависнет, рестарт не выполнится, а синхронизация уже пройдёт — сервис
> останется на старом коде.

## Работа с блокировками Telegram

На некоторых хостингах DNS-резольверы отравлены: `api.telegram.org`
резолвится в мёртвый IP, из-за чего long-polling не стартует или висит
на таймаутах. Рабочий приём на уровне хоста — зафиксировать актуальный
рабочий IP `api.telegram.org` в `/etc/hosts` сервера. Адрес берётся из
проверенных источников и обновляется по мере смены IP; в коде и `.env`
конкретных IP нет и быть не должно.

Резервный контур — `PROXY_URL` в `.env` (`http://host:port` или
`socks5://host:port`). При заданном `PROXY_URL` сессия бота строится
через `ProxyConnector` (зависимость `aiohttp-socks`), и весь трафик
Telegram API — polling, отправка сообщений, скачивание входящих файлов —
идёт через прокси-канал (failover-egress). Пустое значение `PROXY_URL=`
эквивалентно «не задано»: используется прямое соединение.

Дополнительная устойчивость на уровне кода: `/notify` при ошибке Telegram
API возвращает 503 с машиночитаемой причиной (`telegram_api_error`,
`admin_blocked_bot`, `delivery_failed`), чтобы внешний failover-контроллер
повторил отправку; падение polling-таска роняет процесс, и systemd
(`Restart=always`) поднимает сервис заново.

## Безопасность

- Секреты (`BOT_TOKEN`, `ADMIN_CHAT_ID`, `NODE_TOKEN`) живут только в
  `.env` с правами 600; `.env` в `.gitignore` и исключается из
  rsync-деплоя.
- HTTP API слушает только `127.0.0.1` — порт 8085 наружу не публикуется;
  доступ ноды к эндпоинтам идёт через SSH-туннель.
- `POST /heartbeat` и `POST /notify` аутентифицируются заголовком
  `X-Node-Token`; сравнение — constant-time (`hmac.compare_digest`). Без
  настроенного `NODE_TOKEN` эндпоинты отвечают 503.
- Ownership-проверки в хендлерах: «Мои заявки» отдают только заявки
  вызывающего; все админ-коллбэки и команды проверяют, что событие
  пришло из админ-чата.
- Входящие файлы: whitelist типов, кап на файл и суточная квота
  проверяются до скачивания (по метаданным) и повторно на стриме (если
  заявленный размер соврал); retention-цикл удаляет файлы старше
  заданного срока.
- systemd-юнит с sandbox-hardening: `NoNewPrivileges`,
  `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, запись только в
  каталог данных сервиса, `MemoryMax=160M`.
- Токен ноды хранится в отдельном env-файле (mode 600) и в логи не
  попадает.

## Тесты

Запуск: `pytest` (testpaths — `tests/`; в репозитории 122 теста, все
зелёные вместе с `ruff check` и `mypy src`).

| Файл                         | Что покрыто                                                       |
|------------------------------|-------------------------------------------------------------------|
| `test_smoke.py`              | паритет RU/EN локалей, pydantic-модели, рендерер статуса GPU, слой БД |
| `test_navigation.py`         | кнопка «Назад» на всех под-экранах; Back сбрасывает FSM           |
| `test_admin_panel.py`        | кнопка «Админ-панель» в меню (только админ), паритет callback'ов, `/id` |
| `test_admin_tickets.py`      | список/просмотр заявок, `/tickets`, admin-guards, идемпотентный edit |
| `test_admin_dialog.py`       | жизненный цикл диалога админ↔пользователь, relay-мидлвара         |
| `test_ticket_daily_limit.py` | дневной лимит заявок по границам суток MSK                        |
| `test_incoming_files.py`     | кап, квота, whitelist типов входящих файлов                       |
| `test_config.py`             | пустые значения env падают в дефолты                              |
| `test_proxy_notify.py`       | wiring `PROXY_URL` в сессию бота, надёжность доставки `/notify`   |
| `test_reliability.py`        | JSON-логи structlog, детект краша polling-таска                   |

## License

MIT — see [LICENSE](LICENSE).
---

## Экосистема Aurora · Dev & R&D

Проект входит в единый стек инструментов для локального инференса LLM, телеметрии оборудования и отказоустойчивой инфраструктуры от [@stopcrim007-dot](https://github.com/stopcrim007-dot):

- **[VegaPulse](https://github.com/stopcrim007-dot/VegaPulse)** — кастомный C++20/HIP движок инференса для двух AMD `gfx906` (`TP=2`, `PP=2`, DFlash-2 на `45.19 tok/s`).
- **[strata-qwen4-gfx906-ubuntu26-guide](https://github.com/stopcrim007-dot/strata-qwen4-gfx906-ubuntu26-guide)** — официальный гайд в документации Strata Manager (PR #279) и бенчмарки `Qwen4-35B-A3B` на двух MI50 (контекст `131K–1M`).
- **[strata-gfx906-ubuntu26-guide](https://github.com/stopcrim007-dot/strata-gfx906-ubuntu26-guide)** — базовое руководство по запуску `Qwen3.8-Flash-Next` (`IQ3_XXS`, DFlash2) на `gfx906` и Ubuntu 26.04.
- **[pulsedash](https://github.com/stopcrim007-dot/pulsedash)** — операционный дашборд телеметрии (`TTFT`, загрузка HBM2, логи агентов) для локальных LLM-узлов.
- **[aurora-gateway-oss](https://github.com/stopcrim007-dot/aurora-gateway-oss)** — отказоустойчивый асинхронный Telegram-шлюз на Python с витриной GPU-телеметрии и админ-панелью.
- **[auto-vps-vpn](https://github.com/stopcrim007-dot/auto-vps-vpn)** — CLI-утилита развёртывания dual-stack шлюза (`VLESS+REALITY` + `Hysteria 2`) с резервированием через Cloudflare Tunnel.

**Живая телеметрия станции и запросы на R&D:** [@aurora_devbot](https://t.me/aurora_devbot) · `info@radarlot.ru`
