"""Self-contained executive audit exports and SHA-256 integrity verification.

SHA-256 manifests provide content integrity/tamper evidence, not a digital
signature and not authentication of a real-world author or publisher.
"""
from __future__ import annotations
import hashlib
import html
import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Mapping

CONTINUITY_CODES = {
    "INVALID_TIMESTAMP", "OUT_OF_ORDER", "DUPLICATE_TIMESTAMP",
    "PACKET_TIME_GAP", "TELEMETRY_INTERVAL_DEVIATION",
    "PACKET_SEQUENCE_MISSING", "PACKET_SEQUENCE_INVALID",
    "DROPPED_PACKETS", "DUPLICATE_PACKET_SEQUENCE",
    "OUT_OF_ORDER_PACKET_SEQUENCE",
}
ANOMALY_CODES = {
    "OUTSIDE_CONFIGURED_ENVELOPE", "IN_ENVELOPE_JITTER", "SENSOR_FREEZE",
    "RATE_OF_CHANGE_EXCEEDED", "DRILLING_DYSFUNCTION_CANDIDATE",
    "SENSOR_DRIFT_CANDIDATE",
}


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_json(value: Any) -> str:
    return _sha256_bytes(_canonical_bytes(value))


def _receipt_is_valid(receipt: Mapping[str, Any]) -> bool:
    expected = receipt.get("receipt_sha256")
    stable = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
    return isinstance(expected, str) and expected == _sha256_json(stable)


def _rule_pack_summary(pack: Mapping[str, Any] | None) -> dict[str, str]:
    if not pack:
        return {"pack_id": "unspecified", "name": "Unspecified policy", "version": "",
                "content_sha256": "", "manifest_sha256": ""}
    return {
        "pack_id": str(pack.get("pack_id", "")), "name": str(pack.get("name", "")),
        "version": str(pack.get("version", "")),
        "content_sha256": str(pack.get("content_sha256", "")),
        "manifest_sha256": str(pack.get("manifest_sha256", "")),
    }


def _finding_rows(receipt: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for run in receipt.get("runs", []):
        rule_receipt = run.get("rule_receipt", {})
        for key in ("dysfunction_findings", "sensor_drift_findings"):
            for finding in rule_receipt.get(key, []):
                rows.append({
                    "well_id": run.get("well_id", ""), "run_id": run.get("run_id", ""),
                    "row": finding.get("row", ""), "rule_id": finding.get("rule_id", ""),
                    "code": finding.get("code", key.upper()),
                    "detail": finding.get("description") or finding.get("detail") or "",
                })
        benchmark = run.get("benchmark_receipt", {})
        for finding in benchmark.get("findings", []):
            if isinstance(finding, Mapping):
                rows.append({
                    "well_id": run.get("well_id", ""), "run_id": run.get("run_id", ""),
                    "row": finding.get("row", ""), "rule_id": "",
                    "code": finding.get("code", ""), "detail": finding.get("detail", ""),
                })
    return rows


def _flag_counts(receipt: Mapping[str, Any]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for code, count in receipt.get("fleet", {}).get("flag_counts", {}).items():
        try:
            counts[str(code)] += int(count)
        except (TypeError, ValueError):
            continue
    return counts


def render_markdown_report(receipt: Mapping[str, Any],
                           rule_pack: Mapping[str, Any] | None = None,
                           *, generated_utc: str | None = None) -> str:
    fleet = receipt.get("fleet", {})
    pack = _rule_pack_summary(rule_pack)
    generated = generated_utc or datetime.now(timezone.utc).isoformat()
    integrity = "VERIFIED" if _receipt_is_valid(receipt) else "FAILED"
    counts = _flag_counts(receipt)
    lines = [
        "# Energy Edge Executive Audit Report", "",
        f"- Generated (UTC): {generated}",
        f"- Evidence class: {receipt.get('evidence_class', 'UNSPECIFIED')}",
        f"- Mode: {receipt.get('mode', 'UNSPECIFIED')}",
        f"- Rule pack: {pack['name']} ({pack['pack_id']}) version {pack['version']}",
        f"- Receipt integrity self-check: **{integrity}**",
        f"- Fleet: {fleet.get('well_count', 0)} wells; {fleet.get('run_count', 0)} runs; {fleet.get('sample_count', 0)} samples",
        "", "## Data quality and continuity", "",
        "| Category | Finding code | Count |", "|---|---|---:|",
    ]
    if counts:
        for code, count in sorted(counts.items()):
            category = "Continuity" if code in CONTINUITY_CODES else "Anomaly" if code in ANOMALY_CODES else "Data quality"
            lines.append(f"| {category} | {code} | {count} |")
    else:
        lines.append("| Data quality | No flags recorded | 0 |")
    lines.extend(["", "## Well roll-up", "", "| Well | Runs | Samples | Flags |", "|---|---:|---:|---:|"])
    for well in receipt.get("wells", []):
        lines.append(f"| {well.get('well_id', '')} | {well.get('run_count', 0)} | "
                     f"{well.get('sample_count', 0)} | {sum(well.get('flag_counts', {}).values())} |")
    lines.extend(["", "## Rule-pack findings", "",
                  "| Well | Run | Row | Rule | Finding | Detail |",
                  "|---|---|---:|---|---|---|"])
    findings = _finding_rows(receipt)
    for finding in findings:
        cells = [finding.get(key, "") for key in ("well_id", "run_id", "row", "rule_id", "code", "detail")]
        lines.append("| " + " | ".join(str(value).replace("|", "\\|").replace("\n", " ") for value in cells) + " |")
    if not findings:
        lines.append("| — | — | — | — | No rule findings | — |")
    lines.extend([
        "", "## Integrity and evidence boundaries", "",
        f"- Receipt SHA-256: {receipt.get('receipt_sha256', '')}",
        f"- Rule-pack content SHA-256: {pack['content_sha256']}",
        f"- Rule-pack manifest SHA-256: {pack['manifest_sha256']}",
        "- SHA-256 values provide content-integrity/tamper evidence, not a digital signature or publisher identity authentication.",
        "- Local recorded-file replay only; no live rig, PLC, DCS, SCADA, network WITSML, fieldbus, actuator, or write-back interface.",
        "- Findings are candidates for qualified engineering review, not diagnoses or operating instructions.",
        "- No automatic unit conversion is inferred; source units and site-specific thresholds require qualified review.", "",
    ])
    return "\n".join(lines)


def render_html_report(receipt: Mapping[str, Any],
                       rule_pack: Mapping[str, Any] | None = None,
                       *, generated_utc: str | None = None) -> str:
    fleet = receipt.get("fleet", {})
    pack = _rule_pack_summary(rule_pack)
    generated = generated_utc or datetime.now(timezone.utc).isoformat()
    valid = _receipt_is_valid(receipt)
    counts = _flag_counts(receipt)

    def esc(value: Any) -> str:
        return html.escape(str(value), quote=True)

    quality_rows = []
    for code, count in sorted(counts.items()):
        category = "Continuity" if code in CONTINUITY_CODES else "Anomaly" if code in ANOMALY_CODES else "Data quality"
        quality_rows.append(f"<tr><td>{esc(category)}</td><td><code>{esc(code)}</code></td><td class='num'>{int(count)}</td></tr>")
    if not quality_rows:
        quality_rows.append("<tr><td>Data quality</td><td>No flags recorded</td><td class='num'>0</td></tr>")

    well_rows = []
    for well in receipt.get("wells", []):
        flags = sum(int(value) for value in well.get("flag_counts", {}).values())
        well_rows.append("<tr><td>{}</td><td class='num'>{}</td><td class='num'>{}</td><td class='num'>{}</td></tr>".format(
            esc(well.get("well_id", "")), int(well.get("run_count", 0)),
            int(well.get("sample_count", 0)), flags))
    if not well_rows:
        well_rows.append("<tr><td colspan='4'>No well records</td></tr>")

    finding_rows = []
    for finding in _finding_rows(receipt):
        finding_rows.append("<tr>" + "".join(
            f"<td>{esc(finding.get(key, ''))}</td>"
            for key in ("well_id", "run_id", "row", "rule_id", "code", "detail")
        ) + "</tr>")
    if not finding_rows:
        finding_rows.append("<tr><td colspan='6'>No configured rule findings were emitted.</td></tr>")

    status_class = "ok" if valid else "bad"
    status_text = "RECEIPT HASH VERIFIED" if valid else "RECEIPT HASH MISMATCH"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';">
<title>Energy Edge Executive Audit</title>
<style>
:root{{--ink:#182438;--muted:#63728a;--line:#dce4ed;--paper:#f3f6fa;--panel:#fff;--blue:#174d73}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:1120px;margin:32px auto;padding:0 20px}}header{{background:var(--ink);color:#fff;padding:28px;border-radius:16px}}
h1{{margin:0 0 8px;font-size:28px}}h2{{font-size:18px;margin:25px 0 10px}}header .muted{{color:#dce5ef}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:16px 0}}
.metric,.panel{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px}}
.metric strong{{display:block;font-size:25px}}.metric span{{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}}
table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);font-size:13px}}
th,td{{padding:9px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}th{{background:#edf2f7;font-size:12px;text-transform:uppercase;letter-spacing:.04em}}
.num{{text-align:right;font-variant-numeric:tabular-nums}}.ok,.bad{{display:inline-block;border-radius:999px;padding:5px 10px;font-weight:700;font-size:11px}}
.ok{{background:#def3e6;color:#185b36}}.bad{{background:#fde7e7;color:#9c2424}}
.hash{{font:12px ui-monospace,SFMono-Regular,Consolas,monospace;overflow-wrap:anywhere}}
footer{{color:var(--muted);font-size:12px;margin:28px 0}}
@media(max-width:650px){{main{{padding:0 12px}}header{{padding:20px}}table{{font-size:12px}}}}
</style></head><body><main>
<header><p class="muted">EGS ENERGY EDGE · OFFLINE SOFTWARE AUDIT</p><h1>Executive Fleet Audit</h1>
<p>{esc(pack["name"])} · Version {esc(pack["version"])} · Generated {esc(generated)}</p>
<p><span class="{status_class}">{status_text}</span></p></header>
<section class="grid">
<div class="metric"><span>Wells</span><strong>{int(fleet.get("well_count", 0))}</strong></div>
<div class="metric"><span>Runs</span><strong>{int(fleet.get("run_count", 0))}</strong></div>
<div class="metric"><span>Samples</span><strong>{int(fleet.get("sample_count", 0)):,}</strong></div>
<div class="metric"><span>Flags</span><strong>{sum(counts.values())}</strong></div></section>
<section><h2>Well and fleet register</h2><div class="panel"><table><thead><tr><th>Well</th><th class="num">Runs</th><th class="num">Samples</th><th class="num">Flags</th></tr></thead><tbody>{''.join(well_rows)}</tbody></table></div></section>
<section><h2>Data quality and continuity breakdown</h2><div class="panel"><table><thead><tr><th>Category</th><th>Finding code</th><th class="num">Count</th></tr></thead><tbody>{''.join(quality_rows)}</tbody></table></div></section>
<section><h2>Rule-pack findings for engineering review</h2><div class="panel"><table><thead><tr><th>Well</th><th>Run</th><th>Row</th><th>Rule</th><th>Finding</th><th>Detail</th></tr></thead><tbody>{''.join(finding_rows)}</tbody></table></div></section>
<section class="panel"><h2>Integrity receipts</h2>
<p>Receipt SHA-256</p><p class="hash">{esc(receipt.get("receipt_sha256", ""))}</p>
<p>Rule-pack content SHA-256</p><p class="hash">{esc(pack["content_sha256"])}</p>
<p>Rule-pack manifest SHA-256</p><p class="hash">{esc(pack["manifest_sha256"])}</p></section>
<footer><p>Evidence class: {esc(receipt.get("evidence_class", "UNSPECIFIED"))}. Mode: {esc(receipt.get("mode", "UNSPECIFIED"))}.</p>
<p>SHA-256 provides content-integrity/tamper evidence, not a digital publisher signature or proof of identity. This report is based on local recorded-file replay only, not live field validation.</p>
<p>No PLC, DCS, SCADA, network WITSML, actuator, equipment-control, or write-back interface is present. Findings are review candidates, not diagnoses or operating instructions. Units and site-specific thresholds require qualified review.</p>
</footer></main></body></html>"""


def build_audit_exports(receipt: Mapping[str, Any],
                        rule_pack: Mapping[str, Any] | None = None,
                        *, generated_utc: str | None = None) -> dict[str, Any]:
    receipt_json = json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    markdown = render_markdown_report(receipt, rule_pack, generated_utc=generated_utc)
    html_report = render_html_report(receipt, rule_pack, generated_utc=generated_utc)
    hashes = {
        "audit-receipt.json": _sha256_bytes(receipt_json.encode("utf-8")),
        "executive-report.html": _sha256_bytes(html_report.encode("utf-8")),
        "executive-report.md": _sha256_bytes(markdown.encode("utf-8")),
    }
    manifest = {
        "schema_version": "egs.energy.audit-integrity.v1",
        "hash_algorithm": "SHA-256",
        "integrity_model": "content-integrity-and-tamper-evidence-not-a-digital-signature",
        "receipt_internal_sha256": str(receipt.get("receipt_sha256", "")),
        "receipt_internal_verified": _receipt_is_valid(receipt),
        "rule_pack": _rule_pack_summary(rule_pack),
        "files_sha256": hashes,
    }
    manifest["manifest_sha256"] = _sha256_json(manifest)
    return {
        "receipt_json": receipt_json, "html_report": html_report,
        "markdown_report": markdown, "integrity_manifest": manifest,
        "integrity_json": json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
    }


def verify_audit_exports(exports: Mapping[str, Any]) -> dict[str, Any]:
    manifest = exports.get("integrity_manifest")
    if not isinstance(manifest, Mapping):
        return {"valid": False, "reason": "integrity manifest missing"}
    expected = manifest.get("manifest_sha256")
    stable = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    manifest_valid = isinstance(expected, str) and expected == _sha256_json(stable)
    names = {
        "audit-receipt.json": "receipt_json",
        "executive-report.html": "html_report",
        "executive-report.md": "markdown_report",
    }
    file_results = {}
    hashes = manifest.get("files_sha256", {})
    for filename, key in names.items():
        value = exports.get(key)
        file_results[filename] = isinstance(value, str) and hashes.get(filename) == _sha256_bytes(value.encode("utf-8"))
    receipt_valid = False
    receipt_text = exports.get("receipt_json")
    if isinstance(receipt_text, str):
        try:
            parsed_receipt = json.loads(receipt_text)
            receipt_valid = (
                isinstance(parsed_receipt, Mapping)
                and _receipt_is_valid(parsed_receipt)
                and parsed_receipt.get("receipt_sha256") == manifest.get("receipt_internal_sha256")
            )
        except (json.JSONDecodeError, TypeError, ValueError):
            receipt_valid = False
    return {
        "valid": manifest_valid and all(file_results.values()) and receipt_valid,
        "manifest_valid": manifest_valid, "files_valid": file_results,
        "receipt_internal_verified": receipt_valid,
    }
