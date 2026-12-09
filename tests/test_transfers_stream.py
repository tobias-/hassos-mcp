import asyncio
import io
from unittest.mock import AsyncMock

import httpx
import pytest
from hassio_mcp.api_gateway import APIGateway
from hassio_mcp.camera_stream import CameraStreams
from hassio_mcp.cameras import Cameras
from hassio_mcp.config import Settings
from hassio_mcp.review import ReviewStore
from hassio_mcp.transfers import Transfers
from PIL import Image


async def test_reviewed_transfers(tmp_path, monkeypatch):
    monkeypatch.setenv("HA_TRANSFER_DIR", str(tmp_path / "transfer"))
    settings = Settings(
        data_dir=tmp_path / "state", ha_token="fixture-token", api_writes_enabled=True
    )
    t = Transfers(APIGateway(settings, None, ReviewStore(settings)))
    uploaded = []
    blob = b"binary\x00archive\xff"

    def handler(req):
        assert req.headers["authorization"] == "Bearer fixture-token"
        if req.method == "POST":
            uploaded.append(req.content)
            assert blob in req.content and b'name="file"' in req.content
            return httpx.Response(200, json={"file_id": "fixture"})
        return httpx.Response(
            200, content=blob, headers={"content-type": "application/octet-stream"}
        )

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
    )
    staged = t.directory("inbox") / "archive.tar"
    staged.write_bytes(blob)

    async def proposal():
        return await t.propose_upload(
            "archive.tar", "/api/file_upload", "file", {}, "POST", {}
        )

    p = await proposal()
    staged.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        await t.apply_upload(p["proposal_id"], p["digest"], p["after"])
    assert not uploaded
    staged.write_bytes(blob)
    p = await proposal()
    result = await t.apply_upload(p["proposal_id"], p["digest"], p["after"])
    assert result["result"]["file_id"] == "fixture"
    with pytest.raises(ValueError, match="consumed"):
        await t.apply_upload(p["proposal_id"], p["digest"], p["after"])
    p = t.propose_download("/api/backup/download/test", "saved.tar", {})
    await t.apply_download(p["proposal_id"], p["digest"], p["after"])
    assert (t.directory("outbox") / "saved.tar").read_bytes() == blob
    p = t.propose_download("/api/backup/download/test", "saved.tar", {})
    with pytest.raises(ValueError, match="already"):
        await t.apply_download(p["proposal_id"], p["digest"], p["after"])
    with pytest.raises(ValueError):
        t.propose_download("/api/backup/download/test", "../escape", {})
    staged.unlink()
    staged.symlink_to(tmp_path)
    with pytest.raises(OSError):
        await proposal()


@pytest.mark.parametrize("boundary", ["frame", "--frame"])
async def test_esphome_images_and_continuous_stream(monkeypatch, boundary):
    img = io.BytesIO()
    Image.new("RGB", (640, 480), "green").save(img, "JPEG")
    jpeg = img.getvalue()

    class MJPEG(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"--frame\r\n"
            while True:
                for chunk in (
                    b"Content-Type: image/jpeg\r\n\r\n",
                    jpeg[:30],
                    jpeg[30:],
                    b"\r\n--frame\r\n",
                ):
                    yield chunk
                await asyncio.sleep(0.01)

    calls = []

    def handler(req):
        assert req.headers["authorization"] == "Bearer fixture-token"
        calls.append(req.url.path)
        if "proxy_stream" in req.url.path:
            return httpx.Response(
                200,
                stream=MJPEG(),
                headers={
                    "Content-Type": f"multipart/x-mixed-replace; boundary={boundary}"
                },
            )
        return httpx.Response(200, content=jpeg, headers={"Content-Type": "image/jpeg"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    settings = Settings(ha_token="fixture-token")
    ha = AsyncMock()
    ha.ws.side_effect = lambda command: (
        [{"platform": "esphome", "entity_id": "camera.water", "device_id": "a"}]
        if "entity_registry" in command
        else [{"id": "a", "name": "Water meter"}]
    )
    images = Cameras(settings, ha)
    blocks = await images.esphome_snapshot("Water meter", 320)
    assert blocks[1].type == "image"
    streams = CameraStreams(settings)
    opened = await streams.open("camera.water")
    handle = opened["stream_id"]
    import json

    a = await streams.frame(handle, 0, 320)
    b = await streams.frame(handle, json.loads(a[0].text)["sequence"], 320)
    assert b[1].type == "image" and json.loads(b[0].text)["width"] == 320
    await streams.close(handle)
    with pytest.raises(ValueError, match="closed"):
        await streams.frame(handle, 0, 320)
    assert calls == [
        "/api/camera_proxy/camera.water",
        "/api/camera_proxy_stream/camera.water",
    ]
