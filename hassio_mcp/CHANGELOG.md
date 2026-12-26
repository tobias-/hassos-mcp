# 0.34.0

- Configure read-only Frigate recording access in the add-on without editing JSON.

# 0.33.0

- Browse Home Assistant Media Browser sources and download original image, audio, video and other files, including media served by configured integration hosts. Large downloads support resumable chunk reads from a temporary snapshot or a human-approved copy to the private transfer outbox.

# 0.32.1

- Camera state and inventory results include a snapshot request that works with the original `get_state(entity_id)` tool signature. An explicit `#snapshot` request returns JPEG pixels using the same authenticated camera reader and limits as `camera_snapshot`. Current camera state results omit the access token and picture URL.

# 0.32.0

- Add native-resolution camera crops, exact-time Frigate frames, ESPHome credential-preserving section edits, explicit config response fields and paginated text fallback.
- Add a persistent, reviewed local fog detector with day/night reference calibration, Recorder weather history and HA sensor outputs. Set fog_apply to ask every time.

# 0.31.0

- Add reviewed multipart uploads and binary archive downloads, continuous MJPEG frame access, and ESPHome camera discovery and snapshots. Configure both new transfer apply tools to ask every time.

# 0.30.0

- Add bounded WebSocket event/entity observations and reviewed custom subscriptions through the general API gateway, with explicit timeout/count/size/disconnection outcomes and automatic session cleanup.
- Preserve pre-acknowledgment events without treating a rejected subscription as successful. No background monitor, automatic reconnect or physical-connectivity inference.

# 0.29.0

- Add a general Home Assistant REST/WebSocket gateway: recognized reads, direct routine light/automation controls, and exact human-approved requests for all other/unknown operations.
- Return redacted JSON/text and actual camera images, expose policy classification and persistent request audit, and prevent URL/protocol/redirect approval bypasses.
- Add a separate broad API write switch, client-confirmation setup, digest/expiry/replay checks and explicit request previews. Specialized editors remain available; generic calls do not promise backups, target-state checks or rollback.

# 0.28.1

- Complete scoped UniFi connected-client detail reads in addition to device statistics and client inventory.

# 0.28.0

- Add scoped external service configuration patches, private backups, reviewed restoration and separately approved reload/restart.

# 0.27.0

- Add native template sensor helper CRUD and layout-preserving dashboard card management with human-reviewed proposals.

# 0.26.0

- Add allowlisted Frigate recording/event history and timestamped historical frame sampling.

# 0.25.0

- Add authenticated camera snapshots as bounded MCP image content with resolution controls and stripped metadata.

# 0.24.0

- Add allowlisted SNMP v2c/v3 GET, GETNEXT, GETBULK and bounded WALK without SET.

# 0.23.0

- Add bounded PromQL history, scrape target health, metric discovery and redacted Prometheus configuration reads.

# 0.22.0

- Add read-only WLED diagnostics, state, segments, effects, presets/playlists and redacted configuration.

# 0.21.0

- Add worker-independent ESPHome and Bluetooth proxy status with explicit evidence and unknown-state handling.

# 0.20.0

- Add scoped external service profiles, integration diagnostics and read-only UniFi Network data.

# 0.19.0

- Add bounded, redacted ZHA/zigpy logs and human-approved temporary debug captures with durable deadlines and explicit restoration maps.
- Read Supervisor Core logs when the legacy error-log endpoint is unavailable; clearly label warning/error-only fallback.
- Accept scoped dynamic logger fields for reviewed non-debug service actions.

# 0.18.0

- Add optional scoped PostgreSQL/TimescaleDB reads with native parameters, SELECT-only AST checks, read-only transactions, timeouts, row/byte limits and persistent audit events.
- Add separately accepted columnstore settings and policy creation for allowlisted hypertables using a distinct limited maintenance role; retain raw rows and reject arbitrary/destructive administrative SQL.
- Add linked setup for database roles, credentials, TLS and table scope; verify against real TimescaleDB 2.23/PostgreSQL 17.

# 0.17.0

- Return ESPHome configuration views with inline credentials replaced by `<secret>` instead of rejecting the entire file. Preserve existing `!secret` references without expanding them.
- Mark redacted views explicitly, warn agents that they are inspection-only, and retain hashes/sizes of the original bytes. Omit comments and normalize YAML only when redaction is needed.
- Keep runtime snapshots and write proposals protected: reject credential-bearing originals and redaction placeholders, without creating proposals or modifying source files.

# 0.16.2

- Fix false credential detection for literal fallback hotspot names (`wifi.ap.ssid`) and local web account names (`web_server.auth.username`) in ESPHome configurations.
- Preserve exact YAML and !secret references. Continue rejecting inline passwords, encryption keys, external network/account identifiers and known credentials, including within the newly allowed fields.

# 0.16.1

- Advertise the installed Hassos MCP release in the MCP initialization response, matching get_version instead of falling back to the MCP SDK version.
- Verify the advertised version through real MCP sessions and both deployment images. Refresh the ChatGPT connection after upgrading to load updated metadata; ChatGPT controls its own development-mode labels.

# 0.16.0

- Implement ESPHome Phase 4: isolated compilation, persistent progress, immutable artifact IDs and firmware/source/snapshot hashes.
- Add exact-device OTA proposals and single-use acceptance, separate MCP/worker OTA permissions, authenticated live MAC/model/name checks and pinned target addresses.
- Recheck firmware bytes before one native OTA attempt. No automatic upload retries/fallbacks; timeout/lost acknowledgement returns an unknown outcome with a pollable operation ID.
- Add a worker health check, controlled build cleanup/history bounds, actual ESP8266 compilation smoke coverage and OTA preflight/approval/uncertainty tests.

# 0.15.0

- Implement ESPHome Phase 3: toolchain-validated immutable config proposals, exact diffs/content hashes, separate write permission and explicit acceptance.
- Reject stale source/secret snapshots, expired/mismatched/replayed proposals; preserve backups and atomically replace source with existing permissions.
- Add persistent proposal inspection and separately reviewed rollback. Uncertain writes are consumed and never retried automatically.

# 0.14.0

- Implement ESPHome Phase 2: live native API status, bounded device/build logs, and toolchain validation of current/proposed YAML.
- Add an authenticated companion HAOS/Compose worker pinned to ESPHome 2026.10.2, without HA mounts or Docker socket access.
- Persist job results, enforce time/resource/output bounds, and forward only referenced secrets in private snapshots.
- Add operation-status polling, runtime scope restrictions and linked worker setup instructions.

# 0.13.0

- Add esphome_get_config for exact UTF-8 YAML reads with original-byte SHA-256, timestamps and explicit redacted/truncated flags.
- Resolve only enumerated filenames or unique filename stems; never expand secrets, includes, packages or substitutions.
- Reject inline credentials, unsafe/non-device files and oversized or unsupported YAML with structured errors and no source snippets.
- Verify offline discovery and original GPIO/relay inspection through the MCP client and isolated containers.

# 0.12.0

- Add read-only esphome_list_devices with offline file discovery, bounded deterministic pagination, literal metadata, and explicit unknown connectivity.
- Resolve the ESPHome root from the HA config mount or an explicit ESPHome directory setting, with linked HAOS and Compose setup instructions.
- Exclude secrets, symlinks, hard links, nonregular files, oversized/complex YAML and unsafe metadata; report non-device YAML separately.

# 0.11.2

- Fix blueprint consumer inspection when Home Assistant returns expanded runtime configuration without the original blueprint reference.
- Resolve original inputs through saved automation/script configuration IDs, including renamed script entities, with allowlisted automation YAML fallback.
- Keep stale-reference and changed-input protections; explain unavailable source configuration instead of incorrectly reporting a changed dependency index.

# 0.11.1

- Add a read-only get_version tool reporting the running server's installed release version without contacting Home Assistant.

# 0.11.0

- Add explicitly allowlisted configuration-file read/edit/create/delete with accepted diffs and persistent backups.
- Validate YAML locally and full HA config after accepted writes; restore rejected files before reload when untouched externally.
- Add separately accepted whole-file rollback and reviewed optional component reload.
- Exclude secret/hidden/symlink paths and inline credential-bearing management payloads.

# 0.10.0

- Add explicitly accepted service/action proposals for devices, script execution, scene activation, reloads and restart.
- Bind approval to exact arguments, registered schema, explicit target identities and dependency snapshots.
- Reject broadened targets and consumed/uncertain retries; physical effects have no automatic rollback.

# 0.9.0

- Discover entity/device/area/integration metadata and supported service schemas.
- Add availability diagnostics and read-only full configuration validation.
- Exclude config-entry data/options/credentials from discovery responses.

# 0.8.0

- Add reviewed native script/scene configuration CRUD with dependency checks, verification and rollback proposals.
- Add a separate management write switch and persistent management proposal status.

# 0.7.0

- Add explicit rollback proposals for blueprint and automation backups.
- Require fresh acceptance and current-state checks for every restoration.
- Restore only the selected YAML automation while preserving unrelated later edits.

# 0.6.0

- Add dependency inspection and blueprint consumer/input snapshots to proposals.
- Reject changed dependency snapshots and missing blueprint inputs before writes.
- Verify consumer references survive blueprint updates; explicitly report indexing limits.

# 0.5.0

- Add direct automation enable, disable, trigger, inspect, and reload tools without a proposal or additional acceptance step.
- Keep configuration create/update/delete and all blueprint writes behind explicit acceptance.
- Add reviewed automation deletion through the UI API or an allowlisted YAML list.
- Support adding new automations to existing allowlisted YAML files.
- Add automation discovery and combined state/configuration/trace inspection.

# 0.4.0

- Add blueprint list/read and reviewed create/update/delete for automation, script, and template domains.
- Require explicit acceptance before every apply; add a separate disabled-by-default blueprint write setting.
- Persist exact diffs and before/after backups, with expiry, stale-file detection, and one-time application.
- Use HA's native save/delete APIs; report failures as uncertain without unsafe retries or fallback writes.
- Add linked setup guidance and verification for blueprint permissions and recovery.

# 0.3.0

- Add a persistent suggestion box for LLM feature requests and observed bugs.
- Add submit_suggestion and paginated list_suggestions tools, usable with automation writes disabled and Home Assistant offline.
- Retain reports in private SQLite storage across restarts and updates, deduplicate exact repeats, and redact known configured credentials.

# 0.2.0

- Add a setup Web UI with direct links and step-by-step guidance for every setting.
- Keep the guide available before tunnel credentials have been configured.
- Add readable configuration labels and help text to the native HAOS form.
- Explain required settings, automatic HAOS access, and optional InfluxDB v1/v2 values.
- Expand the Documentation tab with matching links and troubleshooting.

# 0.1.0

- Initial private MCP server with outbound OpenAI Secure MCP Tunnel.
- Current state, Recorder history/statistics, and InfluxDB v1/v2 reads.
- Automation configuration, execution traces, and error-log inspection.
- Reviewed automation proposals with expiry, replay rejection, backups, and YAML validation rollback.
- GitHub-backed HAOS installation and Docker Compose fallback.
