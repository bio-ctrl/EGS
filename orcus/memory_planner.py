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


def analyze_attention_package(package: dict) -> dict:
    """Validate the M7 stage schedule and derive A/B traffic and reuse accounting."""
    attention = package.get("attention")
    tokens = package.get("input_tokens")
    schedule = package.get("schedule")
    if not isinstance(attention, dict) or not isinstance(tokens, list) or not isinstance(schedule, list):
        raise ValueError("attention package is missing attention metadata, tokens, or schedule")
    sequence = len(tokens)
    width = len(attention.get("q_weights", []))
    if not 1 <= sequence <= 8 or not 1 <= width <= TILES:
        raise ValueError("M7 attention profile exceeds sequence/model-width capacity")
    if any(len(row) != width for row in tokens):
        raise ValueError("M7 input token width mismatch")
    allowed_pairs = sum(1 for q in range(sequence) for k in range(sequence)
                        if not attention.get("causal") or k <= q)
    a_words = b_words = dispatches = result_pops = 0
    stage_a = {}
    tags = set()
    pending = None
    for index, item in enumerate(schedule):
        op = item.get("op")
        stage = item.get("stage")
        if stage not in {"projection_q", "projection_k", "projection_v", "score", "context"}:
            raise ValueError(f"schedule[{index}] has unsupported attention stage")
        if op == "LOAD_A":
            tile, row, word = item.get("tile"), item.get("row"), item.get("word")
            if type(tile) is not int or not 0 <= tile < TILES or row != 0:
                raise ValueError(f"schedule[{index}] invalid A tile/row")
            if type(word) is not int or not 0 <= word <= 0xFFFFFFFF:
                raise ValueError(f"schedule[{index}] invalid packed A word")
            if item.get("tile_mask") != 1 << tile or item.get("memory") != "A":
                raise ValueError(f"schedule[{index}] A load must target exactly one tile")
            a_words += 1
            stage_a[stage] = stage_a.get(stage, 0) + 1
        elif op == "BROADCAST_B":
            word = item.get("word")
            if item.get("memory") != "B" or item.get("tile_mask") != 0xF or item.get("row") != 0:
                raise ValueError(f"schedule[{index}] B write must broadcast row zero to all tiles")
            if type(word) is not int or not 0 <= word <= 0xFFFFFFFF:
                raise ValueError(f"schedule[{index}] invalid packed B word")
            b_words += 1
        elif op == "DISPATCH":
            tag, mask = item.get("command_tag"), item.get("tile_mask")
            if type(tag) is not int or not 1 <= tag <= 65535 or tag in tags:
                raise ValueError("attention dispatch tags must be unique 16-bit nonzero integers")
            if type(mask) is not int or not 1 <= mask <= 0xF:
                raise ValueError("attention dispatch requires a nonempty four-bit tile mask")
            if item.get("base_addr") != 0 or item.get("k_length") != 1:
                raise ValueError("M7 profile uses base address zero and exactly one K row")
            tags.add(tag)
            pending = (tag, mask, stage)
            dispatches += 1
        elif op == "COLLECT":
            if pending is None:
                raise ValueError(f"schedule[{index}] collection has no preceding dispatch")
            tag, mask, dispatch_stage = pending
            expected_tiles = list(range(mask.bit_count()))
            if (item.get("command_tag"), item.get("stage"), item.get("expected_tiles")) != (
                tag, dispatch_stage, expected_tiles
            ):
                raise ValueError(f"schedule[{index}] result collection does not match dispatch")
            if len(item.get("expected_raw_accumulators", [])) != len(expected_tiles):
                raise ValueError(f"schedule[{index}] expected result count mismatch")
            result_pops += len(expected_tiles)
            pending = None
        else:
            raise ValueError(f"schedule[{index}] unsupported attention operation {op!r}")
    if pending is not None:
        raise ValueError("attention schedule ends with an uncollected dispatch")

    expected_a = 4 * width + sequence
    expected_b = 3 * sequence + allowed_pairs + sequence
    expected_dispatches = 3 * sequence + allowed_pairs + sequence
    expected_results = 3 * sequence * width + allowed_pairs + sequence * width
    if a_words != expected_a or b_words != expected_b:
        raise ValueError("attention schedule memory traffic does not match the stage contract")
    if dispatches != expected_dispatches or result_pops != expected_results:
        raise ValueError("attention schedule dispatch/result totals do not match the stage contract")
    naive_a = 3 * width * sequence + sequence * sequence + width * sequence
    host_writes = (a_words + b_words) * WRITES_PER_MEMORY_WORD + dispatches * WRITES_PER_DISPATCH + result_pops
    naive_host_writes = host_writes + (naive_a - a_words) * WRITES_PER_MEMORY_WORD
    return {
        "tile_count": TILES,
        "lanes_per_tile": LANES,
        "scratchpad_rows_per_memory": SCRATCHPAD_ROWS,
        "sequence_length": sequence,
        "model_width": width,
        "max_a_rows_used": 1,
        "max_b_rows_used": 1,
        "max_scratchpad_row_utilization": 1 / SCRATCHPAD_ROWS,
        "a_weight_words": a_words,
        "b_activation_words": b_words,
        "dispatches": dispatches,
        "result_pops": result_pops,
        "host_write_transactions": host_writes,
        "naive_a_weight_words": naive_a,
        "naive_host_write_transactions": naive_host_writes,
        "host_write_transactions_saved": naive_host_writes - host_writes,
        "projection_weight_words": stage_a.get("projection_q", 0)
            + stage_a.get("projection_k", 0) + stage_a.get("projection_v", 0),
        "score_query_words": stage_a.get("score", 0),
        "context_value_words": stage_a.get("context", 0),
        "weight_stationary_reuse": True,
        "schedule_valid": True,
    }

def analyze_transformer_package(package: dict) -> dict:
    """Validate all M8 M6 subpackages and derive tiled host-managed KV-cache metrics."""
    from math import ceil
    config, tokens, subs = package.get("config"), package.get("input_tokens"), package.get("subpackages")
    if not isinstance(config, dict) or not isinstance(tokens, list) or not isinstance(subs, dict):
        raise ValueError("M8 package requires config, input_tokens, and subpackages")
    seq, width = len(tokens), len(config.get("q_weights", []))
    heads, hidden = config.get("num_heads"), len(config.get("ffn1_weights", []))
    if not 1 <= width <= 256 or not 1 <= seq <= 256 or not 1 <= hidden <= 256:
        raise ValueError("M8 dimensions must be in [1,256]")
    if type(heads) is not int or heads < 1 or width % heads:
        raise ValueError("M8 head count must divide d_model")
    if any(len(row) != width for row in tokens):
        raise ValueError("M8 token width mismatch")
    required = {"projection_q", "projection_k", "projection_v", "ffn"}
    required.update(f"score_head_{h}" for h in range(heads))
    required.update(f"context_head_{h}" for h in range(heads))
    if set(subs) != required:
        raise ValueError("M8 subpackage set does not match QKV, heads and FFN")
    for name, sub in subs.items():
        if sub.get("memory_plan", {}).get("schedule_valid") is not True:
            raise ValueError(f"M8 subpackage {name} has no valid M6 schedule")
    hd = width // heads
    plans = {name: sub["memory_plan"] for name, sub in subs.items()}
    totals = {key: sum(p.get(key, 0) for p in plans.values()) for key in
              ("host_write_transactions", "dispatches", "result_pops", "a_weight_words", "b_activation_broadcast_words")}
    return {
        "schedule_valid": True, "tile_count": 4, "lanes_per_tile": 8, "scratchpad_rows": 512,
        "sequence_length": seq, "d_model": width, "num_heads": heads, "head_dim": hd,
        "ffn_hidden": hidden, "feature_output_groups": ceil(width / 4),
        "input_k_rows": ceil(width / 8),
        "kv_cache": {
            "placement": "host-managed reference cache",
            "layout": "head-major / token-page / 8-feature-word tiles",
            "tile_count": 2 * heads * ceil(hd / 8) * ceil(seq / 512),
            "sequence_pages": ceil(seq / 512),
            "append_elements": 2 * seq * width,
            "read_elements": sum(2 * width * (i + 1 if config.get("causal") else seq) for i in range(seq)),
        },
        "subpackages": plans, "totals": totals,
    }

