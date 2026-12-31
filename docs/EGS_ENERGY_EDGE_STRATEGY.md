# EGS Energy Edge Intelligence — Strategy and Evidence Contract

**Status:** Strategic thesis / research direction. Not a deployed product, validated control system, customer commitment, or safety case.

## Company and product thesis

EGS, Inc. is the proposed Delaware parent company (formation remains subject to counsel and completion). The founder's expanded market thesis is energy infrastructure: oilfield services, drilling operations, wellsite telemetry, geothermal, and power infrastructure.

The proposed product family is **ORCUS Rig-Floor Edge Intelligence**: an edge-resident, air-gap-compatible analytics platform intended first for offline replay and read-only shadow-mode evaluation of drilling and equipment telemetry. ORCUS remains the inference and architecture platform; the energy product is a vertical application hypothesis, not a claim that existing ORCUS RTL already performs drilling analytics.

## Initial safe product boundary

The first product milestone is read-only and non-intervening:

- ingest recorded or explicitly mirrored telemetry through an approved, isolated data interface;
- validate timestamps, units, missingness, numeric validity, and configured data envelopes;
- replay historical datasets and report reproducible data-quality / anomaly candidates;
- expose findings to qualified personnel for review;
- keep all safety-instrumented functions, PLC logic, well-control decisions, setpoints, and actuators independent and authoritative.

No output from this prototype may write to a PLC, fieldbus, drive, valve, rig control system, or safety instrumented system. No autonomous drilling, ROP tuning, wellhead control, kick/blowout prevention, or mitigation claim is made. Any later safety-related application requires a separate hazard analysis, independent safety engineering, applicable standards assessment, vendor/operator approval, and qualified human governance.

## Performance and architecture claims

The proposed sub-10-ms target is an **unverified engineering objective**, not an achieved latency result. Define measurement boundaries before benchmarking: sensor timestamp, edge ingress, preprocessing, inference, result publication, and end-to-end tail latency. Report p50/p95/p99/max under documented load, clock, thermal, fault, and network-isolation conditions. A deterministic compute kernel does not by itself establish deterministic end-to-end system response.

Air-gap compatibility is a deployment requirement to validate, not a blanket statement that every oil major requires identical network architecture. Each operator's OT segmentation, safety, cybersecurity, and vendor-access requirements must be established through authorized review.

ORCUS's signed-INT4, local-memory/KV, descriptor-sequencing, and Python-to-RTL work is an architectural research baseline. It does not establish a complete oilfield model, production compiler/runtime, patent coverage, or hardware fit. Do not claim patent protection unless counsel confirms filings and scope.

## Customer and commercial hypotheses

Potential discovery segments include drilling contractors, operators, and oilfield-service OEMs. Named organizations in founder strategy notes are prospective research targets only; no relationship, endorsement, pilot, LOI, purchase order, or contract is implied.

The proposed $5M–$25M fleet-license range and $5M–$50M+ enterprise/OEM deal range are **untested pricing hypotheses**, not market-cleared pricing or forecast revenue. The stated $500k–$2M/day avoided-downtime figure is an unverified value hypothesis; customer-specific baseline data and causal attribution are required before use in external materials.

A credible first commercial gate is a customer-authorized, read-only shadow-mode evaluation with agreed telemetry ownership, cybersecurity review, data-use terms, benchmark protocol, success criteria, and an independent comparison to the customer's current process. No live rig trial or commercial engagement is claimed.

## Market and competition thesis

Cloud-hosted general-purpose models may be unsuitable for some disconnected OT environments, but they are not categorically or legally disqualified from the entire energy market. EGS must compete on measurable deployment fit, deterministic behavior where demonstrated, data governance, reliability, integration cost, and customer outcomes—not on absolute claims about competitors.

## Company formation and governance

The proposed parent is EGS, Inc., with a DFW commercial base and a Permian Basin customer-discovery focus. Delaware incorporation, dual-class founder voting rights, founder equity, tax treatment, securities issuance, and any adult/guardian participation must be structured by qualified counsel. No incorporation, capitalization, financing, office lease, or incentive is represented as complete.

## Evidence gates

1. **E0 — Dataset rights:** obtain lawful, documented access to representative de-identified or synthetic telemetry.
2. **E1 — Offline data contract:** schema, units, timestamp semantics, missing-data policy, provenance, and reproducible replay.
3. **E2 — Shadow analytics:** benchmark candidate alerts against expert-labelled historical cases; measure false positives, false negatives, lead time, calibration, and drift.
4. **E3 — Edge characterization:** measure resource use and end-to-end latency on named hardware; distinguish CPU/GPU/FPGA simulation and actual device results.
5. **E4 — Cybersecurity review:** threat model, segmentation, signed updates, identity, logging, vulnerability handling, and operator approval.
6. **E5 — Controlled pilot:** customer-authorized read-only shadow mode, documented safety boundary, rollback, independent oversight, and written acceptance criteria.

## Prototype code

The file orcus/energy_shadow.py provides only deterministic validation of recorded samples against caller-supplied envelopes. It does not learn thresholds, diagnose drilling dysfunction, predict equipment failure, or issue control recommendations. Tests are in tests/test_energy_shadow.py.

## Explicit non-claims

No sub-10-ms performance, real-time deterministic end-to-end response, production readiness, validated drilling prediction, safety certification, autonomous control, customer savings, fleet deployment, patent coverage, customer relationship, signed deal, or revenue is established by this strategy document or prototype.


## Offline drilling replay benchmark (EGS-0202)

The software benchmark is implemented in `orcus/energy_benchmark.py` and covered by `tests/test_energy_benchmark.py`. It reads row-oriented CSV/JSON records and WITSML-style `logData` blocks that include a `mnemonicList` and row data. Supported channel mnemonics include timestamp/DateTime, HKLD/hookload, WOB/weight-on-bit, RPM, SPPA/SPP, torque, and ROP. It does not claim full coverage of every WITSML store/API representation.

Input values must already be normalized to these units: hookload and weight-on-bit in kN, rotary speed in rpm, standpipe pressure in MPa, torque in kN.m, and rate of penetration in m/h. The reader does not infer or convert units. Built-in envelopes are illustrative software-sanity bounds, not operational or safety limits; deployments must pass reviewed, rig- and unit-specific envelopes using `--envelopes`.

The deterministic signed-INT4 path calls `orcus.quantized_mlp.run_int4_mlp` with a fixed, transparent reference workload. These weights are not trained on drilling data and do not predict dysfunction, equipment failure, or safe operating actions. Missing or non-numeric features are encoded as zero for the reference kernel and independently surfaced as validation flags. Outputs are benchmark activations only, not alerts or control recommendations.

The receipt identifies `OFFLINE_SOFTWARE_BENCHMARK` and `READ_ONLY_SHADOW_REPLAY`. Per-sample p50/p95/p99 values time the quantized MLP invocation after feature encoding; samples/second is end-to-end for file load, validation, feature encoding, and inference. The input hash covers the exact source bytes. The output hash covers canonical per-row INT4 inputs, outputs, and validation flags, excluding nondeterministic timing fields. Timing results vary by machine and run; the JSON structure and output hash are reproducible for identical inputs and envelopes. No edge hardware, rig-floor, or sub-10-ms result follows from this CPU software benchmark.

Example:

```bash
python3 -m orcus.energy_benchmark path/to/telemetry.csv --receipt artifacts/energy-replay-receipt.json
python3 -m unittest tests/test_energy_benchmark.py -v
```

Tests are authored but remain `PENDING_LOCAL_EXECUTION` until run from a checked-out repository environment. No sample telemetry dataset or benchmark receipt is included in this change.


## Configurable telemetry anomalies and grid/power advisories (software milestone)

The offline validator now accepts optional per-channel policies for:

- **In-envelope jitter:** sliding-window peak-to-peak amplitude plus a configurable minimum number of direction reversals.
- **Sensor freeze:** a configurable number of consecutive samples within an epsilon.
- **Rate of change:** maximum absolute channel-units per second.
- **Grid and site-power context:** optional user-supplied channels for grid price (USD/MWh), grid load (MW), site demand/available power (kW), backup available power (kW), and a grid-availability boolean.

Threshold outcomes are findings such as `GRID_PRICE_SPIKE`, `GRID_LOAD_SPIKE`, `COMPUTE_THROTTLE_ADVISORY`, `POWER_FAILOVER_ADVISORY`, and `POWER_SUPPLY_AT_RISK`. These are deterministic, read-only advisory flags only. The software does not optimize dispatch, issue grid commands, throttle equipment, switch power supplies, or make protection decisions. No ERCOT feed or market adapter is included; values must be supplied from an authorized recorded dataset, and units / timestamps must be normalized under the documented input contract.

Example policy JSON:

```json
{
  "anomaly_policies": {
    "rotary_rpm": {
      "jitter_window": 8,
      "jitter_min_peak_to_peak": 1.5,
      "jitter_min_direction_changes": 4,
      "freeze_min_samples": 12,
      "freeze_epsilon": 0.0,
      "max_rate_per_second": 20.0
    }
  },
  "energy_advisory_policy": {
    "price_spike_threshold_usd_per_mwh": 1000,
    "grid_load_spike_threshold_mw": 90000,
    "minimum_power_margin_kw": 50
  }
}
```

Generate SHA-256-bound JSON and Markdown reports using `python -m orcus.energy_cli INPUT --config POLICY.json`. The receipt's stable digest deliberately excludes nondeterministic timing fields; the integrity manifest hashes the exact emitted JSON and Markdown bytes. Timing is included for analysis but must not be interpreted as a deterministic latency guarantee.

The fixed 6-4-2 signed-INT4 reference workload has an optimized output-only kernel and a cached validated-model API. `python benchmarks/energy_int4_microbenchmark.py` compares it with a transparent scalar Python reference at 256, 4,096, and 16,384 samples, verifies bit-exact output parity, and reports host-only speed ratios. This benchmark does not measure watts, joules, edge hardware, or field performance.


## Packet continuity and temporal-state hardening (software milestone)

`PacketContinuityPolicy` enables deterministic continuity checks for offline replay:

- `expected_interval_seconds` plus `interval_tolerance_seconds` detects timestamp cadence gaps and irregular intervals.
- `require_sequence` plus `sequence_channel` (default `packet_sequence`) detects missing, invalid, duplicate, and out-of-order packet sequence values.
- `max_missing_packets` sets an allowed-loss threshold before emitting a loss finding; any detected cadence/sequence discontinuity still resets temporal anomaly windows.
- Missing or invalid channel values independently reset that channel's freeze, jitter, and rate-of-change history.

Findings include `PACKET_TIME_GAP`, `TELEMETRY_INTERVAL_DEVIATION`, `PACKET_SEQUENCE_MISSING`, `PACKET_SEQUENCE_INVALID`, `DROPPED_PACKETS`, `DUPLICATE_PACKET_SEQUENCE`, `OUT_OF_ORDER_PACKET_SEQUENCE`, and `DUPLICATE_TIMESTAMP`. These are data-integrity findings only; they do not infer physical causes or issue control instructions.

Example CLI policy:

```json
{
  "packet_continuity_policy": {
    "expected_interval_seconds": 1.0,
    "interval_tolerance_seconds": 0.01,
    "max_missing_packets": 0,
    "require_sequence": true,
    "sequence_channel": "packet_sequence"
  }
}
```

The stress harness `benchmarks/energy_regime_stress.py` uses a fixed UTC origin and synthetic packet sequences to test nominal traffic, missing packets, duplicates, reordering, jitter, freeze reset across a gap, sustained freezes, rate spikes, grid/power advisory flags, and throughput bursts through 16,384 samples. The receipt hash excludes nondeterministic elapsed-time/throughput fields; each case has its own deterministic findings digest.


## LAS 2.0 / LAS 3.0 recorded-log adapter (EGS-0221 workstream)

The offline reader supports local LAS 2.0 `~Version`, `~Well`, `~Curve`, and `~ASCII` log sections, including wrapped and unwrapped numeric data, and the LAS 3.0 `~Log_Definition[n]` / `~Log_Data[n]` form. It preserves null values, curve units, well/UWI metadata, index-curve identity, and the exact input byte hash. It selects one recognized drilling log dataset per file and ignores non-log LAS 3.0 dataset sections. It is not a full LAS certification implementation.

A LAS depth or numeric index is not a timestamp. With index-only LAS data, wall-clock-dependent rate/drift checks are not evaluated; sample-window rules remain available. No automatic conversion is performed. Built-in envelopes are applied only to LAS curves with the expected canonical unit; callers must supply reviewed envelopes when source units differ. No external operator dataset was used.


## Multi-well batch replay and configurable rule candidates (EGS-0221 workstream)

The batch runner `python -m orcus.energy_batch MANIFEST.json` replays an explicit list of local files and produces deterministic per-run, per-well, and fleet-level rollups. Each run records a source-byte hash, stable replay receipt, rule findings, and a per-run SHA-256 digest; the fleet receipt digest excludes nondeterministic timing metrics. No network paths or WITSML-store connections are accepted.

Configurable dysfunction patterns are user-defined conjunctions of channel min/max thresholds with a minimum number of consecutive samples. Configurable sensor-drift candidates are rolling linear-regression slopes against wall-clock seconds. Index-only LAS logs do not receive synthetic timestamps; time-dependent drift rules are skipped and recorded as such. The findings are research candidates for expert review, not physical diagnoses, causal conclusions, or drilling actions. Source-unit metadata remains visible and no automatic conversion is performed.
