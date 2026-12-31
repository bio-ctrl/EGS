"""Offline telemetry validation for energy-edge research.

This module is intentionally limited to data-quality and configured-envelope
checks on recorded or synthetic data. It has no PLC, fieldbus, actuator,
setpoint, or equipment-control interface.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class TelemetrySample:
    timestamp: str
    values: Mapping[str, float | int | None]


@dataclass(frozen=True)
class ChannelEnvelope:
    minimum: float
    maximum: float

    def __post_init__(self) -> None:
        if not isfinite(self.minimum) or not isfinite(self.maximum):
            raise ValueError("envelope bounds must be finite")
        if self.minimum > self.maximum:
            raise ValueError("minimum must not exceed maximum")


@dataclass(frozen=True)
class Finding:
    row: int
    channel: str
    code: str
    detail: str



@dataclass(frozen=True, slots=True)
class ChannelAnomalyPolicy:
    """Configurable deterministic jitter, freeze, and rate-of-change rules."""

    freeze_min_samples: int | None = None
    freeze_epsilon: float = 0.0
    jitter_window: int | None = None
    jitter_min_peak_to_peak: float | None = None
    jitter_min_direction_changes: int = 3
    jitter_min_step: float = 0.0
    max_rate_per_second: float | None = None

    def __post_init__(self) -> None:
        if self.freeze_min_samples is not None and self.freeze_min_samples < 2:
            raise ValueError("freeze_min_samples must be at least 2")
        if self.freeze_epsilon < 0 or not isfinite(self.freeze_epsilon):
            raise ValueError("freeze_epsilon must be finite and nonnegative")
        if self.jitter_window is not None and self.jitter_window < 4:
            raise ValueError("jitter_window must be at least 4")
        if self.jitter_min_peak_to_peak is not None:
            if self.jitter_min_peak_to_peak <= 0 or not isfinite(self.jitter_min_peak_to_peak):
                raise ValueError("jitter_min_peak_to_peak must be finite and positive")
            if self.jitter_window is None:
                raise ValueError("jitter_window is required when jitter detection is enabled")
        if self.jitter_min_direction_changes < 1:
            raise ValueError("jitter_min_direction_changes must be positive")
        if self.jitter_min_step < 0 or not isfinite(self.jitter_min_step):
            raise ValueError("jitter_min_step must be finite and nonnegative")
        if self.max_rate_per_second is not None:
            if self.max_rate_per_second <= 0 or not isfinite(self.max_rate_per_second):
                raise ValueError("max_rate_per_second must be finite and positive")


@dataclass(frozen=True, slots=True)
class PacketContinuityPolicy:
    """Optional deterministic packet-sequence and sampling-cadence checks."""

    expected_interval_seconds: float | None = None
    interval_tolerance_seconds: float = 0.0
    max_missing_packets: int = 0
    sequence_channel: str = "packet_sequence"
    require_sequence: bool = False

    def __post_init__(self) -> None:
        interval = self.expected_interval_seconds
        if interval is not None and (not isfinite(interval) or interval <= 0):
            raise ValueError("expected_interval_seconds must be finite and positive")
        if not isfinite(self.interval_tolerance_seconds) or self.interval_tolerance_seconds < 0:
            raise ValueError("interval_tolerance_seconds must be finite and nonnegative")
        if type(self.max_missing_packets) is not int or self.max_missing_packets < 0:
            raise ValueError("max_missing_packets must be a nonnegative integer")
        if not self.sequence_channel or not self.sequence_channel.strip():
            raise ValueError("sequence_channel must be a non-empty string")
        if interval is None and not self.require_sequence:
            raise ValueError("enable timestamp cadence or require_sequence for packet continuity checks")


@dataclass(frozen=True, slots=True)
class EnergyAdvisoryPolicy:
    """Read-only price/load/power thresholds. Never dispatches or controls equipment."""

    price_spike_threshold_usd_per_mwh: float | None = None
    grid_load_spike_threshold_mw: float | None = None
    minimum_power_margin_kw: float = 0.0
    price_channel: str = "grid_price_usd_per_mwh"
    grid_load_channel: str = "grid_load_mw"
    demand_channel: str = "site_power_demand_kw"
    available_channel: str = "site_power_available_kw"
    backup_available_channel: str = "backup_power_available_kw"
    grid_available_channel: str = "grid_available"

    def __post_init__(self) -> None:
        for name in ("price_spike_threshold_usd_per_mwh", "grid_load_spike_threshold_mw"):
            value = getattr(self, name)
            if value is not None and not isfinite(value):
                raise ValueError(f"{name} must be finite")
        if not isfinite(self.minimum_power_margin_kw) or self.minimum_power_margin_kw < 0:
            raise ValueError("minimum_power_margin_kw must be finite and nonnegative")


def _parse_timestamp(value: Any) -> datetime | None:
    try:
        current = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if current.tzinfo is None:
        return current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if isfinite(number) else None


def _grid_available(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        token = value.strip().lower()
        if token in {"true", "yes", "1", "available", "online"}:
            return True
        if token in {"false", "no", "0", "unavailable", "offline"}:
            return False
    return None


def _energy_advisories(row: int, values: Mapping[str, Any],
                       policy: EnergyAdvisoryPolicy) -> list[Finding]:
    findings: list[Finding] = []
    price = _finite_number(values.get(policy.price_channel))
    load = _finite_number(values.get(policy.grid_load_channel))
    demand = _finite_number(values.get(policy.demand_channel))
    available = _finite_number(values.get(policy.available_channel))
    backup = _finite_number(values.get(policy.backup_available_channel))
    grid_up = _grid_available(values.get(policy.grid_available_channel))
    if (policy.price_spike_threshold_usd_per_mwh is not None and price is not None
            and price >= policy.price_spike_threshold_usd_per_mwh):
        findings.append(Finding(row, policy.price_channel, "GRID_PRICE_SPIKE",
                                "price met or exceeded the configured advisory threshold"))
    if (policy.grid_load_spike_threshold_mw is not None and load is not None
            and load >= policy.grid_load_spike_threshold_mw):
        findings.append(Finding(row, policy.grid_load_channel, "GRID_LOAD_SPIKE",
                                "grid load met or exceeded the configured advisory threshold"))
    shortfall = (demand is not None and available is not None
                 and available < demand + policy.minimum_power_margin_kw)
    if shortfall:
        findings.append(Finding(row, policy.available_channel, "COMPUTE_THROTTLE_ADVISORY",
                                "available site power is below demand plus the configured margin"))
    if grid_up is False or shortfall:
        if demand is not None and backup is not None and backup >= demand + policy.minimum_power_margin_kw:
            findings.append(Finding(row, policy.backup_available_channel, "POWER_FAILOVER_ADVISORY",
                                    "backup capacity appears sufficient; operator review required"))
        else:
            findings.append(Finding(row, policy.backup_available_channel, "POWER_SUPPLY_AT_RISK",
                                    "grid/site supply is unavailable or insufficient and backup sufficiency is unverified"))
    return findings


def _anomaly_findings(row: int, channel: str, value: float,
                      timestamp: datetime | None, previous: dict[str, Any],
                      history: dict[str, deque[float]],
                      policy: ChannelAnomalyPolicy) -> list[Finding]:
    findings: list[Finding] = []
    state = previous.setdefault(channel, {
        "value": None, "timestamp": None, "freeze_run": 0,
        "freeze_reported": False, "jitter_reported": False,
    })
    prev_value, prev_time = state["value"], state["timestamp"]
    if prev_value is None or abs(value - prev_value) > policy.freeze_epsilon:
        state["freeze_run"] = 1
        state["freeze_reported"] = False
    else:
        state["freeze_run"] += 1
    if (policy.freeze_min_samples is not None
            and state["freeze_run"] >= policy.freeze_min_samples
            and not state["freeze_reported"]):
        findings.append(Finding(row, channel, "SENSOR_FREEZE",
                                f"{state['freeze_run']} consecutive samples remained within freeze_epsilon"))
        state["freeze_reported"] = True
    if timestamp is not None and prev_time is not None and policy.max_rate_per_second is not None:
        elapsed = (timestamp - prev_time).total_seconds()
        if elapsed > 0 and abs(value - prev_value) / elapsed > policy.max_rate_per_second:
            findings.append(Finding(row, channel, "RATE_OF_CHANGE_EXCEEDED",
                                    "absolute rate of change exceeded the configured per-second threshold"))
    qualifies = False
    if policy.jitter_window is not None:
        window = history.setdefault(channel, deque(maxlen=policy.jitter_window))
        window.append(value)
        if len(window) == policy.jitter_window and policy.jitter_min_peak_to_peak is not None:
            sequence = tuple(window)
            peak_to_peak = max(sequence) - min(sequence)
            signs: list[int] = []
            for left, right in zip(sequence, sequence[1:]):
                delta = right - left
                if abs(delta) >= policy.jitter_min_step and delta != 0:
                    signs.append(1 if delta > 0 else -1)
            reversals = sum(1 for left, right in zip(signs, signs[1:]) if left != right)
            qualifies = (peak_to_peak >= policy.jitter_min_peak_to_peak
                         and reversals >= policy.jitter_min_direction_changes)
    if qualifies and not state["jitter_reported"]:
        findings.append(Finding(row, channel, "IN_ENVELOPE_JITTER",
                                "configured oscillation window and direction-reversal thresholds were met"))
        state["jitter_reported"] = True
    elif not qualifies:
        state["jitter_reported"] = False
    state["value"], state["timestamp"] = value, timestamp
    return findings


def validate_samples(
    samples: Iterable[TelemetrySample],
    envelopes: Mapping[str, ChannelEnvelope],
    *,
    required_channels: Iterable[str] = (),
    anomaly_policies: Mapping[str, ChannelAnomalyPolicy] | None = None,
    energy_policy: EnergyAdvisoryPolicy | None = None,
    packet_policy: PacketContinuityPolicy | None = None,
    allow_missing_timestamps: bool = False,
) -> list[Finding]:
    """Return stable quality, continuity, anomaly, and read-only advisory findings.

    Missing/invalid samples and detected stream discontinuities reset temporal
    anomaly windows. Freeze, jitter, and rate-of-change state therefore never
    bridges an unknown telemetry interval.
    """
    required = tuple(required_channels)
    policies = dict(anomaly_policies or {})
    findings: list[Finding] = []
    previous_timestamp: datetime | None = None
    previous_sequence: int | None = None
    previous_values: dict[str, Any] = {}
    history: dict[str, deque[float]] = {}

    for row, sample in enumerate(samples, start=1):
        timestamp_text = "" if sample.timestamp is None else str(sample.timestamp).strip()
        missing_timestamp_allowed = allow_missing_timestamps and not timestamp_text
        current = None if missing_timestamp_allowed else _parse_timestamp(timestamp_text)
        discontinuity = False

        if current is None and not missing_timestamp_allowed:
            findings.append(Finding(row, "timestamp", "INVALID_TIMESTAMP",
                                    "timestamp is not valid ISO-8601"))
            discontinuity = True
        elif current is not None and previous_timestamp is not None:
            if current < previous_timestamp:
                findings.append(Finding(row, "timestamp", "OUT_OF_ORDER",
                                        "timestamp precedes the prior valid timestamp"))
                discontinuity = True
            elif current == previous_timestamp:
                findings.append(Finding(row, "timestamp", "DUPLICATE_TIMESTAMP",
                                        "timestamp duplicates the prior valid timestamp"))
                discontinuity = True
            else:
                elapsed = (current - previous_timestamp).total_seconds()
                if packet_policy is not None and packet_policy.expected_interval_seconds is not None:
                    interval = packet_policy.expected_interval_seconds
                    tolerance = packet_policy.interval_tolerance_seconds
                    if elapsed > interval + tolerance:
                        steps = max(1, int(round(elapsed / interval)))
                        aligned = abs(elapsed - steps * interval) <= tolerance
                        estimated_missing = max(0, steps - 1)
                        discontinuity = True
                        if aligned and estimated_missing > packet_policy.max_missing_packets:
                            findings.append(Finding(
                                row, "timestamp", "PACKET_TIME_GAP",
                                f"approximately {estimated_missing} sample interval(s) are missing "
                                f"across {elapsed:.6f}s; cadence is {interval:.6f}s",
                            ))
                        elif not aligned:
                            findings.append(Finding(
                                row, "timestamp", "TELEMETRY_INTERVAL_DEVIATION",
                                f"elapsed time {elapsed:.6f}s does not align with the configured "
                                f"{interval:.6f}s cadence within {tolerance:.6f}s",
                            ))
        if current is not None and (previous_timestamp is None or current > previous_timestamp):
            previous_timestamp = current

        if packet_policy is not None:
            raw_sequence = sample.values.get(packet_policy.sequence_channel)
            sequence_value = _finite_number(raw_sequence)
            if raw_sequence is None:
                if packet_policy.require_sequence:
                    findings.append(Finding(
                        row, packet_policy.sequence_channel, "PACKET_SEQUENCE_MISSING",
                        "packet sequence is required but absent or null",
                    ))
                    discontinuity = True
            elif sequence_value is None or not sequence_value.is_integer():
                findings.append(Finding(
                    row, packet_policy.sequence_channel, "PACKET_SEQUENCE_INVALID",
                    "packet sequence must be a finite integer",
                ))
                discontinuity = True
            else:
                sequence = int(sequence_value)
                if previous_sequence is not None:
                    if sequence == previous_sequence:
                        findings.append(Finding(
                            row, packet_policy.sequence_channel, "DUPLICATE_PACKET_SEQUENCE",
                            f"sequence {sequence} duplicates the previous accepted packet",
                        ))
                        discontinuity = True
                    elif sequence < previous_sequence:
                        findings.append(Finding(
                            row, packet_policy.sequence_channel, "OUT_OF_ORDER_PACKET_SEQUENCE",
                            f"sequence {sequence} precedes the previous accepted sequence {previous_sequence}",
                        ))
                        discontinuity = True
                    elif sequence > previous_sequence + 1:
                        missing = sequence - previous_sequence - 1
                        discontinuity = True
                        if missing > packet_policy.max_missing_packets:
                            findings.append(Finding(
                                row, packet_policy.sequence_channel, "DROPPED_PACKETS",
                                f"{missing} packet sequence value(s) missing between "
                                f"{previous_sequence} and {sequence}",
                            ))
                if previous_sequence is None or sequence > previous_sequence:
                    previous_sequence = sequence

        if discontinuity:
            previous_values.clear()
            history.clear()

        for channel in required:
            if channel not in sample.values or sample.values[channel] is None:
                findings.append(Finding(row, channel, "MISSING_VALUE",
                                        "required channel is absent or null"))
                previous_values.pop(channel, None)
                history.pop(channel, None)

        for channel in policies:
            if channel not in sample.values or sample.values[channel] is None:
                if channel not in required:
                    findings.append(Finding(
                        row, channel, "MISSING_VALUE",
                        "channel with an active anomaly policy is absent or null",
                    ))
                previous_values.pop(channel, None)
                history.pop(channel, None)

        for channel, value in sample.values.items():
            if value is None:
                previous_values.pop(channel, None)
                history.pop(channel, None)
                continue
            numeric = _finite_number(value)
            if numeric is None:
                if channel == "grid_available" and _grid_available(value) is not None:
                    continue
                code = ("NON_NUMERIC" if not isinstance(value, (int, float))
                        or isinstance(value, bool) else "NON_FINITE")
                findings.append(Finding(row, channel, code,
                                        "channel value must be a finite numeric value"))
                previous_values.pop(channel, None)
                history.pop(channel, None)
                continue
            envelope = envelopes.get(channel)
            if envelope is not None and not envelope.minimum <= numeric <= envelope.maximum:
                findings.append(Finding(row, channel, "OUTSIDE_CONFIGURED_ENVELOPE",
                                        "value is outside the caller-supplied envelope"))
            policy = policies.get(channel)
            if policy is not None:
                findings.extend(_anomaly_findings(row, channel, numeric, current,
                                                  previous_values, history, policy))
        if energy_policy is not None:
            findings.extend(_energy_advisories(row, sample.values, energy_policy))
    return findings
