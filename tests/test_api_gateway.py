import io
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from hassio_mcp.api_gateway import APIGateway, classification, normalize
from hassio_mcp.config import Settings
from hassio_mcp.ha import HAError
from hassio_mcp.review import ReviewStore
from PIL import Image


@pytest.fixture
def gateway(tmp_path):
    settings = Settings(
        data_dir=tmp_path, ha_token="private-ha-credential", api_writes_enabled=True
    )
    ha = AsyncMock()
    ha.request.side_effect = lambda method, path: {"entity_id": path.rsplit("/", 1)[-1]}
    ha.ws.return_value = {"ok": True}
    return APIGateway(settings, ha, ReviewStore(settings))


def rest(path, method="GET", body=None, **extra):
    return {"transport": "rest", "method": method, "path": path, "body": body, **extra}


def ws(command_name, **parameters):
    return {"transport": "websocket", "command": command_name, "parameters": parameters}


@pytest.mark.parametrize(
    "api_request,category",
    [
        (rest("/api/states"), "read"),
        (rest("/api/camera_proxy/camera.bicycle"), "read"),
        (
            rest("/api/template", "POST", {"template": "{{ states('sensor.test') }}"}),
            "read",
        ),
        (rest("/api/config/core/check_config", "POST", {}), "read"),
        (rest("/api/states/sensor.test", "DELETE"), "review"),
        (rest("/api/events/danger", "POST", {}), "review"),
        (rest("/api/services/homeassistant/restart", "POST", {}), "review"),
        (
            rest(
                "/api/services/light/turn_on",
                "POST",
                {"entity_id": "light.test", "brightness_pct": 10},
            ),
            "control",
        ),
        (rest("/api/services/light/turn_on", "POST", {"entity_id": "all"}), "review"),
        (
            rest("/api/services/light/turn_on", "POST", {"entity_id": "switch.test"}),
            "review",
        ),
        (
            rest(
                "/api/services/light/turn_on",
                "POST",
                {"entity_id": "light.test", "effect": "custom"},
            ),
            "review",
        ),
        (
            rest(
                "/api/services/light/toggle",
                "POST",
                {"entity_id": ["light.a", "light.b"]},
            ),
            "control",
        ),
        (
            rest(
                "/api/services/light/toggle", "POST", {"entity_id": "light.a,light.b"}
            ),
            "review",
        ),
        (rest("/api/services/automation/reload", "POST", {}), "control"),
        (
            rest(
                "/api/services/automation/trigger",
                "POST",
                {"entity_id": "automation.a", "skip_condition": False},
            ),
            "control",
        ),
        (rest("/api/hassio/addons/core_ssh/info"), "review"),
        (rest("/api/custom/delete_everything"), "review"),
        (ws("get_config"), "read"),
        (
            ws(
                "config/entity_registry/update", entity_id="light.a", disabled_by="user"
            ),
            "review",
        ),
        (ws("custom/get_and_delete"), "review"),
        (ws("execute_script", sequence=[]), "review"),
        (
            ws(
                "call_service",
                domain="light",
                service="turn_off",
                target={"entity_id": "light.a"},
            ),
            "control",
        ),
        (
            ws(
                "call_service",
                domain="light",
                service="turn_off",
                target={"area_id": "all"},
            ),
            "review",
        ),
        (
            ws(
                "call_service",
                domain="light",
                service="turn_off",
                target={"entity_id": "light.a"},
                service_data={"entity_id": "light.b"},
            ),
            "review",
        ),
        (
            ws(
                "call_service",
                domain="lock",
                service="unlock",
                target={"entity_id": "lock.front"},
            ),
            "review",
        ),
    ],
)
def test_policy_is_semantic_and_unknown_is_reviewable(api_request, category):
    assert classification(normalize(api_request)) == category


@pytest.mark.parametrize(
    "path",
    [
        "https://evil.invalid/api/states",
        "//evil.invalid/api/states",
        "/api/../auth",
        "/api/%2e%2e/auth",
        "/api/%252e%252e/auth",
        "/api/%2fstates",
        "/api/states?override=1",
        "/api/states#bad",
        "/api/\\evil",
        "/api/%5cevil",
        "/api/%00states",
        "/api/%ZZ",
        "/api//states",
        "/auth/token",
        "/api/websocket",
    ],
)
def test_path_cannot_escape_or_confuse_origin(path):
    with pytest.raises(ValueError):
        normalize(rest(path))


async def test_read_control_boundaries_do_not_execute(gateway):
    gateway.rest = AsyncMock()
    for request in [
        rest("/api/custom/get"),
        rest("/api/states/light.a", "DELETE"),
        ws("execute_script"),
    ]:
        with pytest.raises(ValueError, match="Approval required"):
            await gateway.read(request)
        with pytest.raises(ValueError, match="Only routine"):
            await gateway.control(request)
    gateway.rest.assert_not_called()
    gateway.ha.ws.assert_not_called()


@pytest.mark.parametrize(
    "api_request",
    [
        {**rest("/api/states"), "headers": {"Host": "evil"}},
        ws("get_states", id=100),
        ws("get_states", type="execute_script"),
        ws("get_states", command="execute_script"),
        ws("auth", access_token="leak"),
        rest("/api/states", body={"not": "a read"}),
    ],
)
def test_protocol_overrides_are_rejected(api_request):
    with pytest.raises(ValueError):
        normalize(api_request)


async def test_exact_approval_expiry_replay_and_unknown_routes(gateway):
    request = ws("custom/operate", arbitrary_fields={"foo": 42})
    p = gateway.propose(request)
    gateway.ha.ws.assert_not_called()
    with pytest.raises(ValueError, match="digest"):
        await gateway.apply(p["proposal_id"], "wrong", request)
    assert gateway.reviews.status(p["proposal_id"])["status"] == "pending"
    result = await gateway.apply(p["proposal_id"], p["digest"], request)
    assert result["status"] == "applied"
    gateway.ha.ws.assert_awaited_once_with(
        "custom/operate", arbitrary_fields={"foo": 42}
    )
    with pytest.raises(ValueError, match="consumed"):
        await gateway.apply(p["proposal_id"], p["digest"], request)
    p = gateway.propose(request)
    with gateway.reviews.db() as db:
        db.execute("UPDATE proposals SET created=0 WHERE id=?", (p["proposal_id"],))
    with pytest.raises(ValueError, match="expired"):
        await gateway.apply(p["proposal_id"], p["digest"], request)


async def test_request_or_origin_change_cannot_reuse_approval(gateway):
    request = ws("custom/operate", amount=1)
    p = gateway.propose(request)
    with pytest.raises(ValueError, match="changed"):
        await gateway.apply(
            p["proposal_id"], p["digest"], ws("custom/operate", amount=2)
        )
    gateway.ha.ws.assert_not_called()
    p = gateway.propose(request)
    gateway.settings.ha_url = "http://different.invalid"
    with pytest.raises(ValueError, match="changed"):
        await gateway.apply(p["proposal_id"], p["digest"], request)
    gateway.ha.ws.assert_not_called()


async def test_write_switch_does_not_remove_reads_or_existing_automation_controls(
    gateway,
):
    gateway.settings.api_writes_enabled = False
    await gateway.read(ws("get_config"))
    with pytest.raises(ValueError, match="ALLOW_HA_API_WRITES"):
        await gateway.control(
            ws(
                "call_service",
                domain="light",
                service="turn_on",
                target={"entity_id": "light.a"},
            )
        )
    await gateway.control(ws("call_service", domain="automation", service="reload"))
    p = gateway.propose(ws("custom/write"))
    with pytest.raises(ValueError, match="disabled"):
        await gateway.apply(p["proposal_id"], p["digest"], p["request"])


async def test_failed_apply_is_consumed_and_audited_without_body(gateway):
    request = ws("custom/operate", message="private payload")
    p = gateway.propose(request)
    gateway.ha.ws.side_effect = HAError("transport")
    with pytest.raises(HAError):
        await gateway.apply(p["proposal_id"], p["digest"], request)
    assert gateway.reviews.status(p["proposal_id"])["status"] == "failed_or_uncertain"
    audit = gateway.audit()
    assert audit["items"][0]["status"] == "failed_or_uncertain"
    assert "private payload" not in json.dumps(audit)
    with pytest.raises(ValueError, match="consumed"):
        await gateway.apply(p["proposal_id"], p["digest"], request)
    assert gateway.ha.ws.await_count == 1


async def test_redact_before_select_and_paginate(gateway):
    gateway.ha.ws.return_value = {
        "secret": "do not show",
        "rows": [{"n": i, "access_token": "secret"} for i in range(5)],
    }
    result = await gateway.read(ws("get_config"), select="/rows", offset=1, limit=2)
    assert result["data"]["next_offset"] == 3
    assert result["data"]["items"][0] == {"n": 1, "access_token": "<secret>"}
    assert (await gateway.read(ws("get_config"), select="/secret"))[
        "data"
    ] == "<secret>"
    gateway.ha.ws.reset_mock()
    with pytest.raises(ValueError):
        await gateway.read(ws("get_config"), select="bad-pointer")
    gateway.ha.ws.assert_not_called()


@pytest.mark.parametrize(
    "body",
    [
        {"password": "hidden"},
        {"api_key": "hidden"},
        {"value": "private-ha-credential"},
        {"value": "<secret>"},
    ],
)
def test_credentials_and_placeholders_never_stored_in_review(gateway, body):
    with pytest.raises(ValueError):
        gateway.propose(rest("/api/custom/write", "POST", body))
    with gateway.reviews.db() as db:
        assert db.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 0


async def test_http_images_json_text_empty_redirects_and_no_retry(gateway, monkeypatch):
    img = io.BytesIO()
    Image.new("RGB", (640, 480), "blue").save(img, "JPEG")
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer private-ha-credential"
        assert request.url.host == "homeassistant.local"
        if request.url.path.startswith("/api/camera_proxy/"):
            return httpx.Response(
                200, content=img.getvalue(), headers={"content-type": "image/jpeg"}
            )
        if request.url.path == "/api/template":
            return httpx.Response(
                200, text="42", headers={"content-type": "text/plain"}
            )
        if request.url.path == "/api/states":
            return httpx.Response(200, json=[{"access_token": "hidden", "state": "on"}])
        if request.url.path == "/api/custom/write":
            return httpx.Response(204)
        return httpx.Response(
            302, headers={"Location": "https://evil.invalid"}, text="private-body"
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(handler), **kw),
    )
    result = await gateway.read(rest("/api/camera_proxy/camera.test"), max_edge=256)
    assert [c.type for c in result] == ["text", "image"]
    assert json.loads(result[0].text)["width"] == 256
    assert (await gateway.read(rest("/api/template", "POST", {"template": "42"})))[
        "data"
    ] == "42"
    assert (await gateway.read(rest("/api/states")))["data"]["items"][0][
        "access_token"
    ] == "<secret>"
    p = gateway.propose(rest("/api/custom/write", "POST", {}))
    result = await gateway.apply(p["proposal_id"], p["digest"], p["request"])
    assert result["response"]["status"] == 204
    with pytest.raises(HAError, match="302"):
        await gateway.read(rest("/api/config"))
    assert len(calls) == 5


async def test_known_subscription_read_and_unknown_requires_review(gateway):
    request = {
        **ws("subscribe_entities", entity_ids=["sensor.a"]),
        "observe_seconds": 1,
        "max_events": 5,
    }
    gateway.ha.ws_observe.return_value = {
        "events": [{"access_token": "hidden", "value": 4}],
        "ended_by": "duration",
    }
    result = await gateway.read(request)
    assert result["data"]["events"][0]["access_token"] == "<secret>"
    gateway.ha.ws_observe.assert_awaited_once_with(
        "subscribe_entities", {"entity_ids": ["sensor.a"]}, 1, 5
    )
    request["command"] = "custom/subscribe_and_operate"
    with pytest.raises(ValueError, match="Approval required"):
        await gateway.read(request)
    proposal = gateway.propose(request)
    result = await gateway.apply(proposal["proposal_id"], proposal["digest"], request)
    assert result["status"] == "applied"
    assert gateway.ha.ws_observe.await_count == 2


@pytest.mark.parametrize(
    "seconds,max_events",
    [(0, 10), (21, 10), (-1, 10), (1, 0), (1, 101), (True, 1), (1, False), (1.5, 10)],
)
def test_invalid_observation_cannot_contact_server(seconds, max_events):
    with pytest.raises(ValueError):
        normalize(
            {
                **ws("subscribe_events"),
                "observe_seconds": seconds,
                "max_events": max_events,
            }
        )
