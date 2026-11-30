import io
import json

import pytest
from hassio_mcp.config import Settings
from hassio_mcp.frigate import Frigate
from hassio_mcp.integrations import ExternalServices
from PIL import Image


async def test_camera_scope_gaps_and_event_membership(monkeypatch):
    svc = ExternalServices(
        Settings(
            external_services=[
                {
                    "name": "f",
                    "kind": "frigate",
                    "url": "http://nvr",
                    "cameras": ["garden"],
                }
            ]
        )
    )
    mgr = Frigate(svc)
    calls = []
    image = io.BytesIO()
    Image.new("RGB", (128, 128)).save(image, "JPEG")

    async def request(profile, path, **kwargs):
        calls.append(path)
        if path.startswith("/api/events/"):
            return {"camera": "other"}
        if "/recordings/" in path:
            if len(calls) == 1:
                raise ValueError("404")
            return image.getvalue(), "image/jpeg"
        return [
            {"camera": "garden", "start_time": 1, "end_time": 2, "path": "private/file"}
        ]

    monkeypatch.setattr(svc, "request", request)
    with pytest.raises(ValueError):
        await mgr.frames("f", "other", "2026-11-01T00:00:00Z", "2026-11-01T01:00:00Z")
    assert not calls
    result = await mgr.frames(
        "f", "garden", "2026-11-01T00:00:00Z", "2026-11-01T01:00:00Z", 2
    )
    assert "error" in json.loads(result[0].text) and result[-1].type == "image"
    result = await mgr.history(
        "f", "garden", "2026-11-01T00:00:00Z", "2026-11-01T01:00:00Z"
    )
    assert "path" not in result["items"][0]
    with pytest.raises(ValueError, match="belong"):
        await mgr.event_snapshot("f", "garden", "123.456-event")
    assert not any("/snapshot.jpg" in p and "/events/" in p for p in calls)
