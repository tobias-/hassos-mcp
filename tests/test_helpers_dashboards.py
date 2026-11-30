import copy

import pytest
from hassio_mcp.config import Settings
from hassio_mcp.helpers_dashboards import HelpersDashboards
from hassio_mcp.review import ReviewStore


class HA:
    def __init__(self):
        self.config = {
            "state": "{{ states('sensor.temp') }}",
            "unit_of_measurement": "°C",
        }
        self.title = "Temperature"
        self.modified = 1
        self.dashboard = {
            "title": "Home",
            "views": [
                {
                    "title": "Room",
                    "type": "sections",
                    "sections": [
                        {
                            "type": "grid",
                            "cards": [{"type": "tile", "entity": "light.one"}],
                        }
                    ],
                }
            ],
        }
        self.saved = []
        self.deleted = []
        self.forms = {}
        self.next_id = 0

    def form(self, fid, creating=False):
        fields = {**self.config, **({"name": self.title} if creating else {})}
        return {
            "flow_id": fid,
            "type": "form",
            "step_id": "sensor",
            "data_schema": [
                {"name": k, "description": {"suggested_value": v}}
                for k, v in fields.items()
            ],
        }

    async def ws(self, command, **kwargs):
        if command == "config_entries/get_single":
            return {
                "config_entry": {
                    "entry_id": "entry",
                    "domain": "template",
                    "title": self.title,
                    "modified_at": self.modified,
                    "source": "user",
                }
            }
        if command == "config_entries/update":
            self.title = kwargs["title"]
            return {}
        if command == "lovelace/dashboards/list":
            return [{"url_path": "home", "mode": "storage"}]
        if command == "lovelace/config":
            return copy.deepcopy(self.dashboard)
        if command == "lovelace/config/save":
            self.dashboard = copy.deepcopy(kwargs["config"])
            self.saved.append("dashboard")
            return None
        raise AssertionError(command)

    async def request(self, method, path, body=None, **kwargs):
        if path == "/api/template":
            return "23"
        if method == "DELETE":
            self.deleted.append(path)
            return {}
        base = "/api/config/config_entries/"
        if path in (base + "flow", base + "options/flow"):
            self.next_id += 1
            fid = "flow" + str(self.next_id)
            creating = path == base + "flow"
            self.forms[fid] = creating
            if creating:
                return {"type": "menu", "flow_id": fid, "menu_options": ["sensor"]}
            return self.form(fid)
        fid = path.rsplit("/", 1)[-1]
        if body == {"next_step_id": "sensor"}:
            return self.form(fid, True)
        assert fid in self.forms
        self.config = {k: v for k, v in body.items() if k != "name"}
        self.saved.append("helper")
        self.modified += 1
        return {"type": "create_entry", "result": {"entry_id": "entry"}}


@pytest.fixture
def manager(tmp_path):
    settings = Settings(data_dir=tmp_path, management_writes_enabled=True)
    m = HelpersDashboards(settings, HA(), ReviewStore(settings))

    async def related(kind, value):
        return {"kind": kind, "value": value}

    m.dependencies.related = related
    return m


async def test_helper_drafts_are_discarded_and_updates_require_exact_acceptance(
    manager,
):
    before = await manager.helper("entry")
    assert not manager.ha.saved and manager.ha.deleted[-1].endswith("/flow1")
    config = {**before["config"], "state": "{{ 42 }}"}
    p = await manager.propose_helper("update", config, "entry")
    assert not manager.ha.saved
    with pytest.raises(ValueError, match="digest"):
        await manager.apply_helper(p["proposal_id"], "bad")
    await manager.apply_helper(p["proposal_id"], p["digest"])
    assert manager.ha.config["state"] == "{{ 42 }}" and manager.ha.saved == ["helper"]
    with pytest.raises(ValueError, match="consumed"):
        await manager.apply_helper(p["proposal_id"], p["digest"])


async def test_create_delete_and_stale_helper(manager):
    p = await manager.propose_helper(
        "create", {"name": "New", "state": "{{ 1 }}", "unit_of_measurement": "°C"}
    )
    await manager.apply_helper(p["proposal_id"], p["digest"])
    p = await manager.propose_helper("delete", entry_id="entry")
    manager.ha.modified += 1
    with pytest.raises(ValueError, match="changed"):
        await manager.apply_helper(p["proposal_id"], p["digest"])
    assert "/api/config/config_entries/entry/entry" not in manager.ha.deleted
    p = await manager.propose_helper("delete", entry_id="entry")
    await manager.apply_helper(p["proposal_id"], p["digest"])
    assert manager.ha.deleted[-1] == "/api/config/config_entries/entry/entry"


async def test_card_edit_preserves_layout_stale_checks_and_reviewed_restore(manager):
    original = copy.deepcopy(manager.ha.dashboard)
    p = await manager.propose_card(
        "home", "add", 0, 0, card={"type": "tile", "entity": "sensor.temp"}
    )
    assert manager.ha.dashboard == original and not manager.ha.saved
    assert (
        p["after"]["views"][0]["sections"][0]["cards"][0]
        == original["views"][0]["sections"][0]["cards"][0]
    )
    with pytest.raises(ValueError, match="digest"):
        await manager.apply_card(p["proposal_id"], "bad")
    await manager.apply_card(p["proposal_id"], p["digest"])
    assert len(manager.ha.dashboard["views"][0]["sections"][0]["cards"]) == 2
    restore = await manager.propose_dashboard_restore(p["proposal_id"])
    assert manager.ha.dashboard != original
    await manager.apply_card(restore["proposal_id"], restore["digest"])
    assert manager.ha.dashboard == original
    p = await manager.propose_card("home", "delete", 0, 0, 0)
    manager.ha.dashboard["title"] = "Changed elsewhere"
    with pytest.raises(ValueError, match="changed"):
        await manager.apply_card(p["proposal_id"], p["digest"])


async def test_write_switch_and_unsupported_layout(manager):
    p = await manager.propose_card("home", "delete", 0, 0, 0)
    manager.settings.management_writes_enabled = False
    with pytest.raises(ValueError, match="disabled"):
        await manager.apply_card(p["proposal_id"], p["digest"])
    assert not manager.ha.saved
    manager.ha.dashboard = {"strategy": {"type": "original-states"}}
    with pytest.raises(ValueError, match="Take control"):
        await manager.propose_card(
            None, "add", 0, card={"type": "markdown", "content": "x"}
        )
