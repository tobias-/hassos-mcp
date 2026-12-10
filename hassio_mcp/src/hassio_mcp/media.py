"""Read items selected in Home Assistant's Media Browser."""

import asyncio
import base64
import hashlib
import json
import re
import secrets
import tempfile
from collections import OrderedDict
from urllib.parse import urljoin

import httpx
from mcp.types import (
    AudioContent,
    BlobResourceContents,
    EmbeddedResource,
    ImageContent,
    TextContent,
)

from .ha import HAError
from .integrations import paginate, redact

MAX_MEDIA_BYTES = 256 * 1024 * 1024
INLINE_LIMIT = 2 * 1024 * 1024


def origin(url):
    return url.scheme, url.host, url.port


class MediaLibrary:
    def __init__(self, settings, ha):
        self.settings, self.ha = settings, ha
        self.items = OrderedDict()
        self.downloads = OrderedDict()
        self.active = 0

    def selected(self, handle):
        if handle not in self.items:
            raise ValueError("Browse the media library again to select this item")
        return self.items[handle]

    def describe(self, row):
        identifier = row["media_content_id"]
        handle = hashlib.sha256(identifier.encode()).hexdigest()
        title = str(row.get("title") or "Media item")
        if "://" in title or "?" in title:
            title = "Media item"
        item = {
            "item": handle,
            "title": redact(title[:512], self.settings),
            "media_class": row.get("media_class"),
            "can_expand": bool(row.get("can_expand")),
            "can_play": bool(row.get("can_play")),
        }
        self.items[handle] = identifier, item
        self.items.move_to_end(handle)
        if len(self.items) > 4096:
            self.items.popitem(last=False)
        return item

    async def browse(self, item, offset, limit):
        identifier = ""
        if item:
            identifier, info = self.selected(item)
            if not info["can_expand"]:
                raise ValueError("Select an expandable folder")
        result = await self.ha.ws(
            "media_source/browse_media", media_content_id=identifier
        )
        page = paginate(result.get("children") or [], offset, limit)
        page["items"] = [self.describe(row) for row in page["items"]]
        page["not_shown"] = result.get("not_shown", 0)
        return page

    def playable(self, item):
        identifier, info = self.selected(item)
        if not info["can_play"]:
            raise ValueError("Select a playable file in media_browse")
        if identifier.startswith("media-source://camera/"):
            self.settings.check_camera(
                identifier.removeprefix("media-source://camera/")
            )
        return identifier, info

    async def fetch(self, item, target, limit):
        identifier, info = self.playable(item)
        if identifier.startswith("media-source://"):
            resolved = await self.ha.ws(
                "media_source/resolve_media", media_content_id=identifier
            )
        else:
            # Some integrations list ready-to-use HTTP URLs directly.
            resolved = {"url": identifier}
        base = self.settings.media_base_url or self.settings.ha_url
        approved = {origin(httpx.URL(base))}
        for value in self.settings.media_provider_origins:
            provider = httpx.URL(value)
            if (
                provider.scheme not in ("http", "https")
                or not provider.host
                or provider.userinfo
                or provider.raw_path != b"/"
                or provider.fragment
            ):
                raise ValueError(
                    "Configure each media provider as an exact HTTP(S) origin with no path or credentials"
                )
            approved.add(origin(provider))
        raw = resolved.get("url") or ""
        if raw.startswith("/") and not raw.startswith("//"):
            raw = base.rstrip("/") + raw
        sha = hashlib.sha256()
        size = 0
        try:
            async with asyncio.timeout(120):
                for _ in range(6):
                    if any(ord(c) < 32 for c in raw) or "\\" in raw:
                        raise ValueError("Invalid media URL from provider")
                    url = httpx.URL(raw)
                    if (
                        url.scheme not in ("http", "https")
                        or not url.host
                        or url.userinfo
                    ):
                        raise ValueError(
                            "The provider did not return a downloadable HTTP(S) file"
                        )
                    if origin(url) not in approved:
                        raise ValueError(
                            f"Add the media provider origin {url.copy_with(path='/', query=None, fragment=None)} to media_provider_origins to allow this download"
                        )
                    if url.path.startswith(
                        ("/api/camera_proxy/", "/api/camera_proxy_stream/")
                    ):
                        self.settings.check_camera(url.path.split("/")[3])
                    # HA signs its media URLs. Do not send HA or Supervisor bearer tokens.
                    # Only the configured HA media origin may use its TLS client certificate.
                    tls = (
                        self.settings.tls()
                        if origin(url) == origin(httpx.URL(base))
                        else True
                    )
                    async with httpx.AsyncClient(
                        verify=tls, timeout=30, trust_env=False, follow_redirects=False
                    ) as client:
                        async with client.stream(
                            "GET", url, headers={"Accept-Encoding": "identity"}
                        ) as response:
                            if response.is_redirect and response.headers.get(
                                "location"
                            ):
                                raw = urljoin(str(url), response.headers["location"])
                                continue
                            if response.status_code != 200:
                                raise HAError(response.status_code)
                            mime = (
                                response.headers.get("content-type", "")
                                .partition(";")[0]
                                .strip()
                                .lower()
                            )
                            if mime in ("", "application/octet-stream"):
                                mime = (
                                    resolved.get("mime_type")
                                    or "application/octet-stream"
                                )
                            if (
                                mime in ("text/html", "application/xhtml+xml")
                                or "mpegurl" in mime.lower()
                                or mime.startswith("multipart/")
                            ):
                                raise ValueError(
                                    "This item resolves to a web page, playlist or live stream. Select a downloadable file."
                                )
                            if not re.fullmatch(
                                r"[a-zA-Z0-9.+_-]+/[a-zA-Z0-9.+_-]+", mime
                            ):
                                raise ValueError("Unsupported media content type")
                            if response.headers.get(
                                "content-encoding", "identity"
                            ).lower() not in ("identity", ""):
                                raise ValueError(
                                    "Provider did not honor the request for uncompressed transport"
                                )
                            length = response.headers.get("content-length")
                            if length and length.isdecimal() and int(length) > limit:
                                raise ValueError(
                                    "Media file exceeds the 256 MiB download limit"
                                )
                            async for chunk in response.aiter_bytes(chunk_size=65536):
                                size += len(chunk)
                                if size > limit:
                                    raise ValueError(
                                        "Media file exceeds the 256 MiB download limit"
                                    )
                                target.write(chunk)
                                sha.update(chunk)
                            return {
                                "title": info["title"],
                                "content_type": mime,
                                "size": size,
                                "sha256": sha.hexdigest(),
                            }
                raise ValueError("Too many media provider redirects")
        except (httpx.HTTPError, httpx.InvalidURL, TimeoutError):
            raise ValueError(
                "Media download failed or timed out; browse again and check provider connectivity"
            ) from None

    def discard(self, handle):
        snapshot, _, expiry = self.downloads.pop(handle)
        expiry.cancel()
        snapshot.close()

    def close(self):
        for handle in list(self.downloads):
            self.discard(handle)

    def chunk(self, download_id, offset, length):
        if download_id not in self.downloads:
            raise ValueError("Media download expired; download the item again")
        file, metadata, expiry = self.downloads[download_id]
        if not 0 <= offset < metadata["size"] or not 1 <= length <= INLINE_LIMIT:
            raise ValueError(
                "Select an offset inside the file and a length of 1 byte to 2 MiB"
            )
        expiry.cancel()
        expiry = asyncio.get_running_loop().call_later(600, self.discard, download_id)
        self.downloads[download_id] = file, metadata, expiry
        self.downloads.move_to_end(download_id)
        file.seek(offset)
        part = file.read(length)
        end = offset + len(part)
        return [
            TextContent(
                type="text",
                text=json.dumps(
                    {
                        **metadata,
                        "offset": offset,
                        "length": len(part),
                        "next_offset": end if end < metadata["size"] else None,
                    }
                ),
            ),
            EmbeddedResource(
                type="resource",
                resource=BlobResourceContents(
                    uri=f"ha-media://download/{download_id}/{offset}",
                    mimeType="application/octet-stream",
                    blob=base64.b64encode(part).decode(),
                ),
            ),
        ]

    async def download(self, item):
        self.playable(item)
        if self.active >= 2:
            raise ValueError(
                "Two media downloads are in progress. Try again after one finishes."
            )
        if self.active + len(self.downloads) >= 2:
            self.discard(next(iter(self.downloads)))
        snapshot = tempfile.SpooledTemporaryFile(
            max_size=INLINE_LIMIT, dir=self.settings.data_dir
        )
        self.active += 1
        try:
            metadata = await self.fetch(item, snapshot, MAX_MEDIA_BYTES)
            if metadata["size"] > INLINE_LIMIT:
                handle = secrets.token_urlsafe(24)
                expiry = asyncio.get_running_loop().call_later(
                    600, self.discard, handle
                )
                self.downloads[handle] = snapshot, metadata, expiry
                snapshot = None
                return [
                    TextContent(
                        type="text",
                        text=json.dumps(
                            {
                                **metadata,
                                "download_id": handle,
                                "next_offset": 0,
                                "chunk_tool": "media_read_chunk",
                                "idle_expiry_seconds": 600,
                            }
                        ),
                    )
                ]
            snapshot.seek(0)
            data = base64.b64encode(snapshot.read()).decode()
        finally:
            self.active -= 1
            if snapshot is not None:
                snapshot.close()
        mime = metadata["content_type"]
        if mime in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
            body = ImageContent(type="image", mimeType=mime, data=data)
        elif mime.startswith("audio/"):
            body = AudioContent(type="audio", mimeType=mime, data=data)
        else:
            body = EmbeddedResource(
                type="resource",
                resource=BlobResourceContents(
                    uri="ha-media://item/" + item, mimeType=mime, blob=data
                ),
            )
        return [TextContent(type="text", text=json.dumps(metadata)), body]
