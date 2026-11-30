import base64
import io
import json

import httpx
import pytest
from hassio_mcp.cameras import Cameras, image_result
from hassio_mcp.config import Settings
from hassio_mcp.ha import HAError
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
