"""General HA API access with a server-enforced read/control/review boundary.

Unknown operations are reviewable, not silently classified by their name or verb.
All traffic stays on the configured HA origin, under the existing HA identity.
"""

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from urllib.parse import quote, unquote

import httpx
from mcp.types import TextContent

from .cameras import image_result
from .changes import canonical, digest
from .ha import HAError, entity
from .integrations import bounded, redact
from .privacy import ensure_no_credentials

POLICY_VERSION = 2
MAX_INPUT = 64 * 1024
MAX_RESPONSE = 8 * 1024 * 1024
WS_READS = {
    "subscribe_events",
    "subscribe_entities",
    "get_states",
    "get_config",
    "get_services",
    "get_panels",
    "config/entity_registry/list",
    "config/entity_registry/list_for_display",
    "config/entity_registry/get",
    "config/device_registry/list",
    "config/area_registry/list",
    "config/floor_registry/list",
    "config/label_registry/list",
    "config_entries/get",
    "config_entries/get_single",
    "automation/config",
    "script/config",
    "lovelace/config",
    "lovelace/dashboards/list",
    "lovelace/resources",
    "trace/list",
    "trace/get",
    "history/history_during_period",
    "recorder/statistics_during_period",
    "recorder/list_statistic_ids",
    "recorder/get_statistics_metadata",
    "logbook/get_events",
    "frontend/get_themes",
    "camera/capabilities",
}
REST_READS = (
    r"/api/?",
    r"/api/(config|components|core/state|states|services|events|error_log)",
    r"/api/states/[a-z0-9_]+\.[a-z0-9_]+",
    r"/api/camera_proxy/camera\.[a-z0-9_]+",
    r"/api/(history/period|logbook)(/[^/]+)?",
    r"/api/calendars(/calendar\.[a-z0-9_]+)?",
    r"/api/config/(automation|script|scene)/config/[A-Za-z0-9_-]+",
)
LIGHT_FIELDS = {
    "brightness",
    "brightness_pct",
    "brightness_step",
    "brightness_step_pct",
    "color_name",
    "color_temp",
    "color_temp_kelvin",
    "kelvin",
    "hs_color",
    "rgb_color",
    "rgbw_color",
    "rgbww_color",
    "xy_color",
    "white",
    "transition",
}


def normalize(request):
    """Reject ambiguous paths, protocol overrides and unbounded input before I/O."""
    if not isinstance(request, dict):
        raise ValueError("request must be an object")
    if len(canonical(request).encode()) > MAX_INPUT:
        raise ValueError("Request exceeds 64 KiB")
    # Also rejects NaN/Infinity and detaches mutable caller-owned objects.
    request = json.loads(json.dumps(request, allow_nan=False))
    transport = request.get("transport", "rest")
    if transport == "rest":
        if request.keys() - {"transport", "method", "path", "params", "body"}:
            raise ValueError("REST accepts only transport, method, path, params, body")
        method = request.get("method", "GET")
        if method not in {"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"}:
            raise ValueError("Unsupported HTTP method; use uppercase")
        path = request.get("path")
        if not isinstance(path, str) or not path.startswith("/api/"):
            raise ValueError("Use a relative /api/ path on the configured HA server")
        if re.search(r"[\\?#\x00-\x20\x7f]|%(?![0-9a-fA-F]{2})", path):
            raise ValueError("Invalid path; put query parameters in params")
        if re.search(r"%(?:2f|5c|25)", path, re.I):
            raise ValueError("Encoded separators and double encoding are not allowed")
        path = unquote(path, errors="strict")
        if any(s in (".", "..") for s in path.split("/")) or "//" in path:
            raise ValueError("Path traversal/empty segments are not allowed")
        if re.search(r"[\\?#\x00-\x1f\x7f]", path):
            raise ValueError("Invalid decoded path")
        path = quote(path, safe="/:@-._~")
        params = request.get("params", {})
        if not isinstance(params, dict):
            raise ValueError("params must be an object")
        for value in params.values():
            if not all(
                isinstance(v, (str, int, float, bool)) or v is None
                for v in (value if isinstance(value, list) else [value])
            ):
                raise ValueError("Query parameters must be scalars or lists of scalars")
        body = request.get("body")
        if method in {"GET", "HEAD", "OPTIONS"} and body is not None:
            raise ValueError("GET/HEAD/OPTIONS do not accept a body")
        if path in {"/api/websocket", "/api/stream"}:
            raise ValueError("Use the WebSocket transport for commands/events")
        return {
            "transport": "rest",
            "method": method,
            "path": path,
            "params": params,
            "body": body,
        }
    if transport == "websocket":
        if request.keys() - {
            "transport",
            "command",
            "parameters",
            "observe_seconds",
            "max_events",
        }:
            raise ValueError(
                "WebSocket accepts transport, command, parameters, observe_seconds, max_events"
            )
        command = request.get("command")
        if not isinstance(command, str) or not re.fullmatch(
            r"[a-zA-Z0-9_/-]{1,200}", command
        ):
            raise ValueError("Use a Home Assistant WebSocket command type")
        parameters = request.get("parameters", {})
        if (
            not isinstance(parameters, dict)
            or {"id", "type", "command"} & parameters.keys()
        ):
            raise ValueError(
                "parameters must be an object without protocol id/type/command overrides"
            )
        if command in {
            "auth",
            "auth_required",
            "auth_ok",
            "auth_invalid",
            "ping",
            "supported_features",
        }:
            raise ValueError(
                "Authentication and connection lifecycle are managed by the server"
            )
        seconds, max_events = (
            request.get("observe_seconds", 0),
            request.get("max_events", 100),
        )
        if (
            type(seconds) is not int
            or not 0 <= seconds <= 20
            or type(max_events) is not int
            or not 1 <= max_events <= 100
        ):
            raise ValueError("observe_seconds must be 0–20 and max_events 1–100")
        if command in {"subscribe_events", "subscribe_entities"} and seconds == 0:
            raise ValueError("Use observe_seconds 1–20 for subscriptions")
        return {
            "transport": "websocket",
            "command": command,
            "parameters": parameters,
            "observe_seconds": seconds,
            "max_events": max_events,
        }
    raise ValueError("transport must be rest or websocket")


def service_call(request):
    if request["transport"] == "rest":
        match = re.fullmatch(
            r"/api/services/([a-z0-9_]+)/([a-z0-9_]+)", request["path"]
        )
        if request["method"] != "POST" or not match:
            return None
        if request["params"]:
            return None
        data = request["body"] or {}
        if not isinstance(data, dict):
            return None
        return (*match.groups(), data)
    if request["command"] != "call_service":
        return None
    p = request["parameters"]
    if p.keys() - {"domain", "service", "service_data", "target", "return_response"}:
        return None
    if "return_response" in p and not isinstance(p["return_response"], bool):
        return None
    data, target = p.get("service_data", {}), p.get("target", {})
    if (
        not isinstance(data, dict)
        or not isinstance(target, dict)
        or target.keys() - {"entity_id"}
    ):
        return None
    if "entity_id" in target and "entity_id" in data:
        return None
    return p.get("domain"), p.get("service"), {**data, **target}


def classification(request):
    if request["transport"] == "rest":
        if request["method"] in {"GET", "HEAD"} and any(
            re.fullmatch(pattern, request["path"]) for pattern in REST_READS
        ):
            return "read"
        if (
            request["method"] == "POST"
            and not request["params"]
            and request["path"] in {"/api/template", "/api/config/core/check_config"}
        ):
            return "read"
    elif request["command"] in WS_READS:
        return "read"
    call = service_call(request)
    if call:
        domain, service, data = call
        if domain == "automation" and service == "reload" and not data:
            return "control"
        fields = None
        if domain == "light" and service in {"turn_on", "turn_off", "toggle"}:
            fields = LIGHT_FIELDS if service == "turn_on" else {"transition"}
        if domain == "automation" and service in {"turn_on", "turn_off", "trigger"}:
            fields = (
                {"stop_actions"}
                if service == "turn_off"
                else {"skip_condition"}
                if service == "trigger"
                else set()
            )
        if fields is not None and not data.keys() - (fields | {"entity_id"}):
            targets = data.get("entity_id")
            targets = [targets] if isinstance(targets, str) else targets
            if (
                isinstance(targets, list)
                and 1 <= len(targets) <= 50
                and all(
                    isinstance(t, str) and re.fullmatch(domain + r"\.[a-z0-9_]+", t)
                    for t in targets
                )
            ):
                return "control"
    return "review"


def select_result(value, pointer="", offset=0, limit=100):
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
        raise ValueError("select must be an empty string or a JSON Pointer")
    if not 0 <= offset <= 100000 or not 1 <= limit <= 500:
        raise ValueError("Use offset 0–100000 and limit 1–500")
    if pointer:
        for part in pointer[1:].split("/"):
            if re.search(r"~(?![01])", part):
                raise ValueError("Invalid JSON Pointer escape")
            key = part.replace("~1", "/").replace("~0", "~")
            try:
                if isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
                    value = value[int(key)]
                elif isinstance(value, dict):
                    value = value[key]
                else:
                    raise KeyError(key)
            except (KeyError, IndexError):
                raise ValueError("select does not exist in this response") from None
    if isinstance(value, list):
        end = offset + limit
        return {
            "items": value[offset:end],
            "total": len(value),
            "next_offset": end if end < len(value) else None,
            "pagination_note": "Output slice only; use the endpoint's parameters to limit server work. Data can change between calls.",
        }
    if offset:
        raise ValueError("offset only applies to a selected array")
    return value


class APIGateway:
    def __init__(self, settings, ha, reviews):
        self.settings, self.ha, self.reviews = settings, ha, reviews
        with reviews.db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS api_audit (id INTEGER PRIMARY KEY, created REAL, request_hash TEXT, category TEXT, proposal_id TEXT, status TEXT)"
            )

    def policy(self, request=None):
        result = {
            "policy_version": POLICY_VERSION,
            "api_writes_enabled": self.settings.api_writes_enabled,
            "read_rest_patterns": list(REST_READS),
            "read_websocket_commands": sorted(WS_READS),
            "direct_controls": [
                "light.turn_on/turn_off/toggle (explicit light entities)",
                "automation.turn_on/turn_off/trigger (explicit automation entities)",
                "automation.reload",
            ],
            "unknown_operations": "Accessible through ha_api_propose then ha_api_apply; never inferred safe from GET or a get/list prefix.",
            "client_setup": "Set ha_api_apply to Ask every time. Only ha_api_control may have remembered approval for the listed controls. MCP annotations are hints, not proof of a human click.",
            "scope": "Configured HA origin and its existing identity. REST /api/ and WebSocket commands, including custom integrations and Supervisor proxy where HA permits. No new HA privileges or external service credentials.",
            "limits": "64 KiB JSON requests; 8 MiB responses; 256 KiB text/JSON output; normalized JPEG/PNG/WebP snapshots. Use ha_propose_upload/download for binary transfers and camera_stream_open for continuous MJPEG. WebSocket observe_seconds=1–20 collects at most max_events=1–100 and 192 KiB; session closes automatically. Unknown subscription commands still require review.",
            "discovery": "Read /api/services or get_services for live action schemas; get_config for loaded components. HA does not publish a universal REST/WebSocket endpoint registry. Unknown endpoints can still be proposed.",
        }
        if request is not None:
            req = self.validate(request)
            result.update(request=req, classification=classification(req))
        return result

    def validate(self, request):
        req = normalize(request)
        if req["transport"] == "rest":
            camera = re.fullmatch(
                r"/api/camera_proxy(?:_stream)?/(camera\.[a-z0-9_]+)", req["path"]
            )
            if camera:
                self.settings.check_camera(camera[1])
        ensure_no_credentials(req, self.settings)
        if redact(req, self.settings) != req or "<secret>" in canonical(req):
            raise ValueError(
                "Credential fields/redaction placeholders cannot be forwarded; configure credentials privately"
            )
        return req

    def audit_start(self, req, category, proposal_id=None):
        with self.reviews.db() as db:
            return db.execute(
                "INSERT INTO api_audit(created,request_hash,category,proposal_id,status) VALUES(?,?,?,?,?)",
                (time.time(), digest(canonical(req)), category, proposal_id, "started"),
            ).lastrowid

    def audit_end(self, audit_id, status):
        with self.reviews.db() as db:
            db.execute("UPDATE api_audit SET status=? WHERE id=?", (status, audit_id))

    def audit(self, after_id=0, limit=100):
        if after_id < 0 or not 1 <= limit <= 500:
            raise ValueError("Use nonnegative after_id and limit 1–500")
        with self.reviews.db() as db:
            rows = db.execute(
                "SELECT id,created,request_hash,category,proposal_id,status FROM api_audit WHERE id>? ORDER BY id LIMIT ?",
                (after_id, limit + 1),
            ).fetchall()
        return {
            "items": [
                dict(
                    zip(
                        (
                            "id",
                            "created",
                            "request_hash",
                            "category",
                            "proposal_id",
                            "status",
                        ),
                        row,
                    )
                )
                for row in rows[:limit]
            ],
            "next_after_id": rows[limit - 1][0] if len(rows) > limit else None,
            "note": "No request bodies, response bodies or credentials are logged. started/failed_or_uncertain controls may have executed; never automatically retry.",
        }

    async def read(self, request, select="", offset=0, limit=100, max_edge=1280):
        req = self.validate(request)
        if classification(req) != "read":
            raise ValueError(
                "Approval required: use ha_api_propose, or ha_api_control for a preauthorized control"
            )
        return await self.execute(req, select, offset, limit, max_edge)

    async def control(self, request):
        req = self.validate(request)
        if classification(req) != "control":
            raise ValueError(
                "Only routine light controls and the existing automation controls may run directly; use ha_api_propose"
            )
        domain, _, data = service_call(req)
        if domain == "light" and not self.settings.api_writes_enabled:
            raise ValueError(
                "Enable ALLOW_HA_API_WRITES after configuring client approval; automation runtime tools remain available"
            )
        targets = data.get("entity_id", [])
        for target in [targets] if isinstance(targets, str) else targets:
            state = await self.ha.request(
                "GET", "/api/states/" + entity(target, domain)
            )
            if state.get("entity_id") != target:
                raise ValueError("Target entity was not found")
        return await self.execute(req)

    def propose(self, request):
        req = self.validate(request)
        return self.reviews.propose(
            {
                "kind": "ha_api",
                "policy_version": POLICY_VERSION,
                "ha_origin": self.settings.ha_url,
                "request": req,
                "classification": classification(req),
                "before": None,
                "after": req,
                "effects": "Executes this exact HA request with the configured HA identity. It may change configuration, devices, access, files, add-ons or external services, restart/shutdown, or destroy data. Unknown commands are not assumed safe. No automatic retry, backup or rollback.",
                "limitations": "This is a request preview, not a computed configuration diff or dependency analysis. Prefer specialized editors when their validation/backups are useful. No target-state staleness guarantee: review immediately before applying. Authentication remains server-side; credentials in request payloads are excluded.",
            }
        )

    async def apply(self, proposal_id, approved_digest, request):
        req = self.validate(request)

        async def perform(payload):
            if (
                payload["request"] != req
                or payload["policy_version"] != POLICY_VERSION
                or payload["ha_origin"] != self.settings.ha_url
            ):
                raise ValueError("Request, policy or HA origin changed; propose again")
            return {"response": await self.execute(req, proposal_id=proposal_id)}

        result = await self.reviews.apply(
            proposal_id,
            approved_digest,
            "ha_api",
            perform,
            enabled=self.settings.api_writes_enabled,
        )
        if isinstance(result["response"], list):
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {k: v for k, v in result.items() if k != "response"}
                    ),
                ),
                *result["response"],
            ]
        return result

    async def execute(
        self, req, select="", offset=0, limit=100, max_edge=1280, proposal_id=None
    ):
        # Validate output controls before sending a request that could have effects.
        if (
            not 128 <= max_edge <= 2048
            or not 0 <= offset <= 100000
            or not 1 <= limit <= 500
        ):
            raise ValueError("Invalid output limits")
        if (
            not isinstance(select, str)
            or (select and not select.startswith("/"))
            or re.search(r"~(?![01])", select)
        ):
            raise ValueError("select must be a valid JSON Pointer")
        category = classification(req)
        audit_id = self.audit_start(req, category, proposal_id)
        try:
            if req["transport"] == "websocket":
                if req["observe_seconds"]:
                    data = await self.ha.ws_observe(
                        req["command"],
                        req["parameters"],
                        req["observe_seconds"],
                        req["max_events"],
                    )
                else:
                    data = await self.ha.ws(req["command"], **req["parameters"])
                result = bounded(
                    {
                        "data": select_result(
                            redact(data, self.settings), select, offset, limit
                        ),
                        "redaction": "Credential fields and known credentials masked as <secret>.",
                    }
                )
            else:
                result = await self.rest(req, select, offset, limit, max_edge)
        except BaseException:
            self.audit_end(
                audit_id, "failed" if category == "read" else "failed_or_uncertain"
            )
            raise
        self.audit_end(audit_id, "completed")
        return result

    async def rest(self, req, select, offset, limit, max_edge):
        if not self.settings.ha_token:
            raise ValueError("HA_TOKEN is not configured")
        try:
            async with (
                asyncio.timeout(30),
                httpx.AsyncClient(
                    verify=self.settings.tls(),
                    timeout=25,
                    trust_env=False,
                    follow_redirects=False,
                    headers={"Authorization": "Bearer " + self.settings.ha_token},
                ) as client,
            ):
                async with client.stream(
                    req["method"],
                    self.settings.ha_url.rstrip("/") + req["path"],
                    params=req["params"],
                    json=req["body"],
                ) as response:
                    # Do not expose redirects/headers containing tokens or error bodies.
                    if response.status_code >= 300:
                        raise HAError(response.status_code)
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > MAX_RESPONSE:
                            raise ValueError(
                                "Response exceeds 8 MiB; narrow endpoint query parameters"
                            )
                    mime = (
                        response.headers.get("content-type", "").split(";")[0].lower()
                    )
                    if mime in {"image/jpeg", "image/png", "image/webp"}:
                        return image_result(
                            bytes(raw),
                            mime,
                            {
                                "source": "home_assistant_api",
                                "path": req["path"],
                                "fetched_at": datetime.now(UTC).isoformat(),
                                "note": "Retrieval time, not exposure time; the source may supply cached imagery.",
                            },
                            max_edge,
                        )
                    if not raw:
                        data = None
                    elif mime == "application/json" or mime.endswith("+json"):
                        data = json.loads(raw)
                    elif mime.startswith("text/"):
                        data = raw.decode("utf-8", "replace")
                    else:
                        raise ValueError(
                            "Use ha_propose_download for archives or camera_stream_open for MJPEG"
                        )
                    return bounded(
                        {
                            "status": response.status_code,
                            "content_type": mime,
                            "data": select_result(
                                redact(data, self.settings), select, offset, limit
                            ),
                            "redaction": "Credential fields and known credentials masked as <secret>; arbitrary unlabeled secrets in text cannot be reliably identified.",
                        }
                    )
        except (httpx.HTTPError, TimeoutError):
            raise HAError(
                "transport; outcome may be uncertain, never automatically retry a write"
            ) from None
