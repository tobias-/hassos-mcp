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
2. Set **ha_api_apply**, **ha_apply_upload**, and **ha_apply_download** to **Ask every time** in the ChatGPT client. Keep all existing configuration/firmware apply tools on Ask every time too. You may remember approval for `ha_api_control` if you want the listed routine controls without prompts.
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

General access means API coverage, **not unrestricted host/filesystem access**: HA permissions still apply, Supervisor proxy access may require admin privileges, and external services such as Frigate recordings still need their own adapter/profile if HA does not expose them. Use the dedicated transfer and camera stream tools below for binary media. One-shot WebSocket calls close their session; persistent streaming is not a background runtime.

Generic proposals show the exact request and its possible effects. They do not compute target configuration diffs, discover every dependent device, test arbitrary integration semantics, capture target state for staleness checks, or automatically back up/restore it. Prefer specialized editors when those guarantees are needed. Generic API access intentionally permits broader reviewed changes than the specialized file allowlists.

`ha_api_audit` persists request hashes, classification, timestamps, proposal IDs and outcomes without response/request bodies. Exact reviewed requests remain in the private review store. Inspect `management_change_status` after an interrupted apply. A network error or oversized response after a write can mean it already executed. No automatic retries or rollback; a fresh proposal is required after a consumed/uncertain request.

References: [HA REST API](https://developers.home-assistant.io/docs/api/rest/), [HA WebSocket API](https://developers.home-assistant.io/docs/api/websocket/), [ChatGPT custom MCP setup and permissions](https://developers.openai.com/api/docs/guides/custom-mcp-server).

## Files and archives

On HAOS, place the source file under `/share/hassio-mcp-transfers/inbox/`. In Compose, bind a private directory to `/share/hassio-mcp-transfers` with read/write access for container UID 10001. The operator controls the contents of the transfer directory. Its inbox and outbox must be ordinary directories. Files may be up to 256 MiB.

Call `ha_propose_upload(filename="sample.jpg")` for Home Assistant's multipart `POST /api/file_upload`. For another HA endpoint, supply its relative API path, method, file field, optional text fields and query parameters. Review the endpoint, source filename, size and SHA-256. After acceptance, pass the proposal ID, digest and exact `after` object as `transfer` to `ha_apply_upload`. The server verifies the bytes again before sending. A successful HA file upload returns a file ID for the receiving integration.

For a binary archive use `ha_propose_download(path="/api/backup/download/BACKUP_ID", filename="backup.tar")` with the actual endpoint and ID supported by your HA version. After approval, `ha_apply_download` writes into `outbox/` and returns the byte count and hash. An existing destination is preserved. The archive stays on your host and retains any original encryption. Both apply tools use the broad API writes switch and require client confirmation.

## ESPHome stills and live camera frames

Call `esphome_cameras` to discover cameras exposed by the ESPHome integration. Pass a listed entity ID, device ID or unique device name to `esphome_camera_snapshot`. Home Assistant uses its existing device connection to retrieve a still. The MCP returns JPEG image content with the dimensions and retrieval time.

For continuous MJPEG, call `camera_stream_open(entity_id="camera.example")`, then `camera_stream_frame(stream_id=...)`. Each frame includes a sequence number. Pass it as `after_sequence` to wait for a later image from the same upstream connection. `camera_stream_close` disconnects. The MCP client receives individual images on demand. Handles belong to the running MCP session, with up to three streams and a 60-second idle timeout. A client opening a fresh session must open a new stream handle.

## Media Browser downloads

Call `media_browse()` to list Home Assistant's Media Browser. Pick **My media** or an integration, then pass the folder's `item` back to `media_browse`. Follow `next_offset` in large directories. The items and folder hierarchy come from the connected HA instance. [Home Assistant Media Source](https://www.home-assistant.io/integrations/media_source/)

Call `media_download(item)` with a playable file's handle. The response includes the original byte count, MIME type and SHA-256. Files up to 2 MiB arrive inline as MCP image, audio or embedded binary content. For larger files up to 256 MiB, use the returned `download_id` with `media_read_chunk(download_id, offset)`. Decode each resource's base64 blob, append its bytes, follow `next_offset` until null and verify the assembled hash. The snapshot is stable across chunk reads and expires after ten minutes of inactivity. The process holds up to two snapshots or downloads at a time. Starting another download may evict the oldest snapshot. Client support for displaying or saving media varies.

For a persistent copy, use `ha_propose_media_download(item, filename="clip.mp4")`, review the item and filename, then approve `ha_apply_download` with the exact proposal, digest and transfer. It writes the file to the existing transfer outbox. This uses the same approval, write switch, 256 MiB limit and no-overwrite behavior as archive downloads. Browsing and downloading to the MCP client work with HA writes disabled.

The MCP resolves the selected item when downloading. HA-served files work through HA's signed media URLs. On HAOS with automatic Supervisor authentication, the **Home Assistant URL** setting must point to the reachable Core origin (default `http://homeassistant:8123`) for media delivery. For an integration that serves files from its own server or CDN, add its exact origin, including any non-default port, to `media_provider_origins` (Compose: JSON array `HA_MEDIA_PROVIDER_ORIGINS`). Redirect destinations on additional origins need an entry too. Provider requests receive no HA token or HA client certificate. The MCP can download files exposed over HTTP(S). Live streams, playback-only identifiers and DRM playback sessions have no standalone file to return.
