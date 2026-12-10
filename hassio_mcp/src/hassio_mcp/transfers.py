"""Binary HA API transfers between the configured HA origin and a private staging directory."""

import asyncio
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

import httpx

from .ha import HAError
from .integrations import bounded, redact
from .media import MAX_MEDIA_BYTES, MediaLibrary

MAX_BYTES = 256 * 1024 * 1024


def leaf(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", value
    ):
        raise ValueError(
            "Use a plain file or form name, starting with a letter or digit"
        )
    return value


class Transfers:
    def __init__(self, gateway):
        self.api = gateway
        self.settings = gateway.settings
        self.media = MediaLibrary(self.settings, gateway.ha)
        self.root = Path(
            os.environ.get("HA_TRANSFER_DIR", "/share/hassio-mcp-transfers")
        )

    def directory(self, name):
        directory = self.root / name
        if not directory.is_absolute() or directory.resolve() != directory:
            raise ValueError(
                "Transfer directory must be absolute with no symlink components"
            )
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        return directory

    def snapshot(self, filename, dest=None):
        path = self.directory("inbox") / leaf(filename)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > MAX_BYTES
            ):
                raise ValueError(
                    "Upload needs a regular single-link file of at most 256 MiB"
                )
            size = 0
            sha = hashlib.sha256()
            while chunk := source.read(256 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("Upload exceeds 256 MiB")
                sha.update(chunk)
                if dest:
                    dest.write(chunk)
            return {"size": size, "sha256": sha.hexdigest()}

    def client(self):
        if not self.settings.ha_token:
            raise ValueError("Configure HA authentication")
        return httpx.AsyncClient(
            verify=self.settings.tls(),
            headers={"Authorization": "Bearer " + self.settings.ha_token},
            trust_env=False,
            follow_redirects=False,
            timeout=30,
        )

    async def propose_upload(self, filename, path, field, fields, method, params):
        leaf(field)
        if (
            not isinstance(fields, dict)
            or field in fields
            or any(not isinstance(v, str) for v in fields.values())
        ):
            raise ValueError("Use string form fields distinct from the file field")
        if method not in ("POST", "PUT", "PATCH"):
            raise ValueError("Select POST, PUT, or PATCH")
        req = self.api.validate(
            {"method": method, "path": path, "params": params, "body": fields}
        )
        spec = {
            "filename": leaf(filename),
            "field": field,
            "request": req,
            **await asyncio.to_thread(self.snapshot, filename),
        }
        return self.api.reviews.propose(
            {
                "kind": "ha_upload",
                "origin": self.settings.ha_url,
                "after": spec,
                "effects": "Upload these exact file bytes as multipart data. The chosen HA endpoint controls storage and any resulting changes. Review the staged file and its hash.",
            }
        )

    async def apply_upload(self, proposal_id, approved_digest, transfer):
        async def perform(p):
            spec = p["after"]
            if transfer != spec or p["origin"] != self.settings.ha_url:
                raise ValueError("Transfer or HA origin differs from the proposal")
            req = self.api.validate(spec["request"])
            with tempfile.TemporaryFile() as copy:
                identity = await asyncio.to_thread(
                    self.snapshot, spec["filename"], copy
                )
                if identity != {k: spec[k] for k in identity}:
                    raise ValueError("Staged file changed. Propose again")
                copy.seek(0)
                async with asyncio.timeout(300), self.client() as client:
                    async with client.stream(
                        req["method"],
                        self.settings.ha_url + req["path"],
                        params=req["params"],
                        data=req["body"],
                        files={
                            spec["field"]: (
                                spec["filename"],
                                copy,
                                "application/octet-stream",
                            )
                        },
                    ) as r:
                        if r.status_code >= 300:
                            raise HAError(r.status_code)
                        raw = bytearray()
                        async for part in r.aiter_bytes(chunk_size=65536):
                            raw.extend(part)
                            if len(raw) > 256 * 1024:
                                raise ValueError(
                                    "Upload response too large; inspect HA before retrying"
                                )
                        result = None
                        if (
                            raw
                            and r.headers.get("content-type", "").split(";")[0]
                            == "application/json"
                        ):
                            result = bounded(redact(json.loads(raw), self.settings))
                        return {
                            "http_status": r.status_code,
                            "result": result,
                            **identity,
                        }

        return await self.api.reviews.apply(
            proposal_id,
            approved_digest,
            "ha_upload",
            perform,
            enabled=self.settings.api_writes_enabled,
        )

    def propose_download(self, path, filename, params):
        req = self.api.validate({"method": "GET", "path": path, "params": params})
        spec = {"filename": leaf(filename), "request": req}
        return self.download_review(
            spec,
            "Save this HA API response in the transfer outbox. Backups and archives can contain credentials. Existing files are preserved. Inspect the chosen endpoint before approval.",
        )

    def propose_media_download(self, item, filename):
        _, info = self.media.playable(item)
        return self.download_review(
            {"filename": leaf(filename), "media_item": item, "title": info["title"]},
            "Download the current bytes of this Media Browser item into the private transfer outbox. Existing files are preserved. An integration may update the content before download.",
        )

    def download_review(self, spec, effects):
        return self.api.reviews.propose(
            {
                "kind": "ha_download",
                "origin": self.settings.ha_url,
                "after": spec,
                "effects": effects,
            }
        )

    async def apply_download(self, proposal_id, approved_digest, transfer):
        async def perform(p):
            spec = p["after"]
            if transfer != spec or p["origin"] != self.settings.ha_url:
                raise ValueError("Transfer or HA origin differs from the proposal")
            directory = self.directory("outbox")
            target = directory / leaf(spec["filename"])
            if target.exists():
                raise ValueError("Output filename is already in use")
            with tempfile.NamedTemporaryFile(dir=directory) as tmp:
                if "media_item" in spec:
                    metadata = await self.media.fetch(
                        spec["media_item"], tmp, MAX_MEDIA_BYTES
                    )
                else:
                    metadata = await self.fetch_api_download(spec["request"], tmp)
                tmp.flush()
                os.fsync(tmp.fileno())
                os.link(tmp.name, target)
            return {"filename": target.name, "directory": "outbox", **metadata}

        return await self.api.reviews.apply(
            proposal_id,
            approved_digest,
            "ha_download",
            perform,
            enabled=self.settings.api_writes_enabled,
        )

    async def fetch_api_download(self, request, tmp):
        req = self.api.validate(request)
        sha = hashlib.sha256()
        size = 0
        async with asyncio.timeout(300), self.client() as client:
            async with client.stream(
                "GET",
                self.settings.ha_url + req["path"],
                params=req["params"],
                headers={"Accept-Encoding": "identity"},
            ) as response:
                if response.status_code >= 300:
                    raise HAError(response.status_code)
                mime = response.headers.get("content-type", "").split(";")[0]
                if mime.startswith("text/") or mime == "application/json":
                    raise ValueError(
                        "Expected a binary download; HA returned text/JSON"
                    )
                async for part in response.aiter_bytes(chunk_size=256 * 1024):
                    size += len(part)
                    if size > MAX_BYTES:
                        raise ValueError("Download exceeds 256 MiB")
                    tmp.write(part)
                    sha.update(part)
        return {"content_type": mime, "size": size, "sha256": sha.hexdigest()}
