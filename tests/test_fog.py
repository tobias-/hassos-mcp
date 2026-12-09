from unittest.mock import AsyncMock

from hassio_mcp.config import Settings
from hassio_mcp.fog import Fog, estimate
from hassio_mcp.ha import HAError
from hassio_mcp.integrations import ExternalServices
from hassio_mcp.review import ReviewStore


def test_fog_requires_weather_and_visible_stable_landmarks():
    base = [[40, 20]] * 3
    frame = [[40, 20], [40, 4], [40, 5]]
    wx = {"temperature": 4, "humidity": 97, "wind_speed": 1, "rain_rate": 0}
    assert estimate([frame] * 3, base, wx)["status"] == "dense fog"
    assert estimate([base] * 3, base, wx)["status"] == "clear"
    assert estimate([frame] * 3, base, {**wx, "rain_rate": 1})["status"] == "unknown"
    assert estimate([frame, base, frame], base, wx)["status"] == "unknown"
    assert estimate([[[0, 0]] * 3] * 3, base, wx)["status"] == "unknown"


async def test_worker_resumes_reviewed_plan_without_chat(tmp_path):
    settings = Settings(data_dir=tmp_path, management_writes_enabled=True)
    ha = AsyncMock()
    published = {}

    async def request(method, path, **kwargs):
        if method == "POST":
            published[path] = kwargs["body"]
        elif path not in published:
            raise HAError(404)
        return published.get(path)

    ha.request.side_effect = request

    def start():
        return Fog(ha, ExternalServices(settings), ReviewStore(settings))

    f = start()
    f.calibrate = AsyncMock(
        return_value={"config": {"interval_seconds": 300}, "baseline": {}}
    )
    p = await f.propose({"sample": True})
    assert not published and f.status()["plan"] is None
    await f.apply(p["proposal_id"], p["digest"])
    worker = start()
    worker.evaluate = AsyncMock(return_value={"status": "clear", "confidence": 95})
    await worker.tick()
    assert published["/api/states/sensor.bicycle_fog_status"]["state"] == "clear"
    assert worker.status()["health"]["status"] == "clear"
    p = await f.propose(None)
    await f.apply(p["proposal_id"], p["digest"])
    await worker.tick()
    assert published["/api/states/sensor.bicycle_fog_status"]["state"] == "unavailable"
