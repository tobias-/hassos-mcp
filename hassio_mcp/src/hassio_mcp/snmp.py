"""Scoped SNMP v2c/v3 reads. There is deliberately no SET operation."""

import asyncio
import re
from datetime import UTC, datetime

from pysnmp.hlapi.v3arch import asyncio as snmp

from .integrations import bounded, redact


def oid(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:0|1|2)(?:\.(?:0|[1-9][0-9]{0,9})){1,63}", value
    ):
        raise ValueError(
            "Use a numeric OID without a leading dot; no MIB names or URLs."
        )
    parts = tuple(map(int, value.split(".")))
    if any(v > 4294967295 for v in parts) or (parts[0] < 2 and parts[1] > 39):
        raise ValueError("Invalid OID.")
    return parts


def inside(value, root):
    return value[: len(root)] == root


class SNMP:
    def __init__(self, services):
        self.services = services

    def targets(self):
        return {
            "items": [
                {
                    "name": p["name"],
                    "version": p.get("version", "3"),
                    "oids": p.get("oids", []),
                }
                for p in self.services.profiles()
                if p["kind"] == "snmp"
            ],
            "note": "Only configured devices/OID subtrees. Historical metrics require a recorder/scraper; this tool returns current counter samples.",
        }

    async def exchange(self, p, operation, oids, limit):
        host = p.get("host", "")
        if (
            not isinstance(host, str)
            or not host
            or len(host) > 253
            or any(c in host for c in "/@?#")
        ):
            raise ValueError("Configure a device hostname/IP, not a URL.")
        port = int(p.get("port", 161))
        if not 1 <= port <= 65535:
            raise ValueError("Invalid configured SNMP port.")
        version = str(p.get("version", "3"))
        if version == "2c":
            if not p.get("community"):
                raise ValueError("Configure a read-only SNMP community locally.")
            auth = snmp.CommunityData(p["community"], mpModel=1)
        elif version == "3":
            if not all(p.get(k) for k in ("username", "auth_key", "priv_key")):
                raise ValueError(
                    "SNMPv3 requires local username, SHA-256 auth_key and AES-128 priv_key."
                )
            auth = snmp.UsmUserData(
                p["username"],
                p["auth_key"],
                p["priv_key"],
                authProtocol=snmp.USM_AUTH_HMAC192_SHA256,
                privProtocol=snmp.USM_PRIV_CFB128_AES,
            )
        else:
            raise ValueError("Use SNMP version 2c or 3.")
        engine = snmp.SnmpEngine()
        try:
            transport = (
                snmp.Udp6TransportTarget if ":" in host else snmp.UdpTransportTarget
            )
            target = await transport.create((host, port), timeout=2, retries=0)
            context = snmp.ContextData(contextName=p.get("context", ""))
            objects = [snmp.ObjectType(snmp.ObjectIdentity(o)) for o in oids]
            args = (engine, auth, target, context)
            if operation == "walk":
                async for result in snmp.bulk_walk_cmd(
                    *args,
                    0,
                    min(10, limit),
                    objects[0],
                    lexicographicMode=False,
                    maxRows=limit + 1,
                    lookupMib=False,
                ):
                    yield result
            else:
                if operation == "get":
                    result = await snmp.get_cmd(*args, *objects, lookupMib=False)
                elif operation == "getnext":
                    result = await snmp.next_cmd(*args, *objects, lookupMib=False)
                else:
                    result = await snmp.bulk_cmd(
                        *args, 0, min(10, limit), *objects, lookupMib=False
                    )
                yield result
        finally:
            engine.close_dispatcher()

    async def read(self, profile, operation, oids, limit=100):
        p = self.services.profile(profile, "snmp")
        if operation not in ("get", "getnext", "getbulk", "walk"):
            raise ValueError(
                "Only get, getnext, getbulk and walk are supported; no SET."
            )
        if not 1 <= limit <= 1000 or not 1 <= len(oids) <= 16:
            raise ValueError("Use 1–16 OIDs and limit 1–1000.")
        if operation == "walk" and len(oids) != 1:
            raise ValueError("Walk one subtree per request.")
        roots = [oid(s) for s in p.get("oids", [])]
        requested = [oid(s) for s in oids]
        if any(not any(inside(v, r) for r in roots) for v in requested):
            raise ValueError("Requested OID is outside the configured allowlist.")
        rows = []
        truncated = False
        generator = self.exchange(p, operation, oids, limit)
        try:
            async with asyncio.timeout(20):
                async for error, status, _, bindings in generator:
                    if error or status:
                        raise ValueError(
                            "SNMP read failed; check target, permissions and credentials. Protocol error text withheld."
                        )
                    for key, value in bindings:
                        parts = tuple(int(v) for v in key)
                        if not any(inside(parts, r) for r in roots) or (
                            operation == "walk" and not inside(parts, requested[0])
                        ):
                            truncated = True
                            continue
                        if len(rows) >= limit:
                            truncated = True
                            break
                        text = value.prettyPrint()
                        if len(text) > 4096:
                            text = "<value exceeds 4096 characters>"
                            truncated = True
                        rows.append(
                            {
                                "oid": ".".join(map(str, parts)),
                                "type": type(value).__name__,
                                "value": text,
                            }
                        )
                    if len(rows) >= limit:
                        truncated = True
                        break
        except TimeoutError:
            raise ValueError(
                "SNMP exceeded the 20-second budget; narrow the walk. No automatic retry."
            ) from None
        finally:
            await generator.aclose()
        return bounded(
            {
                "items": redact(rows, self.services.settings),
                "truncated": truncated,
                "observed_at": datetime.now(UTC).isoformat(),
                "note": "Read-only current samples, not rates or historical data. GETNEXT/BULK can reach beyond a subtree; out-of-scope returned values are withheld. Use device-side SNMP views/read-only credentials as the enforcement boundary.",
            }
        )
