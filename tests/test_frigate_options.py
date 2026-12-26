import json

import pytest
from hassio_mcp.launcher import with_frigate_profile


def test_existing_profiles_unchanged_when_disabled():
    options = {"external_services": '[{"name":"frigate","kind":"frigate"}]'}
    assert with_frigate_profile(options) == options
    options.update(frigate_url="", frigate_cameras=[], frigate_token="")
    assert with_frigate_profile(options) == options


@pytest.mark.parametrize("token", ["", "test-token"])
def test_profile_preserves_existing_service(token):
    existing = {"name": "nvr", "kind": "frigate", "cameras": ["garden"]}
    options = {
        "external_services": json.dumps([existing]),
        "frigate_url": "https://nvr.example",
        "frigate_cameras": ["driveway"],
        "frigate_token": token,
    }
    result = with_frigate_profile(options)
    old, new = json.loads(result["external_services"])
    assert old == existing
    assert new == {
        "name": "frigate",
        "kind": "frigate",
        "url": "https://nvr.example",
        "cameras": ["driveway"],
        **({"token": token} if token else {}),
    }
    assert json.loads(options["external_services"]) == [existing]


@pytest.mark.parametrize(
    "overrides",
    [
        {"frigate_url": ""},
        {"frigate_cameras": []},
        {"frigate_cameras": "driveway"},
        {"frigate_cameras": ["camera.driveway"]},
        {"frigate_cameras": ["*"]},
        {"frigate_url": "https://user:pass@nvr.example"},
        {"frigate_url": "http://nvr.example", "frigate_token": "secret"},
        {"external_services": '[{"name":"frigate","kind":"wled"}]'},
        {"external_services": json.dumps([{"name": str(i)} for i in range(50)])},
    ],
)
def test_invalid_options(overrides):
    options = {"frigate_url": "https://nvr.example", "frigate_cameras": ["driveway"]}
    with pytest.raises(ValueError) as exc:
        with_frigate_profile(options | overrides)
    assert "secret" not in str(exc.value)
