"""Bounded parser for LAS 2.0 and LAS 3.0 ASCII log datasets.

This module reads local files only. It does not connect to WITSML stores,
field devices, or control systems. Non-log LAS 3.0 datasets are ignored.
"""
from __future__ import annotations

import math
import re
from typing import Any

_CURVE_ALIASES = {
    "hookload": {"hookload", "hookloadkn", "hkld", "hkldkn"},
    "weight_on_bit": {"weightonbit", "weightonbitkn", "wob", "wobkn"},
    "rotary_rpm": {"rotaryrpm", "rpm", "rotaryspeed", "rotorrpm"},
    "standpipe_pressure": {"standpipepressure", "spp", "sppa", "standpipepress"},
    "torque": {"torque", "torq", "torqueknm", "surfacetorque"},
    "rate_of_penetration": {"rateofpenetration", "rop", "ropmh", "penetrationrate"},
    "grid_price_usd_per_mwh": {"gridpriceusdpermwh", "lmp"},
    "grid_load_mw": {"gridloadmw", "loadmw"},
    "site_power_demand_kw": {"sitepowerdemandkw", "demandkw"},
    "site_power_available_kw": {"sitepoweravailablekw", "availablekw"},
    "backup_power_available_kw": {"backuppoweravailablekw", "backupkw"},
    "grid_available": {"gridavailable", "gridup"},
    "packet_sequence": {"packetsequence", "sequencenumber", "sequence", "seqno"},
}
_LOOKUP = {alias: channel for channel, aliases in _CURVE_ALIASES.items() for alias in aliases}
_EXPECTED_UNITS = {
    "hookload": {"kn"},
    "weight_on_bit": {"kn"},
    "rotary_rpm": {"rpm"},
    "standpipe_pressure": {"mpa"},
    "torque": {"knm", "kn.m"},
    "rate_of_penetration": {"m/h", "mhr", "m/hr"},
}
_NULL_DEFAULT = -999.25


def _canonical(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.strip().lower())


def _section_key(line: str) -> tuple[str, str | None] | None:
    if not line.lstrip().startswith("~"):
        return None
    title = line.lstrip()[1:].strip().split()[0] if line.lstrip()[1:].strip() else ""
    match = re.fullmatch(r"([A-Za-z][A-Za-z0-9_]*)(?:\[(\d+)\])?", title)
    if not match:
        return None
    token, index = match.group(1).lower(), match.group(2)
    aliases = {
        "v": "version", "vers": "version", "version": "version",
        "w": "well", "well": "well",
        "c": "curve", "curve": "curve",
        "a": "ascii", "ascii": "ascii",
        "log_definition": "log_definition", "log_data": "log_data",
    }
    return aliases.get(token, token), index


def _split_sections(text: str) -> dict[tuple[str, str | None], list[str]]:
    sections: dict[tuple[str, str | None], list[str]] = {}
    active: tuple[str, str | None] | None = None
    for raw_line in text.splitlines():
        key = _section_key(raw_line)
        if key is not None:
            active = key
            sections.setdefault(active, [])
            continue
        if active is not None:
            sections[active].append(raw_line)
    return sections


def _header_entry(line: str) -> tuple[str, str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    content = stripped.split(":", 1)[0].strip()
    parts = content.split()
    if not parts:
        return None
    token = parts[0]
    if "." in token:
        mnemonic, unit = token.split(".", 1)
    else:
        mnemonic, unit = token, ""
    value = " ".join(parts[1:]) if len(parts) > 1 else ""
    return mnemonic.strip().upper(), unit.strip(), value.strip()


def _entries(lines: list[str]) -> dict[str, tuple[str, str]]:
    result: dict[str, tuple[str, str]] = {}
    for line in lines:
        item = _header_entry(line)
        if item is not None:
            mnemonic, unit, value = item
            result[mnemonic] = (unit, value)
    return result


def _numeric_token(token: str, null_value: float, *, line_number: int) -> float | None:
    try:
        value = float(token)
    except ValueError as exc:
        raise ValueError(f"LAS data line {line_number} contains non-numeric token {token!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"LAS data line {line_number} contains non-finite numeric data")
    if math.isclose(value, null_value, rel_tol=0.0, abs_tol=1e-12):
        return None
    return value


def _data_rows(lines: list[str], column_count: int, wrap: bool,
               null_value: float, *, delimiter: str = "SPACE") -> list[list[float | None]]:
    separators = {"SPACE": None, "COMMA": ",", "TAB": "\\t"}
    if delimiter not in separators:
        raise ValueError(f"unsupported LAS data delimiter: {delimiter!r}")
    separator = separators[delimiter]
    tokens_by_line: list[tuple[int, list[str]]] = []
    for line_number, raw in enumerate(lines, start=1):
        stripped = raw.split("#", 1)[0].strip()
        if not stripped:
            continue
        if separator is None:
            tokens = stripped.split()
        else:
            import csv
            tokens = [item.strip() for item in next(csv.reader([stripped], delimiter=separator))]
        tokens_by_line.append((line_number, tokens))
    rows: list[list[float | None]] = []
    if wrap:
        flat = [(line_number, token) for line_number, tokens in tokens_by_line for token in tokens]
        if len(flat) % column_count:
            raise ValueError(
                f"LAS wrapped data has {len(flat)} values; not divisible by {column_count} curves"
            )
        for offset in range(0, len(flat), column_count):
            chunk = flat[offset:offset + column_count]
            rows.append([
                _numeric_token(token, null_value, line_number=line_number)
                for line_number, token in chunk
            ])
    else:
        for line_number, tokens in tokens_by_line:
            if len(tokens) != column_count:
                raise ValueError(
                    f"LAS data line {line_number} has {len(tokens)} values; expected {column_count}"
                )
            rows.append([
                _numeric_token(token, null_value, line_number=line_number)
                for token in tokens
            ])
    return rows


def _parse_log_data(curves: list[str], curve_units: list[str], data_lines: list[str],
                    *, wrap: bool, null_value: float, delimiter: str = "SPACE") -> tuple[list[dict[str, Any]], dict[str, str], str, str]:
    if not curves:
        raise ValueError("LAS log data requires a non-empty Curve/Log_Definition section")
    rows = _data_rows(data_lines, len(curves), wrap, null_value, delimiter=delimiter)
    mapped: dict[int, str] = {}
    units: dict[str, str] = {}
    for index, mnemonic in enumerate(curves):
        channel = _LOOKUP.get(_canonical(mnemonic))
        if channel:
            if channel in mapped.values():
                raise ValueError(f"LAS contains duplicate curves mapped to {channel}")
            mapped[index] = channel
            units[channel] = curve_units[index]
    index_mnemonic = curves[0]
    if not any(channel in mapped.values() for channel in (
        "hookload", "weight_on_bit", "rotary_rpm", "standpipe_pressure",
        "torque", "rate_of_penetration",
    )):
        raise ValueError("LAS log dataset contains none of the supported drilling telemetry curves")
    result: list[dict[str, Any]] = []
    for values in rows:
        row: dict[str, Any] = {
            "timestamp": "",
            "index_value": values[0] if values else None,
            "hookload": None, "weight_on_bit": None, "rotary_rpm": None,
            "standpipe_pressure": None, "torque": None, "rate_of_penetration": None,
            "grid_price_usd_per_mwh": None, "grid_load_mw": None,
            "site_power_demand_kw": None, "site_power_available_kw": None,
            "backup_power_available_kw": None, "grid_available": None,
            "packet_sequence": None,
        }
        for column_index, channel in mapped.items():
            row[channel] = values[column_index]
        result.append(row)
    return result, units, index_mnemonic, curve_units[0] if curve_units else ""


def parse_las_bytes(raw: bytes) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse one supported LAS 2.0/3.0 log dataset into canonical records."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("LAS input must be UTF-8 text") from exc
    sections = _split_sections(text)
    version_sections = [lines for (name, _), lines in sections.items() if name == "version"]
    well_sections = [lines for (name, _), lines in sections.items() if name == "well"]
    if not version_sections or not well_sections:
        raise ValueError("LAS requires Version and Well sections")
    version_entries = _entries(version_sections[0])
    version_text = version_entries.get("VERS", version_entries.get("VERSION", ("", "")))[1]
    if not version_text:
        raise ValueError("LAS Version section must declare VERS")
    try:
        major = int(float(version_text))
    except ValueError as exc:
        raise ValueError(f"Unsupported LAS version value: {version_text!r}") from exc
    if major not in {2, 3}:
        raise ValueError(f"Only LAS 2.0 and LAS 3.0 are supported; received {version_text}")
    version = f"{major}.0"

    well_entries = _entries(well_sections[0])
    well_metadata = {
        key.lower(): value
        for key, (_, value) in well_entries.items()
        if key in {"WELL", "UWI", "API", "FLD", "LOC", "COMP", "DATE"}
    }
    null_text = well_entries.get("NULL", ("", str(_NULL_DEFAULT)))[1]
    try:
        null_value = float(null_text)
    except ValueError as exc:
        raise ValueError(f"LAS NULL value is not numeric: {null_text!r}") from exc
    version_wrap = version_entries.get("WRAP", ("", "NO"))[1].upper() == "YES"
    delimiter_entry = well_entries.get("DLM", ("", "SPACE"))
    delimiter_token = _canonical(delimiter_entry[0] or delimiter_entry[1] or "SPACE")
    delimiter_aliases = {
        "space": "SPACE", "blank": "SPACE", "comma": "COMMA", "tab": "TAB",
    }
    data_delimiter = delimiter_aliases.get(delimiter_token)
    if data_delimiter is None:
        raise ValueError("LAS DLM must be SPACE, COMMA, or TAB")
    if major == 2 and data_delimiter != "SPACE":
        raise ValueError("LAS 2.0 data delimiter must be SPACE")
    if major == 3 and version_wrap:
        raise ValueError("LAS 3.0 wrapped log data is not supported by this reader")

    curve_sections = {
        index: lines for (name, index), lines in sections.items()
        if name in {"curve", "log_definition"}
    }
    data_sections = [
        (name, index, lines) for (name, index), lines in sections.items()
        if name in {"ascii", "log_data"}
    ]
    if not data_sections:
        raise ValueError("LAS requires an ASCII or Log_Data section")
    parsed: list[dict[str, Any]] | None = None
    selected_units: dict[str, str] = {}
    selected_index = ""
    selected_index_unit = ""
    selected_section = ""
    for data_name, data_index, data_lines in data_sections:
        curve_lines = curve_sections.get(data_index)
        if curve_lines is None:
            curve_lines = curve_sections.get(None)
        if curve_lines is None and data_name == "ascii":
            curve_lines = curve_sections.get(None)
        if curve_lines is None:
            continue
        curve_entries: list[tuple[str, str]] = []
        for line in curve_lines:
            item = _header_entry(line)
            if item is not None:
                curve_entries.append((item[0], item[1]))
        if not curve_entries:
            continue
        curves = [item[0] for item in curve_entries]
        units = [item[1] for item in curve_entries]
        try:
            parsed, selected_units, selected_index, selected_index_unit = _parse_log_data(
                curves, units, data_lines, wrap=version_wrap, null_value=null_value,
                delimiter=data_delimiter,
            )
        except ValueError:
            if data_name == "log_data":
                raise
            raise
        if parsed:
            selected_section = data_name if data_index is None else f"{data_name}[{data_index}]"
            break
    if not parsed:
        raise ValueError("No supported LAS drilling log dataset was found")

    canonical_unit_warnings = []
    for channel, expected in _EXPECTED_UNITS.items():
        if channel not in selected_units:
            continue
        unit = _canonical(selected_units[channel])
        if unit not in {_canonical(item) for item in expected}:
            canonical_unit_warnings.append({
                "channel": channel, "source_unit": selected_units[channel],
                "expected_canonical_units": sorted(expected),
            })

    metadata = {
        "format": "LAS",
        "version": version,
        "well": well_metadata.get("well"),
        "uwi": well_metadata.get("uwi") or well_metadata.get("api"),
        "field": well_metadata.get("fld"),
        "index_curve": selected_index,
        "index_unit": selected_index_unit,
        "data_section": selected_section,
        "data_delimiter": data_delimiter,
        "curve_units": dict(sorted(selected_units.items())),
        "timestamp_basis": "wall_clock" if any(row["timestamp"] for row in parsed) else "index_only",
        "unit_warnings": canonical_unit_warnings,
        "limitations": [
            "one drilling log dataset is selected from the LAS file",
            "non-log LAS 3.0 datasets are ignored",
            "no unit conversion is performed",
            "depth/time index values are not treated as wall-clock timestamps",
        ],
    }
    return parsed, metadata
