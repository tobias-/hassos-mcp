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
