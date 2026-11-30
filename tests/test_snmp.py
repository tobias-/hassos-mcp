import pytest
from hassio_mcp.config import Settings
from hassio_mcp.integrations import ExternalServices
from hassio_mcp.snmp import SNMP, oid
from pysnmp.proto.rfc1902 import OctetString


async def test_snmp_scope_and_bounded_walk(monkeypatch):
    services = ExternalServices(
        Settings(
            external_services=[
                {
                    "name": "s",
                    "kind": "snmp",
                    "host": "switch",
                    "oids": ["1.3.6.1.2.1.2"],
                    "community": "private-community",
                    "version": "2c",
                }
            ]
        )
    )
    mgr = SNMP(services)
    calls = []
    closed = []

    async def exchange(p, operation, oids, limit):
        calls.append((operation, oids))
        try:
            yield (
                None,
                0,
                0,
                [
                    (oid("1.3.6.1.2.1.2.1"), OctetString("private-community")),
                    (oid("1.3.6.1.2.1.3.1"), OctetString("out of scope")),
                ],
            )
            yield None, 0, 0, [(oid("1.3.6.1.2.1.2.2"), OctetString("value"))]
        finally:
            closed.append(True)

    monkeypatch.setattr(mgr, "exchange", exchange)
    result = await mgr.read("s", "walk", ["1.3.6.1.2.1.2"], 1)
    assert result["truncated"] and len(result["items"]) == 1
    assert result["items"][0]["value"] == "<secret>" and closed
    for op, oids in [
        ("set", ["1.3.6.1.2.1.2"]),
        ("get", ["1.3.6.1.2.1.20"]),
        ("walk", ["1.3.6.1.2.1.2", "1.3.6.1.2.1.2"]),
    ]:
        with pytest.raises(ValueError):
            await mgr.read("s", op, oids)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "value", ["SNMPv2::sysUpTime", "1.3;rm", "1.03.6", "3.1", "1.99", "1.3.4294967296"]
)
def test_invalid_oids(value):
    with pytest.raises(ValueError):
        oid(value)
