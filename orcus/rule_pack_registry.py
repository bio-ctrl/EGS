"""Deterministic, offline-verifiable declarative Energy Edge rule-pack manifests.

Rule packs are JSON data validated against the existing rule schema. They are
never imported as Python, evaluated as code, or connected to operational
systems. SHA-256 detects content/manifest changes; it does not authenticate
the real-world identity of an author or publisher. A future marketplace must
add an explicit publisher-signature and account-verification layer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from orcus.energy_rules import parse_rule_configuration
from orcus.energy_shadow import ChannelAnomalyPolicy, ChannelEnvelope, PacketContinuityPolicy


SCHEMA_VERSION = "egs.energy.rule-pack.v1"
_CANONICAL_UNITS = {
    "hookload": "kN",
    "weight_on_bit": "kN",
    "rotary_rpm": "rpm",
    "standpipe_pressure": "MPa",
    "torque": "kN.m",
    "rate_of_penetration": "m/h",
    "grid_price_usd_per_mwh": "USD/MWh",
    "grid_load_mw": "MW",
    "site_power_demand_kw": "kW",
    "site_power_available_kw": "kW",
    "backup_power_available_kw": "kW",
}
_DEFINITION_KEYS = {
    "pack_id", "name", "version", "description", "engine_compatibility",
    "author", "publisher", "created_utc", "units", "rules",
}
_MANIFEST_KEYS = _DEFINITION_KEYS | {"schema_version", "content_sha256", "manifest_sha256"}
_RULE_KEYS_REQUIRED = {"dysfunction_rules", "sensor_drift_rules"}
_RULE_KEYS_OPTIONAL = {"packet_continuity_policy", "anomaly_policies", "envelopes"}


def _canonical_bytes(value: Any) -> bytes:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"rule-pack content is not canonical JSON data: {exc}") from exc


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON numeric constant is not allowed: {value}")


def _require_text(value: Any, label: str, *, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(f"{label} must be a non-empty string of at most {maximum} characters")
    return value.strip()


def _semver(value: Any, label: str) -> tuple[int, int, int]:
    text = _require_text(value, label, maximum=32)
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", text):
        raise ValueError(f"{label} must be a semantic version such as 1.2.3")
    return tuple(int(part) for part in text.split("."))  # type: ignore[return-value]


def _validate_attribution(value: Any, label: str) -> None:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} attribution must be an object")
    allowed = {"name", "organization", "website"}
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"{label} attribution contains unsupported fields: {sorted(unknown)}")
    _require_text(value.get("name"), f"{label}.name", maximum=120)
    if "organization" in value:
        _require_text(value["organization"], f"{label}.organization", maximum=160)
    if "website" in value:
        website = _require_text(value["website"], f"{label}.website", maximum=300)
        if not website.startswith("https://"):
            raise ValueError(f"{label}.website must use HTTPS")


def _validate_rule_shape(rules: Any) -> None:
    if not isinstance(rules, Mapping):
        raise ValueError("rules must be an object")
    unknown = set(rules) - (_RULE_KEYS_REQUIRED | _RULE_KEYS_OPTIONAL)
    missing = _RULE_KEYS_REQUIRED - set(rules)
    if unknown or missing:
        raise ValueError("rules must contain exactly dysfunction_rules and sensor_drift_rules plus supported optional offline policies")
    dysfunction, drift = rules["dysfunction_rules"], rules["sensor_drift_rules"]
    if not isinstance(dysfunction, list) or not isinstance(drift, list):
        raise ValueError("dysfunction_rules and sensor_drift_rules must be arrays")
    packet = rules.get("packet_continuity_policy")
    anomaly, envelopes = rules.get("anomaly_policies", {}), rules.get("envelopes", {})
    if packet is not None and not isinstance(packet, Mapping):
        raise ValueError("packet_continuity_policy must be an object")
    if not isinstance(anomaly, Mapping) or not isinstance(envelopes, Mapping):
        raise ValueError("anomaly_policies and envelopes must be objects")
    if not (dysfunction or drift or packet or anomaly or envelopes):
        raise ValueError("rule pack must define at least one rule or policy")
    for index, rule in enumerate(dysfunction):
        if not isinstance(rule, Mapping):
            raise ValueError(f"dysfunction_rules[{index}] must be an object")
        if set(rule) - {"rule_id", "conditions", "min_consecutive_samples", "description"}:
            raise ValueError(f"dysfunction_rules[{index}] contains unsupported fields")
        conditions = rule.get("conditions")
        if not isinstance(conditions, Mapping) or not conditions:
            raise ValueError(f"dysfunction_rules[{index}].conditions must be a non-empty object")
        for channel, bounds in conditions.items():
            if not isinstance(bounds, Mapping) or set(bounds) - {"min", "minimum", "max", "maximum"}:
                raise ValueError(f"condition for {channel} contains unsupported threshold fields")
        if "description" in rule:
            _require_text(rule["description"], f"dysfunction_rules[{index}].description", maximum=400)
    for index, rule in enumerate(drift):
        if not isinstance(rule, Mapping):
            raise ValueError(f"sensor_drift_rules[{index}] must be an object")
        if set(rule) - {"rule_id", "channel", "window_samples", "max_abs_slope_per_second", "unit_label"}:
            raise ValueError(f"sensor_drift_rules[{index}] contains unsupported fields")
        _require_text(rule.get("unit_label"), f"sensor_drift_rules[{index}].unit_label", maximum=40)
    if packet is not None:
        try: PacketContinuityPolicy(**dict(packet))
        except (TypeError, ValueError) as exc: raise ValueError(f"invalid packet continuity policy: {exc}") from exc
    for channel, options in anomaly.items():
        if not isinstance(options, Mapping): raise ValueError(f"anomaly policy for {channel} must be an object")
        try: ChannelAnomalyPolicy(**dict(options))
        except (TypeError, ValueError) as exc: raise ValueError(f"invalid anomaly policy for {channel}: {exc}") from exc
    for channel, bounds in envelopes.items():
        if not isinstance(bounds, Mapping) or set(bounds) != {"minimum", "maximum"}:
            raise ValueError(f"envelope for {channel} must contain minimum and maximum")
        try: ChannelEnvelope(float(bounds["minimum"]), float(bounds["maximum"]))
        except (TypeError, ValueError) as exc: raise ValueError(f"invalid envelope for {channel}: {exc}") from exc

def _validate_definition(definition: Mapping[str, Any]) -> None:
    unknown = set(definition) - _DEFINITION_KEYS
    missing = _DEFINITION_KEYS - set(definition)
    if unknown:
        raise ValueError(f"rule-pack definition contains unsupported fields: {sorted(unknown)}")
    if missing:
        raise ValueError(f"rule-pack definition is missing fields: {sorted(missing)}")

    pack_id = _require_text(definition["pack_id"], "pack_id", maximum=64)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", pack_id):
        raise ValueError("pack_id must be a 3-64 character lowercase slug")
    _require_text(definition["name"], "name", maximum=120)
    _semver(definition["version"], "version")
    _require_text(definition["description"], "description", maximum=500)

    compatibility = definition["engine_compatibility"]
    if not isinstance(compatibility, Mapping) or set(compatibility) != {"min_version", "max_version"}:
        raise ValueError("engine_compatibility must contain min_version and max_version")
    minimum = _semver(compatibility["min_version"], "engine_compatibility.min_version")
    maximum = _semver(compatibility["max_version"], "engine_compatibility.max_version")
    if minimum > maximum:
        raise ValueError("engine_compatibility min_version cannot exceed max_version")

    _validate_attribution(definition["author"], "author")
    _validate_attribution(definition["publisher"], "publisher")

    created = _require_text(definition["created_utc"], "created_utc", maximum=40)
    try:
        parsed = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("created_utc must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("created_utc must include an explicit UTC offset")

    units = definition["units"]
    if not isinstance(units, Mapping) or not units:
        raise ValueError("units must be a non-empty channel-to-canonical-unit object")
    for channel, unit in units.items():
        expected = _CANONICAL_UNITS.get(channel)
        if expected is None:
            raise ValueError(f"unsupported canonical-unit channel: {channel}")
        if unit != expected:
            raise ValueError(
                f"unit for {channel} must be declared exactly as {expected}; "
                "automatic unit conversion is not part of rule packs"
            )

    rules = definition["rules"]
    _validate_rule_shape(rules)
    try:
        dysfunction, drift = parse_rule_configuration(rules)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"rule configuration failed engine validation: {exc}") from exc

    for rule in dysfunction:
        for channel in rule.conditions:
            if channel not in units:
                raise ValueError(f"rule channel {channel} has no canonical unit declaration")
    for rule in drift:
        if rule.channel not in units:
            raise ValueError(f"sensor drift channel {rule.channel} has no canonical unit declaration")
        if rule.unit_label != units[rule.channel]:
            raise ValueError(
                f"sensor drift unit_label for {rule.channel} must match declared unit {units[rule.channel]}"
            )

    for channel in rules.get("anomaly_policies", {}):
        if channel not in units:
            raise ValueError(f"anomaly-policy channel {channel} has no canonical unit declaration")
    for channel in rules.get("envelopes", {}):
        if channel not in units:
            raise ValueError(f"envelope channel {channel} has no canonical unit declaration")


def build_rule_pack_manifest(definition: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a definition and add stable content and manifest SHA-256 values."""
    if not isinstance(definition, Mapping):
        raise ValueError("rule-pack definition must be an object")
    _validate_definition(definition)
    stable_definition = dict(definition)
    content_document = {
        "units": stable_definition["units"],
        "rules": stable_definition["rules"],
    }
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        **stable_definition,
        "content_sha256": _digest(content_document),
    }
    manifest["manifest_sha256"] = _digest(manifest)
    verify_rule_pack_manifest(manifest)
    return manifest


def verify_rule_pack_manifest(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Verify schema, canonical units, engine rule contract, and both digests."""
    if not isinstance(manifest, Mapping):
        raise ValueError("rule-pack manifest must be a JSON object")
    if set(manifest) != _MANIFEST_KEYS:
        missing = _MANIFEST_KEYS - set(manifest)
        unknown = set(manifest) - _MANIFEST_KEYS
        raise ValueError(f"rule-pack manifest keys invalid; missing={sorted(missing)}, unknown={sorted(unknown)}")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported rule-pack schema_version: {manifest.get('schema_version')!r}")

    definition = {key: manifest[key] for key in _DEFINITION_KEYS}
    _validate_definition(definition)
    content_document = {"units": definition["units"], "rules": definition["rules"]}
    expected_content = _digest(content_document)
    if manifest.get("content_sha256") != expected_content:
        raise ValueError("content_sha256 mismatch: rule data or unit declarations were changed")
    stable_manifest = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    expected_manifest = _digest(stable_manifest)
    if manifest.get("manifest_sha256") != expected_manifest:
        raise ValueError("manifest_sha256 mismatch: metadata or manifest content was changed")

    return {
        "valid": True,
        "schema_version": SCHEMA_VERSION,
        "pack_id": definition["pack_id"],
        "version": definition["version"],
        "content_sha256": expected_content,
        "manifest_sha256": expected_manifest,
    }


def serialize_rule_pack_manifest(manifest: Mapping[str, Any]) -> bytes:
    verify_rule_pack_manifest(manifest)
    return _canonical_bytes(manifest) + b"\n"


def write_rule_pack(path: str | Path, definition: Mapping[str, Any]) -> dict[str, Any]:
    manifest = build_rule_pack_manifest(definition)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(serialize_rule_pack_manifest(manifest))
    return manifest


def load_rule_pack(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        payload = json.loads(
            source.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"cannot read rule-pack manifest: {exc}") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("rule-pack manifest root must be an object")
    verify_rule_pack_manifest(payload)
    return dict(payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify an offline Energy Edge declarative rule-pack manifest")
    subparsers = parser.add_subparsers(dest="command", required=True)
    verify_parser = subparsers.add_parser("verify", help="verify hashes and rule schema")
    verify_parser.add_argument("manifest", help="Local JSON rule-pack manifest")
    args = parser.parse_args(argv)
    try:
        report = verify_rule_pack_manifest(load_rule_pack(args.manifest))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
