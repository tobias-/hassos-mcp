"""Bounded authenticated snapshots delivered as MCP image content, not token URLs."""

import asyncio
import base64
import io
import json
import time
import warnings
from collections import deque
from datetime import UTC, datetime

import httpx
from mcp.types import ImageContent, TextContent
from PIL import Image, UnidentifiedImageError

from .ha import HAError, entity

SNAPSHOT_SUFFIX = "#snapshot"


class FrameBudget:
    def __init__(self):
        self.times = deque()

    def take(self):
        now = time.monotonic()
        while self.times and self.times[0] <= now - 60:
            self.times.popleft()
        if len(self.times) >= 60:
            raise ValueError("Camera request limit reached. Try again in one minute.")
        self.times.append(now)


def image_result(raw, content_type, metadata, max_edge=1280, crop=None):
    if not 128 <= max_edge <= 4096:
        raise ValueError("max_edge must be 128–4096 pixels.")
    if (
        content_type not in ("image/jpeg", "image/png", "image/webp")
        or len(raw) > 8 * 1024 * 1024
    ):
        raise ValueError("Expected a JPEG, PNG or WebP image under 8 MiB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as original:
                if original.width * original.height > 20_000_000 or getattr(
                    original, "is_animated", False
                ):
                    raise ValueError(
                        "Image dimensions/animation exceed snapshot limits."
                    )
                original.load()
                source_size = original.size
                if crop is not None:
                    if (
                        len(crop) != 4
                        or any(type(v) is not int for v in crop)
                        or not 0 <= crop[0] < crop[2] <= original.width
                        or not 0 <= crop[1] < crop[3] <= original.height
                    ):
                        raise ValueError(
                            "crop must be [left, top, right, bottom] inside the original image, in pixels"
                        )
                    frame = original.crop(tuple(crop)).convert("RGB")
                else:
                    frame = original.convert("RGB")
                frame.thumbnail((max_edge, max_edge))
                frame.info.clear()
                output = io.BytesIO()
                frame.save(output, format="JPEG", quality=85)
                data = output.getvalue()
                if len(data) > 2 * 1024 * 1024:
                    raise ValueError(
                        "Normalized snapshot exceeds 2 MiB; reduce max_edge."
                    )
                details = {
                    **metadata,
                    "original_width": source_size[0],
                    "original_height": source_size[1],
                    "crop": crop,
                    "width": frame.width,
                    "height": frame.height,
                    "mime_type": "image/jpeg",
                    "metadata_stripped": True,
                }
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise ValueError("Camera returned an invalid or oversized image.") from None
    return [
        TextContent(type="text", text=json.dumps(details)),
        ImageContent(
            type="image", mimeType="image/jpeg", data=base64.b64encode(data).decode()
        ),
    ]


class Cameras:
    def __init__(self, settings, ha):
        self.settings, self.ha = settings, ha
        self.budget = FrameBudget()

    def describe_state(self, state):
        entity_id = state["entity_id"]
        if not entity_id.startswith("camera."):
            return state
        # Both attributes grant access to the image outside the MCP.
        state = {
            **state,
            "attributes": {
                key: value
                for key, value in state.get("attributes", {}).items()
                if key not in {"access_token", "entity_picture"}
            },
        }
        allowed = self.settings.camera_entities
        if not allowed or entity_id in allowed:
            return {
                **state,
                "snapshot_request": {
                    "tool": "get_state",
                    "arguments": {"entity_id": entity_id + SNAPSHOT_SUFFIX},
                },
            }
        return state

    async def esphome_cameras(self):
        entities, devices = await asyncio.gather(
            self.ha.ws("config/entity_registry/list"),
            self.ha.ws("config/device_registry/list"),
        )
        names = {
            row["id"]: row.get("name_by_user") or row.get("name") for row in devices
        }
        return [
            {
                "entity_id": row["entity_id"],
                "device_id": row.get("device_id"),
                "device_name": names.get(row.get("device_id")),
                "disabled": bool(row.get("disabled_by")),
            }
            for row in entities
            if row.get("platform") == "esphome"
            and row["entity_id"].startswith("camera.")
        ]

    async def esphome_snapshot(self, device, max_edge):
        rows = [
            row
            for row in await self.esphome_cameras()
            if device
            and device in (row["entity_id"], row["device_id"], row["device_name"])
        ]
        if len(rows) != 1:
            raise ValueError(
                "Select one ESPHome camera entity from esphome_cameras. Device names and IDs must match exactly one camera."
            )
        if rows[0]["disabled"]:
            raise ValueError("The ESPHome camera entity is disabled in Home Assistant")
        return await self.snapshot(rows[0]["entity_id"], max_edge)

    async def snapshot(self, entity_id, max_edge=1280, crop=None):
        entity(entity_id, "camera")
        if not 128 <= max_edge <= 4096:
            raise ValueError("max_edge must be 128–4096 pixels.")
        self.settings.check_camera(entity_id)
        self.budget.take()
        await self.ha.request("GET", "/api/states/" + entity_id)
        if not self.settings.ha_token:
            raise ValueError("HA_TOKEN is not configured.")
        try:
            async with (
                asyncio.timeout(25),
                httpx.AsyncClient(
                    verify=self.settings.tls(),
                    timeout=20,
                    trust_env=False,
                    follow_redirects=False,
                    headers={"Authorization": "Bearer " + self.settings.ha_token},
                ) as client,
            ):
                async with client.stream(
                    "GET", self.settings.ha_url + "/api/camera_proxy/" + entity_id
                ) as response:
                    if response.status_code >= 300:
                        raise HAError(response.status_code)
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 8 * 1024 * 1024:
                            raise ValueError("Camera snapshot exceeds 8 MiB.")
                    return image_result(
                        bytes(raw),
                        response.headers.get("content-type", "").split(";")[0],
                        {
                            "entity_id": entity_id,
                            "source": "home_assistant_camera_proxy",
                            "fetched_at": datetime.now(UTC).isoformat(),
                            "note": "Latest image supplied by integration; it may be cached. fetched_at is retrieval time, not guaranteed exposure time. Camera pixels can contain private information; no camera settings changed.",
                        },
                        max_edge,
                        crop,
                    )
        except (httpx.HTTPError, TimeoutError):
            raise ValueError("Camera snapshot unavailable or timed out.") from None
