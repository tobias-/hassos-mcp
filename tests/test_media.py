import base64
import hashlib
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from hassio_mcp.config import Settings
from hassio_mcp.media import MediaLibrary
from hassio_mcp.server import build_server
from mcp.shared.memory import create_connected_server_and_client_session


def row(identifier, title, *, folder=False):
    return {
        "media_content_id": identifier,
        "title": title,
        "media_class": "directory" if folder else "video",
        "can_expand": folder,
        "can_play": not folder,
    }


async def test_media_over_mcp(tmp_path, monkeypatch):
    monkeypatch.setenv("HA_TRANSFER_DIR", str(tmp_path / "transfers"))
    monkeypatch.setattr("hassio_mcp.media.INLINE_LIMIT", 4)
    settings = Settings(
        data_dir=tmp_path,
        ha_url="http://supervisor/core",
        media_base_url="http://ha:8123",
        ha_token="supervisor-secret",
        media_provider_origins=("https://nvr.test",),
        api_writes_enabled=True,
    )
    ha = AsyncMock()
    source = "media-source://media_source"
    nvr = "media-source://fixture/events"
    clip = nvr + "/clip"

    def ws(command, media_content_id):
        if command == "media_source/browse_media":
            if media_content_id == "":
                return {
                    "children": [
                        row(source, "My media", folder=True),
                        row(nvr, "Recorder", folder=True),
                    ]
                }
            if media_content_id == source:
                return {"children": [row(source + "/local/photo.png", "photo.png")]}
            assert media_content_id == nvr
            return {"children": [row(clip, "clip.mp4")]}
        assert command == "media_source/resolve_media"
        if media_content_id == clip:
            return {
                "url": "https://nvr.test/event?token=hidden",
                "mime_type": "video/mp4",
            }
        assert media_content_id == source + "/local/photo.png"
        return {
            "url": "/media/local/photo.png?authSig=hidden",
            "mime_type": "image/png",
        }

    ha.ws.side_effect = ws
    requests = []

    def handler(req):
        requests.append(req.url.path)
        assert "authorization" not in req.headers
        if req.url.host == "ha":
            assert (
                req.url.path == "/media/local/photo.png"
                and req.url.params["authSig"] == "hidden"
            )
            return httpx.Response(
                200, content=b"png", headers={"content-type": "image/png"}
            )
        assert req.url.host == "nvr.test"
        if req.url.path == "/event":
            return httpx.Response(302, headers={"Location": "/original.mp4"})
        return httpx.Response(
            200,
            content=b"original clip",
            headers={"content-type": "application/octet-stream"},
        )

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
    )
    async with create_connected_server_and_client_session(
        build_server(settings, ha)
    ) as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert all(
            tools[name].annotations.readOnlyHint
            for name in ("media_browse", "media_download", "media_read_chunk")
        )

        async def call(tool, **kw):
            result = await session.call_tool(tool, kw)
            assert not result.isError, result.content
            return result.content

        async def info(tool, **kw):
            return json.loads((await call(tool, **kw))[0].text)

        async def child(parent):
            return (await info("media_browse", item=parent))["items"][0]["item"]

        root = await info("media_browse", limit=1)
        assert root["next_offset"] == 1
        photo = await child(root["items"][0]["item"])
        metadata, image = await call("media_download", item=photo)
        assert base64.b64decode(image.data) == b"png" and image.mimeType == "image/png"
        remote = await child((await info("media_browse", offset=1))["items"][0]["item"])
        manifest = await info("media_download", item=remote)
        assert "hidden" not in str(manifest)
        handle = manifest["download_id"]
        blob = bytearray()
        offset = 0
        while offset is not None:
            data, resource = await call(
                "media_read_chunk", download_id=handle, offset=offset, length=4
            )
            assert json.loads(data.text)["offset"] == len(blob)
            blob.extend(base64.b64decode(resource.resource.blob))
            offset = json.loads(data.text)["next_offset"]
        assert (
            blob == b"original clip"
            and hashlib.sha256(blob).hexdigest() == manifest["sha256"]
        )
        assert requests.count("/event") == 1
        proposal = await info(
            "ha_propose_media_download", item=remote, filename="clip.mp4"
        )
        assert (
            "hidden" not in str(proposal)
            and not (tmp_path / "transfers/outbox/clip.mp4").exists()
        )
        saved = await info(
            "ha_apply_download",
            proposal_id=proposal["proposal_id"],
            approved_digest=proposal["digest"],
            transfer=proposal["after"],
        )
        assert (
            saved["sha256"] == manifest["sha256"]
            and (tmp_path / "transfers/outbox/clip.mp4").read_bytes() == blob
        )


async def test_media_only_fetches_browsed_items_and_trusted_origins(
    tmp_path, monkeypatch
):
    media = MediaLibrary(
        Settings(data_dir=tmp_path, camera_entities=("camera.entry",)), AsyncMock()
    )
    with pytest.raises(ValueError, match="Browse"):
        await media.download("https://anything/")
    denied = media.describe(row("media-source://camera/camera.private", "Private"))
    with pytest.raises(ValueError, match="allowlist"):
        await media.download(denied["item"])
    item = media.describe(row("media-source://integration/file", "File"))["item"]
    media.ha.ws.return_value = {"url": "/api/integration/clip?authSig=private"}
    client = httpx.AsyncClient

    def redirect(req):
        assert req.url.host == "homeassistant.local"
        return httpx.Response(
            302, headers={"location": "https://external.test/file?token=private"}
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(redirect), **kw),
    )
    with pytest.raises(ValueError, match="media_provider_origins") as exc:
        await media.download(item)
    assert "private" not in str(exc.value)
    for url in (
        "file:///etc/passwd",
        "//outside.test/path",
        "https://user:pass@example.org/",
    ):
        media.ha.ws.return_value = {"url": url}
        with pytest.raises(ValueError, match="downloadable"):
            await media.download(item)
    assert media.active == 0 and not media.downloads
