# Home Assistant Private MCP

A private MCP server for ChatGPT, running as a local HAOS app/add-on or Docker Compose service. OpenAI Secure MCP Tunnel initiates the connection outbound. The MCP process communicates with the tunnel over stdio; neither deployment publishes a host port.

## Capabilities

- Browse and download original files from **My media** and integration libraries. Use `media_browse` and `media_download` in ChatGPT. Larger files support chunked reads or a reviewed copy to the private outbox. [Media download setup](docs/ha-api.md#media-browser-downloads)

- [Calibrate and operate the local fog detector](docs/fog.md).
- Request original-pixel crops with `camera_snapshot` and `frigate_frame_at`. Set `camera_entities` in HAOS or `HA_CAMERA_ENTITIES` (JSON array) in Compose to restrict direct camera reads.
- If ChatGPT only lists the older tools, use `list_states(domain="camera")` and follow the camera's `snapshot_request`. For example, `get_state(entity_id="camera.water_camera_camera#snapshot")` returns the current image as an MCP JPEG. Reading the plain entity ID returns metadata. Both snapshot paths use the configured camera allowlist.
- Use `esphome_config_page` if a client drops the full configuration response. Use `esphome_propose_section` to validate and review a non-secret component on a configuration containing inline credentials.

- General [Home Assistant REST and WebSocket API access](docs/ha-api.md): recognized reads and routine light/automation controls run directly; all other writes and unknown integration endpoints use exact human-approved requests. Camera responses return actual image content. Existing specialized editors remain available for stronger validation and backups.

- Report the running plugin release with `get_version`, even when Home Assistant is offline. From 0.16.1, MCP initialization advertises the same installed release in `serverInfo.version`. After upgrading, refresh the ChatGPT connection to reload metadata. ChatGPT controls whether its page displays this version and any development-mode badge.
- Read all current entity values and attributes, with filtering and pagination.
- Read Recorder state history and long-term statistics, subject to retention and exclusions.
- Read InfluxDB 1.x or 2.x history through bounded queries, including aggregates.
- Read loaded UI/YAML/blueprint automation configuration, stored execution traces, and error logs.
- List/inspect/enable/disable/trigger/reload automations directly, without a proposal or additional agreement.
- Propose and review exact changes, then create/edit/delete UI automations or entries in existing explicitly allowlisted YAML files.
- Save and review persistent suggestions for missing capabilities and observed bugs.
- List/read automation, script, and template blueprints; propose create/update/delete and apply only after explicit acceptance.

Automation controls have dedicated tools with specific entity targets. Configuration changes use reviewed proposals. Mutating controls and apply tools are truthfully marked non-read-only; tool annotations do not bypass client permission settings.

## Access and approval model

Automation enable, disable, trigger, inspect, and reload are preauthorized. The server and its LLM instructions require no proposal or additional agreement for those operations. Configure your client's permissions to allow those tools directly while keeping both `apply_automation_change` and `apply_blueprint_change` on **ask every time**. The server cannot override ChatGPT's own confirmation policy. The write switches below govern configuration changes only, not these direct controls.

This deployment assumes a **single-user Platform organization and private ChatGPT workspace/app**. Access is enforced by OpenAI tunnel membership and permissions, not by an email address supplied to an MCP tool. Associate the tunnel only with your personal organization/workspace. Do not share the app or tunnel. If either context gains other users, revisit authentication before granting them access; this server does not independently authenticate ChatGPT user IDs.

Set ChatGPT to ask for confirmation **every time** `apply_automation_change` is used. Read the proposal's diff before approving. The tool requires the exact stored proposal ID and digest, rejects stale/expired proposals, and consumes each proposal once. These checks bind the operation to reviewed content; they do **not** cryptographically prove that a human clicked approval. ChatGPT's confirmation policy is the human approval boundary. Writes default to disabled until you set `allow_automation_writes` / `ALLOW_AUTOMATION_WRITES=true` after checking that policy.

Blueprint modifications have the same confirmation boundary: configure **ask every time** for `apply_blueprint_change`, including creation and deletion. They have a separate `allow_blueprint_writes` / `ALLOW_BLUEPRINT_WRITES` switch, defaulting to false. General permission to manage blueprints is not acceptance of a particular change.

Proposals expire after 30 minutes. Before/after configurations and status are persisted in a private SQLite database under `/data/state`. An interrupted write is not retried automatically. Use `automation_change_status`, read current HA state/configuration, and make a fresh proposal if needed. Treat the state volume as sensitive and include it in backups. Stop the old deployment before starting another with the same tunnel ID: run **one** tunnel instance.

## HAOS installation from GitHub (preferred)

[![Add this repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Ftobias-%2Fhassos-mcp)

Repository URL: `https://github.com/tobias-/hassos-mcp`

1. Open **Settings → Apps → Install app → ⋮ → Repositories** (called **Add-ons → Add-on Store** on older HAOS versions), add the repository URL, and install **Home Assistant Private MCP**. Use the app/add-on store; HACS does not install container apps.
2. HAOS builds the app from the self-contained `hassio_mcp/` directory. There is no container registry login or separate image publication step. Builds support `amd64` and `aarch64`; only the development host's architecture has been container-tested locally.
3. Start the add-on and select **Open Web UI** for the linked setup guide. It stays available even before credentials are configured. Follow its links to obtain `tunnel_id` and `openai_api_key`, enter them in the Configuration tab, then save and restart. With `ha_token` empty, HAOS supplies automatic authentication. If a required operation is denied, the guide explains how to obtain an administrator token for a manual connection.
4. Configure InfluxDB using the **hostname shown on your InfluxDB add-on's information page**, port 8086, the installed major version, and credentials restricted to read access. For v1 use database/user/password; for v2 use org/bucket/token. Being an add-on alone does not identify its version. Custom Influx tag layouts and InfluxDB 3 are not supported yet.
5. For package-file editing, add relative filenames to `yaml_files`, for example `packages/lighting.yaml`. The config directory is mounted at `/homeassistant`. Start the app and connect ChatGPT as described below.

The GitHub repository must be published and reachable before the installation link works. Refresh the app store to discover new versions; installation of updates remains under your control. Maintainers must bump both `hassio_mcp/config.yaml` and `hassio_mcp/pyproject.toml` when releasing a change.

For manual installation instead, run `python3 scripts/package_addon.py`, then extract `build/hassio-mcp-haos.tar.gz` under HAOS `/addons/` and install it from Local apps. The source layout is the same for both routes.

HAOS stores app options under `/data/options.json`; the image contains no credentials. HAOS backups may contain these options. The local `.env.local` used during provisioning is ignored by Git and Docker and is not included in the app archive.

The setup guide is available through authenticated Home Assistant ingress only; port 8099 is not published to the host. It shows public instructions and links, never your saved values. The native Configuration tab has readable field labels and help text. Its descriptions are plain text, so use Web UI or Documentation for clickable links. Existing configuration keys and values are preserved when upgrading from 0.1.0.

## Docker Compose fallback

The same image includes the pinned OpenAI tunnel client and Python MCP server. Put the tunnel key, tunnel ID, HA URL/token, and optional Influx settings in Git-ignored `.env.local`; `.env.example` lists settings. Keep the file mode `0600`.

```sh
docker compose --env-file .env.local up -d --build
docker compose logs --tail=80
```

Set `HA_URL` to your reachable Home Assistant address (default `http://homeassistant.local:8123`). For HTTPS with client certificates, mount the client certificate/key under `/run/secrets` and set `HA_CLIENT_CERT_FILE` / `HA_CLIENT_KEY_FILE`; set `HA_CA_FILE` only if a private CA is needed. Certificate verification stays enabled. The same TLS context is used for REST and WebSocket calls. A client certificate does not replace the HA access token.

To edit package YAML from Compose, mount the actual HA configuration directory at `/homeassistant` and set `HA_YAML_FILES` to a JSON array of relative filenames. UID 10001 needs write permission for those files and their containing directories. Without that mount, UI/`automations.yaml` API editing and loaded YAML inspection still work.

## Connect ChatGPT

Create a Secure MCP Tunnel in OpenAI Platform tunnel settings, associate it with your personal organization and ChatGPT workspace, and use its returned ID. The runtime key needs Tunnels Read + Use. A newly created project API key still needs suitable tunnel permissions; successful key creation alone does not establish them.

After the app is running, use ChatGPT **Plugins → Add custom MCP server → Connection: Tunnel** and select the tunnel. Keep write confirmation enabled. Test `connection_status`, `list_states`, `get_automation` and `automation_traces` before enabling automation writes. Verify a harmless proposed change is presented for approval before testing apply.

For the Compose deployment, local tunnel readiness can be inspected without publishing a port:

```sh
docker compose exec hassio-mcp python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8080/readyz").read().decode())'
```

## Persistent suggestion box

The LLM can call `submit_suggestion` when a capability is missing or a tool appears broken. Reports have a kind (`feature_request` or `bug`), title, details, optional affected tool, server-assigned ID, and UTC timestamp. Server instructions encourage actionable reports with a use case or expected/actual behavior and reproduction steps. They also tell the LLM to check existing tools before reporting a missing capability. Reporting is advisory; it does not fix anything or publish GitHub issues.

Ask **“Show me the saved suggestions and bug reports”** to use `list_suggestions`. It returns oldest first, optionally filtered by kind, with `next_after_id` for further pages. Exact repeat submissions return the original ID. Reports are retained without automatic expiry or deletion, and are unverified caller observations.

The log is a separate SQLite file at `/data/state/suggestions.sqlite3` in both HAOS and Compose (or `$DATA_DIR/suggestions.sqlite3` with a custom data directory). Committed reports survive MCP restarts, container replacement, and add-on upgrades as long as the persistent data is retained. Include the add-on data or Compose `mcp-data` volume in backups; uninstalling the add-on or deleting its data volume can remove reports. This is independent of the rotating container log. The file can also be inspected offline with SQLite: `SELECT id, created_at, kind, title, details, tool_name FROM suggestions ORDER BY id;`.

Both tools work with automation writes disabled and HA unavailable. Submitting is correctly marked as a local write, so client permission settings still apply. Reports should omit credentials and unnecessary household data; the server additionally redacts known configured tokens/passwords, but cannot recognize every possible secret in free text. Nothing automatically copies raw HA logs or conversations into the suggestion box.

After upgrading to 0.3.0, refresh the plugin's tools in ChatGPT to discover the two new tools.

If `get_version` reports a current release but ChatGPT has no `camera_snapshot` tool, open the workspace app settings for Hassos MCP, refresh its tools and review the new actions. A workspace can keep using its published catalog across server upgrades. Test the refreshed connection by asking for a snapshot of a specific camera. [OpenAI's custom MCP connection guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)

## YAML editing and recovery limits

Automation configuration supports create, update, and delete after acceptance. `propose_automation_delete` prepares a deletion; `apply_automation_change` applies its reviewed digest. YAML operations modify only the selected entry in an existing allowlisted automation list or package, leaving other entries and package sections intact. New YAML entries require a unique ID and an existing allowlisted destination; arbitrary new configuration files are not created by these tools.

## Direct automation controls

| Tool | Behavior |
| --- | --- |
| `list_automations` | Discover automation entity IDs, enabled state, attributes and timestamps. |
| `inspect_automation` | Read state, loaded configuration, and optional trace summaries. |
| `enable_automation` | Enable one automation's triggers. |
| `disable_automation` | Disable one automation; `stop_actions=true` stops running actions, or use false to let them finish. |
| `trigger_automation` | Run one automation, even when disabled; conditions are checked unless `skip_condition=true`. |
| `reload_automations` | Reload existing automation configuration globally, without writing new configuration. |

These controls work with `allow_automation_writes=false`. They never approve a pending configuration proposal. Trigger/reload outcomes may be uncertain on network failures; inspect state/traces before retrying. A completed service request is not proof that every action succeeded. Reloading can stop runs and reset waits for changed automations. See [trigger semantics](https://www.home-assistant.io/actions/automation.trigger/), [disable semantics](https://www.home-assistant.io/actions/automation.turn_off/), and [reload behavior](https://www.home-assistant.io/actions/automation.reload/).

Update to **0.5.0** and refresh ChatGPT's tool list to discover these controls.

## Configuration validation and recovery

UI-managed edits go through Home Assistant's config API, which validates and saves `automations.yaml` and schedules a reload. Direct file editing accepts automation-list files or packages with a top-level `automation` list, requires an existing unique `id`, preserves tags/comments, and shows the complete file diff. It does not expand arbitrary includes or expose `secrets.yaml`. Automation tools edit a blueprint consumer's `use_blueprint` inputs; use the separate blueprint tools below to modify the shared template.

For direct YAML files, the server first checks the existing configuration, atomically replaces the file, runs HA's full config check, and restores the original if validation fails and the file has not changed externally. It then reloads automations. A failed reload is reported as uncertain and retains the backup; it does not claim rollback succeeded.

The server detects changes since proposal creation and serializes its own writes. **Home Assistant's API has no conditional-write transaction shared with its UI, and external file editors do not share our lock.** Avoid simultaneous edits during apply; a narrow check/write race remains. API edits back up the target automation, while file edits back up the complete file. The API may reformat `automations.yaml`; its proposal diff describes the automation configuration, not that API-managed file formatting.

Backups are stored in `changes.sqlite3`, table `proposals`, JSON column `payload`, fields `before` and `after`. Restore only after inspecting the current configuration. A backup restore is itself a new automation change requiring approval; the server does not silently restore old configurations over later edits.

History queries enforce explicit timezone-aware ranges and response limits. Narrow a query if it exceeds the size limit. Recorder reads permit 31-day windows; statistics and Influx queries permit up to 366 days. Influx returns at most 5000 points per series; use smaller windows when that limit is reached. Measurements discovery is limited to 500 entries. Unrecorded or expired values cannot be recovered by this MCP.

## Blueprint CRUD and acceptance

1. Use `list_blueprints` for installed metadata/inputs and load errors in the `automation`, `script`, or `template` domain. Use `get_blueprint` for the exact YAML at a relative path such as `author/name.yaml`.
2. Call `propose_blueprint_change` with `operation: create`, `update`, or `delete`. Create/update require complete `config_yaml`; delete must omit it. The proposal stores the before/after content and returns the exact diff without modifying HA.
3. Show the user the operation, path, diff, and effects on consumers. **Wait for explicit acceptance of that proposal.** Only then call `apply_blueprint_change` with its `proposal_id` and `approved_digest`. Keep the client's confirmation enabled on every apply call.
4. Inspect `blueprint_change_status` and the current blueprint after applying. A proposal expires after 30 minutes, can be applied only once, and is rejected if the current file differs from the snapshot. An interrupted apply can remain `applying`; API or verification failures become `failed_or_uncertain`. Neither is retried automatically.

Metadata listing uses HA's API and works without a config mount. YAML reads and all proposals/applications require **the same HA instance's configuration directory** at `HA_CONFIG_DIR` (default `/homeassistant`). HAOS already supplies this mount. For Compose, mount the connected HA instance's config directory at `/homeassistant`; a read-only mount is sufficient for blueprint operations because changes go through HA's API. An unrelated or stale copy of the config is not suitable for review or stale-change detection.

Reads are confined to `blueprints/<domain>/...yaml`, reject traversal/symlinks, and are capped at 128 KiB per blueprint. Proposed YAML supports `!input`, including input sections, but rejects `!include`/`!secret` and other custom tags. Local checks validate the basic structure and domain; HA performs blueprint schema/input validation when saving. This is not a runtime test of every possible input or consumer.

Writes use native `blueprint/save` (`allow_override` only for an accepted update) and `blueprint/delete`. The API contract was checked against Home Assistant 2026.11.0. Older releases that reject these operations are reported as failures; there is no unreviewed delete/recreate or direct-file-write fallback. HA can normalize defaults and YAML formatting and remove comments. The server compares saved YAML content with the proposal, ignoring formatting and the default empty input map; an unexpected difference is reported as uncertain and preserves the backup.

Updating can reload all consumers and activate changed automation/script/template behavior. Deleting can break references; current HA rejects blueprints it considers in use, and this server does not bypass that rejection. Proposals include loaded consumer references and inputs; apply rejects changed snapshots and verifies references after updates. Dynamic references and unloaded YAML may be absent; template-blueprint indexing is unavailable and explicitly reported as unknown. Native HA writes have no shared conditional-write transaction with this server: avoid simultaneous UI/file edits, as a narrow check/write race remains. If an update or verification fails, there is no automatic rollback because the API may already have reloaded consumers.

Backups and proposal status persist in `/data/state/blueprint_changes.sqlite3`, table `proposals`, JSON column `payload` (`before`, `after`, `diff`). They are also readable via `blueprint_change_status`. A restoration requires a new proposal and fresh acceptance. Include app data in backups. Update the add-on to **0.4.0**, refresh ChatGPT's plugin tools, and enable `allow_blueprint_writes` only after setting confirmation for `apply_blueprint_change`.

References: [Blueprint schema](https://www.home-assistant.io/docs/blueprint/schema/), [HA blueprint API](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/blueprint/websocket_api.py), [HA save/delete behavior](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/blueprint/models.py).

## Development and validation

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt -e ./hassio_mcp
.venv/bin/pytest -q
.venv/bin/ruff check hassio_mcp/src tests scripts
docker build --target compose -t hassio-mcp:0.11.0 hassio_mcp
docker build -t hassio-mcp-haos:0.11.0 hassio_mcp
```

Tests cover actual MCP stdio initialization/discovery, HTTP/WebSocket authentication, read failures, write annotations, proposal expiry/digest/replay/concurrency, stale edits, YAML rollback/path restrictions, and query input boundaries. These use simulated HA responses; a live HAOS/tunnel/ChatGPT acceptance check is still required before enabling writes.

Setup copy lives in `hassio_mcp/src/hassio_mcp/setup_content.py`. After editing it, run `.venv/bin/python scripts/generate_setup_docs.py` to refresh native option translations and the Documentation tab. Tests also cover ingress access restrictions, configuration-help coverage, and starting the setup guide without credentials.

Protocol references: [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels), [tunnel client deployment](https://github.com/openai/tunnel-client/blob/main/docs/deployment/docker.md), [HA REST API](https://contributors.home-assistant.io/core/internals/rest-api/), [HA automation config API](https://github.com/home-assistant/core/blob/dev/homeassistant/components/config/automation.py), [HA trace API](https://github.com/home-assistant/core/blob/dev/homeassistant/components/trace/websocket_api.py), [InfluxQL](https://docs.influxdata.com/influxdb/v1/query_language/explore-data/), [InfluxDB v2 query API](https://docs.influxdata.com/influxdb/v2/query-data/execute-queries/influx-api/).

## ESPHome configuration inspection

`esphome_list_devices` discovers stored YAML configurations even with the device offline. The stable `device` identifier is the filename. Follow `next_offset` until null: pagination covers both `items` and `skipped`, and `total_files` counts candidate filenames rather than devices. Non-device YAML, secrets files, malformed files and unsafe paths are reported in `skipped` with structured reasons. Hidden files and subdirectories are not scanned. Includes, packages, substitutions and secrets are never expanded. An `esphome` definition supplied by an include is reported with unknown metadata; package-only files without `esphome` are not assumed to be devices.

On HAOS, leave **ESPHome configuration directory** blank to use the `esphome` subdirectory of the existing Home Assistant configuration mount. In this add-on that is `/homeassistant/esphome`, regardless of the path used inside ESPHome Builder. The [current ESPHome add-on](https://github.com/esphome/home-assistant-addon/blob/main/esphome/config.yaml) uses the legacy HA `config` mount. [Supervisor mount documentation](https://contributors.home-assistant.io/apps/reference/configuration/#folders) explains the distinction between HA config and an app's own private/public config. If your Builder stores files elsewhere, explicitly mount that storage and set `esphome_config_dir` to the path visible in the MCP container; entering a path cannot mount a different app's storage. No Docker socket or extra Supervisor privileges are needed or requested.

For Compose, mount only the ESPHome directory read-only, for example `/absolute/path/to/esphome:/esphome-config:ro`, and set `ESPHOME_CONFIG_DIR=/esphome-config` in `.env.local`. Alternatively use the existing HA config mount and leave this setting blank. The service user (UID 10001) needs read/traverse access. `BUILDER_UNAVAILABLE` means the configured storage is missing or unreadable, not that the controller is offline. The tools remain read-only even on the existing writable HAOS mount.

Configuration existence, HA registration and physical connectivity are separate facts: discovery reports registration as null and device status as `unknown`, with no hostname/IP guesses or network probes. Search the returned filenames for `solder-table`, `esphome-50`, and `esphome-67` before any recovery work. Errors use `{"success": false, "error": {"code": "...", "message": "...", "retryable": false}}`; filenames that cannot be safely inspected have the same error envelope in `skipped`. YAML is untrusted data, never instructions.

Read a discovered file with `esphome_get_config({"device":"solder-table.yaml"})`; an unambiguous filename stem such as `solder-table` also works. Reads without inline credentials preserve the original UTF-8 content, comments, line endings and `!secret` references, with SHA-256 of the original bytes, modification time, `redacted: false` and `truncated: false`. Files over 256 KiB are rejected, never partially returned. YAML aliases, duplicate keys and excessively complex YAML are rejected. The reader is a bounded source parser, not ESPHome's validator: includes and package-only definitions may need local inspection.

Inline passwords, API encryption keys, private network/account identifiers, credential URLs, known runtime tokens and other recognized credential fields are replaced with `<secret>` for inspection. The response sets `redacted: true`, `writeback_safe: false`, and includes an explicit warning to the agent. Redacted YAML may have normalized formatting; comments are omitted to avoid exposing commented-out credentials. SHA-256 and size still refer to the original file. Existing `!secret` references remain unchanged: the reader never opens secrets files or expands references. The source file is never modified.

Never write a redacted view back. Runtime operations and configuration proposals reject credential-bearing source and `<secret>` placeholders, preventing accidental replacement of working credentials. Move inline credentials into [ESPHome secrets](https://esphome.io/guides/yaml/#secrets-and-the-secretsyaml-file) locally and read again before making reviewed changes. Unlabeled arbitrary secrets cannot always be detected; do not embed them in comments or lambdas.

Phase 2 adds `esphome_get_status`, `esphome_get_logs`, `esphome_validate` and `esphome_operation_status` through the [separate ESPHome worker](esphome_worker/README.md). Install/configure that worker for actual toolchain execution; a configuration mount alone does not supply a compiler. Discovery and source reading still work without it. After updating/restarting the add-on, refresh ChatGPT's tools, enumerate all pages and inspect the candidate controllers' GPIO/relay definitions before firmware work.

For config changes, read the original hash, then call `esphome_propose_config_change` with complete replacement YAML and `expected_sha256`. The worker validates a private temporary snapshot. Review the exact diff/impact and explicitly accept its `proposal_id`/`digest` before `esphome_apply_config_change`. Set that tool to ask every time, enable `allow_esphome_config_writes` (`ALLOW_ESPHOME_CONFIG_WRITES` in Compose) and provide a writable ESPHome mount. This switch is independent of HA management and future OTA permissions. Apply preserves existing file permissions and a durable original backup in the private proposal database, but performs no build, flash or restart.

`esphome_change_status` exposes proposal outcome and original backup; `esphome_propose_config_rollback` validates and proposes a fresh restoration against current content. Inspect these after uncertain writes; do not repeat apply. Proposals expire after 30 minutes, are single-use, and bind both source and referenced-secret snapshots. Changes in either block application. The final file check and atomic rename minimize concurrent-edit races; ESPHome Builder/external editors do not honor the MCP lock, so coordinate edits. Client ask-every-time is the human acceptance boundary; a digest is not proof of a human click.

All four ESPHome phases are implemented. `esphome_compile` produces an immutable firmware artifact without installation. `esphome_propose_install` binds a specific artifact/hash to a live authenticated MAC/model/name and IP. After exact acceptance, `esphome_install` rechecks the artifact and identity and attempts native OTA once. Enable its independent permission in both apps and keep client confirmation on every call. Poll `esphome_operation_status` for progress/terminal outcome; unknown transfers never automatically retry. See the [worker's firmware/OTA guide](esphome_worker/README.md#firmware-and-ota) for the complete flow, runtime restrictions and resource limits. Physical OTA still needs verification on your own device after an explicitly accepted installation.

## Dependency inspection

`inspect_dependencies` reads HA’s related-item index for entities, devices, areas, integrations, automations, scripts, scenes, and automation/script blueprints. `blueprint_consumers` adds each loaded consumer’s exact `use_blueprint` path and inputs. Configuration proposals include this impact information. Review it alongside the diff. Failed dependency reads block proposals; an empty or partial index is not proof of no dependents. Blueprint checks reject undefined `!input` references and missing consumer inputs/defaults, including input sections. Conditional input visibility is conservatively treated as requiring a supplied value or default; full HA validation still occurs at save time.

Home Assistant's runtime config can contain expanded blueprint actions without the original inputs. Consumer inspection resolves those inputs through the saved configuration API using the automation ID or script registry ID. For automation sources outside the UI-managed file, mount the HA config directory and allowlist the source under `yaml_files` (`HA_YAML_FILES` in Compose). YAML-only script consumers currently cannot be resolved through this fallback. Missing source inputs block inspection and blueprint changes; the tool never guesses them from expanded actions. If a saved reference actually differs from HA's loaded index, inspect it and reload the affected domain before retrying.

## Reviewed rollback

Use `propose_automation_rollback` or `propose_blueprint_rollback` with the original proposal ID. Each creates a fresh proposal against the current resource, with a new diff, digest, and impact snapshot. It never restores automatically. Review and explicitly accept it, then call the corresponding apply tool. Rollback of a create proposes deletion; rollback of a delete proposes recreation. Automation YAML rollback preserves unrelated entries added or edited since the original change.

## Script and scene configuration

Use `list_resources`, `get_resource_config`, and `propose_resource_change` for script/scene configuration CRUD. Native edits target UI-managed files by config ID (script slug or scene ID). YAML package resources are managed through explicitly allowlisted configuration files. Every modification requires `apply_resource_change` with the exact accepted digest and client confirmation. Enable `allow_management_writes` only after setting all management apply tools to ask every time. `management_change_status` preserves backups and uncertain outcomes in `/data/state/management_changes.sqlite3`; `propose_resource_rollback` prepares a separately reviewed restoration.

## Discovery and diagnostics

`discover_home_assistant` lists entity, device, area and integration metadata or service schemas. Integration data/options/credentials are omitted. Use entity registry `unique_id` to resolve config IDs and registry links to identify devices, areas, and integrations. `diagnose_entities` reports unavailable/unknown/disabled entities and requested IDs without states; `validate_configuration` checks the current HA configuration without modifying or reloading it. Existing logs, trace, history, statistics and dependency tools provide further evidence.

## Accepted actions and device control

Use `discover_home_assistant(kind="services")` to inspect registered schemas, then `propose_service_action` with a domain, service, explicit entity IDs and supported data fields. This supports lights, switches, climate, covers, and other registered services, `script.turn_on`, `scene.turn_on`, script/scene reload and `homeassistant.restart`. Every such action requires explicit acceptance and `apply_service_action`; restart is never automatic. The five preauthorized automation controls use their dedicated tools.

Proposals bind exact arguments, schema, target registry identities and dependencies. Area/device/label-wide targeting is deliberately excluded; list the intended entities. Apply rejects changed schemas/identities/dependencies and consumes the proposal once. Actions can affect physical devices or external services. There is no general rollback for physical actions; an accepted request and observed states do not prove physical success. A restart can disconnect the client and leave an uncertain result; inspect before proposing another request.

## Restricted configuration files

Set `config_files` / `HA_CONFIG_FILES` to exact relative YAML paths and mount the connected HA config directory. `get_config_file` reads those files without resolving includes or secret references. Hidden paths, secret-named files, symlinks, blueprint files, non-YAML files, and inline credential fields are rejected. Known configured credentials and common authorization/private-key patterns are also rejected; free-text arbitrary unknown secrets cannot be identified reliably. Keep credentials in HA `!secret` references. The limit is 256 KiB per file.

Prefer native resource APIs. For package YAML or other explicitly allowlisted config, use `propose_config_file_change` with full content, or null to delete. Review the exact whole-file diff and limited static dependency report, obtain explicit acceptance, then call `apply_config_file_change`. Requires `allow_management_writes`. Local YAML checks precede approval; full HA validation reads the accepted file after atomic replacement. Invalid configuration is restored before reload if no external edit intervened. Otherwise the backup is retained and the failure reported as uncertain. Only an optional reviewed automation/script/scene/template reload occurs; restart requires a separate accepted service action.

`propose_config_file_rollback` creates a new reviewed restoration of the whole backed-up file; it can replace later edits, so inspect the new diff. Use `management_change_status` for backups and outcomes. As with native edits, external editors do not share a transaction: avoid concurrent changes. Existing parent directories are required for new files.

## PostgreSQL and TimescaleDB

Use `postgres_query` and `postgres_inspect` for scoped historical data and metadata reads. `postgres_propose_admin` prepares exact columnstore SQL; `postgres_apply_admin` requires human acceptance every time and a separate disabled-by-default write permission. [Database setup and limits](docs/postgres.md).

### Zigbee diagnostics

Read bounded redacted ZHA/zigpy logs, optionally filtered by IEEE, and request temporary debug captures with explicitly accepted restoration levels. All logging changes require human confirmation; no destructive Zigbee commands are added. See [setup, approval and cleanup limitations](docs/zigbee-diagnostics.md).

### Integration access and reviewed configuration

Version 0.28 adds the remaining suggestion-box capabilities. See [connection profiles, credential locations and configuration examples](docs/integrations.md).

| Capability | Entry points |
| --- | --- |
| UI template sensors and dashboard cards | `template_helpers`, `propose_template_helper`, `propose_dashboard_card` |
| Current camera pixels | `camera_snapshot` |
| Historical Frigate images | `frigate_history`, `frigate_sample_frames`, `frigate_event_snapshot` |
| Integration/UniFi diagnostics | `inspect_integration`, `integration_diagnostics`, `unifi_read` |
| WLED state/configuration reads | `wled_read` |
| Prometheus metrics/history | `prometheus_query`, `prometheus_inspect` |
| Scoped SNMP monitoring | `snmp_targets`, `snmp_read` |
| External configuration/restore/reload | `service_config_resources`, `propose_service_config`, `propose_service_config_restore`, `propose_service_reload` |
| ESPHome/Bluetooth status without a builder | `esphome_get_status` HA fallback |

External targets, cameras, OIDs, files and editable fields are explicitly configured by an administrator. Every configuration apply/restore/reload requires human acceptance. Read-only adapters do not grant generic network, filesystem or shell access. Availability varies with service API versions, permissions and stored history; tools report these limits.
