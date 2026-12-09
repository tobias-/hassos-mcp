"""One continuous Home Assistant MJPEG connection per active camera handle."""

import asyncio
import secrets
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from python_multipart.multipart import MultipartParser, parse_options_header

from .cameras import image_result
from .ha import HAError, entity


@dataclass
class Stream:
    camera: str
    task: asyncio.Task | None = None
    latest: bytes = b""
    sequence: int = 0
    received: str = ""
    error: str = ""
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    last_read: float = 0


class CameraStreams:
    def __init__(self, settings):
        self.settings = settings
        self.active = {}

    async def open(self, camera):
        entity(camera, "camera")
        self.settings.check_camera(camera)
        if not self.settings.ha_token:
            raise ValueError("Configure HA authentication")
        if len(self.active) >= 3:
            raise ValueError("Close an active stream first (maximum three)")
        handle = secrets.token_urlsafe(16)
        stream = Stream(camera, last_read=asyncio.get_running_loop().time())
        self.active[handle] = stream
        stream.task = asyncio.create_task(self.receive(handle, stream))
        try:
            async with asyncio.timeout(25):
                await stream.changed.wait()
            if stream.error:
                raise ValueError(stream.error)
            return {
                "stream_id": handle,
                "entity_id": camera,
                "idle_timeout_seconds": 60,
                "instructions": "Call camera_stream_frame with this handle in the same MCP session. Pass after_sequence for a newer frame. Close when finished.",
            }
        except BaseException:
            await self.close(handle)
            raise

    async def receive(self, handle, stream):
        frame = bytearray()

        def append(data, start, end):
            if len(frame) + end - start > 8 * 1024 * 1024:
                raise ValueError("Frame exceeds the 8 MiB limit")
            frame.extend(data[start:end])

        def finish():
            if not frame.startswith(b"\xff\xd8"):
                raise ValueError("Expected JPEG camera frame")
            stream.latest = bytes(frame)
            stream.sequence += 1
            stream.received = datetime.now(UTC).isoformat()
            stream.changed.set()
            frame.clear()

        try:
            async with httpx.AsyncClient(
                verify=self.settings.tls(),
                trust_env=False,
                follow_redirects=False,
                timeout=25,
                headers={"Authorization": "Bearer " + self.settings.ha_token},
            ) as client:
                async with client.stream(
                    "GET",
                    self.settings.ha_url + "/api/camera_proxy_stream/" + stream.camera,
                ) as r:
                    if r.status_code != 200:
                        raise HAError(r.status_code)
                    mime, options = parse_options_header(
                        r.headers.get("content-type", "")
                    )
                    boundary = options.get(b"boundary", b"")
                    if (
                        mime != b"multipart/x-mixed-replace"
                        or not 1 <= len(boundary) <= 200
                    ):
                        raise ValueError("HA did not return an MJPEG stream")
                    parser = None
                    prefix = bytearray()
                    async for chunk in r.aiter_bytes():
                        if asyncio.get_running_loop().time() - stream.last_read > 60:
                            break
                        if parser is None:
                            prefix.extend(chunk)
                            data = bytes(prefix).lstrip(b"\r\n")
                            first, sep, _ = data.partition(b"\n")
                            if not sep and len(prefix) <= 512:
                                continue
                            first = first.rstrip(b"\r")
                            # Some HA cameras include the delimiter dashes in Content-Type.
                            if first == boundary and boundary.startswith(b"--"):
                                boundary = boundary[2:]
                            elif first != b"--" + boundary:
                                raise ValueError("Invalid opening MJPEG delimiter")
                            parser = MultipartParser(
                                boundary,
                                {"on_part_data": append, "on_part_end": finish},
                            )
                            chunk = data
                            prefix.clear()
                        parser.write(chunk)
        except HAError as exc:
            stream.error = str(exc)
        except Exception:
            stream.error = (
                "Camera stream failed. Check camera availability and MJPEG support."
            )
        finally:
            stream.error = stream.error or "Camera stream ended. Open it again."
            stream.changed.set()
            self.active.pop(handle, None)

    async def frame(self, handle, after_sequence, max_edge):
        stream = self.active.get(handle)
        if not stream:
            raise ValueError("Stream closed or belongs to another MCP session")
        if after_sequence < 0 or not 128 <= max_edge <= 2048:
            raise ValueError("Use a nonnegative sequence and max_edge 128–2048")
        stream.last_read = asyncio.get_running_loop().time()
        async with asyncio.timeout(25):
            while stream.sequence <= after_sequence and not stream.error:
                stream.changed.clear()
                await stream.changed.wait()
        if stream.error:
            raise ValueError(stream.error)
        return image_result(
            stream.latest,
            "image/jpeg",
            {
                "entity_id": stream.camera,
                "sequence": stream.sequence,
                "received_at": stream.received,
                "source": "ha_mjpeg_stream",
            },
            max_edge,
        )

    async def close(self, handle):
        stream = self.active.pop(handle, None)
        if stream and stream.task:
            stream.task.cancel()
            with suppress(asyncio.CancelledError):
                await stream.task
        return {"closed": True}

    async def shutdown(self):
        await asyncio.gather(*(self.close(handle) for handle in list(self.active)))
