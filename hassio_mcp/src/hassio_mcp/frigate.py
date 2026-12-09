"""Read-only historical Frigate camera access with explicit camera scoping."""

import asyncio
import json
import re
from datetime import UTC, datetime

from mcp.types import TextContent

from .cameras import FrameBudget, image_result
from .ha import time_range
from .integrations import bounded, name, paginate, redact


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Use ISO timestamps with an explicit timezone.")
    if not 0 <= dt.timestamp() <= datetime.now(UTC).timestamp() + 60:
        raise ValueError("Select a historical timestamp, not a future time.")
    return dt.timestamp()


class Frigate:
    def __init__(self, services):
        self.services = services
        self.budget = FrameBudget()

    def camera(self, profile, camera):
        p = self.services.profile(profile, "frigate")
        name(camera)
        if camera not in p.get("cameras", []):
            raise ValueError(
                "Select a camera explicitly allowlisted in this Frigate profile."
            )
        return p

    def cameras(self, profile):
        p = self.services.profile(profile, "frigate")
        return {
            "cameras": p.get("cameras", []),
            "note": "Configured camera names, not proof of recording availability. Use history to discover retained segments/events.",
        }

    async def history(
        self, profile, camera, start, end, kind="recordings", offset=0, limit=100
    ):
        self.camera(profile, camera)
        start, end = time_range(start, end, max_days=1)
        after, before = timestamp(start), timestamp(end)
        if not 0 <= offset <= 10000 or not 1 <= limit <= 500:
            raise ValueError("Use offset 0–10000 and limit 1–500.")
        if kind == "recordings":
            data = await self.services.request(
                profile,
                f"/api/{camera}/recordings",
                params={"after": after, "before": before},
            )
            # Exclude backend paths; timestamps and counters suffice to locate frames.
            data = [
                {
                    k: v
                    for k, v in row.items()
                    if k
                    in (
                        "id",
                        "camera",
                        "start_time",
                        "end_time",
                        "duration",
                        "motion",
                        "objects",
                        "segment_size",
                    )
                }
                for row in data
            ]
            result = paginate(data, offset, limit)
        elif kind == "events":
            if offset:
                raise ValueError(
                    "Events use a before-time cursor, not offset; pass next_before as the next end."
                )
            data = await self.services.request(
                profile,
                "/api/events",
                params={
                    "camera": camera,
                    "after": after,
                    "before": before,
                    "limit": limit + 1,
                    "include_thumbnails": 0,
                },
            )
            data = [row for row in data if row.get("camera") == camera]
            result = {
                "items": data[:limit],
                "truncated": len(data) > limit,
                "next_before": datetime.fromtimestamp(
                    data[limit - 1]["start_time"], UTC
                ).isoformat()
                if len(data) > limit
                else None,
                "pagination_note": "Time cursor may overlap or omit events with identical start times; narrow windows and deduplicate IDs.",
            }
        else:
            raise ValueError("Choose recordings or events.")
        return bounded(
            {
                **redact(result, self.services.settings),
                "coverage": "Retained Frigate data only; recording mode, gaps, retention and camera permissions apply. Empty results are not evidence of clear weather.",
            }
        )

    async def frame_at(self, profile, camera, at, max_edge=1280, crop=None):
        self.camera(profile, camera)
        when = timestamp(at)
        self.budget.take()
        try:
            raw, mime = await self.services.request(
                profile,
                f"/api/{camera}/recordings/{when:.6f}/snapshot.jpg",
                binary=True,
                max_bytes=8 * 1024 * 1024,
            )
        except ValueError as exc:
            message = str(exc)
            if "HTTP 404" in message:
                stats = await self.services.request(profile, "/api/stats")
                if camera not in stats.get("cameras", {}):
                    raise ValueError(
                        "Camera unavailable on this Frigate instance"
                    ) from None
                raise ValueError(
                    "No recording retained for this camera at the requested time"
                ) from None
            if "HTTP 401" in message or "HTTP 403" in message:
                raise ValueError("Frigate authorization failed") from None
            raise
        return image_result(
            raw,
            mime,
            {"camera": camera, "requested_at": at, "source": "frigate_recording"},
            max_edge,
            crop,
        )

    async def frames(self, profile, camera, start, end, samples=3, max_edge=1280):
        self.camera(profile, camera)
        start, end = time_range(start, end, max_days=1)
        a, b = timestamp(start), timestamp(end)
        if not 1 <= samples <= 4 or not 128 <= max_edge <= 2048:
            raise ValueError("Use 1–4 frames and max_edge 128–2048.")
        results = []
        try:
            async with asyncio.timeout(55):
                for i in range(samples):
                    when = a if samples == 1 else a + (b - a) * i / (samples - 1)
                    stamp = datetime.fromtimestamp(when, UTC).isoformat()
                    try:
                        raw, mime = await self.services.request(
                            profile,
                            f"/api/{camera}/recordings/{when:.6f}/snapshot.jpg",
                            params={"height": max_edge},
                            binary=True,
                            max_bytes=8 * 1024 * 1024,
                        )
                        results.extend(
                            image_result(
                                raw,
                                mime,
                                {
                                    "camera": camera,
                                    "requested_at": stamp,
                                    "source": "frigate_recording",
                                    "note": "Timestamp requested from recording; extraction may round within a segment. Correlate with timezone-aware HA/Prometheus history. No new recording/export created.",
                                },
                                max_edge,
                            )
                        )
                    except ValueError:
                        results.append(
                            TextContent(
                                type="text",
                                text=json.dumps(
                                    {
                                        "camera": camera,
                                        "requested_at": stamp,
                                        "error": "Frame unavailable: inspect recording retention, gaps, permissions and adapter connection. No inference about weather.",
                                    }
                                ),
                            )
                        )
        except TimeoutError:
            results.append(
                TextContent(
                    type="text",
                    text="Frame sampling time budget reached; remaining samples were not retrieved. Narrow selection.",
                )
            )
        return results

    async def event_snapshot(self, profile, camera, event_id, max_edge=1280):
        self.camera(profile, camera)
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?", event_id)
            or len(event_id) > 128
        ):
            raise ValueError("Use an event ID returned by Frigate history.")
        data = await self.services.request(profile, "/api/events/" + event_id)
        if data.get("camera") != camera:
            raise ValueError("Event does not belong to the selected camera.")
        raw, mime = await self.services.request(
            profile,
            f"/api/events/{event_id}/snapshot.jpg",
            binary=True,
            max_bytes=8 * 1024 * 1024,
        )
        return image_result(
            raw,
            mime,
            {
                "camera": camera,
                "event_id": event_id,
                "event_start": data.get("start_time"),
                "source": "frigate_event_snapshot",
                "note": "Event representative image, not necessarily an image at the event start timestamp.",
            },
            max_edge,
        )
