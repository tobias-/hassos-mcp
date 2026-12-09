import asyncio
import json

import httpx
import pytest
from hassio_mcp.config import Settings
from hassio_mcp.ha import HAError, HomeAssistant
from websockets.asyncio.server import serve


async def test_rest_auth_no_redirects_and_private_errors(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["Authorization"] == "Bearer test-secret"
        if request.url.path == "/api/states":
            return httpx.Response(
                200, json=[{"entity_id": "sensor.test", "state": "42"}]
            )
        return httpx.Response(
            302,
            headers={"location": "https://untrusted.invalid/"},
            text="private server error",
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )
    ha = HomeAssistant(Settings(ha_token="test-secret"))
    assert (await ha.states())[0]["state"] == "42"
    with pytest.raises(HAError) as exc:
        await ha.request("GET", "/redirect")
    assert "private server error" not in str(exc.value)
    assert len(calls) == 2


async def test_websocket_auth_and_command_dispatch():
    observed = []

    async def handler(ws):
        await ws.send(json.dumps({"type": "auth_required"}))
        observed.append(json.loads(await ws.recv()))
        await ws.send(json.dumps({"type": "auth_ok"}))
        command = json.loads(await ws.recv())
        observed.append(command)
        await ws.send(
            json.dumps(
                {
                    "id": command["id"],
                    "success": True,
                    "result": {"config": {"alias": "Test"}},
                }
            )
        )

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ha = HomeAssistant(
            Settings(ha_url=f"http://127.0.0.1:{port}", ha_token="test-secret")
        )
        result = await ha.ws("automation/config", entity_id="automation.test")
    assert result["config"]["alias"] == "Test"
    assert observed[0] == {"type": "auth", "access_token": "test-secret"}
    assert observed[1] == {
        "id": 1,
        "type": "automation/config",
        "entity_id": "automation.test",
    }


async def test_websocket_redirect_never_receives_ha_credentials():
    from http import HTTPStatus

    from websockets.exceptions import InvalidStatus

    contacted = []

    async def destination(ws):
        contacted.append(True)
        await ws.close()

    async with serve(destination, "127.0.0.1", 0) as target:
        target_port = target.sockets[0].getsockname()[1]

        def redirect(connection, request):
            response = connection.respond(HTTPStatus.FOUND, "redirect")
            response.headers["Location"] = f"ws://127.0.0.1:{target_port}/api/websocket"
            return response

        async with serve(
            destination, "127.0.0.1", 0, process_request=redirect
        ) as origin:
            port = origin.sockets[0].getsockname()[1]
            ha = HomeAssistant(
                Settings(ha_url=f"http://127.0.0.1:{port}", ha_token="secret")
            )
            with pytest.raises(InvalidStatus):
                await ha.ws("get_config")
    assert not contacted


@pytest.mark.parametrize(
    "mode,ended_by",
    [
        ("events", "max_events"),
        ("quiet", "duration"),
        ("big", "byte_limit"),
        ("close", "disconnected"),
    ],
)
async def test_real_bounded_subscription_closes_connection(mode, ended_by):
    closed = asyncio.Event()
    observed = []

    async def handler(ws):
        try:
            await ws.send(json.dumps({"type": "auth_required"}))
            auth = json.loads(await ws.recv())
            assert auth["access_token"] == "private-token"
            await ws.send(json.dumps({"type": "auth_ok"}))
            cmd = json.loads(await ws.recv())
            observed.append(cmd)
            await ws.send(
                json.dumps({"id": 1, "type": "result", "success": True, "result": None})
            )
            if mode == "events":
                for n in range(3):
                    await ws.send(
                        json.dumps({"id": 1, "type": "event", "event": {"n": n}})
                    )
            if mode == "big":
                await ws.send(
                    json.dumps({"id": 1, "type": "event", "event": "x" * (200 * 1024)})
                )
            if mode == "close":
                await ws.close()
            await ws.wait_closed()
        finally:
            closed.set()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ha = HomeAssistant(
            Settings(ha_url=f"http://127.0.0.1:{port}", ha_token="private-token")
        )
        result = await ha.ws_observe(
            "subscribe_events", {"event_type": "state_changed"}, 1, 2
        )
        await asyncio.wait_for(closed.wait(), 2)
    assert result["ended_by"] == ended_by
    assert len(result["events"]) == (2 if mode == "events" else 0)
    assert observed == [
        {"id": 1, "type": "subscribe_events", "event_type": "state_changed"}
    ]


async def test_subscription_rejection_does_not_report_success():
    async def handler(ws):
        await ws.send(json.dumps({"type": "auth_required"}))
        await ws.recv()
        await ws.send(json.dumps({"type": "auth_ok"}))
        await ws.recv()
        await ws.send(
            json.dumps({"id": 1, "type": "event", "event": {"not": "acknowledgment"}})
        )
        await ws.send(
            json.dumps(
                {
                    "id": 1,
                    "type": "result",
                    "success": False,
                    "error": {"code": "not_allowed"},
                }
            )
        )
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ha = HomeAssistant(
            Settings(ha_url=f"http://127.0.0.1:{port}", ha_token="private-token")
        )
        with pytest.raises(HAError, match="not_allowed"):
            await ha.ws_observe("subscribe_events", {}, 1, 10)
