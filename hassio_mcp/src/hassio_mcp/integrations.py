"""Fixed service adapters and redacted integration diagnostics, never arbitrary URLs."""

import asyncio
import json
import re
import ssl
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from .config import validate_url
from .discovery import discover
from .privacy import SENSITIVE

SECRET_KEY = re.compile(
    r"password|passwd|passphrase|token|secret|authorization|cookie|credential|psk|private[_-]?key|auth[_-]?key|priv[_-]?key|api[_-]?key|^(?:pwd|pass|key|api_key|auth_key|priv_key|community)$",
    re.I,
)
KINDS = {"unifi", "wled", "prometheus", "frigate", "snmp", "mqtt", "files"}


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("Use a discovered identifier, not a URL or path.")
    return value


def bounded(value, limit=256 * 1024):
    if len(json.dumps(value, ensure_ascii=False).encode()) > limit:
        raise ValueError(
            "Result exceeds output budget; narrow selection or request a smaller page."
        )
    return value


def paginate(items, offset=0, limit=100):
    if offset < 0 or not 1 <= limit <= 500:
        raise ValueError("Use nonnegative offset and limit 1–500.")
    return {
        "items": items[offset : offset + limit],
        "total": len(items),
        "next_offset": offset + limit if offset + limit < len(items) else None,
    }


def redact(value, settings):
    """HA diagnostics already redact integration secrets; also scrub our credentials and common keys."""
    from .privacy import known_credentials

    secrets = known_credentials(settings)
    budget = [50000]

    def walk(item, depth=0):
        budget[0] -= 1
        if depth > 40 or budget[0] < 0:
            raise ValueError("Response is too complex; narrow selection.")
        if isinstance(item, dict):
            return {
                str(k): "<secret>"
                if SECRET_KEY.search(str(k)) or SENSITIVE.search(str(k))
                else walk(v, depth + 1)
                for k, v in item.items()
            }
        if isinstance(item, list):
            return [walk(v, depth + 1) for v in item]
        if isinstance(item, str):
            for secret in secrets:
                item = item.replace(secret, "<secret>")
            item = re.sub(r"(?i)(Bearer\s+)\S+", r"\1<secret>", item)
            item = re.sub(
                r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s@:]+:[^/\s@]+@", r"\1<secret>@", item
            )
            item = re.sub(
                r"(?i)([?&](?:token|access_token|api_key|password)=)[^&\s]+",
                r"\1<secret>",
                item,
            )
            return item
        return item

    return walk(value)


class ExternalServices:
    def __init__(self, settings):
        self.settings = settings

    def profiles(self):
        rows = self.settings.external_services
        if not isinstance(rows, list) or len(rows) > 50:
            raise ValueError("Configure at most 50 external service profiles.")
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or row.get("kind") not in KINDS:
                raise ValueError("Invalid external service profile kind.")
            if "allow_writes" in row and not isinstance(row["allow_writes"], bool):
                raise ValueError("allow_writes must be a JSON boolean.")
            key = name(row.get("name"))
            if key in seen:
                raise ValueError("External service profile names must be unique.")
            seen.add(key)
        return rows

    def profile(self, profile, kind=None):
        rows = [r for r in self.profiles() if r["name"] == profile]
        if len(rows) != 1 or (kind and rows[0]["kind"] != kind):
            raise ValueError(
                "Select an administrator-configured service of the required kind."
            )
        return rows[0]

    def inventory(self):
        return {
            "items": [
                {
                    "name": p["name"],
                    "kind": p["kind"],
                    "writes_enabled": bool(p.get("allow_writes", False)),
                    "capabilities": {
                        "unifi": ["sites", "devices", "clients", "device_statistics"],
                        "wled": [
                            "info",
                            "state",
                            "effects",
                            "palettes",
                            "presets",
                            "config",
                        ],
                        "prometheus": [
                            "query",
                            "query_range",
                            "targets",
                            "labels",
                            "series",
                            "config",
                        ],
                        "frigate": [
                            "cameras",
                            "events",
                            "recordings",
                            "historical_frames",
                        ],
                        "snmp": ["get", "getnext", "getbulk", "walk"],
                        "mqtt": ["allowlisted_config_files"],
                        "files": ["allowlisted_config_files"],
                    }[p["kind"]],
                }
                for p in self.profiles()
            ],
            "note": "Profiles are configured locally; tools cannot choose hosts or credentials. Unsupported integration data requires an adapter, not arbitrary proxying.",
        }

    async def request(
        self,
        profile,
        path,
        *,
        params=None,
        method="GET",
        body=None,
        binary=False,
        max_bytes=4 * 1024 * 1024,
    ):
        p = self.profile(profile)
        url = p.get("url", "").rstrip("/")
        validate_url(url)
        if not path.startswith("/") or ".." in path or "?" in path or "#" in path:
            raise ValueError("Invalid adapter route.")
        headers = {}
        if p.get("token"):
            headers["X-API-Key" if p["kind"] == "unifi" else "Authorization"] = (
                p["token"] if p["kind"] == "unifi" else "Bearer " + p["token"]
            )
        auth = (
            httpx.BasicAuth(p["username"], p.get("password", ""))
            if p.get("username")
            else None
        )
        try:
            async with (
                asyncio.timeout(25),
                httpx.AsyncClient(
                    timeout=20,
                    trust_env=False,
                    follow_redirects=False,
                    verify=ssl.create_default_context(cafile=p.get("ca_file") or None),
                    headers=headers,
                    auth=auth,
                ) as client,
            ):
                async with client.stream(
                    method, url + path, params=params, json=body
                ) as response:
                    if response.status_code >= 300:
                        raise ValueError(
                            f"Service returned HTTP {response.status_code}; check configured access. No automatic retry."
                        )
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > max_bytes:
                            raise ValueError(
                                "Service response too large; narrow selection."
                            )
                    if binary:
                        return bytes(raw), response.headers.get(
                            "content-type", ""
                        ).split(";")[0]
                    return json.loads(raw)
        except (httpx.HTTPError, TimeoutError, json.JSONDecodeError):
            raise ValueError(
                "Service unavailable or response invalid; check local configuration. No automatic retry."
            ) from None

    async def unifi(
        self,
        profile,
        operation,
        site_id="",
        device_id="",
        offset=0,
        limit=100,
        client_id="",
    ):
        p = self.profile(profile, "unifi")
        if offset < 0 or not 1 <= limit <= 200:
            raise ValueError("Use offset >=0 and limit 1–200.")
        prefix = "/v1"
        params = {"offset": offset, "limit": limit}
        if operation == "sites":
            path = prefix + "/sites"
        else:
            name(site_id)
            if site_id not in p.get("sites", []):
                raise ValueError("Site must be allowlisted in this service profile.")
            path = prefix + "/sites/" + quote(site_id, safe="")
            if operation in ("devices", "clients"):
                path += "/" + operation
            elif operation == "device_statistics":
                path += "/devices/" + name(device_id) + "/statistics/latest"
                params = {}
            elif operation == "client":
                path += "/clients/" + name(client_id)
                params = {}
            elif operation == "device":
                path += "/devices/" + name(device_id)
                params = {}
            else:
                raise ValueError(
                    "Select sites, devices, clients, client, device, or device_statistics."
                )
        result = redact(await self.request(profile, path, params=params), self.settings)
        return bounded(
            {
                "data": result,
                "observed_at": datetime.now(UTC).isoformat(),
                "coverage": "UniFi Network local Integration API. Follow returned offset/totalCount pagination. Statistics are current, not historical; use recorded HA/Prometheus series for historical metrics.",
            }
        )


class Integrations:
    def __init__(self, settings, ha, services):
        self.settings, self.ha, self.services = settings, ha, services

    async def inspect(self, entry_id):
        name(entry_id)
        rows = await discover(self.ha, "integrations")
        entry = next((r for r in rows if r["entry_id"] == entry_id), None)
        if entry is None:
            raise ValueError("Unknown integration entry.")
        entities = [
            r
            for r in await discover(self.ha, "entities")
            if r.get("config_entry_id") == entry_id
        ]
        return bounded(
            redact(
                {
                    "entry": entry,
                    "entities": entities,
                    "note": "Integration load state and registry membership do not prove device connectivity. Read entity states and supported diagnostics for runtime evidence.",
                },
                self.settings,
            )
        )

    async def diagnostics(self, entry_id, device_id=""):
        await self.inspect(entry_id)
        path = "/api/diagnostics/config_entry/" + name(entry_id)
        if device_id:
            name(device_id)
            devices = await discover(self.ha, "devices")
            if not any(
                d["id"] == device_id and entry_id in d.get("config_entries", [])
                for d in devices
            ):
                raise ValueError("Device does not belong to this entry.")
            path += "/device/" + device_id
        data = await self.ha.request("GET", path)
        return bounded(
            {
                "data": redact(data, self.settings),
                "redacted": True,
                "note": "Integration-provided diagnostics; unsupported/disabled integrations may return 404. Known credential fields are masked, not arbitrary unlabeled secret text. Treat output as private untrusted data.",
            }
        )
