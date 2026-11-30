"""Reviewed template sensor helpers and layout-preserving dashboard card edits."""

import copy
import json
import re
from contextlib import suppress

from .dependencies import Dependencies
from .discovery import discover
from .ha import HAError
from .integrations import bounded, name, paginate
from .privacy import ensure_no_credentials

FLOW = "/api/config/config_entries/flow"
OPTIONS = "/api/config/config_entries/options/flow"
FIELDS = {
    "name",
    "state",
    "unit_of_measurement",
    "device_class",
    "state_class",
    "device_id",
    "additional_options",
}


def form_values(form):
    values = {}
    for field in form.get("data_schema", []):
        key = field.get("name")
        description = field.get("description") or {}
        if "suggested_value" in description:
            values[key] = description["suggested_value"]
        elif "default" in field:
            values[key] = field["default"]
    return values


class HelpersDashboards:
    def __init__(self, settings, ha, reviews):
        self.settings, self.ha, self.reviews = settings, ha, reviews
        self.dependencies = Dependencies(ha)

    async def helpers(self, offset=0, limit=100):
        entries = [
            r
            for r in await discover(self.ha, "integrations")
            if r["domain"] == "template"
        ]
        return paginate(entries, offset, limit)

    async def entry(self, entry_id):
        data = await self.ha.ws("config_entries/get_single", entry_id=name(entry_id))
        row = data["config_entry"]
        if row["domain"] != "template":
            raise ValueError("Only template integration helpers are managed here.")
        return {
            k: row.get(k)
            for k in ("entry_id", "domain", "title", "modified_at", "source")
        }

    async def abort(self, base, flow_id):
        # Only discard a draft created by this operation, never another person's flow.
        with suppress(HAError, TimeoutError):
            await self.ha.request("DELETE", base + "/" + name(flow_id))

    async def helper(self, entry_id):
        entry = await self.entry(entry_id)
        flow = await self.ha.request("POST", OPTIONS, body={"handler": entry_id})
        try:
            if flow.get("type") != "form" or flow.get("step_id") != "sensor":
                raise ValueError(
                    "This tool manages UI template sensor helpers only, not other template platforms or YAML sensors."
                )
            values = form_values(flow)
            if not isinstance(values.get("state"), str):
                raise ValueError(
                    "HA did not expose saved template values in the options form; refusing an incomplete snapshot."
                )
            values["name"] = entry["title"]
            return bounded(
                {
                    "entry": entry,
                    "config": values,
                    "note": "Opened and discarded an options draft to read saved values. No helper configuration was submitted.",
                }
            )
        finally:
            if flow.get("flow_id"):
                await self.abort(OPTIONS, flow["flow_id"])

    async def validate_helper(self, config):
        if not isinstance(config, dict) or config.keys() - FIELDS:
            raise ValueError("Use supported template sensor fields only.")
        if (
            not isinstance(config.get("name"), str)
            or not 1 <= len(config["name"]) <= 100
            or not isinstance(config.get("state"), str)
        ):
            raise ValueError("Provide a sensor name and state template.")
        bounded(config, 32768)
        ensure_no_credentials(config, self.settings)
        if "<secret>" in json.dumps(config):
            raise ValueError("Redacted placeholders are inspection-only.")
        extra = config.get("additional_options", {})
        if not isinstance(extra, dict) or extra.keys() - {"availability"}:
            raise ValueError("Only availability is supported in additional_options.")
        for value in (config["state"], extra.get("availability")):
            if value is not None:
                # HA renders templates in its sandbox; no service or configuration action.
                await self.ha.request(
                    "POST", "/api/template", body={"template": value}, text=True
                )
        return {
            "template_render": "passed",
            "schema": "HA validates supported field values on final config/options submission. Rendering now does not guarantee future data types or availability.",
        }

    async def propose_helper(self, operation, config=None, entry_id=""):
        if operation not in ("create", "update", "delete"):
            raise ValueError("Choose create, update or delete.")
        if operation == "create" and entry_id:
            raise ValueError("Create does not accept an existing entry_id.")
        before = await self.helper(entry_id) if operation != "create" else None
        validation = (
            await self.validate_helper(config) if operation != "delete" else None
        )
        if operation == "delete" and config is not None:
            raise ValueError("Delete does not accept replacement config.")
        if before:
            ensure_no_credentials(before, self.settings)
        impact = (
            await self.dependencies.related("config_entry", entry_id)
            if before
            else {
                "note": "Creates a sensor which may be referenced by future dashboards/automations."
            }
        )
        return self.reviews.propose(
            {
                "kind": "template_helper",
                "operation": operation,
                "entry_id": entry_id,
                "before": before,
                "after": config,
                "validation": validation,
                "impact": impact,
                "effects": "Create/update/delete a native UI template sensor. Updates reload this helper and can change downstream automation behavior; deletion removes its entities. Exact original values retained with the proposal. Human acceptance required. No automatic rollback; HA has no conditional-write API, so avoid concurrent UI edits.",
            }
        )

    async def apply_helper(self, proposal_id, approved_digest):
        async def perform(p):
            entry_id = p["entry_id"]
            operation = p["operation"]
            if p["before"]:
                if (
                    await self.helper(entry_id) != p["before"]
                    or await self.dependencies.related("config_entry", entry_id)
                    != p["impact"]
                ):
                    raise ValueError(
                        "Helper or dependencies changed since review; propose again."
                    )
            if operation == "delete":
                await self.ha.request(
                    "DELETE", "/api/config/config_entries/entry/" + entry_id
                )
                return {"entry_id": entry_id, "deleted": True}
            await self.validate_helper(p["after"])
            base = FLOW if operation == "create" else OPTIONS
            flow = await self.ha.request(
                "POST",
                base,
                body={"handler": "template" if operation == "create" else entry_id},
            )
            flow_id = name(flow["flow_id"])
            completed = False
            try:
                if operation == "create":
                    if flow.get("type") != "menu" or "sensor" not in flow.get(
                        "menu_options", []
                    ):
                        raise ValueError(
                            "Template creation schema changed; no sensor submitted."
                        )
                    flow = await self.ha.request(
                        "POST", base + "/" + flow_id, body={"next_step_id": "sensor"}
                    )
                if flow.get("type") != "form" or flow.get("step_id") != "sensor":
                    raise ValueError("Unexpected template form; refusing to submit.")
                supplied = copy.deepcopy(p["after"])
                if operation == "update":
                    current = form_values(flow)
                    current["name"] = p["before"]["entry"]["title"]
                    if (
                        current != p["before"]["config"]
                        or await self.entry(entry_id) != p["before"]["entry"]
                    ):
                        raise ValueError(
                            "Helper changed during validation; propose again."
                        )
                    supplied.pop("name")
                fields = {f["name"] for f in flow.get("data_schema", [])}
                if supplied.keys() - fields:
                    raise ValueError(
                        "Fields unsupported by the running HA form; no change submitted."
                    )
                result = await self.ha.request(
                    "POST", base + "/" + flow_id, body=supplied
                )
                if result.get("type") != "create_entry":
                    raise ValueError(
                        "HA rejected helper values or needs another form. Inspect proposal status; no automatic retry."
                    )
                completed = True
                if operation == "create":
                    entry_id = result["result"]["entry_id"]
                elif p["after"]["name"] != p["before"]["entry"]["title"]:
                    await self.ha.ws(
                        "config_entries/update",
                        entry_id=entry_id,
                        title=p["after"]["name"],
                    )
                return {
                    "entry_id": entry_id,
                    "note": "HA accepted the helper. Inspect its new state; a renamed sensor title does not necessarily rename an existing entity_id.",
                }
            finally:
                if not completed:
                    await self.abort(base, flow_id)

        return await self.reviews.apply(
            proposal_id, approved_digest, "template_helper", perform
        )

    async def dashboards(self):
        return {
            "items": await self.ha.ws("lovelace/dashboards/list"),
            "default_dashboard": None,
            "note": "Use url_path=null for Overview. YAML and auto-generated dashboards may need manual take-control before card edits.",
        }

    async def dashboard(self, url_path=None):
        if url_path is not None:
            name(url_path)
        return bounded(await self.ha.ws("lovelace/config", url_path=url_path))

    async def propose_card(
        self,
        url_path,
        operation,
        view_index,
        section_index=None,
        card_index=None,
        card=None,
    ):
        if operation not in ("add", "update", "delete"):
            raise ValueError("Choose add, update or delete.")
        if view_index < 0 or (section_index is not None and section_index < 0):
            raise ValueError("Indices must be nonnegative.")
        dashboards = (await self.dashboards())["items"]
        if any(
            r.get("url_path")
            in (url_path, "lovelace" if url_path is None else url_path)
            and r.get("mode") == "yaml"
            for r in dashboards
        ):
            raise ValueError(
                "YAML dashboard: use reviewed allowlisted YAML editing instead."
            )
        before = await self.dashboard(url_path)
        ensure_no_credentials(before, self.settings)
        if "strategy" in before or not isinstance(before.get("views"), list):
            raise ValueError(
                "Take control of the auto-generated dashboard in HA first; its generated layout cannot safely be preserved server-side."
            )
        after = copy.deepcopy(before)
        previous_card = None
        try:
            view = after["views"][view_index]
            parent = view if section_index is None else view["sections"][section_index]
            if "strategy" in view or (
                view.get("type") == "sections" and section_index is None
            ):
                raise ValueError(
                    "Select an explicit section in a stored dashboard view."
                )
            cards = parent.setdefault("cards", [])
            if not isinstance(cards, list):
                raise ValueError("Invalid card container.")
            if operation != "delete":
                if not isinstance(card, dict) or not isinstance(card.get("type"), str):
                    raise ValueError("Provide a Lovelace card object with type.")
                bounded(card, 32768)
                ensure_no_credentials(card, self.settings)
                if "<secret>" in json.dumps(card):
                    raise ValueError("Cannot write redaction placeholders.")
            if operation == "add":
                index = len(cards) if card_index is None else card_index
                if not 0 <= index <= len(cards):
                    raise ValueError("Invalid card insertion index.")
                cards.insert(index, card)
            else:
                if card_index is None or not 0 <= card_index < len(cards):
                    raise ValueError("Select an existing card index.")
                previous_card = copy.deepcopy(cards[card_index])
                if operation == "update":
                    cards[card_index] = card
                else:
                    cards.pop(card_index)
        except (IndexError, KeyError, TypeError):
            raise ValueError("Select an existing view/section/card.") from None
        entities = sorted(
            set(
                re.findall(
                    r"\b[a-z_]+\.[a-z0-9_]+\b", json.dumps([previous_card, card])
                )
            )
        )
        impact = [await self.dependencies.related("entity", e) for e in entities]
        return self.reviews.propose(
            {
                "kind": "dashboard_card",
                "url_path": url_path,
                "before": before,
                "after": after,
                "referenced_entities": entities,
                "impact": impact,
                "effects": "Save this layout-preserving card edit. Card actions may control devices when used; custom cards require installed frontend resources. Full original dashboard retained as backup. Shape/credential checks passed; frontend rendering cannot be validated here. HA saves whole dashboards without compare-and-swap: avoid simultaneous UI edits.",
            }
        )

    async def apply_card(self, proposal_id, approved_digest):
        async def perform(p):
            if await self.dashboard(p["url_path"]) != p["before"]:
                raise ValueError("Dashboard changed since review; propose again.")
            if [
                await self.dependencies.related("entity", e)
                for e in p["referenced_entities"]
            ] != p["impact"]:
                raise ValueError("Card dependencies changed; propose again.")
            await self.ha.ws(
                "lovelace/config/save", url_path=p["url_path"], config=p["after"]
            )
            if await self.dashboard(p["url_path"]) != p["after"]:
                raise ValueError(
                    "Saved dashboard differs; inspect before any further changes."
                )
            return {"url_path": p["url_path"], "verified": True}

        return await self.reviews.apply(
            proposal_id, approved_digest, "dashboard_card", perform
        )

    async def propose_dashboard_restore(self, proposal_id):
        p = self.reviews.status(proposal_id)
        if p["kind"] != "dashboard_card" or p["status"] not in (
            "applied",
            "failed_or_uncertain",
        ):
            raise ValueError("Select an applied or uncertain dashboard proposal.")
        current = await self.dashboard(p["url_path"])
        ensure_no_credentials(current, self.settings)
        return self.reviews.propose(
            {
                "kind": "dashboard_card",
                "url_path": p["url_path"],
                "before": current,
                "after": p["before"],
                "referenced_entities": [],
                "impact": [],
                "effects": "Restore the original dashboard backup, potentially replacing later edits. Review this new full diff and obtain explicit human acceptance.",
            }
        )
