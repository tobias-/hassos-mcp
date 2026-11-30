"""Bounded Prometheus query and metadata APIs, excluding admin and reload endpoints."""

from datetime import datetime
from urllib.parse import quote

from ruamel.yaml import YAML

from .ha import time_range
from .integrations import bounded, paginate, redact


class Prometheus:
    def __init__(self, services):
        self.services = services

    async def call(self, profile, route, params=None):
        self.services.profile(profile, "prometheus")
        data = await self.services.request(profile, "/api/v1/" + route, params=params)
        if data.get("status") != "success":
            raise ValueError(
                "Prometheus query rejected; check syntax, permissions, or timeout. Backend error text withheld."
            )
        return data["data"]

    async def query(self, profile, query, start="", end="", step_seconds=60, limit=100):
        if not query.strip() or len(query) > 8192:
            raise ValueError("Use a nonempty PromQL expression up to 8192 characters.")
        if not 1 <= limit <= 1000:
            raise ValueError("Limit must be 1–1000 series.")
        params = {"query": query, "timeout": "15s", "limit": limit + 1}
        route = "query"
        if start or end:
            start, end = time_range(start, end)
            seconds = (
                datetime.fromisoformat(end) - datetime.fromisoformat(start)
            ).total_seconds()
            if not 1 <= step_seconds <= 86400 or seconds / step_seconds > 10000:
                raise ValueError(
                    "Choose a 1–86400 second step and at most 10000 samples per series."
                )
            route = "query_range"
            params.update(start=start, end=end, step=step_seconds)
        data = await self.call(profile, route, params)
        truncated = False
        if data.get("resultType") in ("matrix", "vector"):
            truncated = len(data["result"]) > limit
            data["result"] = data["result"][:limit]
        return bounded(
            {
                "data": redact(data, self.services.settings),
                "truncated": truncated,
                "coverage": "Prometheus stored samples and configured retention. Range queries evaluate PromQL at steps, not raw HA state changes. Output capped at 256 KiB; narrow range/series if exceeded.",
            }
        )

    async def inspect(
        self,
        profile,
        operation,
        selector="",
        label="",
        start="",
        end="",
        offset=0,
        limit=100,
    ):
        params = {"limit": 10001}
        if start or end:
            start, end = time_range(start, end)
            params.update(start=start, end=end)
        if selector:
            if len(selector) > 4096:
                raise ValueError("Selector too long.")
            params["match[]"] = selector
        routes = {
            "targets": "targets",
            "metrics": "label/__name__/values",
            "labels": "labels",
            "series": "series",
            "config": "status/config",
            "build": "status/buildinfo",
        }
        if operation == "label_values":
            import re

            if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,127}", label):
                raise ValueError("Use a Prometheus label name.")
            route = "label/" + quote(label, safe="") + "/values"
        elif operation in routes:
            route = routes[operation]
        else:
            raise ValueError(
                "Select targets, metrics, labels, label_values, series, config or build."
            )
        if operation == "series" and (not selector or not start or not end):
            raise ValueError(
                "Series discovery requires a selector and bounded start/end."
            )
        data = await self.call(profile, route, params)
        if operation == "config":
            # Never return the raw YAML string: secrets may be nested in it.
            try:
                data = YAML(typ="safe").load(data["yaml"])
            except Exception:
                raise ValueError(
                    "Cannot parse Prometheus configuration safely."
                ) from None
        data = redact(data, self.services.settings)
        if operation == "targets":
            data = {
                key: paginate(data.get(key, []), offset, limit)
                for key in ("activeTargets", "droppedTargets")
            }
        elif isinstance(data, list):
            data = paginate(data, offset, limit)
        return bounded(
            {
                "data": data,
                "redacted": True,
                "note": "Configuration is an inspection-only parsed view; credential values are replaced by <secret>. No reload, deletion or admin API is called.",
            }
        )
