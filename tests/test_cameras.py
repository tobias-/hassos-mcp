import base64
import io
import json

import httpx
import pytest
from hassio_mcp.cameras import Cameras, image_result
from hassio_mcp.config import Settings
from hassio_mcp.ha import HAError
from hassio_mcp.server import build_server
from mcp.shared.memory import create_connected_server_and_client_session
from PIL import Image


def fixture_image():
    buffer = io.BytesIO()
    Image.new("RGB", (800, 400), "blue").save(
        buffer, "JPEG", comment=b"private metadata"
    )
    return buffer.getvalue()


def test_image_content_resized_and_metadata_removed():
    result = image_result(fixture_image(), "image/jpeg", {"source": "test"}, 256)
    metadata = json.loads(result[0].text)
    assert (metadata["width"], metadata["height"]) == (256, 128)
    image = Image.open(io.BytesIO(base64.b64decode(result[1].data)))
    assert "comment" not in image.info
    with pytest.raises(ValueError):
        image_result(b"<html>error</html>", "text/html", {})
    with pytest.raises(ValueError):
        image_result(b"bad", "image/jpeg", {})


async def test_camera_uses_only_auth_header_and_explicit_entity(monkeypatch):
    class HA:
        async def request(self, method, path):
            assert path == "/api/states/camera.garden"

    seen = []

    def response(request):
        seen.append(request)
        return httpx.Response(
            200, content=fixture_image(), headers={"Content-Type": "image/jpeg"}
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        "hassio_mcp.cameras.httpx.AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(response), **kw),
    )
    manager = Cameras(Settings(ha_url="http://ha", ha_token="private-token"), HA())
    result = await manager.snapshot("camera.garden")
    assert result[1].type == "image" and "private-token" not in result[0].text
    assert str(seen[0].url) == "http://ha/api/camera_proxy/camera.garden"
    assert seen[0].headers["authorization"] == "Bearer private-token"
    with pytest.raises(ValueError):
        await manager.snapshot("camera.garden/../../api")
    monkeypatch.setattr(
        "hassio_mcp.cameras.httpx.AsyncClient",
        lambda **kw: real(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(302, headers={"Location": "https://other"})
            ),
            **kw,
        ),
    )
    with pytest.raises(HAError):
        await manager.snapshot("camera.garden")


async def test_camera_discovery_and_image_through_existing_state_tools(
    tmp_path, monkeypatch
):
    states = [
        {
            "entity_id": name,
            "state": "idle",
            "attributes": {
                "access_token": "private",
                "entity_picture": "/example?token=private",
                "friendly_name": "Camera",
            },
        }
        for name in ("camera.garden", "camera.indoor")
    ]
    sensor = {
        "entity_id": "sensor.outdoor",
        "state": "20",
        "attributes": {"unit_of_measurement": "C"},
    }
    settings = Settings(
        ha_url="http://ha",
        ha_token="test",
        camera_entities=("camera.garden",),
        data_dir=tmp_path,
    )
    paths = []

    def handle(request):
        assert request.headers["authorization"] == "Bearer test"
        path = request.url.path
        paths.append(path)
        if path == "/api/states":
            return httpx.Response(200, json=states + [sensor])
        if path == "/api/states/camera.garden":
            return httpx.Response(200, json=states[0])
        if path == "/api/states/sensor.outdoor":
            return httpx.Response(200, json=sensor)
        assert path == "/api/camera_proxy/camera.garden"
        return httpx.Response(
            200, content=fixture_image(), headers={"Content-Type": "image/jpeg"}
        )

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(handle), **kw),
    )
    async with create_connected_server_and_client_session(
        build_server(settings)
    ) as session:
        listing = await session.call_tool("list_states", {"domain": "camera"})
        assert not listing.isError, listing.content
        garden, indoor = json.loads(listing.content[0].text)["items"]
        assert "private" not in listing.model_dump_json()
        assert garden["attributes"] == {"friendly_name": "Camera"}
        assert "snapshot_request" not in indoor
        state = await session.call_tool("get_state", {"entity_id": "camera.garden"})
        assert (
            state.structuredContent == garden
            and "private" not in state.model_dump_json()
        )
        ordinary = await session.call_tool("get_state", {"entity_id": "sensor.outdoor"})
        assert (
            ordinary.structuredContent == json.loads(ordinary.content[0].text) == sensor
        )
        assert not any("camera_proxy" in path for path in paths)
        call = garden["snapshot_request"]
        image = await session.call_tool(call["tool"], call["arguments"])
        assert (
            not image.isError
            and image.structuredContent["entity_id"] == "camera.garden"
        )
        jpeg = image.content[1]
        assert jpeg.type == "image" and jpeg.mimeType == "image/jpeg"
        with Image.open(io.BytesIO(base64.b64decode(jpeg.data))) as frame:
            assert frame.size == (800, 400) and frame.format == "JPEG"
        count = len(paths)
        for invalid in (
            "camera.indoor#snapshot",
            "sensor.outdoor#snapshot",
            "camera.garden/extra#snapshot",
        ):
            result = await session.call_tool("get_state", {"entity_id": invalid})
            assert result.isError
        assert len(paths) == count
