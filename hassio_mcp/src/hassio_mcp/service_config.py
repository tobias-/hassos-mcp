"""Scoped external configuration patches with private backups and exact approvals."""

import asyncio
import copy
import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError
from jsonschema.exceptions import SchemaError

from .dependencies import Dependencies
from .integrations import SECRET_KEY, bounded, name, redact
from .privacy import ensure_no_credentials
from .yaml_files import dump, yaml_engine

MAX_FILE = 256 * 1024


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def pointer(path):
    if not isinstance(path, str) or not path.startswith("/") or len(path) > 512:
        raise ValueError(
            "Use a nonempty JSON Pointer such as /scrape_configs/0/job_name."
        )
    tokens = path[1:].split("/")
    if any(not t or "~" in t for t in tokens):
        raise ValueError("Empty or escaped pointer components are unsupported.")
    if any(SECRET_KEY.search(t) for t in tokens):
        raise ValueError(
            "Credential fields cannot be changed through configuration tools."
        )
    return tokens


def locate(value, tokens):
    current = value
    for key in tokens:
        current = (
            current[int(key)]
            if isinstance(current, list) and key.isdecimal()
            else current[key]
        )
    return current


def patch_document(before, patch, allowed):
    if not isinstance(patch, list) or not 1 <= len(patch) <= 32:
        raise ValueError("Provide 1–32 explicit add/replace/remove operations.")
    after = copy.deepcopy(before)
    paths = []
    for item in patch:
        if not isinstance(item, dict) or item.keys() - {"op", "path", "value"}:
            raise ValueError("Patch uses only op/path/value.")
        operation = item.get("op")
        path = item.get("path", "")
        tokens = pointer(path)
        if not any(path == a or path.startswith(a.rstrip("/") + "/") for a in allowed):
            raise ValueError("Patch is outside the resource field allowlist.")
        if any(
            path == old or path.startswith(old + "/") or old.startswith(path + "/")
            for old in paths
        ):
            raise ValueError(
                "Patch paths cannot overlap; submit one coherent replacement."
            )
        paths.append(path)
        try:
            parent = locate(after, tokens[:-1])
            key = tokens[-1]
            if isinstance(parent, list):
                if not key.isdecimal():
                    raise ValueError("Use explicit numeric array indices.")
                key = int(key)
                if operation == "add":
                    if not 0 <= key <= len(parent):
                        raise ValueError("Array index out of range.")
                    parent.insert(key, item["value"])
                    continue
            elif not isinstance(parent, dict):
                raise ValueError("Parent is not a configuration container.")
            if operation == "remove":
                if "value" in item:
                    raise ValueError("Remove does not accept a value.")
                del parent[key]
            elif operation in ("replace", "add"):
                if operation == "replace":
                    parent[key]  # Must exist.
                parent[key] = item["value"]
            else:
                raise ValueError("Only add, replace and remove are supported.")
        except (KeyError, IndexError, TypeError):
            raise ValueError(
                "Patch path/value does not match current configuration."
            ) from None
    return after


@contextmanager
def parent_fd(path):
    path = Path(path)
    if (
        not path.is_absolute()
        or any(p in (".", "..") or p.startswith(".") for p in path.parts[1:])
        or path.parts[1] in ("proc", "sys", "dev", "run")
        or "secret" in path.name.lower()
    ):
        raise ValueError(
            "Configure an absolute non-hidden regular configuration path outside protected locations."
        )
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
            )
            os.close(fd)
            fd = child
        yield fd, path.name
    except OSError:
        raise ValueError(
            "Configuration path unavailable, symlinked or inaccessible; mount the exact configuration directory."
        ) from None
    finally:
        os.close(fd)


def read_at(fd, filename):
    handle = os.open(filename, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    with os.fdopen(handle, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Configuration must be a regular non-linked file.")
        raw = stream.read(MAX_FILE + 1)
    if len(raw) > MAX_FILE:
        raise ValueError("Configuration exceeds 256 KiB.")
    try:
        return raw.decode("utf-8"), info
    except UnicodeError:
        raise ValueError(
            "Configuration must be UTF-8 text; content withheld."
        ) from None


def write_file(path, before, after):
    with parent_fd(path) as (fd, filename):
        current, info = read_at(fd, filename)
        if current != before:
            raise ValueError("File changed before replacement; propose again.")
        temporary = "mcp-" + secrets.token_hex(16) + ".tmp"
        handle = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=fd,
        )
        try:
            with os.fdopen(handle, "w") as stream:
                if os.geteuid() != info.st_uid or os.getegid() != info.st_gid:
                    os.fchown(stream.fileno(), info.st_uid, info.st_gid)
                os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode))
                stream.write(after)
                stream.flush()
                os.fsync(stream.fileno())
            if read_at(fd, filename)[0] != before:
                raise ValueError("File changed while preparing replacement.")
            os.replace(temporary, filename, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
        finally:
            try:
                os.unlink(temporary, dir_fd=fd)
            except FileNotFoundError:
                pass


class ServiceConfig:
    def __init__(self, services, ha, reviews):
        self.services, self.ha, self.reviews = services, ha, reviews
        self.settings = services.settings
        self.dependencies = Dependencies(ha)
        with reviews.db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS service_config_backups (id TEXT PRIMARY KEY, before_content TEXT, after_content TEXT)"
            )

    def resource(self, profile, resource):
        p = self.services.profile(profile)
        name(resource)
        r = p.get("resources", {}).get(resource)
        if not isinstance(r, dict):
            raise ValueError("Select a locally allowlisted configuration resource.")
        if not isinstance(r.get("allowed_fields"), list) or not r["allowed_fields"]:
            raise ValueError(
                "Configure exact allowed_fields pointers for this resource."
            )
        for allowed in r["allowed_fields"]:
            pointer(allowed)
        if "file" in r:
            if r.get("format") not in ("yaml", "json", "prometheus", "mosquitto"):
                raise ValueError("Choose yaml/json/prometheus/mosquitto file format.")
        elif p["kind"] == "wled":
            if r.get("path") != "/json/cfg":
                raise ValueError("WLED configuration only supports /json/cfg.")
        elif p["kind"] == "unifi":
            path = r.get("path", "")
            if not re.fullmatch(
                r"/v1/sites/[A-Za-z0-9_-]+/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+", path
            ) or path.split("/")[3] not in p.get("sites", []):
                raise ValueError(
                    "UniFi configuration must be a fixed resource in an allowlisted site."
                )
            if r.get("method", "PUT") not in ("PUT", "PATCH"):
                raise ValueError(
                    "Only explicit UniFi PUT/PATCH configuration resources are supported."
                )
        else:
            raise ValueError(
                "This adapter uses scoped mounted files for configuration."
            )
        return p, r

    def identity(self, p, r):
        return sha(encoded({"profile": p, "resource": r}))

    def inventory(self):
        return {
            "items": [
                {
                    "profile": p["name"],
                    "kind": p["kind"],
                    "writes_enabled": p.get("allow_writes") is True
                    and self.settings.management_writes_enabled,
                    "resources": [
                        {
                            "name": key,
                            "format": r.get("format", "json"),
                            "allowed_fields": r.get("allowed_fields", []),
                        }
                        for key, r in p.get("resources", {}).items()
                    ],
                    "reload_configured": bool(p.get("reload")),
                }
                for p in self.services.profiles()
                if p.get("resources") or p.get("reload")
            ],
            "note": "Resources and fields are administrator allowlisted; no arbitrary filesystem or API routes. All applies/reloads require human acceptance.",
        }

    def parse(self, raw, r):
        try:
            if r.get("format") == "mosquitto":
                return {"lines": raw.splitlines()}
            document = (
                json.loads(raw)
                if r.get("format", "json") == "json"
                else yaml_engine().load(raw)
            )
            if not isinstance(document, (dict, list)):
                raise ValueError("Expected a structured configuration.")
            # Bounds and alias/depth handling apply before displaying or proposing.
            bounded(redact(json.loads(encoded(document)), self.settings))
            return document
        except Exception:
            raise ValueError(
                "Cannot parse configuration safely; content withheld."
            ) from None

    def render(self, document, r):
        if r.get("format") == "mosquitto":
            return "\n".join(document["lines"]) + "\n"
        if r.get("format", "json") == "json":
            return json.dumps(document, indent=2, ensure_ascii=False) + "\n"
        return dump(document)

    def view(self, document, r):
        if r.get("format") == "mosquitto":
            document = copy.deepcopy(document)
            document["lines"] = [
                "<secret> # credential directive withheld"
                if SECRET_KEY.search(line.split(maxsplit=1)[0] if line.strip() else "")
                else line
                for line in document["lines"]
            ]
        return redact(json.loads(encoded(document)), self.settings)

    async def snapshot(self, profile, resource):
        _, r = self.resource(profile, resource)
        if "file" in r:
            with parent_fd(r["file"]) as (fd, filename):
                raw, _ = read_at(fd, filename)
        else:
            raw = encoded(await self.services.request(profile, r["path"]))
        return raw, self.parse(raw, r)

    async def read(self, profile, resource):
        raw, document = await self.snapshot(profile, resource)
        _, r = self.resource(profile, resource)
        return {
            "config": self.view(document, r),
            "sha256": sha(raw),
            "redacted": True,
            "writeback_safe": False,
            "note": "Inspection only. Propose explicit scoped patches; existing credential values remain server-side.",
        }

    async def validate(self, document, r):
        if len(self.render(document, r).encode()) > MAX_FILE:
            raise ValueError("Configuration exceeds 256 KiB.")
        if r.get("schema"):
            try:
                Draft202012Validator.check_schema(r["schema"])
                # Never resolve remote schemas: configuration validation must not make requests.
                if re.search(r'"\$(?:ref|dynamicRef)"', encoded(r["schema"])):
                    raise ValueError(
                        "Schema references are unsupported; use an inline schema."
                    )
                Draft202012Validator(r["schema"]).validate(
                    json.loads(encoded(document))
                )
            except (ValidationError, SchemaError):
                raise ValueError(
                    "Candidate fails the locally configured JSON schema; no change applied."
                ) from None
        if r.get("format") == "prometheus":
            if not isinstance(document, dict) or not isinstance(
                document.get("scrape_configs", []), list
            ):
                raise ValueError(
                    "Expected Prometheus mapping with scrape_configs list."
                )
            jobs = [
                job.get("job_name")
                for job in document.get("scrape_configs", [])
                if isinstance(job, dict)
            ]
            if (
                len(jobs) != len(document.get("scrape_configs", []))
                or not all(isinstance(n, str) and n for n in jobs)
                or len(jobs) != len(set(jobs))
            ):
                raise ValueError(
                    "Prometheus jobs require unique nonempty job_name values."
                )
            with tempfile.TemporaryDirectory(prefix="mcp-promtool-") as directory:
                source = Path(directory) / "candidate.yml"
                source.write_text(self.render(document, r))
                source.chmod(0o600)
                try:
                    process = await asyncio.create_subprocess_exec(
                        "/usr/local/bin/promtool",
                        "check",
                        "config",
                        "--syntax-only",
                        str(source),
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                        cwd=directory,
                        env={"PATH": "/usr/local/bin:/usr/bin:/bin"},
                    )
                except OSError:
                    raise ValueError(
                        "Native promtool validator unavailable; use the supplied add-on/Compose image."
                    ) from None
                try:
                    async with asyncio.timeout(10):
                        if await process.wait() != 0:
                            raise ValueError(
                                "Promtool rejected the candidate configuration; inspect it locally. Validator output withheld to protect credentials."
                            )
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()
        if r.get("format") == "mosquitto":
            lines = document.get("lines") if isinstance(document, dict) else None
            if not isinstance(lines, list) or any(
                not isinstance(line, str)
                or "\n" in line
                or "\r" in line
                or "\x00" in line
                for line in lines
            ):
                raise ValueError(
                    "Mosquitto changes must preserve one directive/comment per line."
                )
        return "Parsed configuration, scope, credential and optional inline-schema checks passed; Prometheus also uses bundled promtool --syntax-only. Native service semantics/files/includes are not fully validated; no reload is implicit. Validate with the service before a separately approved reload."

    def check_patch(self, patch, before, after, r):
        ensure_no_credentials(patch, self.settings)
        if "<secret>" in encoded(patch):
            raise ValueError("Redaction placeholders cannot be written back.")
        # Reject credential directives hidden in plaintext Mosquitto lines.
        if r.get("format") == "mosquitto":
            old = before["lines"]
            new = after["lines"]
            for line in new:
                if (
                    line not in old
                    and line.strip()
                    and not line.lstrip().startswith("#")
                ):
                    directive = line.split()[0]
                    if directive not in r.get(
                        "allowed_directives", []
                    ) or SECRET_KEY.search(directive):
                        raise ValueError(
                            "Changed Mosquitto directive is not explicitly allowlisted."
                        )
            if any(
                line not in new
                and line.strip()
                and not line.lstrip().startswith("#")
                and (
                    line.split()[0] not in r.get("allowed_directives", [])
                    or SECRET_KEY.search(line.split()[0])
                )
                for line in old
            ):
                raise ValueError("Cannot remove an unallowlisted Mosquitto directive.")
        if "file" not in r:
            if any(
                item["op"] != "replace"
                or any(t.isdecimal() for t in pointer(item["path"]))
                for item in patch
            ):
                raise ValueError(
                    "Remote configurations support existing object-field replacements only, not array indices or deletion."
                )
            for item in patch:
                old = locate(before, pointer(item["path"]))
                new = item["value"]
                if old is not None and type(old) is not type(new):
                    raise ValueError(
                        "Remote replacement must preserve the existing value type."
                    )

    def remote_body(self, p, r, after, patch):
        if p["kind"] == "unifi" and r.get("method", "PUT") == "PUT":
            ensure_no_credentials(after, self.settings)
            if "<secret>" in encoded(after):
                raise ValueError(
                    "Cannot PUT a resource with masked/unknown credential fields; use an endpoint supporting safe partial updates."
                )
            return after
        body = {}
        for item in patch:
            tokens = pointer(item["path"])
            current = body
            for key in tokens[:-1]:
                current = current.setdefault(key, {})
            current[tokens[-1]] = item["value"]
        return body

    def save_proposal(
        self,
        profile,
        resource,
        p,
        r,
        before_raw,
        after_raw,
        patch,
        validation,
        effects,
        impact,
    ):
        backup_id = secrets.token_hex(24)
        with self.reviews.db() as db:
            db.execute(
                "INSERT INTO service_config_backups VALUES (?,?,?)",
                (backup_id, before_raw, after_raw),
            )
        return self.reviews.propose(
            {
                "kind": "service_config",
                "impact": impact,
                "profile": profile,
                "resource": resource,
                "identity": self.identity(p, r),
                "backup_id": backup_id,
                "before": self.view(self.parse(before_raw, r), r),
                "after": self.view(self.parse(after_raw, r), r),
                "before_sha256": sha(before_raw),
                "after_sha256": sha(after_raw),
                "patch": patch,
                "validation": validation,
                "effects": effects,
                "target": r.get("file") or p.get("url", "") + r["path"],
            }
        )

    async def impact(self, profile):
        p = self.services.profile(profile)
        if p.get("ha_entry_id"):
            return await self.dependencies.related(
                "config_entry", name(p["ha_entry_id"])
            )
        return {
            "coverage": "No HA entry mapping configured. Direct resource snapshot checked; external clients/dependencies are not enumerable. Configure ha_entry_id to include HA dependency checks."
        }

    async def propose(self, profile, resource, patch):
        p, r = self.resource(profile, resource)
        before_raw, before = await self.snapshot(profile, resource)
        after = patch_document(before, patch, r["allowed_fields"])
        self.check_patch(patch, before, after, r)
        validation = await self.validate(after, r)
        if "file" not in r:
            self.remote_body(p, r, after, patch)
        return self.save_proposal(
            profile,
            resource,
            p,
            r,
            before_raw,
            self.render(after, r),
            patch,
            validation,
            "Apply this exact scoped configuration patch. Original and candidate raw values are backed up privately; only redacted views appear in proposals/status. Remote APIs may activate changes immediately and interrupt network/device access. File edits do not reload. Avoid concurrent edits. Require explicit HUMAN acceptance; no automatic retry or rollback.",
            impact=await self.impact(profile),
        )

    def backup(self, p):
        with self.reviews.db() as db:
            row = db.execute(
                "SELECT before_content,after_content FROM service_config_backups WHERE id=?",
                (p["backup_id"],),
            ).fetchone()
        if (
            not row
            or sha(row[0]) != p["before_sha256"]
            or sha(row[1]) != p["after_sha256"]
        ):
            raise ValueError("Private backup changed or is unavailable.")
        return row

    async def apply(self, proposal_id, approved_digest):
        original = self.reviews.status(proposal_id)
        profile = original.get("profile", "")
        enabled = (
            self.settings.management_writes_enabled
            and self.services.profile(profile).get("allow_writes") is True
        )

        async def perform(proposal):
            p, r = self.resource(profile, proposal["resource"])
            if self.identity(p, r) != proposal["identity"]:
                raise ValueError(
                    "Service target, fields or permissions changed; propose again."
                )
            if await self.impact(profile) != proposal["impact"]:
                raise ValueError("HA dependency impact changed; propose again.")
            before_raw, after_raw = self.backup(proposal)
            current_raw, _ = await self.snapshot(profile, proposal["resource"])
            if current_raw != before_raw:
                raise ValueError("Configuration changed since review; propose again.")
            after = self.parse(after_raw, r)
            await self.validate(after, r)
            if "file" in r:
                write_file(r["file"], before_raw, after_raw)
                if (await self.snapshot(profile, proposal["resource"]))[0] != after_raw:
                    raise ValueError(
                        "File differs after write; inspect before retrying."
                    )
            else:
                body = self.remote_body(p, r, after, proposal["patch"])
                await self.services.request(
                    profile,
                    r["path"],
                    method="POST" if p["kind"] == "wled" else r.get("method", "PUT"),
                    body=body,
                    binary=True,
                )
                _, observed = await self.snapshot(profile, proposal["resource"])
                for item in proposal["patch"]:
                    if locate(observed, pointer(item["path"])) != item["value"]:
                        raise ValueError(
                            "Remote readback differs; outcome uncertain. Inspect before further action."
                        )
            return {
                "profile": profile,
                "resource": proposal["resource"],
                "verified": True,
                "reloaded": False,
            }

        return await self.reviews.apply(
            proposal_id, approved_digest, "service_config", perform, enabled=enabled
        )

    async def restore(self, proposal_id):
        old = self.reviews.status(proposal_id)
        if old["kind"] != "service_config" or old["status"] not in (
            "applied",
            "failed_or_uncertain",
        ):
            raise ValueError(
                "Select an applied or uncertain service configuration proposal."
            )
        p, r = self.resource(old["profile"], old["resource"])
        if self.identity(p, r) != old["identity"]:
            raise ValueError(
                "Target or allowlist changed; do not restore this backup automatically."
            )
        before_raw, _ = self.backup(old)
        if "file" not in r:
            document = self.parse(before_raw, r)
            inverse = [
                {
                    "op": "replace",
                    "path": item["path"],
                    "value": locate(document, pointer(item["path"])),
                }
                for item in old["patch"]
            ]
            return await self.propose(old["profile"], old["resource"], inverse)
        current, _ = await self.snapshot(old["profile"], old["resource"])
        validation = await self.validate(self.parse(before_raw, r), r)
        return self.save_proposal(
            old["profile"],
            old["resource"],
            p,
            r,
            current,
            before_raw,
            [],
            validation,
            "Restore the original complete file from private backup. This can replace subsequent edits, including credentials; review the redacted full diff. HUMAN acceptance required. No reload or restart.",
            impact=await self.impact(old["profile"]),
        )

    async def propose_reload(self, profile):
        p = self.services.profile(profile)
        reload = p.get("reload")
        if reload == "prometheus" and p["kind"] == "prometheus":
            target = {"method": "POST", "path": "/-/reload"}
        elif isinstance(reload, dict) and set(reload) == {"ha_addon"}:
            target = {
                "method": "POST",
                "path": "/api/services/hassio/app_restart",
                "body": {"app": name(reload["ha_addon"])},
            }
        else:
            raise ValueError(
                'Configure reload="prometheus" or an exact HA add-on slug. No shell/container socket access is provided.'
            )
        snapshots = {
            key: sha((await self.snapshot(profile, key))[0])
            for key in p.get("resources", {})
        }
        return self.reviews.propose(
            {
                "kind": "service_reload",
                "profile": profile,
                "identity": sha(encoded(p)),
                "before": snapshots,
                "after": target,
                "effects": "Reload Prometheus or restart the exact configured HA add-on. This may interrupt monitoring/MQTT/network availability and activates current configuration. Native configuration validation remains the operator responsibility. HUMAN must accept this action separately from file edits. No automatic retries.",
            }
        )

    async def apply_reload(self, proposal_id, approved_digest):
        proposal = self.reviews.status(proposal_id)
        p = self.services.profile(proposal.get("profile", ""))

        async def perform(change):
            current = self.services.profile(change["profile"])
            if (
                sha(encoded(current)) != change["identity"]
                or {
                    key: sha((await self.snapshot(change["profile"], key))[0])
                    for key in current.get("resources", {})
                }
                != change["before"]
            ):
                raise ValueError(
                    "Profile/configuration changed since reload proposal; propose again."
                )
            action = change["after"]
            if action["path"] == "/-/reload":
                await self.services.request(
                    change["profile"],
                    action["path"],
                    method="POST",
                    binary=True,
                    max_bytes=4096,
                )
            else:
                await self.ha.request("POST", action["path"], body=action["body"])
            return {
                "accepted": True,
                "note": "Service accepted reload/restart request. Asynchronous completion and physical operation are not proven; inspect status, never retry blindly.",
            }

        return await self.reviews.apply(
            proposal_id,
            approved_digest,
            "service_reload",
            perform,
            enabled=self.settings.management_writes_enabled
            and p.get("allow_writes") is True,
        )
