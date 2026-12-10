"""RU/EN localisation. All user-facing strings live here.

NOTE: the bot sends messages with ParseMode.HTML, so markup uses <b>/<i>/&amp;
and never markdown asterisks. Placeholders are named-only ({model}), because
t() relies on str.format.
"""
from __future__ import annotations

from typing import Any

# Language codes that map to Russian (per spec: ru/be/kk/uk -> RU).
_RU_CODES = {"ru", "be", "kk", "uk"}
DEFAULT_LANG = "ru"

LOCALES: dict[str, dict[str, str]] = {
    "ru": {
        # -- welcome (UX spec §2) ------------------------------------------
        "welcome": (
            "👋 <b>Добро пожаловать! Разработка надёжных Telegram-ботов под ключ.</b>\n\n"
            "Помогаю бизнесу автоматизировать приём заявок, поддержку клиентов "
            "и сбор данных в Telegram.\n\n"
            "<b>Почему клиенты выбирают мои решения:</b>\n"
            "✅ <b>Соблюдение 152-ФЗ:</b> базы данных и логика работают строго "
            "на российских серверах, при этом бот стабильно держит связь с "
            "Telegram 24/7.\n"
            "✅ <b>Порядок в заявках:</b> ваши менеджеры отвечают клиентам "
            "прямо из бота, меняют статусы и видят историю в привычных "
            "таблицах.\n"
            "✅ <b>Официально:</b> договор, счёт и закрывающие документы "
            "по ЭДО.\n\n"
            "👇 Выберите нужное действие в меню ниже:"
        ),
        "captcha_prompt": "Подтвердите, что вы не робот:",
        "captcha_button": "✅ Я не робот",
        "captcha_done": "Спасибо! Доступ открыт.",
        "need_captcha": "Для начала подтвердите, что вы не робот (кнопка ниже или /start).",
        "menu": "Меню:",
        "btn_status": "📊 Статус GPU-ноды",
        "btn_ticket": "🛠 Оставить заявку",
        "btn_cases": "📁 Кейсы и стек",
        "btn_project": "📡 Project Alpha",
        "btn_lang": "🌐 Сменить язык",
        "back": "⬅️ Назад",
        # -- B2B v2 navigation & business categories -----
        "btn_new_ticket": "📝 Оставить заявку",
        "btn_services": "💼 Услуги и цены",
        "btn_my_tickets": "📋 Мои заявки",
        "btn_rnd_lab": "⚙️ Кейсы и R&D-стенд",
        "btn_commands": "ℹ️ Команды",
        "btn_gpu_status": "🖥 Статус GPU-ноды",
        "btn_github": "🐙 GitHub (Open Source)",
        "btn_back_main": "⬅️ В главное меню",
        "rnd_hub_text": (
            "⚙️ <b>Инженерная лаборатория и открытые проекты</b>\n\n"
            "Здесь — живая телеметрия домашней GPU-станции (локальный "
            "инференс LLM на AMD ROCm), открытые репозитории и пет-проекты.\n\n"
            "Выберите раздел:"
        ),
        "services_text": (
            "<b>Услуги и цены</b>\n\n"
            "Разрабатываю Telegram-ботов и системы автоматизации под ключ:\n"
            "• Приём заявок, мини-CRM и диалоги с клиентами\n"
            "• Парсинг, мониторинг и сбор данных\n"
            "• Локальные ИИ-ассистенты и интеграции LLM\n\n"
            "Стоимость — под задачу, после короткого обсуждения. Договор, "
            "счёт и закрывающие документы — официально. Оставьте заявку — "
            "отвечу в течение суток."
        ),
        "cat_bot": "🤖 Telegram-бот для бизнеса",
        "cat_migrate": "🔄 Перенос бота в РФ (152-ФЗ)",
        "cat_parsing": "📊 Парсинг и сбор данных",
        "cat_ai_other": "🧠 ИИ-ассистент / Другое",
        "cat_bot_intro": (
            "<b>Telegram-бот для бизнеса под ключ</b>\n\n"
            "Приём заявок, мини-CRM, уведомления, Mini Apps и интеграции. "
            "Боты работают на российских серверах (152-ФЗ) и стабильно "
            "держат связь с Telegram 24/7."
        ),
        "cat_bot_prompt": (
            "Опишите задачу: что должен делать бот, для какого бизнеса и "
            "в какие сроки:"
        ),
        "cat_migrate_intro": (
            "<b>Перенос бота в РФ и 152-ФЗ</b>\n\n"
            "Миграция хранения данных на российские серверы, защита "
            "персональных данных и hardening при сохранении стабильного "
            "доступа к Telegram."
        ),
        "cat_migrate_prompt": (
            "Опишите текущего бота, где сейчас хранятся данные и что нужно "
            "перенести:"
        ),
        "cat_parsing_intro": (
            "<b>Парсинг и сбор данных</b>\n\n"
            "Сбор каталогов и объявлений с защитой от ботов, мониторинг цен "
            "и статусов, выгрузка в таблицы и интеграции по API."
        ),
        "cat_parsing_prompt": (
            "Укажите источник данных, нужный формат результата и периодичность:"
        ),
        "cat_ai_other_intro": (
            "<b>ИИ-ассистент или другая задача</b>\n\n"
            "Локальные LLM и RAG-ассистенты, автоматизация процессов и "
            "нестандартный R&amp;D — опишите задачу в свободной форме."
        ),
        "cat_ai_other_prompt": "Расскажите о задаче в свободной форме:",
        "ticket_created": (
            "✅ <b>Заявка #{ticket_id} принята!</b>\n\n"
            "Я уже получил уведомление и изучу детали. Обычно отвечаю в "
            "течение <b>30–60 минут</b> в рабочее время.\n\n"
            "Статус можно отслеживать в разделе <b>«📋 Мои заявки»</b>."
        ),
        "choose_category": "Выберите направление вашей задачи:",
        "cat_ai": "🧠 Локальный ИИ",
        "cat_net": "🌐 Сети и шлюзы",
        "cat_parse": "🔧 Парсинг и автоматизация",
        "cat_other": "📦 Другое",
        # -- category intro/prompt pairs (UX spec §4) -----------------------
        "cat_ai_intro": (
            "<b>Развёртывание и настройка локальных ИИ</b>\n\n"
            "Подбор железа и квантования, запуск моделей на AMD (ROCm / gfx906) "
            "и NVIDIA, RAG-пайплайны, настройка API-шлюзов и автономных агентов."
        ),
        "cat_ai_prompt": "Опишите задачу своими словами (цель, желаемая модель или железо, сроки):",
        "cat_parse_intro": (
            "<b>Парсинг данных и автоматизация процессов</b>\n\n"
            "Сбор сложных каталогов с защитой от ботов, мониторинг цен и "
            "объявлений, Telegram-боты, интеграции по API и фоновые воркеры."
        ),
        "cat_parse_prompt": "Укажите источник данных, нужный формат результата и периодичность:",
        "cat_net_intro": (
            "<b>Сетевая инфраструктура, туннели и серверы</b>\n\n"
            "Настройка Linux-серверов, защищённые туннели между облаком и "
            "локальными нодами, маршрутизация трафика, Docker/Podman и мониторинг."
        ),
        "cat_net_prompt": "Опишите текущую схему или задачу, которую нужно решить:",
        "cat_other_intro": (
            "<b>Нестандартная разработка и R&amp;D</b>\n\n"
            "Прототипирование, реверс-инжиниринг протоколов, отладка "
            "нестандартного железа и софта."
        ),
        "cat_other_prompt": "Расскажите о задаче в свободной форме:",
        "ticket_received": "Заявка принята. Отвечу в течение суток.",
        "ticket_need_text": "Пожалуйста, отправьте текстовое описание заявки.",
        "rate_limited": "Слишком часто. Подождите минуту.",
        "tickets_limit": "Достигнут дневной лимит заявок. Попробуйте позже.",
        # -- ticket statuses & «Мои заявки» ----------
        "st_new": "🆕 Новая",
        "st_in_progress": "🔧 В работе",
        "st_waiting": "⏳ Ожидает решения",
        "st_rejected": "❌ Отклонена",
        "my_tickets_title": "📋 <b>Мои заявки</b>",
        "my_tickets_empty": (
            "У вас пока нет заявок. Оставить заявку — кнопка «🛠 Заявка» в меню."
        ),
        "my_ticket_status": "Статус: {status}",
        # -- incoming files ------------------------------------------------
        "file_too_large": (
            "Файл слишком большой (максимум {max_mb} МБ). Если файл критически "
            "важен — отправьте его на почту: {support_email}"
        ),
        "quota_exceeded": (
            "Достигнут дневной лимит загрузки файлов ({quota_mb} МБ/сутки). "
            "Попробуйте завтра или отправьте файл на почту: {support_email}"
        ),
        "type_not_allowed": (
            "Этот тип файлов не поддерживается. Разрешены: документы, фото, "
            "видео, голосовые, аудио, анимации."
        ),
        "file_received": "Файл получен. Спасибо!",
        "file_download_failed": "⚠️ Не удалось скачать файл. Попробуйте ещё раз.",
        # -- GPU status card (UX spec §3) -----------------------------------
        "status_online": "🟢 <b>GPU NODE STATUS: ONLINE</b>",
        "status_updated": "<i>Обновлено: {when}</i>",
        "status_fresh_now": "только что",
        "status_fresh_min": "{n} мин назад",
        "status_hardware": "<b>Железо:</b> {spec}",
        "status_engine": "<b>Движок:</b> {engine}",
        "status_gpu_line": "GPU {idx}: {body}",
        "status_vram": "VRAM: {used} / {total} ГБ",
        "status_hbm_total": "<b>Итого HBM2:</b> {used} / {total} ГБ ({pct}%)",
        "status_model": "<b>Активная модель:</b> {model}",
        "status_speed_ctx": "<b>Контекст / Скорость:</b> {value}",
        "status_tok": "~{n} ток/с",
        "status_ctx_k": "{n}K",
        "status_uptime": "<b>Аптайм сессии:</b> {uptime}",
        "status_sleep": "💤 <b>GPU NODE STATUS: SLEEP MODE</b>",
        "status_last_activity": "<i>Последняя активность: {when}</i>",
        "msk_today": "сегодня в {time} (МСК)",
        "msk_date": "{date} в {time} (МСК)",
        "status_sleep_explain": (
            "Домашняя GPU-станция запускается эпизодически под задачи инференса, "
            "обучения и R&amp;D. Приёмная бота на VPS работает 24/7 — вы можете "
            "оставить заявку в любое время."
        ),
        "status_snapshot_header": "<b>Последний зафиксированный снапшот:</b>",
        "status_snapshot_config": "• <b>Конфигурация:</b> {config}",
        "status_snapshot_model": "• <b>Модель:</b> {model}",
        "status_snapshot_peak": "• <b>Пиковая скорость:</b> {speed}",
        "status_snapshot_ctx_suffix": "(контекст {ctx}K)",
        "status_snapshot_temps": "• <b>Температуры под нагрузкой:</b> {temps}",
        "status_tok_plain": "{n} ток/с",
        "status_no_data": "Данных о GPU-ноде ещё нет.",
        "tgbots_text": (
            "<b>Telegram-боты под ключ</b>\n\n"
            "Разрабатываю ботов для бизнеса и частных задач:\n"
            "• Приём заявок и диалоги с клиентами (этот бот — живой пример)\n"
            "• Уведомления и мониторинг: цены, статусы, логи\n"
            "• Mini Apps (TWA) и сценарии внутри Telegram\n"
            "• Интеграции: локальные и облачные LLM, парсинг, CRM\n\n"
            "Стек: Python (aiogram 3), SQLite/PostgreSQL, Docker, systemd на VPS, "
            "резервные копии и мониторинг.\n\n"
            "Обсудим задачу? Оставьте заявку — отвечу в течение суток."
        ),
        "dialog_opened": (
            "💬 Диалог с автором заявки #{ticket_id} открыт. Отправляйте "
            "сообщения в этот чат — они уйдут пользователю. "
            "Закрыть: /dialog_stop"
        ),
        "dialog_user_msg": (
            "💬 <b>Сообщение от пользователя</b> "
            "(id <code>{user_id}</code>):\n\n{text}"
        ),
        "dialog_closed": "Диалог закрыт.",
        # -- cases & stack (UX spec §4) --------------------------------------
        "cases_text": (
            "<b>Инженерный стек</b>\n\n"
            "• GitHub: <a href=\"https://github.com\">github.com</a>\n"
            "• Стек: Python, C++/HIP, Linux (Ubuntu), Docker/Distrobox, "
            "FastAPI, aiogram, ROCm."
        ),
        # -- Showcase project (UX spec §4) -----------------------------------
        "project_info": (
            "Project Alpha (Example Service) — шаблон витрины подключённого "
            "проекта: описание сервиса, его возможности и канал обратной "
            "связи.\n\n"
            "Если вы нашли баг, хотите предложить функцию или задать вопрос по "
            "работе сервиса — нажмите кнопку ниже, и сообщение уйдёт напрямую "
            "разработчику."
        ),
        "project_link": "Сайт: https://github.com",
        "btn_bugreport": "🐞 Сообщить о баге / отзыв",
        "bugreport_prompt": "Опишите баг или отзыв одним сообщением:",
        "lang_set": "Язык переключён: Русский",
        "admin_reply_prefix": "💬 Ответ от Aurora:",
        "help_text": "Я — приёмная Aurora · Dev & R&D.\n"
                     "/start — главное меню\n/status — состояние GPU-ноды\n"
                     "Заявки отвечаются в течение суток.",
    },
    "en": {
        # -- welcome (UX spec §2) ------------------------------------------
        "welcome": (
            "👋 <b>Welcome! Custom production-grade Telegram bots &amp; AI "
            "automation.</b>\n\n"
            "I help businesses automate lead generation, customer support, "
            "and data pipelines inside Telegram.\n\n"
            "<b>Why work with me:</b>\n"
            "✅ <b>24/7 Reliability:</b> zero-downtime deployment on "
            "self-hosted infrastructure with strict rate-limiting and "
            "automated backups.\n"
            "✅ <b>Built-in Mini-CRM:</b> manage ticket statuses, chat with "
            "clients directly via the bot, and sync data to spreadsheets.\n"
            "✅ <b>B2B Ready:</b> official contracts, invoicing, and clean "
            "documentation.\n\n"
            "👇 Choose an action from the menu below:"
        ),
        "captcha_prompt": "Confirm you are not a robot:",
        "captcha_button": "✅ I'm not a robot",
        "captcha_done": "Thanks! Access granted.",
        "need_captcha": "Please confirm you are not a robot first (button below or /start).",
        "menu": "Menu:",
        "btn_status": "📊 GPU node status",
        "btn_ticket": "🛠 Submit a request",
        "btn_cases": "📁 Cases & Stack",
        "btn_project": "📡 Project Alpha",
        "btn_lang": "🌐 Change language",
        "back": "⬅️ Back",
        # -- B2B v2 navigation & business categories -----
        "btn_new_ticket": "📝 Submit a Request",
        "btn_services": "💼 Services & Pricing",
        "btn_my_tickets": "📋 My Requests",
        "btn_rnd_lab": "⚙️ Cases & R&D Lab",
        "btn_commands": "ℹ️ Commands",
        "btn_gpu_status": "🖥 GPU Node Status",
        "btn_github": "🐙 GitHub (Open Source)",
        "btn_back_main": "⬅️ Back to Main Menu",
        "rnd_hub_text": (
            "⚙️ <b>Engineering Lab &amp; Open Source</b>\n\n"
            "Live telemetry from my local GPU inference rig (local LLM "
            "inference on AMD ROCm), open-source repositories and R&amp;D "
            "side projects.\n\n"
            "Select a section:"
        ),
        "services_text": (
            "<b>Services &amp; Pricing</b>\n\n"
            "I build Telegram bots and automation systems end to end:\n"
            "• Lead intake, mini-CRM and client dialogs\n"
            "• Scraping, monitoring and data collection\n"
            "• Local AI assistants and LLM integrations\n\n"
            "Pricing is per project, agreed after a short discussion. Formal "
            "contract, invoice and sign-off documents are provided. Leave a "
            "request — I'll reply within a day."
        ),
        "cat_bot": "🤖 Business Telegram Bot",
        "cat_migrate": "🔄 Bot Migration & 152-FZ Compliance",
        "cat_parsing": "📊 Web Scraping & Data Collection",
        "cat_ai_other": "🧠 AI Assistant / Other",
        "cat_bot_intro": (
            "<b>Business Telegram bot, end to end</b>\n\n"
            "Lead intake, mini-CRM, notifications, Mini Apps and integrations. "
            "Bots run on Russian servers (152-FZ) and keep a stable Telegram "
            "connection 24/7."
        ),
        "cat_bot_prompt": (
            "Describe the task: what should the bot do, for which business, "
            "and by when:"
        ),
        "cat_migrate_intro": (
            "<b>Bot migration to Russia &amp; 152-FZ</b>\n\n"
            "Moving data storage to Russian servers, personal-data protection "
            "and hardening while keeping stable Telegram access."
        ),
        "cat_migrate_prompt": (
            "Describe your current bot, where its data is stored and what "
            "must be migrated:"
        ),
        "cat_parsing_intro": (
            "<b>Web scraping &amp; data collection</b>\n\n"
            "Building catalogs and listings with anti-bot protection, price "
            "and status monitoring, export to spreadsheets and API "
            "integrations."
        ),
        "cat_parsing_prompt": (
            "Specify the data source, the desired output format and the "
            "frequency:"
        ),
        "cat_ai_other_intro": (
            "<b>AI assistant or another task</b>\n\n"
            "Local LLMs and RAG assistants, process automation and "
            "non-standard R&amp;D — describe your task in free form."
        ),
        "cat_ai_other_prompt": "Tell me about your task in free form:",
        "ticket_created": (
            "✅ <b>Request #{ticket_id} received!</b>\n\n"
            "I have received your details and will review them shortly. "
            "Typical response time is <b>30–60 minutes</b>.\n\n"
            "You can track progress under <b>«📋 My Requests»</b>."
        ),
        "choose_category": "Select your project category:",
        "cat_ai": "🧠 Local AI",
        "cat_net": "🌐 Networks & gateways",
        "cat_parse": "🔧 Parsing & automation",
        "cat_other": "📦 Other",
        # -- category intro/prompt pairs (UX spec §4) -----------------------
        "cat_ai_intro": (
            "<b>Local AI deployment &amp; tuning</b>\n\n"
            "Hardware selection and quantization, running models on AMD "
            "(ROCm / gfx906) and NVIDIA, RAG pipelines, API gateways and "
            "autonomous agents."
        ),
        "cat_ai_prompt": (
            "Describe your task in your own words (goal, desired model or "
            "hardware, deadlines):"
        ),
        "cat_parse_intro": (
            "<b>Data scraping &amp; process automation</b>\n\n"
            "Building complex catalogs with anti-bot protection, price and "
            "listing monitoring, Telegram bots, API integrations and "
            "background workers."
        ),
        "cat_parse_prompt": "Specify the data source, the desired output format and the frequency:",
        "cat_net_intro": (
            "<b>Network infrastructure, tunnels &amp; servers</b>\n\n"
            "Linux server setup, secure tunnels between cloud and local nodes, "
            "traffic routing, Docker/Podman and monitoring."
        ),
        "cat_net_prompt": "Describe your current setup or the task to be solved:",
        "cat_other_intro": (
            "<b>Non-standard development &amp; R&amp;D</b>\n\n"
            "Prototyping, protocol reverse engineering, debugging of "
            "non-standard hardware and software."
        ),
        "cat_other_prompt": "Tell me about your task in free form:",
        "ticket_received": "Request received. I'll reply within a day.",
        "ticket_need_text": "Please send a text description of your request.",
        "rate_limited": "Too often. Please wait a minute.",
        "tickets_limit": "Daily request limit reached. Try later.",
        # -- ticket statuses & «My tickets» ----------
        "st_new": "🆕 New",
        "st_in_progress": "🔧 In progress",
        "st_waiting": "⏳ Awaiting decision",
        "st_rejected": "❌ Rejected",
        "my_tickets_title": "📋 <b>My tickets</b>",
        "my_tickets_empty": (
            "You have no tickets yet. Use the «🛠 Request» button in the menu."
        ),
        "my_ticket_status": "Status: {status}",
        # -- incoming files ------------------------------------------------
        "file_too_large": (
            "File is too large (max {max_mb} MB). If the file is critically "
            "important, email it to: {support_email}"
        ),
        "quota_exceeded": (
            "Daily file upload limit reached ({quota_mb} MB/day). "
            "Try tomorrow or email the file to: {support_email}"
        ),
        "type_not_allowed": (
            "This file type is not supported. Allowed: documents, photos, "
            "videos, voice messages, audio, animations."
        ),
        "file_received": "File received. Thank you!",
        "file_download_failed": "⚠️ Could not download the file. Please try again.",
        # -- GPU status card (UX spec §3) -----------------------------------
        "status_online": "🟢 <b>GPU NODE STATUS: ONLINE</b>",
        "status_updated": "<i>Updated: {when}</i>",
        "status_fresh_now": "just now",
        "status_fresh_min": "{n} min ago",
        "status_hardware": "<b>Hardware:</b> {spec}",
        "status_engine": "<b>Engine:</b> {engine}",
        "status_gpu_line": "GPU {idx}: {body}",
        "status_vram": "VRAM: {used} / {total} GB",
        "status_hbm_total": "<b>Total HBM2:</b> {used} / {total} GB ({pct}%)",
        "status_model": "<b>Active model:</b> {model}",
        "status_speed_ctx": "<b>Context / Throughput:</b> {value}",
        "status_tok": "~{n} tok/s",
        "status_ctx_k": "{n}K",
        "status_uptime": "<b>Session uptime:</b> {uptime}",
        "status_sleep": "💤 <b>GPU NODE STATUS: SLEEP MODE</b>",
        "status_last_activity": "<i>Last activity: {when}</i>",
        "msk_today": "today at {time} (MSK)",
        "msk_date": "{date} at {time} (MSK)",
        "status_sleep_explain": (
            "The home GPU station is started episodically for inference, "
            "training and R&amp;D tasks. The bot's reception desk on the VPS "
            "runs 24/7 — you can submit a request at any time."
        ),
        "status_snapshot_header": "<b>Last recorded snapshot:</b>",
        "status_snapshot_config": "• <b>Configuration:</b> {config}",
        "status_snapshot_model": "• <b>Model:</b> {model}",
        "status_snapshot_peak": "• <b>Peak speed:</b> {speed}",
        "status_snapshot_ctx_suffix": "(context {ctx}K)",
        "status_snapshot_temps": "• <b>Temperatures under load:</b> {temps}",
        "status_tok_plain": "{n} tok/s",
        "status_no_data": "No GPU node data yet.",
        "tgbots_text": (
            "<b>Telegram bots, end to end</b>\n\n"
            "I build bots for business and personal tasks:\n"
            "• Intake and client dialogs (this bot is a live example)\n"
            "• Notifications and monitoring: prices, statuses, logs\n"
            "• Mini Apps (TWA) and in-Telegram flows\n"
            "• Integrations: local and cloud LLMs, parsing, CRM\n\n"
            "Stack: Python (aiogram 3), SQLite/PostgreSQL, Docker, systemd on a "
            "VPS, backups and monitoring.\n\n"
            "Want to discuss a project? Leave a request — I'll reply within a day."
        ),
        "dialog_opened": (
            "💬 Dialog with the ticket author #{ticket_id} is open. Send "
            "messages in this chat — they go to the user. "
            "Close: /dialog_stop"
        ),
        "dialog_user_msg": (
            "💬 <b>Message from the user</b> "
            "(id <code>{user_id}</code>):\n\n{text}"
        ),
        "dialog_closed": "Dialog closed.",
        # -- cases & stack (UX spec §4) --------------------------------------
        "cases_text": (
            "<b>Engineering stack</b>\n\n"
            "• GitHub: <a href=\"https://github.com\">github.com</a>\n"
            "• Stack: Python, C++/HIP, Linux (Ubuntu), Docker/Distrobox, "
            "FastAPI, aiogram, ROCm."
        ),
        # -- Showcase project (UX spec §4) -----------------------------------
        "project_info": (
            "Project Alpha (Example Service) — a showcase template for a "
            "connected project: the service description, its features and "
            "the feedback channel.\n\n"
            "If you found a bug, want to suggest a feature or have a question "
            "about the service — press the button below and your message goes "
            "directly to the developer."
        ),
        "project_link": "Website: https://github.com",
        "btn_bugreport": "🐞 Report a bug / feedback",
        "bugreport_prompt": "Describe the bug or feedback in one message:",
        "lang_set": "Language switched: English",
        "admin_reply_prefix": "💬 Message from Aurora:",
        "help_text": "I'm the Aurora · Dev & R&D intake desk.\n"
                     "/start — main menu\n/status — GPU node state\n"
                     "Requests are answered within a day.",
    },
}


def detect_lang(language_code: str | None) -> str:
    """Map a Telegram language_code to 'ru' or 'en'."""
    if language_code and language_code[:2].lower() in _RU_CODES:
        return "ru"
    return "en"


def t(lang: str, key: str, **fmt: Any) -> str:
    """Return a localized string, falling back to RU then to the key itself."""
    bundle = LOCALES.get(lang) or LOCALES[DEFAULT_LANG]
    text = bundle.get(key) or LOCALES[DEFAULT_LANG].get(key) or key
    return text.format(**fmt) if fmt else text