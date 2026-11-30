import pytest
from hassio_mcp.config import Settings
from hassio_mcp.integrations import ExternalServices
from hassio_mcp.prometheus import Prometheus


@pytest.fixture
def manager(monkeypatch):
    services = ExternalServices(
        Settings(
            external_services=[
                {"name": "p", "kind": "prometheus", "url": "http://prom"}
            ]
        )
    )
    calls = []

    async def request(profile, path, params=None):
        calls.append((path, params))
        if path.endswith("config"):
            return {
                "status": "success",
                "data": {
                    "yaml": "scrape_configs:\n- basic_auth:\n    password: private\n  job_name: job"
                },
            }
        if path.endswith("targets"):
            return {
                "status": "success",
                "data": {"activeTargets": [{"health": "up"}, {"health": "down"}]},
            }
        return {
            "status": "success",
            "data": {
                "resultType": "vector",
                "result": [{"value": [1, "2"]}, {"value": [1, "3"]}],
            },
        }

    monkeypatch.setattr(services, "request", request)
    return Prometheus(services), calls


async def test_query_ranges_limits_and_routes(manager):
    p, calls = manager
    result = await p.query("p", "up", limit=1)
    assert result["truncated"] and len(result["data"]["result"]) == 1
    await p.query("p", "up", "2026-11-01T00:00:00Z", "2026-11-01T01:00:00Z", 60)
    assert calls[-1][0] == "/api/v1/query_range" and calls[-1][1]["timeout"] == "15s"
    with pytest.raises(ValueError):
        await p.query("p", "up", "2026-11-01T00:00:00Z", "2026-11-30T00:00:00Z", 1)
    with pytest.raises(ValueError):
        await p.inspect("p", "series")
    assert len(calls) == 2


async def test_config_yaml_is_parsed_before_redaction(manager):
    p, _ = manager
    result = await p.inspect("p", "config")
    assert result["data"]["scrape_configs"][0]["basic_auth"]["password"] == "<secret>"
    result = await p.inspect("p", "targets", limit=1)
    assert result["data"]["activeTargets"]["next_offset"] == 1
