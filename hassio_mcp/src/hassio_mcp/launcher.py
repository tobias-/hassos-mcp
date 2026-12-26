"""Load HAOS options or Compose environment; run the tunnel as PID 1."""

import json
import os
import re
import signal
import subprocess
from contextlib import suppress
from pathlib import Path
from threading import Event

from .config import validate_url
from .setup_ui import start_setup_server


def run_haos(missing, *, ingress=True):
    """Keep setup accessible before credentials exist; supervise the tunnel once ready."""
    server = start_setup_server() if ingress else None
    stop = Event()
    previous = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous[signum] = signal.signal(signum, lambda *_: stop.set())
    child = None
    try:
        if missing:
            print(
                "Setup needed: open Web UI for links and instructions, then save Configuration and restart. Missing: "
                + ", ".join(missing),
                flush=True,
            )
        else:
            child = subprocess.Popen(["tunnel-client", "run"], start_new_session=True)
        while not stop.wait(0.5):
            if child is not None and child.poll() is not None:
                return child.returncode or 1
        return 0
    finally:
        if child is not None and child.poll() is None:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        if server:
            server.shutdown()
            server.server_close()
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def with_frigate_profile(options):
    """Translate the optional HAOS fields into an existing read-only profile."""
    url = options.get("frigate_url", "").strip()
    cameras = options.get("frigate_cameras", [])
    token = options.get("frigate_token", "").strip()
    if not (url or cameras or token):
        return options
    if not url or not cameras or not isinstance(cameras, list):
        raise ValueError("Set both Frigate URL and allowed camera names.")
    validate_url(url)
    if token and not url.lower().startswith("https://"):
        raise ValueError("Use HTTPS with a Frigate token.")
    if any(
        not isinstance(c, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", c)
        for c in cameras
    ):
        raise ValueError("Use Frigate camera names without paths or HA prefixes.")
    profiles = json.loads(options.get("external_services", "[]"))
    if not isinstance(profiles, list) or len(profiles) >= 50:
        raise ValueError("Frigate requires a free slot in the external services list.")
    if any(p.get("name") == "frigate" for p in profiles):
        raise ValueError("The external service name 'frigate' is already in use.")
    profile = {"kind": "frigate", "name": "frigate", "url": url, "cameras": cameras}
    if token:
        profile["token"] = token
    return {**options, "external_services": json.dumps([*profiles, profile])}


def main():
    os.umask(0o077)
    options_path = Path("/data/options.json")
    if options_path.exists():
        options = with_frigate_profile(json.loads(options_path.read_text()))
        mapping = {
            "ha_url": "HA_URL",
            "postgres_host": "POSTGRES_HOST",
            "postgres_port": "POSTGRES_PORT",
            "postgres_database": "POSTGRES_DATABASE",
            "postgres_user": "POSTGRES_USER",
            "postgres_password": "POSTGRES_PASSWORD",
            "postgres_admin_user": "POSTGRES_ADMIN_USER",
            "postgres_admin_password": "POSTGRES_ADMIN_PASSWORD",
            "postgres_sslmode": "POSTGRES_SSLMODE",
            "postgres_tables": "POSTGRES_TABLES",
            "camera_entities": "HA_CAMERA_ENTITIES",
            "media_provider_origins": "HA_MEDIA_PROVIDER_ORIGINS",
            "external_services": "EXTERNAL_SERVICES",
            "allow_zha_debug": "ALLOW_ZHA_DEBUG",
            "allow_postgres_writes": "ALLOW_POSTGRES_WRITES",
            "ha_token": "HA_TOKEN",
            "tunnel_id": "CONTROL_PLANE_TUNNEL_ID",
            "openai_api_key": "CONTROL_PLANE_API_KEY",
            "allow_automation_writes": "ALLOW_AUTOMATION_WRITES",
            "allow_blueprint_writes": "ALLOW_BLUEPRINT_WRITES",
            "allow_management_writes": "ALLOW_MANAGEMENT_WRITES",
            "allow_ha_api_writes": "ALLOW_HA_API_WRITES",
            "influx_url": "INFLUX_URL",
            "influx_version": "INFLUX_VERSION",
            "influx_database": "INFLUX_DATABASE",
            "influx_user": "INFLUX_USER",
            "influx_password": "INFLUX_PASSWORD",
            "influx_token": "INFLUX_TOKEN",
            "influx_org": "INFLUX_ORG",
            "influx_bucket": "INFLUX_BUCKET",
            "yaml_files": "HA_YAML_FILES",
            "config_files": "HA_CONFIG_FILES",
            "esphome_config_dir": "ESPHOME_CONFIG_DIR",
            "esphome_worker_url": "ESPHOME_WORKER_URL",
            "esphome_worker_token": "ESPHOME_WORKER_TOKEN",
            "allow_esphome_config_writes": "ALLOW_ESPHOME_CONFIG_WRITES",
            "allow_esphome_install": "ALLOW_ESPHOME_INSTALL",
        }
        for key, env in mapping.items():
            if key in options:
                value = options[key]
                os.environ[env] = (
                    json.dumps(value) if isinstance(value, (bool, list)) else str(value)
                )
        os.environ["DATA_DIR"] = "/data/state"
        os.environ["HA_CONFIG_DIR"] = "/homeassistant"
        if not os.environ.get("HA_TOKEN") and os.environ.get("SUPERVISOR_TOKEN"):
            os.environ["HA_TOKEN"] = os.environ["SUPERVISOR_TOKEN"]
            os.environ["HA_MEDIA_BASE_URL"] = (
                os.environ.get("HA_URL") or "http://homeassistant:8123"
            )
            os.environ["HA_URL"] = "http://supervisor/core"
    if not os.environ.get("CONTROL_PLANE_API_KEY"):
        os.environ["CONTROL_PLANE_API_KEY"] = os.environ.get("OPENAI_API_KEY", "")
    required = ("CONTROL_PLANE_API_KEY", "CONTROL_PLANE_TUNNEL_ID", "HA_TOKEN")
    missing = [name for name in required if not os.environ.get(name)]
    # No HTTP MCP endpoint. The subprocess serves JSON-RPC on its private pipes.
    os.environ["MCP_COMMAND"] = "hassio-mcp"
    os.environ["HEALTH_LISTEN_ADDR"] = "127.0.0.1:8080"
    if missing and not options_path.exists():
        raise SystemExit("Missing configuration: " + ", ".join(missing))
    import asyncio
    from threading import Thread

    from .config import Settings
    from .fog import monitor

    if os.environ.get("HA_TOKEN"):
        settings = Settings.from_env()
        Thread(
            target=lambda: asyncio.run(monitor(settings)),
            daemon=True,
            name="local-fog-detector",
        ).start()
    raise SystemExit(run_haos(missing, ingress=options_path.exists()))


if __name__ == "__main__":
    main()
