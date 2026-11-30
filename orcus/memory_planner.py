"""M6.2 validation and accounting for the four-tile memory/command plan."""
from __future__ import annotations

from math import ceil

TILES = 4
LANES = 8
SCRATCHPAD_ROWS = 512
WRITES_PER_MEMORY_WORD = 5
WRITES_PER_DISPATCH = 5
WRITES_PER_RESULT_POP = 1


def analyze_package(package: dict) -> dict:
    """Validate every generated schedule record and derive explicit capacity/traffic metrics."""
    model = package.get("model")
    samples = package.get("input_samples")
    groups = package.get("weight_groups")
    schedule = package.get("schedule")
    if not isinstance(model, dict) or not isinstance(samples, list) or not isinstance(groups, list) or not isinstance(schedule, list):
        raise ValueError("compiled package is missing model, samples, weight groups, or schedule")
    layers = model.get("layers")
    if not isinstance(layers, list) or not layers or not samples:
        raise ValueError("compiled package must contain layers and at least one sample")
    group_map = {(item["layer_index"], item["group_index"]): item for item in groups}
    if len(group_map) != len(groups):
        raise ValueError("duplicate layer/group weight allocation")
    cursor = 0
    tags = set()
    a_words = b_words = dispatches = result_pops = 0
    per_layer = []
    max_k_rows = 0

    def take(expected_op: str) -> dict:
        nonlocal cursor
        if cursor >= len(schedule):
            raise ValueError(f"schedule ended before expected {expected_op}")
        item = schedule[cursor]
        cursor += 1
        if item.get("op") != expected_op:
            raise ValueError(f"schedule[{cursor - 1}] expected {expected_op}, got {item.get('op')}")
        return item

    for layer_index, layer in enumerate(layers):
        weights = layer.get("weights")
        if not isinstance(weights, list) or not weights:
            raise ValueError(f"layer {layer_index} has no output weight rows")
        input_width = len(weights[0])
        if input_width < 1 or any(len(row) != input_width for row in weights):
            raise ValueError(f"layer {layer_index} has inconsistent weight row widths")
        k_rows = ceil(input_width / LANES)
        if k_rows > SCRATCHPAD_ROWS:
            raise ValueError(f"layer {layer_index} requires {k_rows} K rows, limit is {SCRATCHPAD_ROWS}")
        max_k_rows = max(max_k_rows, k_rows)
        layer_dispatches = layer_results = layer_a_words = layer_b_words = 0
        for group_index, first_output in enumerate(range(0, len(weights), TILES)):
            key = (layer_index, group_index)
            if key not in group_map:
                raise ValueError(f"missing weight allocation for layer/group {key}")
            group = group_map[key]
            active_count = min(TILES, len(weights) - first_output)
            active_mask = (1 << active_count) - 1
            if group.get("active_tile_mask") != active_mask or group.get("k_length") != k_rows:
                raise ValueError(f"layer/group {key} has incorrect tile mask or K length")
            tile_records = group.get("tiles", [])
            if len(tile_records) != TILES:
                raise ValueError(f"layer/group {key} must describe all four tile slots")
            for tile in range(TILES):
                tile_record = tile_records[tile]
                expected_output = first_output + tile if tile < active_count else None
                if tile_record.get("tile_id") != tile or tile_record.get("output_index") != expected_output:
                    raise ValueError(f"layer/group {key} tile {tile} output mapping is invalid")
                words = tile_record.get("words", [])
                if len(words) != (k_rows if tile < active_count else 0):
                    raise ValueError(f"layer/group {key} tile {tile} A row count is invalid")
                for row, word in enumerate(words):
                    item = take("LOAD_A")
                    if (item.get("layer"), item.get("group"), item.get("tile"), item.get("row"), item.get("word")) != (
                        layer_index, group_index, tile, row, word
                    ):
                        raise ValueError(f"layer/group {key} tile {tile} A write row {row} does not match allocation")
                    if item.get("tile_mask") != (1 << tile) or item.get("memory") != "A":
                        raise ValueError("A-memory writes must use one-hot tile masks")
                    a_words += 1
                    layer_a_words += 1

            for sample_index in range(len(samples)):
                for row in range(k_rows):
                    item = take("BROADCAST_B")
                    if (
                        item.get("layer"), item.get("group"), item.get("sample"),
                        item.get("tile_mask"), item.get("memory"), item.get("row")
                    ) != (layer_index, group_index, sample_index, 0xF, "B", row):
                        raise ValueError(f"layer/group {key} sample {sample_index} B broadcast row {row} is invalid")
                    b_words += 1
                    layer_b_words += 1
                dispatch = take("DISPATCH")
                tag = dispatch.get("command_tag")
                if type(tag) is not int or not 1 <= tag <= 65535 or tag in tags:
                    raise ValueError("dispatch tags must be unique integers in [1, 65535]")
                tags.add(tag)
                if (
                    dispatch.get("layer"), dispatch.get("group"), dispatch.get("sample"),
                    dispatch.get("tile_mask"), dispatch.get("base_addr"), dispatch.get("k_length")
                ) != (layer_index, group_index, sample_index, active_mask, 0, k_rows):
                    raise ValueError(f"layer/group {key} dispatch metadata is invalid")
                collect = take("COLLECT")
                expected_outputs = list(range(first_output, first_output + active_count))
                if (
                    collect.get("layer"), collect.get("group"), collect.get("sample"),
                    collect.get("command_tag"), len(collect.get("expected_raw_accumulators", []))
                ) != (layer_index, group_index, sample_index, tag, active_count):
                    raise ValueError(f"layer/group {key} result collection is invalid")
                host = take("HOST_REQUANTIZE")
                if (
                    host.get("layer"), host.get("group"), host.get("sample"),
                    host.get("multiplier"), host.get("shift"), host.get("relu")
                ) != (
                    layer_index, group_index, sample_index,
                    layer["multiplier"], layer["shift"], layer["relu"]
                ):
                    raise ValueError(f"layer/group {key} host requantization contract is invalid")
                dispatches += 1
                result_pops += active_count
                layer_dispatches += 1
                layer_results += active_count
        per_layer.append({
            "layer_index": layer_index,
            "layer_name": layer["name"],
            "input_width": input_width,
            "output_width": len(weights),
            "k_rows": k_rows,
            "a_weight_words": layer_a_words,
            "b_activation_words": layer_b_words,
            "dispatches": layer_dispatches,
            "result_pops": layer_results,
        })

    if cursor != len(schedule):
        raise ValueError(f"schedule contains {len(schedule) - cursor} unexpected trailing operations")
    host_writes = (
        (a_words + b_words) * WRITES_PER_MEMORY_WORD
        + dispatches * WRITES_PER_DISPATCH
        + result_pops * WRITES_PER_RESULT_POP
    )
    return {
        "tile_count": TILES,
        "lanes_per_tile": LANES,
        "scratchpad_rows_per_memory": SCRATCHPAD_ROWS,
        "max_k_rows": max_k_rows,
        "max_scratchpad_row_utilization": max_k_rows / SCRATCHPAD_ROWS,
        "a_weight_words": a_words,
        "b_activation_broadcast_words": b_words,
        "dispatches": dispatches,
        "result_pops": result_pops,
        "host_write_transactions": host_writes,
        "tile_slot_utilization": result_pops / (dispatches * TILES) if dispatches else 0.0,
        "per_layer": per_layer,
        "schedule_valid": True,
    }
