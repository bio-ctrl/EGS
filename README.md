# ORCUS

**Optimized Representation & Computational Understanding System**

ORCUS is an experimental autonomous computational-architecture discovery
project. Its first deliverable is a reproducible Boolean-circuit search engine
that establishes a transparent baseline before more ambitious search methods
are introduced.

> Status: research prototype, v0.1.0. This is not a production synthesizer and
> does not make claims about physical silicon performance or algorithmic
> novelty.

## What is implemented

- Packed truth tables for small combinational Boolean functions.
- A configurable primitive gate library: NOT, AND, OR, XOR, NAND, NOR, XNOR.
- Deterministic enumerative expression-tree synthesis in increasing gate count.
- A circuit IR with structural common-subexpression deduplication.
- A multi-output DAG network representation that shares repeated logic across outputs.
- Multi-output truth-table verification and Verilog emission.
- Exhaustive functional verification for every input assignment.
- Gate-count, logic-depth, fanout, and explicitly limited switching-proxy
  metrics.
- Verilog emission for inspection and downstream synthesis experiments.
- A reproducible benchmark harness and JSON Lines result records.
- Unit tests and a GitHub Actions workflow.

## Quick start

Requires Python 3.11 or newer. The core project has no third-party runtime
dependencies.

```bash
python -m unittest discover -s tests -v
python -m orcus synthesize parity3 --max-gates 7
python -m orcus synthesize majority3 --max-gates 7 --verilog artifacts/majority3.v
python -m orcus benchmark --max-gates 7 --output artifacts/baseline.jsonl
```

Install as a local CLI if desired:

```bash
python -m pip install -e .
orcus synthesize mux3 --max-gates 7
```

## Search model

The initial engine enumerates single-output expression trees by increasing
primitive-gate count. It packs each Boolean function into an integer whose bit
positions correspond to input assignments in lexicographic order. For three
inputs, all eight input rows fit in one byte. Each gate applies bit-parallel
operations to these truth-table integers.

A lower-gate implementation of the same truth table dominates a higher-gate
implementation for the current tree-cost objective. The engine retains one
minimum-gate representative per truth function and breaks equal-cost ties by
logic depth and deterministic structural order. This gives a transparent
baseline for small functions; it is not a complete account of technology-aware
logic synthesis.

## Metrics and limitations

`gate_count` counts unique gate nodes in the compiled IR. `logic_depth` is the
longest gate path. `max_fanout` and `input_fanout` are structural counts.
`output_toggle_proxy` is an output activity proxy under uniform,
independent input vectors, not a power estimate.

For three inputs, the configured library reaches all 256 Boolean truth tables within the enumerated search bound; the exhaustive test suite verifies each emitted circuit against every input row. The current implementation does not model a standard-cell library, gate drive
strength, area, delay, capacitance, fanout buffering, routing, placement,
clocking, hazards, or manufacturing constraints. No claim about real silicon
PPA should be drawn from these metrics.

## Project map

```text
orcus/                 Core package
  truth_table.py       Truth-table encoding and bit-parallel operations
  gates.py             Primitive gate library
  expression.py        Immutable expression representation
  synthesis.py         Deterministic enumerative search
  circuit.py           Single-output circuit IR and structural metrics
  network.py           Multi-output DAG representation and validation
  network_verilog.py   Multi-output Verilog emitter
  verilog.py           Verilog emitter
  targets.py           Canonical benchmark functions
  experiment.py        Reproducible experiment records
  cli.py               Command-line interface
tests/                 Unit and functional-verification tests
examples/              Small usage example
benchmarks/            Baseline runner
docs/                  Research plan and experimental protocol
.github/workflows/     Continuous-integration test workflow
```

## Next research milestones

1. Add a search procedure that directly optimizes multi-output DAGs instead of only compiling shared expressions.
2. Introduce Pareto search over gate count, depth, fanout, and activity.
3. Add larger benchmark suites and compare against independent synthesis tools.
4. Export and map Verilog against a documented cell library.
5. Only then investigate physical PPA and FPGA validation.

See [docs/RESEARCH_PLAN.md](docs/RESEARCH_PLAN.md) and
[docs/EXPERIMENT_PROTOCOL.md](docs/EXPERIMENT_PROTOCOL.md).


## Energy-edge research direction (shadow-mode only)

EGS is exploring an energy-infrastructure application thesis for ORCUS. The initial prototype is limited to offline telemetry validation and read-only shadow-mode research; it does not connect to PLCs, actuators, well-control systems, or safety instrumented systems. See [docs/EGS_ENERGY_EDGE_STRATEGY.md](docs/EGS_ENERGY_EDGE_STRATEGY.md) and the bounded validator in [orcus/energy_shadow.py](orcus/energy_shadow.py). This is a research direction, not a deployed oilfield product or validated drilling capability.

## Offline drilling telemetry replay benchmark

Run a recorded CSV or JSON export without a rig connection:

```bash
python3 -m orcus.energy_benchmark path/to/telemetry.csv --receipt artifacts/energy-replay-receipt.json
python3 -m unittest tests/test_energy_shadow.py tests/test_energy_benchmark.py -v
```

The reader supports row-oriented CSV/JSON and WITSML-style `logData` exports with mnemonic lists. Values must already be normalized to kN (hookload/WOB), rpm, MPa (standpipe pressure), kN.m (torque), and m/h (ROP); no silent unit conversion is performed. The fixed signed-INT4 MLP is a reference benchmark workload, not a trained drilling model. Inference percentiles time the Python MLP call; throughput covers file loading, validation, quantization, and inference. This is offline software timing, not an edge-device or rig-floor latency measurement. See [docs/EGS_ENERGY_EDGE_STRATEGY.md](docs/EGS_ENERGY_EDGE_STRATEGY.md) for envelope and evidence boundaries.


## Energy Edge offline audit CLI

Run a recorded CSV, JSON, or supported WITSML-style `logData` export without a rig connection:

```bash
python3 -m orcus.energy_cli path/to/telemetry.csv \
  --config path/to/energy-policy.json \
  --json-output artifacts/energy-audit.json \
  --markdown-output artifacts/energy-audit.md \
  --integrity-output artifacts/energy-audit.integrity.json
```

The CLI has no third-party runtime dependencies. It creates a JSON receipt, a Markdown audit report, and a SHA-256 integrity manifest. Threshold policies are read-only advisories; there is no PLC, fieldbus, actuator, rig-control, or grid-control write path. The INT4 workload is a fixed reference model, not a trained oilfield predictor. All latency and throughput values are CPU software timings unless a separate hardware measurement explicitly says otherwise.


### Packet continuity and regime stress validation

The offline validator accepts an optional `packet_continuity_policy` in the CLI JSON configuration. Use `expected_interval_seconds` for timestamp cadence checks and/or `require_sequence: true` for monotonic packet sequence checks. It reports packet gaps, missing/invalid sequence values, duplicate packets, and out-of-order packet/timestamp values. A detected discontinuity resets per-channel freeze, jitter, and rate-of-change windows so those detectors do not bridge unknown telemetry intervals.

Run the deterministic synthetic regime suite:

```bash
python3 benchmarks/energy_regime_stress.py --sizes 256,4096,16384 \
  --receipt artifacts/energy-regime-stress.json
```

It covers nominal traffic, packet loss, duplicates, out-of-order packets, in-envelope jitter, freeze-window reset, persistent freeze, rate spikes, grid/power advisories, and 256/4,096/16,384-sample bursts. All output is synthetic offline software evidence.


## LAS 2.0 / LAS 3.0 recorded-log ingestion

Energy Edge accepts local `.las` ASCII log exports using LAS 2.0 Version/Well/Curve/ASCII sections and the LAS 3.0 Log_Definition/Log_Data section pair. The current reader selects one supported drilling log dataset from a LAS file, preserves its well/UWI, index mnemonic, curve units, LAS version, and source-byte SHA-256, and maps recognized hookload, WOB, RPM, standpipe pressure, torque, ROP, and optional context mnemonics. LAS 3.0 non-log datasets are ignored. Multi-dataset LAS 3.0 files should be split or normalized by the data owner before replay.

Depth/index values are never relabelled as wall-clock time. For index-only LAS logs, time-dependent rate/drift checks are skipped unless an actual wall-clock timestamp curve is present. Values are not converted: the built-in envelopes are used for LAS only when the curve unit matches the documented canonical unit; otherwise a caller must provide reviewed, unit-matched envelopes. This parser is a bounded offline adapter, not a claim of full LAS certification or support for every LAS vendor extension.


## Multi-well / multi-run fleet replay and rule candidates

Create a local batch manifest and run `python3 -m orcus.energy_batch path/to/batch.json --receipt artifacts/fleet-replay.json`. Each row in `runs` identifies a `well_id`, `run_id`, and local path. Supported files are CSV, JSON, WITSML-style JSON `logData`, and the bounded LAS 2.0/3.0 log adapter. The report includes per-run receipts, per-well rollups, fleet totals, source hashes, and deterministic SHA-256 digests. The batch runner rejects network URLs and duplicate well/run identifiers.

The manifest `policy` section may include `envelopes`, `anomaly_policies`, `energy_advisory_policy`, `packet_continuity_policy`, `dysfunction_rules`, and `sensor_drift_rules`. Dysfunction rules are configurable multi-channel threshold patterns with a required consecutive-sample count. Sensor-drift rules are rolling linear slopes per second and require wall-clock timestamps; index-only LAS data is reported as skipped for those rules. Both rule families emit candidate flags for expert review, never diagnoses or operating recommendations. No sample data is sent anywhere, and no control interface is present.
