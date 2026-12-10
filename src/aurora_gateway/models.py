"""Pydantic contracts shared between the HTTP API and the bot."""
from __future__ import annotations

from pydantic import BaseModel, Field


class GpuReading(BaseModel):
    """Per-GPU telemetry sample. Any field may be absent on gfx906."""

    temp_edge: float | None = None
    temp_junction: float | None = None
    hbm_used_gb: float | None = None
    hbm_total_gb: float | None = None
    util_pct: float | None = None
    power_w: float | None = None


class HeartbeatPayload(BaseModel):
    """Body of POST /heartbeat from the GPU-station agent."""

    node_id: str = Field(min_length=1, max_length=64)
    ts: str  # ISO-8601 timestamp; parsed leniently by the formatter
    gpu: list[GpuReading] = Field(default_factory=list)
    model: str | None = None
    uptime_s: float | None = None
    # Optional inference throughput fields; older nodes simply omit them.
    tok_per_s: float | None = None
    context_k: int | None = None


class NotifyPayload(BaseModel):
    """Body of POST /notify — push notification from the station to admin."""

    text: str = Field(min_length=1, max_length=4000)
    level: str = "info"  # info | warn | critical


class HealthResponse(BaseModel):
    """Body of GET /health."""

    ok: bool
    uptime_s: float
    last_heartbeat_age_s: float | None = None