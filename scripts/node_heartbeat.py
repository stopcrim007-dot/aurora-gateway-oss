#!/usr/bin/env python3
"""GPU-node heartbeat sender for the aurora-gateway.

Collects Strata /health + rocm-smi telemetry (via a ROCm container,
AURORA_ROCM_CONTAINER) and POSTs a HeartbeatPayload to the gateway's
/heartbeat endpoint, authenticated with the X-Node-Token header.
Designed to run from a systemd user timer once per minute. No secrets
on disk except ~/.config/aurora-node/env (mode 600).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ENDPOINT = os.environ.get("AURORA_HEARTBEAT_URL", "https://gateway.example.com/heartbeat")
NODE_ID = os.environ.get("AURORA_NODE_ID", "home-gfx906")
TOKEN_FILE = Path(
    os.environ.get("AURORA_NODE_ENV", str(Path.home() / ".config/aurora-node/env"))
)
ROCM_CONTAINER = os.environ.get("AURORA_ROCM_CONTAINER", "rocm6-ubuntu22")
STRATA_HEALTH_URL = os.environ.get("AURORA_STRATA_URL", "http://127.0.0.1:8080/health")


def read_token() -> str:
    """Reads the node token from a 600-perms env file; never logged."""
    if not TOKEN_FILE.exists():
        raise SystemExit(f"token file missing: {TOKEN_FILE}")
    for line in TOKEN_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("NODE_TOKEN="):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("NODE_TOKEN not found in env file")


def strata_health() -> dict:
    try:
        with urllib.request.urlopen(STRATA_HEALTH_URL, timeout=5) as resp:
            data = json.loads(resp.read())
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — heartbeat must survive a local outage
        return {}


def rocm_smi_readings() -> list[dict]:
    """Parse rocm-smi sections into GpuReading-shaped dicts (best effort)."""
    try:
        out = subprocess.run(
            [
                "podman", "exec", ROCM_CONTAINER, "rocm-smi",
                "--showtemp", "--showuse", "--showmeminfo", "vram", "--showpower",
            ],
            capture_output=True, text=True, timeout=25, check=False,
        ).stdout
    except Exception:  # noqa: BLE001
        return []
    gpus: dict[int, dict[str, float]] = {}
    for line in out.splitlines():
        m = re.match(r"GPU\[(\d+)\]\s*:\s*(.+?):\s*([\d.]+)\s*$", line.strip())
        if not m:
            continue
        idx, field, value = int(m.group(1)), m.group(2), float(m.group(3))
        g = gpus.setdefault(idx, {})
        if "Temperature (Sensor edge)" in field:
            g["temp_edge"] = value
        elif "Temperature (Sensor junction)" in field:
            g["temp_junction"] = value
        elif "Socket Graphics Package Power" in field:
            g["power_w"] = value
        elif "GPU use" in field:
            g["util_pct"] = value
        elif "VRAM Total Memory" in field:
            g["hbm_total_gb"] = round(value / 1024**3, 1)
        elif "VRAM Total Used Memory" in field:
            g["hbm_used_gb"] = round(value / 1024**3, 1)
    return [gpus[k] for k in sorted(gpus)]


def build_payload() -> dict:
    health = strata_health()
    try:
        uptime_s = float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
    except Exception:  # noqa: BLE001
        uptime_s = None
    return {
        "node_id": NODE_ID,
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "gpu": rocm_smi_readings(),
        "model": health.get("model"),
        "uptime_s": uptime_s,
    }


def main() -> int:
    token = read_token()
    payload = build_payload()
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Node-Token": token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read())
    except Exception as exc:  # noqa: BLE001 — timer retries next minute
        print(f"heartbeat failed: {exc}", file=sys.stderr)
        return 1
    print(body)
    return 0 if body.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())