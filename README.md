# EGS Energy Edge

**Active product direction: pure-Python oilfield drilling telemetry software.**

EGS Energy Edge is a local-first software product surface for recorded drilling telemetry, read-only fleet auditing, configurable engineering-review rules, executive audit exports, and offline rule-pack distribution. Active product engineering is focused entirely on Energy Edge software. Cloud FPGA builds, physical development boards, and hardware deployment are not part of this product.

## Active capabilities

- Offline ingestion of local CSV, JSON, WITSML-style `logData` JSON, and bounded LAS 2.0 / LAS 3.0 ASCII log exports.
- Packet sequence and timestamp continuity checks, data-quality flags, sensor freeze / jitter / rate-of-change checks, and configurable multi-channel drilling-pattern candidates.
- Multi-well / multi-run fleet receipts with per-run, per-well, and fleet roll-ups.
- Declarative JSON rule packs with explicit canonical channel units, engine compatibility, content SHA-256, and manifest SHA-256.
- Self-contained HTML and Markdown executive audit reports, JSON receipts, and a downloadable integrity bundle.
- A zero-third-party-dependency local browser portal using Python's standard-library HTTP server.
- Multi-well / multi-run batch uploads from the browser, with per-file well/run identifiers and a combined fleet receipt.
- A built-in Instant Demo Audit that generates a clearly labelled `SYNTHETIC_DEMO` multi-well / multi-run receipt so the complete dashboard can be explored without customer or field data.
- Adaptive recorded-channel plots built from parsed source values (up to 600 deterministic chart points per channel/run); selectable by well and run, with units and timestamp/sample axes.
- Optional local SQLite audit-output history (`--history-db`) that retains receipts, reports, and bounded chart series across restarts. Original uploaded source files are never stored by the history module.
- The SENTINET dashboard (`orcus/energy_portal_ui.html`) projects actual audit receipts into responsive samples-by-well and findings-by-category charts, with a source-linked competitive capability matrix and customer-entered value scenario. It does not invent integrity percentages, severity counts, customer ROI, or live telemetry.

## Quick start

Requires Python 3.11 or newer. Runtime code uses the Python standard library only.

Verify the bundled rule packs:

```bash
python3 -m orcus.rule_pack_registry verify rule_packs/permian_continuity_sensor_health.json
python3 -m orcus.rule_pack_registry verify rule_packs/drilling_dysfunction_screening.json
python3 -m orcus.rule_pack_registry verify rule_packs/standpipe_hookload_envelope.json
```

Start the local browser portal:

```bash
python3 -m orcus.energy_portal --serve --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765` in a browser on the same machine. The server rejects non-loopback binding. Uploads are processed in a temporary local directory, and the service has no outbound network client or remote telemetry connector.

For a browser workflow that retains derived audit outputs across restarts, explicitly enable local SQLite history:

```bash
python3 -m orcus.energy_portal --serve --host 127.0.0.1 --port 8765 --history-db ~/.egs-energy-edge/history.sqlite3
```

History persistence is opt-in. It stores audit summaries, report exports, integrity bundles, and bounded chart series; it does **not** store the uploaded source telemetry files. The dashboard's Settings section displays the active mode and limits. Use **Clear history** to delete locally retained outputs.

The batch CLI can audit a local manifest:

```bash
python3 -m orcus.energy_batch path/to/batch.json --receipt artifacts/fleet-audit.json
```

## Built-in starter rule packs

| File | Purpose |
|---|---|
| `rule_packs/permian_continuity_sensor_health.json` | Packet gaps, duplicate / out-of-order sequence values, sensor freeze, and in-envelope jitter. |
| `rule_packs/drilling_dysfunction_screening.json` | Configurable high-torque / low-ROP / elevated-WOB pattern screening for engineer review. |
| `rule_packs/standpipe_hookload_envelope.json` | Canonical MPa / kN / rpm / m/h envelope and rate-of-change audit. |

Thresholds and envelopes in these starter packs are review templates, not universal rig limits, drilling instructions, or safety thresholds. A qualified engineer must review actual input units, site configuration, and thresholds before interpreting findings. No automatic unit conversion is inferred.

## Evidence and safety boundaries

- Offline local-file replay only. No network WITSML store, live rig, PLC, DCS, SCADA, fieldbus, actuator, equipment-control, or write-back path.
- Findings are engineering-review candidates, not diagnoses, autonomous decisions, or operating recommendations.
- No sample file is sent to EGS or another service by the local portal.
- Instant Demo Audit data is generated locally and labelled `SYNTHETIC_DEMO`; it is illustrative software test data, not real well, rig, operator, field, customer, or performance evidence.
- The HTML report is self-contained and does not load external CDNs, fonts, scripts, or stylesheets.
- SHA-256 hashes provide content integrity and tamper evidence. They are **not** digital publisher signatures and do not authenticate the identity of a pack author or publisher.
- CPU timing, where present, is software-reference measurement only. It is not a hardware, FPGA, edge-device, live-rig, energy-savings, or production-performance claim.
- This repository state does not claim live deployment, customer traction, revenue, patent filing, or patent-pending status.

## Active product architecture

```text
orcus/energy_benchmark.py       CSV / JSON / WITSML-style telemetry parsing and replay
orcus/energy_las.py             Bounded LAS 2.0 / 3.0 local-file adapter
orcus/energy_shadow.py          Read-only validation and continuity engine
orcus/energy_rules.py           Configurable engineering-review rule evaluation
orcus/energy_batch.py           Multi-well / multi-run fleet receipts
orcus/rule_pack_registry.py     Offline JSON manifest validation and SHA-256 integrity
orcus/builtin_rule_packs.py     Allowlisted bundled pack loader / policy adapter
orcus/energy_report.py          HTML / Markdown / JSON / SHA-256 export bundle
orcus/energy_portal.py          Localhost-only upload, audit, preview and downloads
orcus/energy_portal_ui.html    SENTINET dashboard, adaptive charts and local workspace UI
orcus/energy_history.py        Opt-in local SQLite history for derived audit outputs
rule_packs/                     Built-in declarative rule-pack JSON manifests
tests/test_energy*.py           Pure-Python Energy Edge test suites
.github/workflows/energy-edge-ci.yml
                                Fast pure-Python Energy Edge acceptance workflow
```

## HISTORICAL / ARCHIVED RESEARCH — NOT THE ACTIVE PRODUCT PATH

The following material is retained for historical research provenance only. It is not part of the Energy Edge runtime, product deployment path, customer portal, or active product engineering roadmap.

| Retained path | Classification |
|---|---|
| `orcus/rtl/` | **HISTORICAL / ARCHIVED RESEARCH** — legacy RTL and hardware-facing source. |
| `boards/` | **HISTORICAL / ARCHIVED RESEARCH** — board pinouts, constraints, and physical development-board artifacts. |
| `formal/` | **HISTORICAL / ARCHIVED RESEARCH** — prior hardware/formal research collateral. |
| `docs/ORCUS_AWS_F2*` | **HISTORICAL / ARCHIVED RESEARCH** — cloud FPGA plans and interface contracts. |
| `docs/ORCUS_M11*` | **HISTORICAL / ARCHIVED RESEARCH** — legacy M11 architecture and platform-port research. |
| Other FPGA / RTL research scripts and board reports | **HISTORICAL / ARCHIVED RESEARCH** — preserved without deletion or history rewriting. |

No Git history is deleted. Legacy research workflows remain independently scoped to their historical research branches and/or explicit hardware-related path filters. They are excluded from active Energy Edge pull-request acceptance.

## Software acceptance

The Energy Edge Software CI workflow installs no HDL, FPGA, board, or cloud hardware toolchain. It runs only Python compilation, Energy Edge unit/integration tests, local rule-pack verification, and bounded local software smoke benchmarks. There are no Icarus Verilog, Yosys, Vivado, AWS FPGA HDK, or physical-board dependencies in this workflow.
