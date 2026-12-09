# General Home Assistant API

The MCP now has a general REST/WebSocket gateway, rather than requiring a new tool for each integration endpoint. Specialized tools remain available for their validation, backups, history queries and easier workflows. Requests use the configured Home Assistant URL and existing HA token (including the automatic Supervisor token on HAOS). No new credential is needed for HA camera images.

## Access policy

| Request | Tool | Human approval |
| --- | --- | --- |
| Recognized HA reads, camera images, template rendering/configuration checks | `ha_api_read` | No server-side approval |
| Routine `light.turn_on`, `light.turn_off`, `light.toggle`, with explicit light entity IDs | `ha_api_control` | Preauthorized |
| Automation enable/disable/trigger/reload | Existing dedicated tools or `ha_api_control` | Preauthorized |
| Other writes, custom/unknown REST routes or WebSocket commands | `ha_api_propose` → `ha_api_apply` | Every request |
| Authentication/session protocol overrides, other hosts, caller-supplied headers | Not forwarded | Configure authentication privately |

Use `ha_api_policy(request=...)` to inspect the exact classification without executing anything. Unknown requests are reviewable, not permanently blocked. A new endpoint named `get_*`, or an HTTP GET on a custom integration, is not automatically considered safe. Locks, switches, scripts, scenes, arbitrary service calls, event firing, configuration edits, firmware/install/update, restarts, deletion, backups/restoration and Supervisor operations are reviewed unless explicitly recognized as reads. The policy cannot establish that an arbitrary custom API follows HTTP read semantics.

The direct light path accepts routine brightness/color/transition fields and explicit `light.*` entities. Effects, area/device/label targets, wildcard/all targets and unfamiliar fields go through review. A light change can still trigger your existing automations. Automation inspection is a read. No general action is made read-only merely to avoid ChatGPT's confirmation dialog.

## Enable and refresh

1. Update the add-on and refresh its tool list in ChatGPT. Check that `ha_api_policy`, `ha_api_read`, `ha_api_control`, `ha_api_propose`, `ha_api_apply`, and `ha_api_audit` appear.
2. Set **ha_api_apply → Ask every time** in the ChatGPT client. Keep all existing configuration/firmware apply tools on Ask every time too. You may remember approval for `ha_api_control` if you want the listed routine controls without prompts.
3. Enable **Allow reviewed Home Assistant API requests and routine light controls** (`allow_ha_api_writes`) in the add-on, or `ALLOW_HA_API_WRITES=true` in Compose. Save/restart. Reads and existing automation controls do not require this switch. Existing specialized write switches remain independent.

MCP annotations are hints. The server binds approvals to an immutable request, digest, HA origin, policy version and 30-minute expiry, and consumes each proposal once. It **cannot independently prove a human clicked approval**. The client must enforce confirmation. `ha_api_apply` repeats the complete reviewed request in its arguments so the confirmation dialog need not show only opaque IDs.

## Examples

Pass the following objects as `request`:

```json
{"transport":"rest","method":"GET","path":"/api/states"}
```

```json
{"transport":"rest","method":"GET","path":"/api/camera_proxy/camera.camera_bicycle"}
```

```json
{"transport":"websocket","command":"config/entity_registry/list","parameters":{}}
```

For `ha_api_control`:

```json
{"transport":"rest","method":"POST","path":"/api/services/light/turn_on","body":{"entity_id":"light.kitchen","brightness_pct":40}}
```

An arbitrary registered service can be proposed, even if its fields are dynamic and unsupported by the specialized action editor:

```json
{"transport":"websocket","command":"call_service","parameters":{"domain":"logger","service":"set_level","service_data":{"custom_components.example":"warning"}}}
```

REST query parameters go in `params`, not the path. WebSocket fields go in `parameters`; the server owns authentication, `id` and `type`. HTTP bodies are JSON (including JSON strings). For API discovery, read `/api/services` or `get_services` for live service schemas and `get_config` for loaded components. HA does not expose a complete universal endpoint/command catalog; use the integration's documented route when it isn't in the known read policy. Unknown operations can still be proposed and executed after approval.

## Results, failures and limits

### Bounded event observation

Use `ha_api_read` with a WebSocket subscription and a bounded observation window:

```json
{"transport":"websocket","command":"subscribe_events","parameters":{"event_type":"state_changed"},"observe_seconds":10,"max_events":30}
```

For entity updates, use `subscribe_entities` with `parameters: {"entity_ids":["sensor.example"]}`. HA decides which events/entities your token may read. These two subscriptions are recognized reads. Other integration-specific subscription commands use the same request shape through proposal/approval. `observe_seconds` must be 1–20; `max_events` 1–100. The connection closes after the time, count or 192 KiB collection limit. Results identify the stop reason, initial response and received events. Quiet periods are successful empty observations, not proof that a device is offline. Disconnections are labeled and no reconnect/retry occurs. There is no persistent background monitor.

Reads return credential-redacted JSON/text or real MCP image content. `select` is an optional JSON Pointer into the response; `offset`/`limit` page a selected array after retrieval. These are output controls: pass the API's native query/filter/pagination arguments to limit work in HA. Data may change between calls. Redaction happens before selection so selecting a credential field cannot bypass it.

Requests are limited to 64 KiB, responses to 8 MiB, and returned JSON/text to 256 KiB. Camera images are bounded and normalized using the existing snapshot path (max edge 2048, 20 megapixels input, 2 MiB output). Retrieval time is not guaranteed exposure time. Credential fields, known credentials and token-bearing URLs are masked; arbitrary unlabeled secrets in prose cannot be reliably detected. Credential-bearing request payloads and `<secret>` placeholders are not forwarded. Supply credentials through private configuration/UI instead.

General access means API coverage, **not unrestricted host/filesystem access**: HA permissions still apply, Supervisor proxy access may require admin privileges, and external services such as Frigate recordings still need their own adapter/profile if HA does not expose them. No arbitrary headers/hosts, multipart uploads, archive downloads or video streaming are provided. One-shot WebSocket calls close their session; persistent streaming is not a background runtime.

Generic proposals show the exact request and its possible effects. They do not compute target configuration diffs, discover every dependent device, test arbitrary integration semantics, capture target state for staleness checks, or automatically back up/restore it. Prefer specialized editors when those guarantees are needed. Generic API access intentionally permits broader reviewed changes than the specialized file allowlists.

`ha_api_audit` persists request hashes, classification, timestamps, proposal IDs and outcomes without response/request bodies. Exact reviewed requests remain in the private review store. Inspect `management_change_status` after an interrupted apply. A network error or oversized response after a write can mean it already executed. No automatic retries or rollback; a fresh proposal is required after a consumed/uncertain request.

References: [HA REST API](https://developers.home-assistant.io/docs/api/rest/), [HA WebSocket API](https://developers.home-assistant.io/docs/api/websocket/), [ChatGPT custom MCP setup and permissions](https://developers.openai.com/api/docs/guides/custom-mcp-server).
