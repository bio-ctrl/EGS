"""Configurable, offline-only drilling-pattern and sensor-drift candidates.

These are descriptive analytics flags, not drilling diagnoses or operating
recommendations. They never emit control instructions or write to equipment.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

_ALLOWED_CHANNELS = {
    "hookload", "weight_on_bit", "rotary_rpm", "standpipe_pressure",
    "torque", "rate_of_penetration", "grid_price_usd_per_mwh",
    "grid_load_mw", "site_power_demand_kw", "site_power_available_kw",
    "backup_power_available_kw",
}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    numeric = float(value)
    return numeric if math.isfinite(numeric) else None


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _rule_id(value: Any) -> str:
    token = str(value or "").strip()
    if not token or len(token) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        raise ValueError("rule_id must be 1-64 letters, digits, underscores, or hyphens")
    return token


@dataclass(frozen=True, slots=True)
class DysfunctionRule:
    rule_id: str
    conditions: Mapping[str, Mapping[str, float]]
    min_consecutive_samples: int = 1
    description: str = "Configured drilling telemetry pattern"

    def __post_init__(self) -> None:
        _rule_id(self.rule_id)
        if type(self.min_consecutive_samples) is not int or self.min_consecutive_samples < 1:
            raise ValueError("min_consecutive_samples must be a positive integer")
        if not self.conditions:
            raise ValueError("dysfunction rule requires at least one channel condition")
        for channel, bounds in self.conditions.items():
            if channel not in _ALLOWED_CHANNELS:
                raise ValueError(f"unsupported dysfunction-rule channel: {channel}")
            if not isinstance(bounds, Mapping) or not ({"min", "minimum", "max", "maximum"} & set(bounds)):
                raise ValueError(f"condition for {channel} requires min and/or max")
            low = bounds.get("min", bounds.get("minimum"))
            high = bounds.get("max", bounds.get("maximum"))
            for label, value in (("minimum", low), ("maximum", high)):
                if value is not None and (not isinstance(value, (int, float)) or
                                          isinstance(value, bool) or not math.isfinite(float(value))):
                    raise ValueError(f"{label} threshold for {channel} must be finite")
            if low is not None and high is not None and float(low) > float(high):
                raise ValueError(f"minimum exceeds maximum for {channel}")


@dataclass(frozen=True, slots=True)
class SensorDriftRule:
    rule_id: str
    channel: str
    window_samples: int
    max_abs_slope_per_second: float
    unit_label: str = "source_channel_unit"

    def __post_init__(self) -> None:
        _rule_id(self.rule_id)
        if self.channel not in _ALLOWED_CHANNELS:
            raise ValueError(f"unsupported sensor-drift channel: {self.channel}")
        if type(self.window_samples) is not int or self.window_samples < 3:
            raise ValueError("window_samples must be an integer >= 3")
        if (not isinstance(self.max_abs_slope_per_second, (int, float)) or
                isinstance(self.max_abs_slope_per_second, bool) or
                not math.isfinite(float(self.max_abs_slope_per_second)) or
                self.max_abs_slope_per_second <= 0):
            raise ValueError("max_abs_slope_per_second must be finite and positive")
        if not str(self.unit_label).strip():
            raise ValueError("unit_label must be non-empty")


def parse_rule_configuration(payload: Mapping[str, Any]) -> tuple[list[DysfunctionRule], list[SensorDriftRule]]:
    dysfunction_payload = payload.get("dysfunction_rules", [])
    drift_payload = payload.get("sensor_drift_rules", [])
    if not isinstance(dysfunction_payload, list) or not isinstance(drift_payload, list):
        raise ValueError("dysfunction_rules and sensor_drift_rules must be arrays")
    dysfunction = [
        DysfunctionRule(
            rule_id=item["rule_id"],
            conditions=item["conditions"],
            min_consecutive_samples=item.get("min_consecutive_samples", 1),
            description=item.get("description", "Configured drilling telemetry pattern"),
        )
        for item in dysfunction_payload if isinstance(item, Mapping)
    ]
    drift = [
        SensorDriftRule(
            rule_id=item["rule_id"],
            channel=item["channel"],
            window_samples=item.get("window_samples", 8),
            max_abs_slope_per_second=item["max_abs_slope_per_second"],
            unit_label=item.get("unit_label", "source_channel_unit"),
        )
        for item in drift_payload if isinstance(item, Mapping)
    ]
    if len(dysfunction) != len(dysfunction_payload) or len(drift) != len(drift_payload):
        raise ValueError("every drilling and sensor rule must be a JSON object")
    all_ids = [rule.rule_id for rule in dysfunction + drift]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("rule_id values must be unique across all rule types")
    return dysfunction, drift


def evaluate_configured_rules(
    rows: Sequence[Mapping[str, Any]],
    dysfunction_rules: Sequence[DysfunctionRule] = (),
    sensor_drift_rules: Sequence[SensorDriftRule] = (),
) -> dict[str, Any]:
    """Evaluate configured patterns and time-based drift candidates on replay rows."""
    dysfunction_findings: list[dict[str, Any]] = []
    drift_findings: list[dict[str, Any]] = []

    for rule in dysfunction_rules:
        consecutive = 0
        active = False
        for index, row in enumerate(rows, start=1):
            qualifies = True
            evidence: dict[str, float] = {}
            for channel, bounds in rule.conditions.items():
                value = _number(row.get(channel))
                if value is None:
                    qualifies = False
                    break
                minimum = bounds.get("min", bounds.get("minimum"))
                maximum = bounds.get("max", bounds.get("maximum"))
                if minimum is not None and value < float(minimum):
                    qualifies = False
                if maximum is not None and value > float(maximum):
                    qualifies = False
                evidence[channel] = value
            consecutive = consecutive + 1 if qualifies else 0
            if qualifies and consecutive >= rule.min_consecutive_samples and not active:
                dysfunction_findings.append({
                    "row": index,
                    "rule_id": rule.rule_id,
                    "code": "DRILLING_DYSFUNCTION_CANDIDATE",
                    "description": rule.description,
                    "evidence": dict(sorted(evidence.items())),
                    "consecutive_samples": consecutive,
                    "detail": "Configured multi-channel pattern met; expert review required.",
                })
                active = True
            elif not qualifies:
                active = False

    drift_status: list[dict[str, Any]] = []
    for rule in sensor_drift_rules:
        evaluated_windows = 0
        active = False
        for end in range(rule.window_samples, len(rows) + 1):
            window = rows[end - rule.window_samples:end]
            times = [_timestamp(row.get("timestamp")) for row in window]
            values = [_number(row.get(rule.channel)) for row in window]
            if any(item is None for item in times) or any(item is None for item in values):
                active = False
                continue
            xs = [(item - times[0]).total_seconds() for item in times]  # type: ignore[operator]
            if any(xs[i] <= xs[i - 1] for i in range(1, len(xs))):
                active = False
                continue
            evaluated_windows += 1
            mean_x = sum(xs) / len(xs)
            numeric_values = [float(item) for item in values if item is not None]
            mean_y = sum(numeric_values) / len(numeric_values)
            denominator = sum((x - mean_x) ** 2 for x in xs)
            if denominator <= 0:
                active = False
                continue
            slope = sum((x - mean_x) * (y - mean_y)
                        for x, y in zip(xs, numeric_values)) / denominator
            qualifies = abs(slope) > rule.max_abs_slope_per_second
            if qualifies and not active:
                drift_findings.append({
                    "row": end,
                    "rule_id": rule.rule_id,
                    "channel": rule.channel,
                    "code": "SENSOR_DRIFT_CANDIDATE",
                    "slope_per_second": round(slope, 12),
                    "unit_label": rule.unit_label,
                    "threshold": rule.max_abs_slope_per_second,
                    "detail": "Configured linear-drift threshold exceeded; calibration review required.",
                })
            active = qualifies
        if not any(_timestamp(row.get("timestamp")) for row in rows):
            state = "skipped_no_wall_clock_time_basis"
        elif evaluated_windows == 0:
            state = "not_enough_valid_timestamped_samples"
        else:
            state = "evaluated"
        drift_status.append({
            "rule_id": rule.rule_id,
            "channel": rule.channel,
            "status": state,
            "evaluated_windows": evaluated_windows,
        })

    return {
        "dysfunction_findings": dysfunction_findings,
        "sensor_drift_findings": drift_findings,
        "rule_status": {
            "dysfunction_rules": [rule.rule_id for rule in dysfunction_rules],
            "sensor_drift_rules": drift_status,
        },
    }
