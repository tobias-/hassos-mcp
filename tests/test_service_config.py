import copy
import json
from types import SimpleNamespace

import pytest
from hassio_mcp.config import Settings
from hassio_mcp.integrations import ExternalServices
from hassio_mcp.review import ReviewStore
from hassio_mcp.service_config import ServiceConfig, patch_document


@pytest.fixture
def manager(tmp_path):
    file = tmp_path / "service.yaml"
    file.write_text(
        "name: old\npassword: existing-private-password\nsettings:\n  enabled: true\n"
    )
    profile = {
        "name": "service",
        "kind": "files",
        "allow_writes": True,
        "reload": {"ha_addon": "app_slug"},
        "resources": {
            "main": {
                "file": str(file),
                "format": "yaml",
                "allowed_fields": ["/name", "/settings"],
            }
        },
    }
    settings = Settings(
        data_dir=tmp_path / "state",
        management_writes_enabled=True,
        external_services=[profile],
    )
    writes = []

    async def request(method, path, body=None):
        writes.append((path, body))
        return []

    m = ServiceConfig(
        ExternalServices(settings),
        SimpleNamespace(request=request),
        ReviewStore(settings),
    )
    return m, file, profile, writes


async def test_file_patch_private_backup_approval_readback_and_restore(manager):
    m, file, _, writes = manager
    original = file.read_text()
    assert (await m.read("service", "main"))["config"]["password"] == "<secret>"
    proposal = await m.propose(
        "service", "main", [{"op": "replace", "path": "/name", "value": "new"}]
    )
    assert (
        file.read_text() == original
        and "existing-private-password" not in json.dumps(proposal)
    )
    assert "existing-private-password" not in json.dumps(
        m.reviews.status(proposal["proposal_id"])
    )
    with pytest.raises(ValueError, match="digest"):
        await m.apply(proposal["proposal_id"], "bad")
    await m.apply(proposal["proposal_id"], proposal["digest"])
    assert (
        "name: new" in file.read_text()
        and "existing-private-password" in file.read_text()
    )
    assert not writes
    with pytest.raises(ValueError, match="consumed"):
        await m.apply(proposal["proposal_id"], proposal["digest"])
    restore = await m.restore(proposal["proposal_id"])
    assert file.read_text() != original
    await m.apply(restore["proposal_id"], restore["digest"])
    assert file.read_text() == original


async def test_scope_staleness_disabled_and_symlinks(manager, tmp_path):
    m, file, profile, _ = manager
    for patch in [
        [{"op": "replace", "path": "/password", "value": "new"}],
        [{"op": "add", "path": "/notallowed", "value": 1}],
        [{"op": "replace", "path": "/name", "value": "<secret>"}],
    ]:
        with pytest.raises(ValueError):
            await m.propose("service", "main", patch)
    p = await m.propose(
        "service", "main", [{"op": "replace", "path": "/name", "value": "new"}]
    )
    profile["allow_writes"] = False
    with pytest.raises(ValueError, match="disabled"):
        await m.apply(p["proposal_id"], p["digest"])
    profile["allow_writes"] = True
    file.write_text(file.read_text() + "# external edit\n")
    with pytest.raises(ValueError, match="changed"):
        await m.apply(p["proposal_id"], p["digest"])
    link = tmp_path / "linked.yaml"
    link.symlink_to(file)
    profile["resources"]["main"]["file"] = str(link)
    with pytest.raises(ValueError, match="symlinked"):
        await m.read("service", "main")


async def test_reload_requires_separate_exact_approval_and_current_config(manager):
    m, file, profile, writes = manager
    p = await m.propose_reload("service")
    assert not writes
    file.write_text(file.read_text() + "# changed\n")
    with pytest.raises(ValueError, match="changed"):
        await m.apply_reload(p["proposal_id"], p["digest"])
    assert not writes
    p = await m.propose_reload("service")
    await m.apply_reload(p["proposal_id"], p["digest"])
    assert writes == [("/api/services/hassio/app_restart", {"app": "app_slug"})]


async def test_wled_partial_write_never_resends_hidden_credentials(
    tmp_path, monkeypatch
):
    settings = Settings(
        data_dir=tmp_path,
        management_writes_enabled=True,
        external_services=[
            {
                "name": "led",
                "kind": "wled",
                "url": "http://led",
                "allow_writes": True,
                "resources": {
                    "cfg": {"path": "/json/cfg", "allowed_fields": ["/id/name"]}
                },
            }
        ],
    )
    svc = ExternalServices(settings)
    current = {"id": {"name": "old"}, "nw": {"psk": "********"}}
    writes = []

    async def request(profile, path, method="GET", body=None, **kwargs):
        assert path == "/json/cfg"
        if method == "POST":
            writes.append(copy.deepcopy(body))
            current["id"]["name"] = body["id"]["name"]
            return b"{}", "application/json"
        return copy.deepcopy(current)

    monkeypatch.setattr(svc, "request", request)
    m = ServiceConfig(svc, None, ReviewStore(settings))
    p = await m.propose(
        "led", "cfg", [{"op": "replace", "path": "/id/name", "value": "new"}]
    )
    assert not writes
    await m.apply(p["proposal_id"], p["digest"])
    assert writes == [{"id": {"name": "new"}}]
    restore = await m.restore(p["proposal_id"])
    await m.apply(restore["proposal_id"], restore["digest"])
    assert current["id"]["name"] == "old"


async def test_native_promtool_is_fixed_no_shell_and_output_is_withheld(
    manager, monkeypatch
):
    m, _, _, _ = manager
    calls = []

    class Process:
        returncode = 0

        async def wait(self):
            return self.returncode

    async def execute(*args, **kwargs):
        calls.append((args, kwargs))
        return Process()

    monkeypatch.setattr(
        "hassio_mcp.service_config.asyncio.create_subprocess_exec", execute
    )
    await m.validate(
        {"scrape_configs": [{"job_name": "test"}]}, {"format": "prometheus"}
    )
    assert calls[0][0][:4] == (
        "/usr/local/bin/promtool",
        "check",
        "config",
        "--syntax-only",
    )
    assert "shell" not in calls[0][1] and calls[0][1]["env"] == {
        "PATH": "/usr/local/bin:/usr/bin:/bin"
    }
    Process.returncode = 1
    with pytest.raises(ValueError, match="Promtool rejected"):
        await m.validate({"scrape_configs": []}, {"format": "prometheus"})


async def test_mosquitto_directives_and_inline_schema(manager):
    m, file, profile, _ = manager
    file.write_text("listener 1883\nremote_password private\n# preserved\n")
    r = profile["resources"]["main"]
    r.update(
        format="mosquitto", allowed_fields=["/lines"], allowed_directives=["listener"]
    )
    assert "private" not in json.dumps(await m.read("service", "main"))
    p = await m.propose(
        "service",
        "main",
        [{"op": "replace", "path": "/lines/0", "value": "listener 1884"}],
    )
    await m.apply(p["proposal_id"], p["digest"])
    assert (
        "remote_password private" in file.read_text()
        and "# preserved" in file.read_text()
    )
    with pytest.raises(ValueError):
        await m.propose(
            "service",
            "main",
            [{"op": "replace", "path": "/lines/1", "value": "remote_password new"}],
        )
    with pytest.raises(ValueError):
        await m.validate(
            {"port": "bad"},
            {
                "format": "json",
                "schema": {
                    "type": "object",
                    "properties": {"port": {"type": "integer"}},
                },
            },
        )


def test_patch_rejects_overlaps_and_malformed_arrays():
    with pytest.raises(ValueError):
        patch_document(
            {"a": {"b": 1}},
            [
                {"op": "replace", "path": "/a", "value": {}},
                {"op": "add", "path": "/a/b", "value": 2},
            ],
            ["/a"],
        )
    with pytest.raises(ValueError):
        patch_document({"a": []}, [{"op": "add", "path": "/a/999", "value": 2}], ["/a"])
