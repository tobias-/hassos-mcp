import pytest
from hassio_mcp.config import Settings
from hassio_mcp.integrations import ExternalServices
from hassio_mcp.wled import read_wled


async def test_wled_routes_and_preset_pagination(monkeypatch):
    services = ExternalServices(
        Settings(
            external_services=[{"name": "led", "kind": "wled", "url": "http://led"}]
        )
    )
    seen = []

    async def request(profile, path):
        seen.append(path)
        if path == "/presets.json":
            return {"1": {"n": "one"}, "2": {"playlist": {"ps": [1]}}}
        return {"nw": {"ins": [{"psk": "private"}]}, "sync": True}

    monkeypatch.setattr(services, "request", request)
    result = await read_wled(services, "led", "presets", 1, 1)
    assert (
        result["data"]["items"][0]["id"] == "2"
        and result["data"]["next_offset"] is None
    )
    result = await read_wled(services, "led", "config")
    assert result["data"]["nw"]["ins"][0]["psk"] == "<secret>"
    with pytest.raises(ValueError):
        await read_wled(services, "led", "win&T=1")
    assert seen == ["/presets.json", "/json/cfg"]
