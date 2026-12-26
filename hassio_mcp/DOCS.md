# Set up Home Assistant Private MCP

Open **Web UI** on this add-on's Information tab for a guided setup page with clickable links. It works before credentials are configured. Enter values in the **Configuration** tab, then **Save and restart**. The guide never collects or displays your credentials.

**Quick start:** On HAOS, only **Tunnel ID** and **OpenAI runtime API key** need to be filled in. Leave the Home Assistant token blank, InfluxDB URL blank, and automation writes off for your first connection.

## Connect to ChatGPT

You only need two values to start on HAOS. Get them from the same personal OpenAI organization. Keep the tunnel associated only with your own organization and ChatGPT workspace.

### Tunnel ID (required)

Configuration field: `tunnel_id`

Open OpenAI tunnel settings, create a Secure MCP Tunnel, and copy its tunnel ID here. Associate it with your personal ChatGPT workspace so it appears when you add the app.

Starts with tunnel_ — copy the whole ID, not a URL.

[Open tunnel settings](https://platform.openai.com/settings/organization/tunnels) · [Tunnel setup and permissions](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

### OpenAI runtime API key (required)

Configuration field: `openai_api_key`

In OpenAI API keys, create a dedicated runtime key for this add-on and copy the secret value into this password field. The key's identity needs Tunnels Read + Use. This is the runtime key, not an admin key or a ChatGPT password.

Use the same organization as the tunnel. Save the key when it is shown.

[Open API keys](https://platform.openai.com/settings/organization/api-keys) · [Required tunnel permissions](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels#permissions-and-access)

## Home Assistant connection

Leave these settings at their defaults for the HAOS app. It obtains access through Supervisor automatically. Use a manual token only when that connection is denied or when running outside HAOS.

### Home Assistant URL

Configuration field: `ha_url`

Leave http://homeassistant:8123 on HAOS. With a manual token, enter the Home Assistant base address reachable from the add-on, without /api. When the token is blank, the app uses the automatic Supervisor connection instead.

HAOS default: http://homeassistant:8123

[Manual connection instructions](https://github.com/tobias-/hassos-mcp/blob/master/hassio_mcp/DOCS.md#home-assistant-connection)

### Home Assistant access token

Configuration field: `ha_token`

Normally leave blank. For a manual connection, open your Home Assistant user profile → Security → Long-lived access tokens, create a token, and paste it here. Automation editing and traces require an administrator account.

Blank = use HAOS automatic authentication.

[Open Home Assistant profile](https://my.home-assistant.io/redirect/profile/) · [Home Assistant authentication help](https://www.home-assistant.io/docs/authentication/)

## Automation and blueprint changes

Automation enable, disable, trigger, inspect, and reload are directly authorized and work even with configuration writes disabled. Configuration create/edit/delete and blueprint changes require explicit acceptance of each proposal. Configure ChatGPT permissions separately for direct controls and apply tools.

### Allow explicitly accepted blueprint changes

Configuration field: `allow_blueprint_writes`

Keep off until ChatGPT is set to ask every time for apply_blueprint_change. Create, update, and delete each require review of the exact proposal and explicit acceptance. Updates can reload all consumers; deletion can break references. HAOS provides the config mount automatically. Compose needs the connected HA config mounted, which can be read-only for blueprint API writes.

Default: off. Independent of automation editing permission.

[Blueprint review and recovery](https://github.com/tobias-/hassos-mcp#blueprint-crud-and-acceptance) · [Home Assistant blueprint schema](https://www.home-assistant.io/docs/blueprint/schema/)

### Allow accepted management changes

Configuration field: `allow_management_writes`

Enables reviewed scripts/scenes and other management apply tools. Every write requires explicit acceptance of the exact proposal. Keep all management apply tools on ask every time in ChatGPT. The five direct automation operations remain independent of this switch.

Default: off. Configure client confirmation before enabling.

[Management and approval workflow](https://github.com/tobias-/hassos-mcp#access-and-approval-model)

### Allow accepted automation configuration changes

Configuration field: `allow_automation_writes`

Controls configuration create, edit, and delete only. First set ChatGPT to ask every time for apply_automation_change, then enable this and restart. Review the exact diff before accepting. Enable/disable/trigger/inspect/reload use separate direct tools and do not require this switch or a proposal.

Default: off. Direct automation controls remain available.

[Connect the app in ChatGPT](https://developers.openai.com/api/docs/guides/custom-mcp-server) · [How approval and recovery work](https://github.com/tobias-/hassos-mcp#access-and-approval-model)

### Allowed automation YAML files

Configuration field: `yaml_files`

Leave empty for UI-managed automations. To edit package YAML, add the existing file paths relative to your Home Assistant configuration directory. Each target automation needs an id. This grants access only to the listed files.

Example: packages/lighting.yaml

[Home Assistant packages](https://www.home-assistant.io/docs/configuration/packages/) · [Supported YAML layouts](https://github.com/tobias-/hassos-mcp#yaml-editing-and-recovery-limits)

### Allowed configuration files

Configuration field: `config_files`

List exact YAML paths relative to the connected Home Assistant config directory, for example packages/lights.yaml or scripts.yaml. This grants read and reviewed whole-file editing access. Secret files, hidden paths, symlinks, blueprint files, and inline credentials are excluded. Use native automation/script/scene APIs where possible. Configuration writes also require accepted proposals and allow_management_writes.

Default: empty. Whole-file rollback can replace later edits; review the new diff.

[Restricted configuration editing](https://github.com/tobias-/hassos-mcp#restricted-configuration-files)

## ESPHome configuration discovery

Find stored device configurations even when the hardware is offline. This only inspects local YAML; it does not check device connectivity or run ESPHome Builder.

### Allow explicitly accepted ESPHome OTA

Configuration field: `allow_esphome_install`

First set ChatGPT to ask every time for esphome_install. Each installation requires a compiled artifact/hash and a fresh accepted proposal naming the exact MAC, model and LAN address. Enable this switch and allow_install in the companion worker. Compose uses ALLOW_ESPHOME_INSTALL for both. A live encrypted native API identity and matching board/name are mandatory. The worker attempts native OTA once; transfers usually reboot the device. Unknown outcomes must be inspected, never automatically retried.

Default: off. Source editing or compilation never grants OTA approval.

[OTA identity, artifact and recovery requirements](https://github.com/tobias-/hassos-mcp/blob/master/esphome_worker/README.md#firmware-and-ota)

### Allow accepted ESPHome configuration changes

Configuration field: `allow_esphome_config_writes`

First configure ChatGPT to ask every time for esphome_apply_config_change, then enable this switch. Each change needs toolchain validation, exact diff review and explicit acceptance. The selected ESPHome directory must be writable. Applying only replaces source YAML; it never compiles, flashes or restarts HA/Builder. Backups are retained with the proposal; rollback requires fresh acceptance.

Default: off. Independent of Home Assistant management writes and OTA permission.

[ESPHome review and recovery](https://github.com/tobias-/hassos-mcp#esphome-configuration-inspection)

### ESPHome worker URL

Configuration field: `esphome_worker_url`

Install the Hassos MCP ESPHome worker add-on from this repository. Copy its Hostname from Information and enter http://HOSTNAME:6053. This is a separate pinned ESPHome runtime, not Builder's UI URL. Compose: enable the esphome profile and use http://esphome-worker:6053. The worker needs LAN access to devices and internet for compiler dependencies; no HA config mount or Docker socket is used.

Blank disables runtime operations; source discovery/reading still work.

[Worker setup](https://github.com/tobias-/hassos-mcp/blob/master/esphome_worker/README.md)

### ESPHome worker authentication token

Configuration field: `esphome_worker_token`

Generate a new random token with openssl rand -hex 32 and save the same value in this field and the worker add-on's worker_token field. Compose uses ESPHOME_WORKER_TOKEN in .env.local. Keep the worker on a trusted private network; use HTTPS when crossing an untrusted network. Never use a Home Assistant or OpenAI API key here.

At least 32 characters. Do not paste it into chat or commit it.

[Worker authentication and isolation](https://github.com/tobias-/hassos-mcp/blob/master/esphome_worker/README.md)

### ESPHome configuration directory

Configuration field: `esphome_config_dir`

Normally leave blank on HAOS: the app uses the esphome subdirectory of its Home Assistant configuration mount (/homeassistant/esphome in this app). In ESPHome Builder, check the YAML filenames and its startup log for the configuration directory. A /config/esphome path inside Builder refers to the shared HA config; use /homeassistant/esphome here. For another layout, enter the absolute directory as mounted inside this MCP container. Setting a path does not create a mount or grant access to another app's private storage. Compose users must mount the directory read-only and set ESPHOME_CONFIG_DIR to that container path.

Blank = HA_CONFIG_DIR/esphome. Compose example: /esphome-config. Discovery never implies that a device is online.

[ESPHome mount and recovery setup](https://github.com/tobias-/hassos-mcp#esphome-configuration-inspection) · [ESPHome Builder configuration](https://github.com/esphome/home-assistant-addon/blob/main/esphome/config.yaml) · [Home Assistant mount paths](https://contributors.home-assistant.io/apps/reference/configuration/#folders) · [ESPHome YAML and secrets](https://esphome.io/guides/yaml/)

## InfluxDB history

Home Assistant's Recorder history works without InfluxDB settings. Add InfluxDB only for data already stored there. Choose the database server's major version, not the Home Assistant add-on release number.

### InfluxDB server URL

Configuration field: `influx_url`

Open the InfluxDB add-on's Information tab and copy its Hostname. Use http://HOSTNAME:8086, or your configured HTTPS address. This is the database API address, not the browser's ingress URL. Leave blank to skip InfluxDB.

Example: http://a0d7b954-influxdb:8086 — verify your own hostname.

[InfluxDB add-on setup](https://github.com/hassio-addons/app-influxdb/blob/main/influxdb/DOCS.md) · [Find your existing HA InfluxDB settings](https://www.home-assistant.io/integrations/influxdb/)

### InfluxDB major version

Configuration field: `influx_version`

Find the database server version in the InfluxDB UI or its startup logs. Choose 1 for database/username/password, or 2 for organization/bucket/token. This app does not support InfluxDB 3 queries.

1.x: use the three v1 fields. 2.x: use the three v2 fields.

[Compare Home Assistant InfluxDB settings](https://www.home-assistant.io/integrations/influxdb/)

### InfluxDB v1: database

Configuration field: `influx_database`

For version 1 only. Copy the database name from the influxdb section of your Home Assistant configuration or the database list in InfluxDB. Use the existing database containing your recorded values.

Often homeassistant; verify the name in your configuration.

[Locate the v1 database setting](https://www.home-assistant.io/integrations/influxdb/#influxdb-1x-configuration-options)

### InfluxDB v1: read-only username

Configuration field: `influx_user`

For version 1 only. Create a dedicated InfluxDB user and grant READ on your Home Assistant database. Enter that username here. This is an InfluxDB account, not your Home Assistant login.

Suggested account name: hassio_mcp_reader

[Create users and grant database READ access](https://docs.influxdata.com/influxdb/v1/administration/authentication_and_authorization/#user-management-commands)

### InfluxDB v1: password

Configuration field: `influx_password`

For version 1 only. Enter the password you chose for the read-only InfluxDB user. If you no longer have it, set a new password for that dedicated account in InfluxDB.

Use the password for the username above.

[Manage InfluxDB user credentials](https://docs.influxdata.com/influxdb/v1/administration/authentication_and_authorization/#user-management-commands)

### InfluxDB v2: organization

Configuration field: `influx_org`

For version 2 only. In the InfluxDB UI, open the account menu → Switch Organizations and copy the organization name that owns your Home Assistant bucket.

This is your InfluxDB organization, independent of OpenAI.

[Find your InfluxDB organization](https://docs.influxdata.com/influxdb/v2/admin/organizations/view-orgs/)

### InfluxDB v2: bucket

Configuration field: `influx_bucket`

For version 2 only. Open InfluxDB → Load Data → Buckets and copy the name of the bucket receiving Home Assistant data. It should match the bucket in your HA influxdb configuration.

Enter the existing bucket name, not its ID.

[Find your bucket](https://docs.influxdata.com/influxdb/v2/admin/buckets/view-buckets/)

### InfluxDB v2: read-only API token

Configuration field: `influx_token`

For version 2 only. In InfluxDB, open Load Data → API Tokens → Generate API Token → Custom API Token. Grant Read for your Home Assistant bucket, then copy the token here. Leave the v1 username and password blank.

Grant bucket Read access; this app does not need Write access.

[Create a scoped InfluxDB API token](https://docs.influxdata.com/influxdb/v2/admin/tokens/create-token/)

## External integration access

Connect dedicated read-only service accounts. URLs and credentials are configured here, never supplied by tools.

### Frigate URL

Configuration field: `frigate_url`

Enter the base URL reachable from this add-on. Leave blank when using only JSON profiles.

Example: https://frigate.example

[Frigate setup](https://github.com/tobias-/hassos-mcp/blob/master/docs/integrations.md#frigate-history)

### Allowed Frigate cameras

Configuration field: `frigate_cameras`

Enter one Frigate camera name per item. At least one is required with a URL.

Example: driveway

[Frigate setup](https://github.com/tobias-/hassos-mcp/blob/master/docs/integrations.md#frigate-history)

### Frigate bearer token

Configuration field: `frigate_token`

Use a read-only token over HTTPS if required. Omit the Bearer prefix.

Default: empty

[Frigate setup](https://github.com/tobias-/hassos-mcp/blob/master/docs/integrations.md#frigate-history)

### External service profiles (private JSON)

Configuration field: `external_services`

A JSON array of named profiles for UniFi, WLED, Prometheus, Frigate, SNMP and scoped configuration files. Create least-privilege credentials in each service and keep writes off until human confirmation is configured. See the setup link for exact schemas and credential locations.

Default: []

[Service setup and examples](https://github.com/tobias-/hassos-mcp/blob/master/docs/integrations.md)

## Zigbee diagnostics

Read-only logs work without enabling changes. Temporary debug logging requires a human-approved restoration plan.

### Allow temporary Zigbee debug logging

Configuration field: `allow_zha_debug`

Keep off until zha_apply_debug and zha_apply_restore ask every time in ChatGPT. A human must verify and accept the exact logger scope, duration and restoration levels. Cleanup is best effort while MCP runs and resumes on restart.

false

[Zigbee diagnostics setup](https://github.com/tobias-/hassos-mcp/blob/master/docs/zigbee-diagnostics.md)

## PostgreSQL and TimescaleDB

Scoped SQL reads and separately accepted columnstore administration. Read credentials and admin credentials are independent.

### PostgreSQL host

Configuration field: `postgres_host`

Copy the PostgreSQL/TimescaleDB app hostname from its Information tab, or use the trusted database server address. One configured server only; tools cannot choose connection URLs.

Default: ""

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### PostgreSQL port

Configuration field: `postgres_port`

Use the PostgreSQL server port, usually 5432. This connects directly to PostgreSQL, not pgAdmin.

Default: 5432

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### PostgreSQL database

Configuration field: `postgres_database`

Use the database containing your historical tables. Create dedicated roles and grant only required schemas/tables; do not use the postgres superuser.

Default: ""

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### PostgreSQL read-only role

Configuration field: `postgres_user`

Create a non-superuser role with CONNECT, schema USAGE and SELECT only on approved tables and metadata views. Revoke access to unsafe user-defined functions. The MCP additionally forces read-only transactions and an SQL allowlist.

Default: ""

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### PostgreSQL read-only password

Configuration field: `postgres_password`

Set the dedicated read-only role password locally. Never paste credentials into SQL tools; values stay in app options.

Default: ""

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### PostgreSQL scoped maintenance role

Configuration field: `postgres_admin_user`

Optional separate non-superuser role owning only approved Timescale hypertables. Never grant superuser, CREATEROLE, CREATEDB, replication or BYPASSRLS. Maintenance tools support columnstore settings and policy creation only.

Default: ""

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### PostgreSQL maintenance password

Configuration field: `postgres_admin_password`

Optional password for the scoped maintenance role. Leave blank with the maintenance role unset to keep writes unavailable.

Default: ""

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### PostgreSQL TLS mode

Configuration field: `postgres_sslmode`

Use require for encrypted transport, verify-full with a trusted certificate and matching hostname. Use disable only for a trusted private container/LAN server without TLS.

Default: require

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### PostgreSQL allowed tables

Configuration field: `postgres_tables`

List exact lowercase schema.table names, for example timeseries.sensor_readings. Read SQL must use these relations or built-in metadata views. Maintenance is restricted to these exact targets.

Default: []

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

### Allow human-approved PostgreSQL maintenance

Configuration field: `allow_postgres_writes`

Keep off until postgres_apply_admin asks every time in ChatGPT. Every operation requires an exact SQL proposal, human acceptance, digest, expiry and one-time use. A consumed or uncertain write must never be retried automatically.

Default: false

[Database setup and permissions](https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md)

## General Home Assistant API access

Use REST and WebSocket APIs without adding a separate MCP tool for each integration. Known reads work immediately; unknown requests and other writes require exact review.

### Allow reviewed Home Assistant API requests and routine light controls

Configuration field: `allow_ha_api_writes`

Before enabling, set ha_api_apply, ha_apply_upload and ha_apply_download to Ask every time in ChatGPT and refresh the tool list. This grants broad access with the existing HA identity, including unknown integration/Supervisor requests after approval. Routine light turn_on/off/toggle with explicit entities can run directly through ha_api_control; existing automation controls remain preauthorized. Generic requests have no automatic backup or rollback. The server cannot verify a ChatGPT approval click.

Default: false

[API policy, examples and client setup](https://github.com/tobias-/hassos-mcp/blob/master/docs/ha-api.md)

### Allowed HA camera entities

Configuration field: `camera_entities`

Optional restriction on camera snapshot and stream tools and direct HA camera proxy paths. Empty uses your HA identity's camera access. Frigate uses its separate profile allowlist.

Default: []

[Camera setup](https://github.com/tobias-/hassos-mcp/blob/master/docs/ha-api.md)

### Media integration download origins

Configuration field: `media_provider_origins`

For a Media Browser integration that serves files on another host, add the exact HTTP or HTTPS origin reported by the download tool. Include a non-default port. HA-served media works with the default empty list.

Example: ["https://media.example.org"]

[Home Assistant Media Source](https://www.home-assistant.io/integrations/media_source/)

## Save and connect

1. Enter the values in this add-on's Configuration tab, then Save and restart the add-on. This guide does not collect or display your credentials.
2. Open ChatGPT → Plugins → Add custom MCP server. Choose Connection: Tunnel and select the tunnel you created.
3. Ask ChatGPT to run connection_status and list a few Home Assistant states. Keep automation writes off until those reads work.

## Troubleshooting

| What you see | What to check |
| --- | --- |
| Setup guide opens but ChatGPT cannot connect | Enter both required OpenAI values, save, and restart the add-on. An available guide does not mean the tunnel is connected. |
| Tunnel is missing in ChatGPT | Check that it is associated with your ChatGPT workspace and that the key/user has Tunnels Read + Use. |
| Permission error from Home Assistant | Leave the HA token blank for automatic access first. If a required API is denied, use an administrator token and the manual URL. |
| No InfluxDB data | Verify the server version, hostname, database/bucket, read permissions, and existing HA InfluxDB integration. This app reads stored data; it does not start recording it. |
| Fields still have old names | Refresh the app store, update to 0.2.0 or newer, and reload the configuration page. |
| Automation writes are disabled | Confirm read access first, configure ChatGPT to ask before each apply, then enable approved edits and restart. |

## Approval and privacy

Keep this tunnel and ChatGPT app private to your personal organization/workspace. The server relies on tunnel access control; it does not independently authenticate ChatGPT user IDs. Run only one instance for a tunnel ID.

An exact proposal ID/digest, expiry, and replay protection bind an apply to a proposed change. They do not prove human approval: ChatGPT's ask-every-time setting is the human confirmation boundary. Saving may activate triggers. Avoid simultaneous edits elsewhere.

Credentials are stored in HAOS app options. Proposal backups live under `/data/state`. Treat HAOS backups as sensitive. If a write fails with uncertain status, inspect the current configuration before proposing again.

[Full access and recovery documentation](https://github.com/tobias-/hassos-mcp#readme)
