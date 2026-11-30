"""HA-native ESPHome observations, independent of the build worker and local YAML."""

from datetime import UTC, datetime

from .discovery import discover
from .ha import HAError
from .integrations import bounded, redact


async def inspect_esphome(settings, ha, device):
    def normalized(value):
        return (
            str(value)
            .removesuffix(".yaml")
            .removesuffix(".yml")
            .casefold()
            .replace("_", "-")
            .replace(" ", "-")
        )

    entries = [
        e for e in await discover(ha, "integrations") if e["domain"] == "esphome"
    ]
    matches = [
        e
        for e in entries
        if device == e["entry_id"]
        or normalized(device) == normalized(e.get("title", ""))
    ]
    if len(matches) != 1:
        raise ValueError(
            "Select a unique ESPHome integration entry_id or title from discover_home_assistant. Filename matching is only a convenience, not device identity."
        )
    entry = matches[0]
    registry = [
        r
        for r in await discover(ha, "entities")
        if r.get("config_entry_id") == entry["entry_id"]
    ]
    ids = {r["entity_id"] for r in registry}
    states = [
        {
            k: r.get(k)
            for k in (
                "entity_id",
                "state",
                "last_changed",
                "last_updated",
                "last_reported",
            )
        }
        for r in await ha.states()
        if r["entity_id"] in ids
    ]
    available = [r for r in states if r["state"] not in ("unknown", "unavailable")]
    diag = None
    diagnostic_error = None
    try:
        data = await ha.request(
            "GET", "/api/diagnostics/config_entry/" + entry["entry_id"]
        )
        diag = data.get("data", data)
    except (HAError, ValueError, TimeoutError):
        diagnostic_error = "HA diagnostics unavailable: check admin permission, integration support and current load state."
    bluetooth = diag.get("bluetooth") if isinstance(diag, dict) else None
    # A live Bluetooth proxy's availability is native API evidence, unlike persisted registry/storage data.
    proxy_available = (
        bluetooth.get("available") if isinstance(bluetooth, dict) else None
    )
    return bounded(
        redact(
            {
                "success": True,
                "source": "home_assistant",
                "device": device,
                "entry": entry,
                "observed_at": datetime.now(UTC).isoformat(),
                "status": "online" if proxy_available is True else "unknown",
                "native_api_evidence": "Bluetooth proxy reports available"
                if proxy_available is True
                else "No direct native API connectivity observation; builder probe unavailable.",
                "ha_availability": "available"
                if available
                else "unavailable_or_unknown",
                "entities": states,
                "bluetooth": bluetooth,
                "diagnostics": diag,
                "diagnostic_error": diagnostic_error,
                "coverage": "Integration load state, entity last_reported timestamps and stored device information are HA observations, not device last-seen or proof of connectivity. Bluetooth fields (free/limit connections, scanner advertisements/timestamps) depend on HA support and current runtime. Missing advertisements do not prove radio silence. No probing, firmware changes or writes.",
            },
            settings,
        )
    )
