"""Deterministic synthetic telemetry continuity and regime stress suite.

The suite is offline-only. It validates recorded/synthetic samples and emits
read-only findings; it never connects to field devices or performs controls.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from orcus.energy_shadow import (
    ChannelAnomalyPolicy,
    ChannelEnvelope,
    EnergyAdvisoryPolicy,
    PacketContinuityPolicy,
    TelemetrySample,
    validate_samples,
)

_ORIGIN = datetime(2026, 12, 30, tzinfo=timezone.utc)
_ENVELOPES = {"rotary_rpm": ChannelEnvelope(0.0, 500.0)}
_PACKET_POLICY = PacketContinuityPolicy(
    expected_interval_seconds=1.0,
    interval_tolerance_seconds=0.01,
    max_missing_packets=0,
    require_sequence=True,
)


def _sample(second: float, sequence: int | None, rpm: float | None, **extra: Any) -> TelemetrySample:
    timestamp = (_ORIGIN + timedelta(seconds=second)).isoformat().replace("+00:00", "Z")
    values: dict[str, Any] = {"rotary_rpm": rpm, "packet_sequence": sequence}
    values.update(extra)
    return TelemetrySample(timestamp=timestamp, values=values)


def _stable_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _run_case(
    name: str,
    samples: Sequence[TelemetrySample],
    *,
    anomaly_policy: ChannelAnomalyPolicy | None = None,
    packet_policy: PacketContinuityPolicy | None = _PACKET_POLICY,
    energy_policy: EnergyAdvisoryPolicy | None = None,
) -> dict[str, Any]:
    policies = {"rotary_rpm": anomaly_policy} if anomaly_policy is not None else {}
    started = time.perf_counter_ns()
    findings = validate_samples(
        samples,
        _ENVELOPES,
        anomaly_policies=policies,
        energy_policy=energy_policy,
        packet_policy=packet_policy,
    )
    elapsed_ns = max(1, time.perf_counter_ns() - started)
    rendered = [
        {"row": finding.row, "channel": finding.channel,
         "code": finding.code, "detail": finding.detail}
        for finding in findings
    ]
    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding.code] = counts.get(finding.code, 0) + 1
    stable = {
        "name": name,
        "samples": len(samples),
        "flag_counts": dict(sorted(counts.items())),
        "findings": rendered,
    }
    return {
        **stable,
        "elapsed_ms": round(elapsed_ns / 1_000_000.0, 6),
        "throughput_samples_per_second": round(len(samples) / (elapsed_ns / 1_000_000_000), 3),
        "result_sha256": hashlib.sha256(_stable_json(stable)).hexdigest(),
    }


def _scale_samples(size: int) -> list[TelemetrySample]:
    return [
        _sample(index, index, 100.0 + (index % 13))
        for index in range(size)
    ]


def run_regime_suite(sample_sizes: Sequence[int] = (256, 4096, 16384)) -> dict[str, Any]:
    """Run deterministic packet, sensor, grid/power, and burst regimes."""
    if not sample_sizes or any(type(size) is not int or size < 1 for size in sample_sizes):
        raise ValueError("sample_sizes must contain positive integers")

    freeze_policy = ChannelAnomalyPolicy(freeze_min_samples=4)
    jitter_policy = ChannelAnomalyPolicy(
        jitter_window=6, jitter_min_peak_to_peak=2.0,
        jitter_min_direction_changes=3, jitter_min_step=0.5,
    )
    rate_policy = ChannelAnomalyPolicy(max_rate_per_second=20.0)

    nominal = [_sample(i, i + 1, 100.0 + (i % 10)) for i in range(256)]
    packet_loss = [
        _sample(second, sequence, 100.0 + i)
        for i, (second, sequence) in enumerate(((0, 1), (1, 2), (2, 3), (5, 6), (6, 7)))
    ]
    duplicate = [_sample(i, sequence, 100.0 + i)
                 for i, sequence in enumerate((1, 2, 2, 3))]
    out_of_order = [
        _sample(second, sequence, 100.0 + i)
        for i, (second, sequence) in enumerate(((0, 1), (1, 2), (0.5, 1), (2, 3)))
    ]
    jitter = [_sample(i, i + 1, value)
              for i, value in enumerate((100, 103, 100, 103, 100, 103, 100, 103))]
    freeze_reset = [
        _sample(0, 1, 50.0),
        _sample(1, 2, 50.0),
        _sample(2, 3, 50.0),
        _sample(3, 4, None),
        _sample(4, 5, 50.0),
        _sample(5, 6, 50.0),
        _sample(6, 7, 50.0),
    ]
    freeze_continuous = [_sample(i, i + 1, 50.0) for i in range(6)]
    rate_spike = [_sample(i, i + 1, value) for i, value in enumerate((100, 101, 102, 160))]
    power_event = [_sample(
        0, 1, 100.0,
        grid_price_usd_per_mwh=1500.0,
        grid_load_mw=92000.0,
        site_power_demand_kw=1000.0,
        site_power_available_kw=700.0,
        backup_power_available_kw=1200.0,
        grid_available=False,
    )]
    energy_policy = EnergyAdvisoryPolicy(
        price_spike_threshold_usd_per_mwh=1000.0,
        grid_load_spike_threshold_mw=90000.0,
        minimum_power_margin_kw=50.0,
    )

    cases = [
        _run_case("nominal", nominal, anomaly_policy=freeze_policy),
        _run_case("dropped-packets", packet_loss, anomaly_policy=freeze_policy),
        _run_case("duplicate-packet", duplicate, anomaly_policy=freeze_policy),
        _run_case("out-of-order-packet", out_of_order, anomaly_policy=freeze_policy),
        _run_case("in-envelope-jitter", jitter, anomaly_policy=jitter_policy),
        _run_case("freeze-window-reset-after-missing-sample", freeze_reset, anomaly_policy=freeze_policy),
        _run_case("continuous-sensor-freeze", freeze_continuous, anomaly_policy=freeze_policy),
        _run_case("rate-of-change-spike", rate_spike, anomaly_policy=rate_policy),
        _run_case("grid-price-load-and-power-shortfall", power_event,
                  anomaly_policy=freeze_policy, energy_policy=energy_policy),
    ]
    bursts = [
        _run_case(f"high-throughput-burst-{size}", _scale_samples(size),
                  anomaly_policy=freeze_policy)
        for size in sample_sizes
    ]
    stable = {
        "schema_version": "egs.energy.regime-stress.v1",
        "evidence_class": "SYNTHETIC_OFFLINE_SOFTWARE_STRESS",
        "mode": "READ_ONLY_SHADOW_VALIDATION",
        "control_interfaces": [],
        "cases": [{k: v for k, v in case.items()
                   if k not in {"elapsed_ms", "throughput_samples_per_second"}} for case in cases],
        "bursts": [{k: v for k, v in case.items()
                    if k not in {"elapsed_ms", "throughput_samples_per_second"}} for case in bursts],
    }
    receipt_sha256 = hashlib.sha256(_stable_json(stable)).hexdigest()
    return {
        **stable,
        "cases": cases,
        "bursts": bursts,
        "receipt_sha256": receipt_sha256,
        "limitations": [
            "synthetic timestamps and packet sequences",
            "CPU Python validation only",
            "not live ERCOT, operator, rig, or edge-device validation",
            "advisories do not dispatch, throttle equipment, or switch power",
        ],
    }
