"""Smoke tests: locales parity, models, status renderer, database layer."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aurora_gateway import locales
from aurora_gateway.bot.handlers import format_node_status
from aurora_gateway.db import Database, heartbeat_age_s, parse_ts
from aurora_gateway.models import GpuReading, HeartbeatPayload, NotifyPayload


# -- locales ---------------------------------------------------------------
def test_locales_have_parity() -> None:
    ru = set(locales.LOCALES["ru"])
    en = set(locales.LOCALES["en"])
    assert ru == en, f"ru-only: {ru - en}, en-only: {en - ru}"


@pytest.mark.parametrize(
    "code,expected",
    [("ru-RU", "ru"), ("be", "ru"), ("kk", "ru"), ("uk-UA", "ru"),
     ("en", "en"), ("de", "en"), (None, "en")],
)
def test_detect_lang(code: str | None, expected: str) -> None:
    assert locales.detect_lang(code) == expected


def test_t_formatting() -> None:
    assert "123" in locales.t("ru", "dialog_user_msg", user_id=123, text="hi")
    assert locales.t("ru", "nonexistent_key") == "nonexistent_key"


# -- models ----------------------------------------------------------------
def test_heartbeat_payload_optional_gpu_fields() -> None:
    hb = HeartbeatPayload(node_id="station-1", ts="2026-12-08T10:00:00+00:00")
    assert hb.gpu == []
    assert hb.model is None


def test_heartbeat_payload_throughput_defaults_none() -> None:
    # Old nodes omit tok_per_s/context_k entirely; the payload must still parse.
    hb = HeartbeatPayload.model_validate(
        {"node_id": "station-1", "ts": "2026-12-08T10:00:00+00:00", "model": "m"}
    )
    assert hb.tok_per_s is None
    assert hb.context_k is None


def test_gpu_reading_all_optional() -> None:
    g = GpuReading()
    assert g.temp_edge is None and g.util_pct is None


def test_notify_payload_defaults() -> None:
    n = NotifyPayload(text="hello")
    assert n.level == "info"


# -- status renderer (pure) -------------------------------------------------
def _hb(
    age_seconds: float,
    *,
    tok_per_s: float | None = None,
    context_k: int | None = None,
    gpu: list[GpuReading] | None = None,
) -> HeartbeatPayload:
    ts = datetime.now(UTC) - timedelta(seconds=age_seconds)
    return HeartbeatPayload(
        node_id="station-1",
        ts=ts.isoformat(),
        gpu=gpu
        if gpu is not None
        else [
            GpuReading(
                temp_edge=62.0,
                temp_junction=71.0,
                hbm_used_gb=12.5,
                hbm_total_gb=32.0,
                util_pct=45.0,
            )
        ],
        model="strata/qwen",
        uptime_s=3725.0,
        tok_per_s=tok_per_s,
        context_k=context_k,
    )


def test_status_online() -> None:
    text = format_node_status(_hb(30), 30, 120, "ru")
    assert "ONLINE" in text
    assert "только что" in text
    assert "MI50" in text  # hardware line from config constants
    assert "Strata Engine" in text
    assert "GPU 0: 62°C" in text
    assert "VRAM: 12.5 / 32.0 ГБ" in text
    assert "Итого HBM2:</b> 12.5 / 32.0 ГБ (39.1%)" in text
    assert "strata/qwen" in text
    assert "1 ч 2 мин" in text
    # Throughput line must NOT render when the fields are absent.
    assert "Скорость" not in text


def test_status_online_throughput() -> None:
    text = format_node_status(_hb(10, tok_per_s=61.2, context_k=131), 10, 120, "ru")
    assert "Контекст / Скорость:</b> 131K | ~61.2 ток/с" in text
    assert "5 мин" not in text  # fresh heartbeat says "только что"


def test_status_online_freshness_minutes() -> None:
    text = format_node_status(_hb(150), 150, 1200, "ru")
    assert "2 мин назад" in text


def test_status_sleep() -> None:
    text = format_node_status(_hb(300), 300, 120, "ru")
    assert "SLEEP MODE" in text
    assert "24/7" in text
    # Snapshot block rendered from the last stored heartbeat.
    assert "Последний зафиксированный снапшот" in text
    assert "MI50" in text
    assert "strata/qwen" in text
    assert "62°C" in text
    # No throughput fields -> no peak-speed line.
    assert "Пиковая скорость" not in text


def test_status_sleep_snapshot_peak() -> None:
    text = format_node_status(_hb(300, tok_per_s=61.2, context_k=131), 300, 120, "ru")
    assert "Пиковая скорость:</b> 61.2 ток/с (контекст 131K)" in text


def test_status_sleep_msk_today() -> None:
    hb = _hb(300)
    now = parse_ts(hb.ts) + timedelta(seconds=300)
    text = format_node_status(hb, 300, 120, "ru", now=now)
    assert "(МСК)" in text
    assert "сегодня в" in text


def test_status_sleep_msk_dated() -> None:
    # Heartbeat from a different MSK day than "now" -> dated variant.
    ts = datetime(2026, 12, 8, 8, 42, tzinfo=UTC)  # 11:42 MSK on 08.12.2026
    hb = HeartbeatPayload(
        node_id="station-1", ts=ts.isoformat(), gpu=[], model=None
    )
    now = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    text = format_node_status(hb, 100_000, 120, "ru", now=now)
    assert "08.12.2026 в 11:42 (МСК)" in text


def test_status_no_data() -> None:
    assert "нет" in format_node_status(None, None, 120, "ru").lower()


def test_status_model_html_escaped() -> None:
    # Model names come from the node; HTML markup must never leak into messages.
    hb = _hb(30)
    hb.model = "evil<b>tag</b>"
    text = format_node_status(hb, 30, 120, "ru")
    assert "evil&lt;b&gt;tag&lt;/b&gt;" in text
    assert "evil<b>" not in text


def test_status_multi_gpu_aggregation() -> None:
    gpus = [
        GpuReading(temp_edge=38.0, hbm_used_gb=12.7, hbm_total_gb=16.0),
        GpuReading(temp_junction=40.0, hbm_used_gb=13.8, hbm_total_gb=16.0),
    ]
    text = format_node_status(_hb(30, gpu=gpus), 30, 120, "ru")
    assert "GPU 0: 38°C" in text
    assert "GPU 1: 40°C" in text  # junction fallback
    assert "Итого HBM2:</b> 26.5 / 32.0 ГБ (82.8%)" in text


# -- spec texts -------------------------------------------------------------
@pytest.mark.parametrize(
    "category",
    # B2B v2 categories first, then the legacy ones kept
    # for tickets already stored in the database.
    ["bot", "migrate", "parsing", "ai_other", "ai", "net", "parse", "other"],
)
def test_category_intro_prompt_keys(category: str) -> None:
    for lang in ("ru", "en"):
        intro = locales.t(lang, f"cat_{category}_intro")
        prompt = locales.t(lang, f"cat_{category}_prompt")
        assert intro != f"cat_{category}_intro"
        assert prompt != f"cat_{category}_prompt"


def test_cases_text_has_no_habr_url() -> None:
    # The spec provides no Habr article URL; we must not invent one.
    # The article may be mentioned by name, but never linked.
    for lang in ("ru", "en"):
        text = locales.t(lang, "cases_text").lower()
        assert "habr.com" not in text
        assert 'href="https://habr' not in text
        assert "github.com" in text
        assert "rocm" in text


def test_no_locale_mentions_habr() -> None:
    # the Habr article is not published yet — no
    # user-facing text may mention it at all (name or URL).
    for lang in ("ru", "en"):
        for key, value in locales.LOCALES[lang].items():
            lowered = value.lower()
            assert "habr" not in lowered, f"{lang}.{key} mentions habr"
            assert "хабр" not in lowered, f"{lang}.{key} mentions хабр"


def test_ticket_received_has_no_ticket_number() -> None:
    # the requester must not see their ticket number.
    for lang in ("ru", "en"):
        text = locales.t(lang, "ticket_received")
        assert "#" not in text
        assert "ticket_id" not in text


def test_project_text_mentions_spec_phrases() -> None:
    ru = locales.t("ru", "project_info")
    assert "Project Alpha" in ru and "Example Service" in ru


# -- database --------------------------------------------------------------
def test_db_roundtrip(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "test.db")
        conn = await db.open()
        try:
            await db.ensure_user(conn, 111, "ru")
            assert not await db.is_verified(conn, 111)
            await db.set_verified(conn, 111)
            assert await db.is_verified(conn, 111)
            assert await db.get_lang(conn, 111) == "ru"

            tid = await db.add_ticket(conn, 111, "ai", "тест")
            assert tid == 1
            assert await db.tickets_today(conn, 111) == 1

            await db.map_admin_reply(conn, 555, 111)
            assert await db.user_for_admin_msg(conn, 555) == 111

            hb = _hb(5)
            await db.save_heartbeat(conn, hb)
            latest = await db.latest_heartbeat(conn)
            assert latest is not None and latest.node_id == "station-1"
            assert heartbeat_age_s(latest) < 60
        finally:
            await conn.close()

    asyncio.run(scenario())


def test_parse_ts_lenient() -> None:
    dt = parse_ts("2026-12-08T10:00:00Z")
    assert dt.tzinfo is not None
    naive = parse_ts("2026-12-08T10:00:00")
    assert naive.tzinfo == UTC