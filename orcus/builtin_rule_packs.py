"""Allowlisted built-in Energy Edge rule packs and batch-policy projection."""
from __future__ import annotations
from pathlib import Path
from typing import Any, Mapping
from orcus.rule_pack_registry import load_rule_pack, verify_rule_pack_manifest

PACK_FILES = {
    "permian-continuity-sensor-health": "permian_continuity_sensor_health.json",
    "drilling-dysfunction-screening": "drilling_dysfunction_screening.json",
    "standpipe-hookload-envelope": "standpipe_hookload_envelope.json",
}
RULE_PACK_DIRECTORY = Path(__file__).resolve().parents[1] / "rule_packs"


def load_builtin_rule_pack(pack_id: str) -> dict[str, Any]:
    if pack_id not in PACK_FILES:
        raise ValueError(f"unknown built-in rule pack: {pack_id}")
    manifest = load_rule_pack(RULE_PACK_DIRECTORY / PACK_FILES[pack_id])
    if manifest.get("pack_id") != pack_id:
        raise ValueError("built-in filename and manifest identity do not match")
    verify_rule_pack_manifest(manifest)
    return manifest


def list_builtin_rule_packs() -> list[dict[str, str]]:
    result = []
    for pack_id, filename in PACK_FILES.items():
        manifest = load_builtin_rule_pack(pack_id)
        result.append({
            "pack_id": pack_id, "filename": filename,
            "name": manifest["name"], "version": manifest["version"],
            "description": manifest["description"],
            "content_sha256": manifest["content_sha256"],
            "manifest_sha256": manifest["manifest_sha256"],
        })
    return result


def rule_pack_to_batch_policy(manifest: Mapping[str, Any]) -> dict[str, Any]:
    verify_rule_pack_manifest(manifest)
    rules = manifest["rules"]
    allowed = {
        "dysfunction_rules", "sensor_drift_rules",
        "packet_continuity_policy", "anomaly_policies", "envelopes",
    }
    unknown = set(rules) - allowed
    if unknown:
        raise ValueError(f"unsupported batch rule-pack policy fields: {sorted(unknown)}")
    return {key: rules[key] for key in allowed
            if key in rules and rules[key] not in (None, {}, [])}
