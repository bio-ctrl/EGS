# SENTINET Fleet Intelligence

## Scope

SENTINET Fleet Command is a local-first receiver and review surface for node telemetry submitted to the EGS Energy Edge portal.

It supports actual event ingestion, persistence, latest-node snapshots, site-level rollups, policy-based alert generation, and operator alert triage. It is not a remote fleet-agent, field gateway, WITSML network client, industrial protocol driver, or equipment-control system.

The HTTP server continues to bind only to 127.0.0.1. Node telemetry must be submitted by a process or operator-controlled gateway that can reach the portal on the same host. No node is discovered automatically and no telemetry is created until an event is submitted.

## Startup and persistence

Enable fleet persistence by starting the portal with an explicit SQLite history path:

    python3 -m orcus.energy_portal --serve --host 127.0.0.1 --port 8765 --history-db ~/.egs-energy-edge/history.sqlite3

The --history-db option enables both SENTINET audit-output history and node-event persistence. Without it:

- The existing recorded-file audit workflow continues to work in session-only mode.
- Fleet ingest and fleet query APIs return HTTP 503 with a clear requirement to enable the database.
- No in-memory or synthetic fleet nodes are inserted.

The database stores normalized node events, their payload SHA-256, latest per-node projections, configured policies, and alert lifecycle metadata. The existing audit-history layer continues to store derived audit outputs and bounded chart series. Uploaded recorded source files are not copied to the history database.

## Node event contract

Schema identifier: egs.sentinet.node.v1

Each accepted event contains:

| Field | Contract |
|---|---|
| schema_version | Exact version identifier above. |
| event_id | Required stable unique identifier, 1–128 permitted characters. |
| site_id | Required site identifier. |
| node_id | Required device/node identifier. |
| observed_utc | Required ISO-8601 timestamp with an explicit timezone. |
| health_status | healthy, degraded, or critical. |
| uptime_seconds | Finite non-negative node-reported uptime counter. |
| metrics | Optional object of finite numeric readings, up to 32 metric keys. |
| device_model, firmware_version, well_id, run_id | Optional bounded metadata labels. |

Standard metric keys:

- power_kw: instantaneous reported power in kW; non-negative.
- energy_kwh: node-reported cumulative energy meter in kWh; non-negative.
- temperature_c: reported temperature in degrees Celsius; signed values allowed.

Additional metrics are retained as finite numeric readings. No unit conversion or semantic interpretation is guessed for arbitrary keys.

The receiver accepts a single event object, an array of events, or an object with an events array at POST /api/fleet/ingest. A request contains at most 500 events. The request body is limited to 2 MiB.

Accepted event timestamps are normalized to UTC with millisecond precision before storage. Repeated event_id with an identical normalized payload is an idempotent duplicate. Reusing an event ID with a different normalized payload returns a validation error. Event timestamps more than five minutes ahead of the receiver clock are rejected.

Out-of-order events remain in event history. Only the greatest observation timestamp updates the latest-node projection or clears alerts against that node's current state.

## Site and node aggregation

GET /api/fleet returns:

- Site count and node count.
- Current per-node state, reported health, last-seen timestamp, age, uptime, and metrics.
- Per-site counts of healthy, degraded, critical and offline nodes.
- Sum of the latest power_kw reading reported by each node that provides it.
- Sum of each node's latest energy_kwh meter reading.
- Mean of the latest node-reported uptime counters.
- Active and acknowledged alert totals and alert records.

The cumulative energy sum is meaningful only where node meters represent non-overlapping measurement scopes. The service does not infer meter topology or deduplicate overlapping electrical meters. The UI labels values as reported node metrics, not a verified site energy balance.

GET /api/fleet/nodes/{node_id}?site_id={site_id} returns one node projection and up to 50 most recent persisted node events.

## Alert policies and evaluation

A site-wide policy uses node_id equal to *. A node-specific policy overrides the site-wide values where it defines a value.

| Policy | Behavior |
|---|---|
| offline_after_seconds | Node is offline when age since its latest accepted event exceeds the configured number of seconds. Default: 120; configurable range: 10–86400. |
| max_power_kw | Optional power threshold. A reported value above it creates POWER_LIMIT_BREACH. |
| max_temperature_c | Optional signed Celsius threshold. A reported value above it creates TEMPERATURE_LIMIT_BREACH. |
| drift_threshold_ratio | Optional ratio threshold for power deviation from a rolling historical median. |
| drift_window | Number of prior power events considered, 3–100. Drift evaluation requires at least three prior values (up to five according to window size). |

Alert codes:

- NODE_OFFLINE — no event in the configured heartbeat window.
- DEVICE_HEALTH_DEGRADED and DEVICE_HEALTH_CRITICAL — device-reported health state.
- POWER_LIMIT_BREACH — configured power threshold exceeded.
- TEMPERATURE_LIMIT_BREACH — configured temperature threshold exceeded.
- POWER_DRIFT_CANDIDATE — power deviates from the configured rolling median by at least the configured ratio.
- UPTIME_COUNTER_RESET — current latest uptime counter decreased from the prior latest counter.

Missing metric fields do not clear an existing metric-threshold alert. A metric alert clears after a later accepted latest event includes that metric and it is at or below the configured threshold; explicitly removing a policy threshold disables and clears the corresponding alert. A later healthy heartbeat automatically resolves an offline alert. Repeated dashboard polling does not create repeated offline occurrences.

Alerts use ACTIVE, ACKNOWLEDGED, and RESOLVED states. Active alerts can be acknowledged or resolved; resolved records remain in history and are not reopened. A new event after resolution can create a new alert record.

All findings and alerts are review signals, not diagnoses, safety interlocks, drilling instructions, or automatic operating decisions.

## API inventory

| Method | Route | Purpose |
|---|---|---|
| POST | /api/fleet/ingest | Submit one node event or a batch of up to 500. |
| GET | /api/fleet | Fleet snapshot and site rollups. |
| GET | /api/fleet/alerts?status=... | List alert states; status can be ACTIVE, ACKNOWLEDGED, RESOLVED, or ALL. |
| GET | /api/fleet/policies?site_id=... | Read policies. |
| POST | /api/fleet/policies | Create or update site-wide or node-specific policy. |
| GET | /api/fleet/nodes/{node_id}?site_id=... | Node detail and recent event history. |
| POST | /api/fleet/alerts/{alert_id}/acknowledge | Acknowledge an open alert. |
| POST | /api/fleet/alerts/{alert_id}/resolve | Resolve an open alert. |

Mutations are restricted by the same loopback Host and Origin checks as the rest of the portal. JSON requests must use Content-Type: application/json.

## UI behavior

Fleet Command refreshes the local fleet snapshot every five seconds. Site filtering applies to site rollups, node roster and alert triage. Node-state and free-text filters apply to the roster. Selecting a node opens its latest snapshot and event history. Operators can acknowledge or resolve active alerts and save site-wide or node-specific policies.

No default fleet nodes or telemetry records are created for the interface. Empty fleet state is the expected state until real node events are submitted.

## Verification boundaries and deployment gaps

This feature provides a real local event-ingest and review workflow, not a live industrial connection. It does not include:

- Remote device discovery, agent installation or remote transport.
- A WITSML network client or live rig integration.
- MQTT, OPC UA, Modbus, PLC, DCS, SCADA, fieldbus or actuator interfaces.
- Equipment-control, command dispatch or write-back.
- User accounts, multi-tenant authorization, remote API authentication, TLS termination or production deployment hardening.

Do not expose the loopback application directly to a network. A future field gateway or remote ingest deployment requires a separately reviewed security and protocol architecture.

The current branch's tests exercise real SQLite writes and actual HTTP requests against an ephemeral loopback server with local event fixtures. A subprocess integration test also launches the actual portal CLI with --serve and --history-db, waits for the live local HTTP settings endpoint, reads the fleet snapshot, and terminates the server process. Test fixtures validate software behavior only; they are not field telemetry, customer evidence, operational performance, or proof of a deployed fleet.
