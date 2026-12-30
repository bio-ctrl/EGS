"""Offline telemetry validation for energy-edge research.

This module is intentionally limited to data-quality and configured-envelope
checks on recorded or synthetic data. It has no PLC, fieldbus, actuator,
setpoint, or equipment-control interface.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Iterable, Mapping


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


def validate_samples(
    samples: Iterable[TelemetrySample],
    envelopes: Mapping[str, ChannelEnvelope],
    *,
    required_channels: Iterable[str] = (),
) -> list[Finding]:
    """Return deterministic data-quality findings; never recommend control actions."""
    required = tuple(required_channels)
    findings: list[Finding] = []
    previous: datetime | None = None

    for row, sample in enumerate(samples, start=1):
        try:
            current = datetime.fromisoformat(sample.timestamp.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            findings.append(Finding(row, "timestamp", "INVALID_TIMESTAMP",
                                    "timestamp is not valid ISO-8601"))
            current = None

        if current is not None and previous is not None and current < previous:
            findings.append(Finding(row, "timestamp", "OUT_OF_ORDER",
                                    "timestamp precedes the prior valid timestamp"))
        if current is not None:
            previous = current

        for channel in required:
            if channel not in sample.values or sample.values[channel] is None:
                findings.append(Finding(row, channel, "MISSING_VALUE",
                                        "required channel is absent or null"))

        for channel, value in sample.values.items():
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                findings.append(Finding(row, channel, "NON_NUMERIC",
                                        "channel value must be a finite number"))
                continue
            numeric = float(value)
            if not isfinite(numeric):
                findings.append(Finding(row, channel, "NON_FINITE",
                                        "channel value must be finite"))
                continue
            envelope = envelopes.get(channel)
            if envelope is not None and not envelope.minimum <= numeric <= envelope.maximum:
                findings.append(Finding(row, channel, "OUTSIDE_CONFIGURED_ENVELOPE",
                                        "value is outside the caller-supplied envelope"))

    return findings
