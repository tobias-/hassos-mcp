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


async def test_real_snmp_v2c_udp_roundtrip():
    import asyncio

    from pyasn1.codec.ber import decoder, encoder
    from pysnmp.proto.api import v2c

    class Agent(asyncio.DatagramProtocol):
        def connection_made(self, transport):
            self.transport = transport

        def datagram_received(self, packet, peer):
            message, _ = decoder.decode(packet, asn1Spec=v2c.Message())
            request = v2c.apiMessage.get_pdu(message)
            response = v2c.apiMessage.get_response(message)
            pdu = v2c.apiMessage.get_pdu(response)
            bindings = v2c.apiPDU.get_varbinds(request)
            v2c.apiPDU.set_varbinds(
                pdu, [(key, v2c.Counter32(42)) for key, _ in bindings]
            )
            self.transport.sendto(encoder.encode(response), peer)

    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        Agent, local_addr=("127.0.0.1", 0)
    )
    try:
        port = transport.get_extra_info("sockname")[1]
        svc = ExternalServices(
            Settings(
                external_services=[
                    {
                        "name": "local",
                        "kind": "snmp",
                        "host": "127.0.0.1",
                        "port": port,
                        "version": "2c",
                        "community": "read-only-test",
                        "oids": ["1.3.6.1.2.1.1"],
                    }
                ]
            )
        )
        result = await SNMP(svc).read("local", "get", ["1.3.6.1.2.1.1.3.0"])
        assert result["items"] == [
            {"oid": "1.3.6.1.2.1.1.3.0", "type": "Counter32", "value": "42"}
        ]
    finally:
        transport.close()
