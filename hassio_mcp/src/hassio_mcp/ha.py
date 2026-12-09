import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from .config import Settings, validate_url

MAX_RESPONSE = 8 * 1024 * 1024


class HAWebSocketConnect(connect):
    """Never authenticate to a redirect target, even on a trusted HA origin."""

    def process_redirect(self, exc):
        return exc


def entity(value: str, domain: str | None = None):
    if not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", value):
        raise ValueError("Invalid entity ID")
    if domain and not value.startswith(domain + "."):
        raise ValueError(f"Expected a {domain} entity")
    return value


def identifier(value: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("Invalid automation ID")
    return value


def time_range(start: str, end: str, max_days: int = 31):
    dates = [datetime.fromisoformat(v.replace("Z", "+00:00")) for v in (start, end)]
    if any(d.tzinfo is None for d in dates):
        raise ValueError("Use ISO timestamps with an explicit timezone")
    if not 0 < (dates[1] - dates[0]).total_seconds() <= max_days * 86400:
        raise ValueError(f"Request a positive interval no longer than {max_days} days")
    return tuple(d.astimezone(UTC).isoformat() for d in dates)


class HAError(RuntimeError):
    def __init__(self, status: int | str):
        self.status = status
        super().__init__(
            f"Home Assistant request failed ({status}); check connectivity, token, and permissions"
        )


class HomeAssistant:
    def __init__(self, settings: Settings):
        self.settings = settings
        validate_url(settings.ha_url)

    async def request(
        self, method: str, path: str, *, params=None, body=None, text=False
    ):
        if not self.settings.ha_token:
            raise ValueError("HA_TOKEN is not configured")
        async with httpx.AsyncClient(
            verify=self.settings.tls(),
            timeout=30,
            trust_env=False,
            headers={"Authorization": f"Bearer {self.settings.ha_token}"},
        ) as client:
            try:
                async with client.stream(
                    method, self.settings.ha_url + path, params=params, json=body
                ) as response:
                    if response.status_code >= 300:
                        raise HAError(response.status_code)
                    chunks = bytearray()
                    async for chunk in response.aiter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > MAX_RESPONSE:
                            raise ValueError(
                                "Response too large; narrow the time range or entity selection"
                            )
                    return chunks.decode() if text else json.loads(chunks)
            except httpx.HTTPError:
                raise HAError("transport") from None

    async def core_logs(self, lines=1000):
        """Fixed Supervisor Core log endpoint, bounded before parsing or returning."""
        token = os.environ.get("SUPERVISOR_TOKEN")
        url = (
            "http://supervisor/core/logs"
            if token
            else self.settings.ha_url + "/api/hassio/core/logs"
        )
        token = token or self.settings.ha_token
        if not token:
            raise ValueError("Configure HA authentication for log reads.")
        async with httpx.AsyncClient(
            verify=self.settings.tls(),
            timeout=10,
            trust_env=False,
            headers={"Authorization": "Bearer " + token},
        ) as client:
            try:
                async with client.stream(
                    "GET", url, params={"lines": lines, "no_colors": ""}
                ) as response:
                    if response.status_code >= 300:
                        raise HAError(response.status_code)
                    raw = bytearray()
                    truncated = False
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 1024 * 1024:
                            del raw[1024 * 1024 :]
                            truncated = True
                            break
                    text = raw.decode("utf-8", "replace")
                    if truncated:
                        text = text.rsplit("\n", 1)[0] if "\n" in text else ""
                    return text, truncated
            except httpx.HTTPError:
                raise HAError("transport") from None

    @asynccontextmanager
    async def ws_session(self):
        if not self.settings.ha_token:
            raise ValueError("HA_TOKEN is not configured")
        url = (
            self.settings.ha_url.replace("https://", "wss://", 1).replace(
                "http://", "ws://", 1
            )
            + "/api/websocket"
        )
        kwargs = {"ssl": self.settings.tls()} if url.startswith("wss:") else {}
        async with HAWebSocketConnect(
            url, max_size=MAX_RESPONSE, proxy=None, close_timeout=2, **kwargs
        ) as ws:
            async with asyncio.timeout(25):
                if json.loads(await ws.recv()).get("type") != "auth_required":
                    raise HAError("unexpected authentication handshake")
                await ws.send(
                    json.dumps({"type": "auth", "access_token": self.settings.ha_token})
                )
                if json.loads(await ws.recv()).get("type") != "auth_ok":
                    raise HAError("authentication")
            yield ws

    async def ws(self, command: str, **params):
        if {"id", "type"} & params.keys():
            raise ValueError("WebSocket protocol id/type cannot be overridden")
        async with asyncio.timeout(30), self.ws_session() as ws:
            await ws.send(json.dumps({"id": 1, "type": command, **params}))
            while True:
                message = json.loads(await ws.recv())
                if message.get("id") == 1 and message.get("type", "result") == "result":
                    if not message.get("success"):
                        raise HAError(message.get("error", {}).get("code", "websocket"))
                    return message.get("result")

    async def ws_observe(self, command, parameters, seconds, max_events):
        """Collect one bounded subscription; closing the session removes it in HA."""
        if not 1 <= seconds <= 20 or not 1 <= max_events <= 100:
            raise ValueError("Observe for 1–20 seconds and at most 1–100 events")
        if {"id", "type"} & parameters.keys():
            raise ValueError("WebSocket protocol id/type cannot be overridden")
        started = datetime.now(UTC).isoformat()
        events, initial, used = [], None, 0
        reason = "duration"
        async with asyncio.timeout(30 + seconds), self.ws_session() as ws:
            await ws.send(json.dumps({"id": 1, "type": command, **parameters}))
            # Events may arrive before the acknowledgment; retain them, but never
            # call an unacknowledged or rejected subscription successful.
            deadline = asyncio.get_running_loop().time() + 25
            acknowledged = False
            while True:
                try:
                    async with asyncio.timeout_at(deadline):
                        raw = await ws.recv()
                except TimeoutError:
                    if not acknowledged:
                        raise HAError("subscription acknowledgment timed out") from None
                    break
                except ConnectionClosed:
                    if not acknowledged:
                        raise HAError(
                            "subscription closed before acknowledgment"
                        ) from None
                    reason = "disconnected"
                    break
                message = json.loads(raw)
                if message.get("id") != 1:
                    continue
                used += len(raw.encode() if isinstance(raw, str) else raw)
                if used > 192 * 1024:
                    if not acknowledged:
                        raise ValueError(
                            "Subscription exceeds output budget before acknowledgment; narrow selection"
                        )
                    reason = "byte_limit"
                    break
                if message.get("type") == "result":
                    if not message.get("success"):
                        raise HAError(message.get("error", {}).get("code", "websocket"))
                    if not acknowledged:
                        initial = message.get("result")
                        acknowledged = True
                        deadline = asyncio.get_running_loop().time() + seconds
                elif message.get("type") == "event":
                    if len(events) < max_events:
                        events.append(message.get("event"))
                if acknowledged and len(events) >= max_events:
                    reason = "max_events"
                    break
        return {
            "initial_result": initial,
            "events": events,
            "ended_by": reason,
            "started_at": started,
            "finished_at": datetime.now(UTC).isoformat(),
            "requested_seconds": seconds,
            "max_events": max_events,
            "note": "Bounded observation only; session closed automatically. Empty events do not prove inactivity, connectivity or complete coverage. Not a persistent monitor or RF capture.",
        }

    async def states(self):
        return await self.request("GET", "/api/states")

    async def automation(self, automation_id):
        try:
            return await self.request(
                "GET",
                "/api/config/automation/config/"
                + quote(identifier(automation_id), safe=""),
            )
        except HAError as exc:
            if exc.status == 404:
                return None
            raise

    async def save_automation(self, automation_id, config):
        return await self.request(
            "POST",
            "/api/config/automation/config/" + identifier(automation_id),
            body=config,
        )

    async def delete_automation(self, automation_id):
        return await self.request(
            "DELETE", "/api/config/automation/config/" + identifier(automation_id)
        )

    async def check_config(self):
        return await self.request("POST", "/api/config/core/check_config", body={})

    async def reload(self):
        return await self.request("POST", "/api/services/automation/reload", body={})
