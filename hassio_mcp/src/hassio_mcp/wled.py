"""Read-only WLED JSON endpoints; never its mutating HTTP GET API."""

from .integrations import bounded, paginate, redact

ROUTES = {
    "info": "/json/info",
    "state": "/json/state",
    "effects": "/json/eff",
    "palettes": "/json/pal",
    "presets": "/presets.json",
    "config": "/json/cfg",
}


async def read_wled(services, profile, operation, offset=0, limit=100):
    services.profile(profile, "wled")
    if operation not in ROUTES:
        raise ValueError("Select info, state, effects, palettes, presets or config.")
    result = redact(
        await services.request(profile, ROUTES[operation]), services.settings
    )
    if operation in ("effects", "palettes"):
        result = paginate(
            [{"id": i, "name": n} for i, n in enumerate(result)], offset, limit
        )
    elif operation == "presets":
        result = paginate(
            [{"id": k, "config": v} for k, v in result.items()], offset, limit
        )
    elif offset or limit != 100:
        raise ValueError("Pagination applies to effects, palettes and presets only.")
    return bounded(
        {
            "operation": operation,
            "data": result,
            "redacted": True,
            "coverage": "Current WLED JSON response. State includes segments, active playlist and brightness; info includes firmware/LED/power diagnostics when supported. Presets may contain playlists. Firmware can omit protected configuration. No state changes, preset activation or configuration writes.",
        }
    )
