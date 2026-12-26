"""Shared, public setup guidance for the HA configuration form, Web UI, and docs."""

TUNNEL_GUIDE = "https://developers.openai.com/api/docs/guides/secure-mcp-tunnels"
TUNNELS = "https://platform.openai.com/settings/organization/tunnels"
KEYS = "https://platform.openai.com/settings/organization/api-keys"
HA_AUTH = "https://www.home-assistant.io/docs/authentication/"
INFLUX_HA = "https://www.home-assistant.io/integrations/influxdb/"
INFLUX_ADDON = (
    "https://github.com/hassio-addons/app-influxdb/blob/main/influxdb/DOCS.md"
)
INFLUX_V1 = "https://docs.influxdata.com/influxdb/v1/administration/authentication_and_authorization/"
INFLUX_TOKEN = "https://docs.influxdata.com/influxdb/v2/admin/tokens/create-token/"
DOCS = "https://github.com/tobias-/hassos-mcp/blob/master/hassio_mcp/DOCS.md"

GROUPS = [
    {
        "id": "openai",
        "title": "Connect to ChatGPT",
        "badge": "Start here",
        "intro": "You only need two values to start on HAOS. Get them from the same personal OpenAI organization. Keep the tunnel associated only with your own organization and ChatGPT workspace.",
        "fields": [
            {
                "key": "tunnel_id",
                "name": "Tunnel ID",
                "required": True,
                "help": "Open OpenAI tunnel settings, create a Secure MCP Tunnel, and copy its tunnel ID here. Associate it with your personal ChatGPT workspace so it appears when you add the app.",
                "example": "Starts with tunnel_ — copy the whole ID, not a URL.",
                "links": [
                    ("Open tunnel settings", TUNNELS),
                    ("Tunnel setup and permissions", TUNNEL_GUIDE),
                ],
            },
            {
                "key": "openai_api_key",
                "name": "OpenAI runtime API key",
                "required": True,
                "help": "In OpenAI API keys, create a dedicated runtime key for this add-on and copy the secret value into this password field. The key's identity needs Tunnels Read + Use. This is the runtime key, not an admin key or a ChatGPT password.",
                "example": "Use the same organization as the tunnel. Save the key when it is shown.",
                "links": [
                    ("Open API keys", KEYS),
                    (
                        "Required tunnel permissions",
                        TUNNEL_GUIDE + "#permissions-and-access",
                    ),
                ],
            },
        ],
    },
    {
        "id": "home-assistant",
        "title": "Home Assistant connection",
        "badge": "Automatic on HAOS",
        "intro": "Leave these settings at their defaults for the HAOS app. It obtains access through Supervisor automatically. Use a manual token only when that connection is denied or when running outside HAOS.",
        "fields": [
            {
                "key": "ha_url",
                "name": "Home Assistant URL",
                "required": False,
                "help": "Leave http://homeassistant:8123 on HAOS. With a manual token, enter the Home Assistant base address reachable from the add-on, without /api. When the token is blank, the app uses the automatic Supervisor connection instead.",
                "example": "HAOS default: http://homeassistant:8123",
                "links": [
                    (
                        "Manual connection instructions",
                        DOCS + "#home-assistant-connection",
                    )
                ],
            },
            {
                "key": "ha_token",
                "name": "Home Assistant access token",
                "required": False,
                "help": "Normally leave blank. For a manual connection, open your Home Assistant user profile → Security → Long-lived access tokens, create a token, and paste it here. Automation editing and traces require an administrator account.",
                "example": "Blank = use HAOS automatic authentication.",
                "links": [
                    (
                        "Open Home Assistant profile",
                        "https://my.home-assistant.io/redirect/profile/",
                    ),
                    ("Home Assistant authentication help", HA_AUTH),
                ],
            },
        ],
    },
    {
        "id": "automations",
        "title": "Automation and blueprint changes",
        "badge": "Optional",
        "intro": "Automation enable, disable, trigger, inspect, and reload are directly authorized and work even with configuration writes disabled. Configuration create/edit/delete and blueprint changes require explicit acceptance of each proposal. Configure ChatGPT permissions separately for direct controls and apply tools.",
        "fields": [
            {
                "key": "allow_blueprint_writes",
                "name": "Allow explicitly accepted blueprint changes",
                "required": False,
                "help": "Keep off until ChatGPT is set to ask every time for apply_blueprint_change. Create, update, and delete each require review of the exact proposal and explicit acceptance. Updates can reload all consumers; deletion can break references. HAOS provides the config mount automatically. Compose needs the connected HA config mounted, which can be read-only for blueprint API writes.",
                "example": "Default: off. Independent of automation editing permission.",
                "links": [
                    (
                        "Blueprint review and recovery",
                        "https://github.com/tobias-/hassos-mcp#blueprint-crud-and-acceptance",
                    ),
                    (
                        "Home Assistant blueprint schema",
                        "https://www.home-assistant.io/docs/blueprint/schema/",
                    ),
                ],
            },
            {
                "key": "allow_management_writes",
                "name": "Allow accepted management changes",
                "required": False,
                "help": "Enables reviewed scripts/scenes and other management apply tools. Every write requires explicit acceptance of the exact proposal. Keep all management apply tools on ask every time in ChatGPT. The five direct automation operations remain independent of this switch.",
                "example": "Default: off. Configure client confirmation before enabling.",
                "links": [
                    (
                        "Management and approval workflow",
                        "https://github.com/tobias-/hassos-mcp#access-and-approval-model",
                    )
                ],
            },
            {
                "key": "allow_automation_writes",
                "name": "Allow accepted automation configuration changes",
                "required": False,
                "help": "Controls configuration create, edit, and delete only. First set ChatGPT to ask every time for apply_automation_change, then enable this and restart. Review the exact diff before accepting. Enable/disable/trigger/inspect/reload use separate direct tools and do not require this switch or a proposal.",
                "example": "Default: off. Direct automation controls remain available.",
                "links": [
                    (
                        "Connect the app in ChatGPT",
                        "https://developers.openai.com/api/docs/guides/custom-mcp-server",
                    ),
                    (
                        "How approval and recovery work",
                        "https://github.com/tobias-/hassos-mcp#access-and-approval-model",
                    ),
                ],
            },
            {
                "key": "yaml_files",
                "name": "Allowed automation YAML files",
                "required": False,
                "help": "Leave empty for UI-managed automations. To edit package YAML, add the existing file paths relative to your Home Assistant configuration directory. Each target automation needs an id. This grants access only to the listed files.",
                "example": "Example: packages/lighting.yaml",
                "links": [
                    (
                        "Home Assistant packages",
                        "https://www.home-assistant.io/docs/configuration/packages/",
                    ),
                    (
                        "Supported YAML layouts",
                        "https://github.com/tobias-/hassos-mcp#yaml-editing-and-recovery-limits",
                    ),
                ],
            },
            {
                "key": "config_files",
                "name": "Allowed configuration files",
                "required": False,
                "help": "List exact YAML paths relative to the connected Home Assistant config directory, for example packages/lights.yaml or scripts.yaml. This grants read and reviewed whole-file editing access. Secret files, hidden paths, symlinks, blueprint files, and inline credentials are excluded. Use native automation/script/scene APIs where possible. Configuration writes also require accepted proposals and allow_management_writes.",
                "example": "Default: empty. Whole-file rollback can replace later edits; review the new diff.",
                "links": [
                    (
                        "Restricted configuration editing",
                        "https://github.com/tobias-/hassos-mcp#restricted-configuration-files",
                    )
                ],
            },
        ],
    },
    {
        "id": "esphome",
        "title": "ESPHome configuration discovery",
        "badge": "Read-only",
        "intro": "Find stored device configurations even when the hardware is offline. This only inspects local YAML; it does not check device connectivity or run ESPHome Builder.",
        "fields": [
            {
                "key": "allow_esphome_install",
                "name": "Allow explicitly accepted ESPHome OTA",
                "required": False,
                "help": "First set ChatGPT to ask every time for esphome_install. Each installation requires a compiled artifact/hash and a fresh accepted proposal naming the exact MAC, model and LAN address. Enable this switch and allow_install in the companion worker. Compose uses ALLOW_ESPHOME_INSTALL for both. A live encrypted native API identity and matching board/name are mandatory. The worker attempts native OTA once; transfers usually reboot the device. Unknown outcomes must be inspected, never automatically retried.",
                "example": "Default: off. Source editing or compilation never grants OTA approval.",
                "links": [
                    (
                        "OTA identity, artifact and recovery requirements",
                        "https://github.com/tobias-/hassos-mcp/blob/master/esphome_worker/README.md#firmware-and-ota",
                    )
                ],
            },
            {
                "key": "allow_esphome_config_writes",
                "name": "Allow accepted ESPHome configuration changes",
                "required": False,
                "help": "First configure ChatGPT to ask every time for esphome_apply_config_change, then enable this switch. Each change needs toolchain validation, exact diff review and explicit acceptance. The selected ESPHome directory must be writable. Applying only replaces source YAML; it never compiles, flashes or restarts HA/Builder. Backups are retained with the proposal; rollback requires fresh acceptance.",
                "example": "Default: off. Independent of Home Assistant management writes and OTA permission.",
                "links": [
                    (
                        "ESPHome review and recovery",
                        "https://github.com/tobias-/hassos-mcp#esphome-configuration-inspection",
                    )
                ],
            },
            {
                "key": "esphome_worker_url",
                "name": "ESPHome worker URL",
                "required": False,
                "help": "Install the Hassos MCP ESPHome worker add-on from this repository. Copy its Hostname from Information and enter http://HOSTNAME:6053. This is a separate pinned ESPHome runtime, not Builder's UI URL. Compose: enable the esphome profile and use http://esphome-worker:6053. The worker needs LAN access to devices and internet for compiler dependencies; no HA config mount or Docker socket is used.",
                "example": "Blank disables runtime operations; source discovery/reading still work.",
                "links": [
                    (
                        "Worker setup",
                        "https://github.com/tobias-/hassos-mcp/blob/master/esphome_worker/README.md",
                    )
                ],
            },
            {
                "key": "esphome_worker_token",
                "name": "ESPHome worker authentication token",
                "required": False,
                "help": "Generate a new random token with openssl rand -hex 32 and save the same value in this field and the worker add-on's worker_token field. Compose uses ESPHOME_WORKER_TOKEN in .env.local. Keep the worker on a trusted private network; use HTTPS when crossing an untrusted network. Never use a Home Assistant or OpenAI API key here.",
                "example": "At least 32 characters. Do not paste it into chat or commit it.",
                "links": [
                    (
                        "Worker authentication and isolation",
                        "https://github.com/tobias-/hassos-mcp/blob/master/esphome_worker/README.md",
                    )
                ],
            },
            {
                "key": "esphome_config_dir",
                "name": "ESPHome configuration directory",
                "required": False,
                "help": "Normally leave blank on HAOS: the app uses the esphome subdirectory of its Home Assistant configuration mount (/homeassistant/esphome in this app). In ESPHome Builder, check the YAML filenames and its startup log for the configuration directory. A /config/esphome path inside Builder refers to the shared HA config; use /homeassistant/esphome here. For another layout, enter the absolute directory as mounted inside this MCP container. Setting a path does not create a mount or grant access to another app's private storage. Compose users must mount the directory read-only and set ESPHOME_CONFIG_DIR to that container path.",
                "example": "Blank = HA_CONFIG_DIR/esphome. Compose example: /esphome-config. Discovery never implies that a device is online.",
                "links": [
                    (
                        "ESPHome mount and recovery setup",
                        "https://github.com/tobias-/hassos-mcp#esphome-configuration-inspection",
                    ),
                    (
                        "ESPHome Builder configuration",
                        "https://github.com/esphome/home-assistant-addon/blob/main/esphome/config.yaml",
                    ),
                    (
                        "Home Assistant mount paths",
                        "https://contributors.home-assistant.io/apps/reference/configuration/#folders",
                    ),
                    ("ESPHome YAML and secrets", "https://esphome.io/guides/yaml/"),
                ],
            },
        ],
    },
    {
        "id": "influx",
        "title": "InfluxDB history",
        "badge": "Optional",
        "intro": "Home Assistant's Recorder history works without InfluxDB settings. Add InfluxDB only for data already stored there. Choose the database server's major version, not the Home Assistant add-on release number.",
        "fields": [
            {
                "key": "influx_url",
                "name": "InfluxDB server URL",
                "required": False,
                "help": "Open the InfluxDB add-on's Information tab and copy its Hostname. Use http://HOSTNAME:8086, or your configured HTTPS address. This is the database API address, not the browser's ingress URL. Leave blank to skip InfluxDB.",
                "example": "Example: http://a0d7b954-influxdb:8086 — verify your own hostname.",
                "links": [
                    ("InfluxDB add-on setup", INFLUX_ADDON),
                    ("Find your existing HA InfluxDB settings", INFLUX_HA),
                ],
            },
            {
                "key": "influx_version",
                "name": "InfluxDB major version",
                "required": False,
                "help": "Find the database server version in the InfluxDB UI or its startup logs. Choose 1 for database/username/password, or 2 for organization/bucket/token. This app does not support InfluxDB 3 queries.",
                "example": "1.x: use the three v1 fields. 2.x: use the three v2 fields.",
                "links": [("Compare Home Assistant InfluxDB settings", INFLUX_HA)],
            },
            {
                "key": "influx_database",
                "name": "InfluxDB v1: database",
                "required": False,
                "help": "For version 1 only. Copy the database name from the influxdb section of your Home Assistant configuration or the database list in InfluxDB. Use the existing database containing your recorded values.",
                "example": "Often homeassistant; verify the name in your configuration.",
                "links": [
                    (
                        "Locate the v1 database setting",
                        INFLUX_HA + "#influxdb-1x-configuration-options",
                    )
                ],
            },
            {
                "key": "influx_user",
                "name": "InfluxDB v1: read-only username",
                "required": False,
                "help": "For version 1 only. Create a dedicated InfluxDB user and grant READ on your Home Assistant database. Enter that username here. This is an InfluxDB account, not your Home Assistant login.",
                "example": "Suggested account name: hassio_mcp_reader",
                "links": [
                    (
                        "Create users and grant database READ access",
                        INFLUX_V1 + "#user-management-commands",
                    )
                ],
            },
            {
                "key": "influx_password",
                "name": "InfluxDB v1: password",
                "required": False,
                "help": "For version 1 only. Enter the password you chose for the read-only InfluxDB user. If you no longer have it, set a new password for that dedicated account in InfluxDB.",
                "example": "Use the password for the username above.",
                "links": [
                    (
                        "Manage InfluxDB user credentials",
                        INFLUX_V1 + "#user-management-commands",
                    )
                ],
            },
            {
                "key": "influx_org",
                "name": "InfluxDB v2: organization",
                "required": False,
                "help": "For version 2 only. In the InfluxDB UI, open the account menu → Switch Organizations and copy the organization name that owns your Home Assistant bucket.",
                "example": "This is your InfluxDB organization, independent of OpenAI.",
                "links": [
                    (
                        "Find your InfluxDB organization",
                        "https://docs.influxdata.com/influxdb/v2/admin/organizations/view-orgs/",
                    )
                ],
            },
            {
                "key": "influx_bucket",
                "name": "InfluxDB v2: bucket",
                "required": False,
                "help": "For version 2 only. Open InfluxDB → Load Data → Buckets and copy the name of the bucket receiving Home Assistant data. It should match the bucket in your HA influxdb configuration.",
                "example": "Enter the existing bucket name, not its ID.",
                "links": [
                    (
                        "Find your bucket",
                        "https://docs.influxdata.com/influxdb/v2/admin/buckets/view-buckets/",
                    )
                ],
            },
            {
                "key": "influx_token",
                "name": "InfluxDB v2: read-only API token",
                "required": False,
                "help": "For version 2 only. In InfluxDB, open Load Data → API Tokens → Generate API Token → Custom API Token. Grant Read for your Home Assistant bucket, then copy the token here. Leave the v1 username and password blank.",
                "example": "Grant bucket Read access; this app does not need Write access.",
                "links": [("Create a scoped InfluxDB API token", INFLUX_TOKEN)],
            },
        ],
    },
]

GROUPS.append(
    {
        "id": "external",
        "title": "External integration access",
        "badge": "Optional",
        "intro": "Connect dedicated read-only service accounts. URLs and credentials are configured here, never supplied by tools.",
        "fields": [
            {
                "key": "frigate_url",
                "name": "Frigate URL",
                "required": False,
                "example": "Example: https://frigate.example",
                "help": "Enter the base URL reachable from this add-on. Leave blank when using only JSON profiles.",
                "links": [
                    (
                        "Frigate setup",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/integrations.md#frigate-history",
                    )
                ],
            },
            {
                "key": "frigate_cameras",
                "name": "Allowed Frigate cameras",
                "required": False,
                "example": "Example: driveway",
                "help": "Enter one Frigate camera name per item. At least one is required with a URL.",
                "links": [
                    (
                        "Frigate setup",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/integrations.md#frigate-history",
                    )
                ],
            },
            {
                "key": "frigate_token",
                "name": "Frigate bearer token",
                "required": False,
                "example": "Default: empty",
                "help": "Use a read-only token over HTTPS if required. Omit the Bearer prefix.",
                "links": [
                    (
                        "Frigate setup",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/integrations.md#frigate-history",
                    )
                ],
            },
            {
                "key": "external_services",
                "name": "External service profiles (private JSON)",
                "required": False,
                "example": "Default: []",
                "help": "A JSON array of named profiles for UniFi, WLED, Prometheus, Frigate, SNMP and scoped configuration files. Create least-privilege credentials in each service and keep writes off until human confirmation is configured. See the setup link for exact schemas and credential locations.",
                "links": [
                    (
                        "Service setup and examples",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/integrations.md",
                    )
                ],
            },
        ],
    }
)

GROUPS.append(
    {
        "id": "zigbee",
        "badge": "Optional",
        "title": "Zigbee diagnostics",
        "intro": "Read-only logs work without enabling changes. Temporary debug logging requires a human-approved restoration plan.",
        "fields": [
            {
                "key": "allow_zha_debug",
                "required": False,
                "name": "Allow temporary Zigbee debug logging",
                "where": "Home Assistant app configuration",
                "example": "false",
                "help": "Keep off until zha_apply_debug and zha_apply_restore ask every time in ChatGPT. A human must verify and accept the exact logger scope, duration and restoration levels. Cleanup is best effort while MCP runs and resumes on restart.",
                "links": [
                    (
                        "Zigbee diagnostics setup",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/zigbee-diagnostics.md",
                    )
                ],
            }
        ],
    }
)

GROUPS.append(
    {
        "id": "postgres",
        "title": "PostgreSQL and TimescaleDB",
        "badge": "Optional",
        "intro": "Scoped SQL reads and separately accepted columnstore administration. Read credentials and admin credentials are independent.",
        "fields": [
            {
                "key": "postgres_host",
                "name": "PostgreSQL host",
                "required": False,
                "help": "Copy the PostgreSQL/TimescaleDB app hostname from its Information tab, or use the trusted database server address. One configured server only; tools cannot choose connection URLs.",
                "example": 'Default: ""',
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "postgres_port",
                "name": "PostgreSQL port",
                "required": False,
                "help": "Use the PostgreSQL server port, usually 5432. This connects directly to PostgreSQL, not pgAdmin.",
                "example": "Default: 5432",
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "postgres_database",
                "name": "PostgreSQL database",
                "required": False,
                "help": "Use the database containing your historical tables. Create dedicated roles and grant only required schemas/tables; do not use the postgres superuser.",
                "example": 'Default: ""',
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "postgres_user",
                "name": "PostgreSQL read-only role",
                "required": False,
                "help": "Create a non-superuser role with CONNECT, schema USAGE and SELECT only on approved tables and metadata views. Revoke access to unsafe user-defined functions. The MCP additionally forces read-only transactions and an SQL allowlist.",
                "example": 'Default: ""',
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "postgres_password",
                "name": "PostgreSQL read-only password",
                "required": False,
                "help": "Set the dedicated read-only role password locally. Never paste credentials into SQL tools; values stay in app options.",
                "example": 'Default: ""',
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "postgres_admin_user",
                "name": "PostgreSQL scoped maintenance role",
                "required": False,
                "help": "Optional separate non-superuser role owning only approved Timescale hypertables. Never grant superuser, CREATEROLE, CREATEDB, replication or BYPASSRLS. Maintenance tools support columnstore settings and policy creation only.",
                "example": 'Default: ""',
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "postgres_admin_password",
                "name": "PostgreSQL maintenance password",
                "required": False,
                "help": "Optional password for the scoped maintenance role. Leave blank with the maintenance role unset to keep writes unavailable.",
                "example": 'Default: ""',
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "postgres_sslmode",
                "name": "PostgreSQL TLS mode",
                "required": False,
                "help": "Use require for encrypted transport, verify-full with a trusted certificate and matching hostname. Use disable only for a trusted private container/LAN server without TLS.",
                "example": "Default: require",
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "postgres_tables",
                "name": "PostgreSQL allowed tables",
                "required": False,
                "help": "List exact lowercase schema.table names, for example timeseries.sensor_readings. Read SQL must use these relations or built-in metadata views. Maintenance is restricted to these exact targets.",
                "example": "Default: []",
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
            {
                "key": "allow_postgres_writes",
                "name": "Allow human-approved PostgreSQL maintenance",
                "required": False,
                "help": "Keep off until postgres_apply_admin asks every time in ChatGPT. Every operation requires an exact SQL proposal, human acceptance, digest, expiry and one-time use. A consumed or uncertain write must never be retried automatically.",
                "example": "Default: false",
                "links": [
                    (
                        "Database setup and permissions",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/postgres.md",
                    )
                ],
            },
        ],
    }
)

GROUPS.append(
    {
        "id": "ha-api",
        "title": "General Home Assistant API access",
        "badge": "Optional writes",
        "intro": "Use REST and WebSocket APIs without adding a separate MCP tool for each integration. Known reads work immediately; unknown requests and other writes require exact review.",
        "fields": [
            {
                "key": "allow_ha_api_writes",
                "name": "Allow reviewed Home Assistant API requests and routine light controls",
                "required": False,
                "example": "Default: false",
                "help": "Before enabling, set ha_api_apply, ha_apply_upload and ha_apply_download to Ask every time in ChatGPT and refresh the tool list. This grants broad access with the existing HA identity, including unknown integration/Supervisor requests after approval. Routine light turn_on/off/toggle with explicit entities can run directly through ha_api_control; existing automation controls remain preauthorized. Generic requests have no automatic backup or rollback. The server cannot verify a ChatGPT approval click.",
                "links": [
                    (
                        "API policy, examples and client setup",
                        "https://github.com/tobias-/hassos-mcp/blob/master/docs/ha-api.md",
                    )
                ],
            }
        ],
    }
)

GROUPS[-1]["fields"].append(
    {
        "key": "camera_entities",
        "name": "Allowed HA camera entities",
        "required": False,
        "example": "Default: []",
        "help": "Optional restriction on camera snapshot and stream tools and direct HA camera proxy paths. Empty uses your HA identity's camera access. Frigate uses its separate profile allowlist.",
        "links": [
            (
                "Camera setup",
                "https://github.com/tobias-/hassos-mcp/blob/master/docs/ha-api.md",
            )
        ],
    }
)

GROUPS[-1]["fields"].append(
    {
        "key": "media_provider_origins",
        "name": "Media integration download origins",
        "required": False,
        "example": 'Example: ["https://media.example.org"]',
        "help": "For a Media Browser integration that serves files on another host, add the exact HTTP or HTTPS origin reported by the download tool. Include a non-default port. HA-served media works with the default empty list.",
        "links": [
            (
                "Home Assistant Media Source",
                "https://www.home-assistant.io/integrations/media_source/",
            )
        ],
    }
)

FINISH = [
    "Enter the values in this add-on's Configuration tab, then Save and restart the add-on. This guide does not collect or display your credentials.",
    "Open ChatGPT → Plugins → Add custom MCP server. Choose Connection: Tunnel and select the tunnel you created.",
    "Ask ChatGPT to run connection_status and list a few Home Assistant states. Keep automation writes off until those reads work.",
]
