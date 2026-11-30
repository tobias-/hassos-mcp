import pytest
from hassio_mcp.config import Settings
from hassio_mcp.esphome_runtime import ESPHomeRuntime
from hassio_mcp.ha import HAError


class HA:
    available = None

    async def ws(self, command):
        if command == "config_entries/get":
            return [
                {
                    "entry_id": "proxy-id",
                    "domain": "esphome",
                    "title": "BT proxy",
                    "state": "loaded",
                }
            ]
        return [{"entity_id": "sensor.proxy", "config_entry_id": "proxy-id"}]

    async def states(self):
        return [
            {
                "entity_id": "sensor.proxy",
                "state": "23",
                "last_updated": "2026-11-30T00:00:00Z",
            }
        ]

    async def request(self, method, path):
        if self.available is None:
            raise HAError(404)
        return {
            "data": {
                "config": {"noise_psk": "private"},
                "bluetooth": {
                    "available": self.available,
                    "connections_free": 2,
                    "connections_limit": 3,
                    "scanner": {"last_seen": 123},
                },
            }
        }


async def test_workerless_status_does_not_infer_online_from_entity_or_registry(
    tmp_path,
):
    ha = HA()
    runtime = ESPHomeRuntime(Settings(data_dir=tmp_path), ha)
    result = await runtime.status("BT proxy")
    assert result["success"] and result["status"] == "unknown"
    assert result["ha_availability"] == "available" and result["diagnostic_error"]
    ha.available = True
    result = await runtime.status("proxy-id")
    assert result["status"] == "online" and result["bluetooth"]["connections_free"] == 2
    assert result["diagnostics"]["config"]["noise_psk"] == "<secret>"
    ha.available = False
    assert (await runtime.status("bt-proxy.yaml"))["status"] == "unknown"
    with pytest.raises(ValueError, match="unique"):
        await runtime.status("../unknown")
