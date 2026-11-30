import json

import httpx
import pytest
from hassio_mcp.config import Settings
from hassio_mcp.integrations import ExternalServices, Integrations, redact


@pytest.fixture
def services():
    return ExternalServices(
        Settings(
            external_services=[
                {
                    "name": "net",
                    "kind": "unifi",
                    "url": "https://unifi.test/proxy/network/integration",
                    "token": "private-api-token",
                    "sites": ["site-one"],
                }
            ]
        )
    )


async def test_fixed_unifi_routes_scope_paging_and_redaction(services, monkeypatch):
    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "device",
                        "password": "sensitive",
                        "note": "private-api-token",
                    }
                ],
                "totalCount": 1,
            },
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        "hassio_mcp.integrations.httpx.AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(respond), **kw),
    )
    result = await services.unifi("net", "devices", "site-one", offset=5, limit=10)
    assert "sensitive" not in json.dumps(
        result
    ) and "private-api-token" not in json.dumps(result)
    assert (
        str(seen[0].url)
        == "https://unifi.test/proxy/network/integration/v1/sites/site-one/devices?offset=5&limit=10"
    )
    assert seen[0].headers["x-api-key"] == "private-api-token"
    assert "private-api-token" not in json.dumps(services.inventory())
    for args in [
        ("net", "devices", "other"),
        ("net", "device", "site-one", "../bad"),
        ("https://evil", "sites", ""),
        ("net", "restart", "site-one"),
    ]:
        with pytest.raises(ValueError):
            await services.unifi(*args)
    assert len(seen) == 1


async def test_redirects_and_oversized_bodies_rejected(services, monkeypatch):
    real = httpx.AsyncClient
    response = httpx.Response(302, headers={"Location": "https://attacker.test"})
    count = 0

    def respond(request):
        nonlocal count
        count += 1
        return response

    monkeypatch.setattr(
        "hassio_mcp.integrations.httpx.AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(respond), **kw),
    )
    with pytest.raises(ValueError, match="302"):
        await services.request("net", "/v1/sites")
    assert count == 1
    response = httpx.Response(200, content=b"x" * 101)
    with pytest.raises(ValueError, match="too large"):
        await services.request("net", "/v1/sites", max_bytes=100)


def test_nested_redaction_and_known_credentials(services):
    result = redact(
        {
            "config": {"noise_psk": "key", "community": "public", "auth_key": "abc"},
            "url": "https://x:password@host/?token=abc",
            "text": "Bearer abc private-api-token",
        },
        services.settings,
    )
    assert (
        "password" not in json.dumps(result)
        and "private-api-token" not in json.dumps(result)
        and "abc" not in json.dumps(result)
    )
    assert result["config"]["community"] == "<secret>"


async def test_diagnostics_validates_membership_and_hides_secrets(services):
    class HA:
        async def ws(self, command):
            if command == "config_entries/get":
                return [
                    {
                        "entry_id": "entry",
                        "domain": "unifi",
                        "state": "loaded",
                        "data": {"password": "secret"},
                    }
                ]
            if command == "config/entity_registry/list":
                return []
            if command == "config/device_registry/list":
                return [{"id": "dev", "config_entries": ["entry"]}]
            raise AssertionError(command)

        async def request(self, method, path):
            assert path == "/api/diagnostics/config_entry/entry/device/dev"
            return {"data": {"password": "secret", "state": "connected"}}

    mgr = Integrations(services.settings, HA(), services)
    assert "password" not in json.dumps(await mgr.inspect("entry"))
    assert (await mgr.diagnostics("entry", "dev"))["data"]["data"][
        "password"
    ] == "<secret>"
    with pytest.raises(ValueError):
        await mgr.diagnostics("entry", "other")


async def test_unifi_client_details_stay_within_allowed_site(services, monkeypatch):
    calls = []

    async def request(profile, path, params=None):
        calls.append(path)
        return {"id": "client-one", "type": "WIRELESS"}

    monkeypatch.setattr(services, "request", request)
    result = await services.unifi("net", "client", "site-one", client_id="client-one")
    assert result["data"]["id"] == "client-one"
    assert calls == ["/v1/sites/site-one/clients/client-one"]
    with pytest.raises(ValueError):
        await services.unifi("net", "client", "site-one", client_id="../other")
    assert len(calls) == 1
