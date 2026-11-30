"""M6.1 deterministic compiler front-end for ORCUS signed-INT4 dense networks.

This module produces a validated model package, four-tile packed weight groups,
per-sample golden outputs, and a deterministic register-command IR. It does not
claim to execute RTL; that is the M6.3 runtime milestone.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from collections.abc import Sequence

from orcus.memory_planner import analyze_package

INT4_MIN = -8
INT4_MAX = 7
TILE_COUNT = 4
LANES = 8
SCRATCHPAD_ROWS = 512

REGISTERS = {
    "CONTROL": 0x00,
    "TILE_MASK": 0x0C,
    "COMMAND_TAG": 0x10,
    "BASE_ADDR": 0x14,
    "K_LENGTH": 0x18,
    "MEM_ADDR": 0x1C,
    "MEM_SELECT": 0x20,
    "DATA": 0x24,
    "MEM_COMMIT": 0x28,
    "RESULT_STATUS": 0x2C,
    "RESULT_DATA": 0x30,
    "RESULT_META": 0x34,
    "RESULT_POP": 0x38,
}


@dataclass(frozen=True)
class DenseLayer:
    name: str
    weights: tuple[tuple[int, ...], ...]
    multiplier: int = 1
    shift: int = 0
    relu: bool = True


@dataclass(frozen=True)
class Network:
    name: str
    layers: tuple[DenseLayer, ...]


def _validate_int4(values: Sequence[int], label: str) -> tuple[int, ...]:
    result = tuple(values)
    if not result:
        raise ValueError(f"{label} must not be empty")
    if any(type(value) is not int or not INT4_MIN <= value <= INT4_MAX for value in result):
        raise ValueError(f"{label} must contain signed INT4 integers in [-8, 7]")
    return result


def pack_int4(values: Sequence[int]) -> int:
    """Pack up to eight signed INT4 lanes, lane zero in the least-significant nibble."""
    row = _validate_int4(values, "pack_int4 values")
    if len(row) > LANES:
        raise ValueError("pack_int4 accepts at most eight lanes")
    padded = row + (0,) * (LANES - len(row))
    word = 0
    for lane, value in enumerate(padded):
        word |= (value & 0xF) << (4 * lane)
    return word


def unpack_int4(word: int, lanes: int = LANES) -> tuple[int, ...]:
    if type(word) is not int or not 0 <= word <= 0xFFFFFFFF:
        raise ValueError("packed word must be an unsigned 32-bit integer")
    if type(lanes) is not int or not 1 <= lanes <= LANES:
        raise ValueError("lanes must be in [1, 8]")
    values = []
    for lane in range(lanes):
        nibble = (word >> (4 * lane)) & 0xF
        values.append(nibble - 16 if nibble & 0x8 else nibble)
    return tuple(values)


def requantize_int4(accumulator: int, multiplier: int, shift: int, relu: bool = True) -> int:
    product = accumulator * multiplier
    if shift:
        magnitude = abs(product)
        quotient, remainder = divmod(magnitude, 1 << shift)
        if remainder * 2 >= (1 << shift):
            quotient += 1
        scaled = -quotient if product < 0 else quotient
    else:
        scaled = product
    if relu:
        return min(INT4_MAX, max(0, scaled))
    return min(INT4_MAX, max(INT4_MIN, scaled))


def validate_network(network: Network) -> int:
    if not isinstance(network, Network):
        raise TypeError("network must be a Network")
    if not network.name.strip():
        raise ValueError("network name must not be empty")
    if not network.layers:
        raise ValueError("network must contain at least one dense layer")
    previous_width = None
    for index, layer in enumerate(network.layers):
        if not isinstance(layer, DenseLayer):
            raise TypeError(f"layers[{index}] must be a DenseLayer")
        if not layer.name.strip():
            raise ValueError(f"layers[{index}].name must not be empty")
        if not layer.weights:
            raise ValueError(f"layers[{index}].weights must contain output rows")
        rows = tuple(_validate_int4(row, f"layers[{index}].weights[{row_index}]")
                     for row_index, row in enumerate(layer.weights))
        width = len(rows[0])
        if any(len(row) != width for row in rows):
            raise ValueError(f"layers[{index}] weight rows must have equal input width")
        if previous_width is not None and width != previous_width:
            raise ValueError(
                f"layers[{index}] input width {width} does not match previous output width {previous_width}"
            )
        if type(layer.multiplier) is not int or layer.multiplier < 0:
            raise ValueError(f"layers[{index}].multiplier must be a nonnegative integer")
        if type(layer.shift) is not int or not 0 <= layer.shift <= 30:
            raise ValueError(f"layers[{index}].shift must be an integer in [0, 30]")
        if type(layer.relu) is not bool:
            raise ValueError(f"layers[{index}].relu must be boolean")
        k_rows = (width + LANES - 1) // LANES
        if k_rows > SCRATCHPAD_ROWS:
            raise ValueError(
                f"layers[{index}] input width {width} requires {k_rows} K rows; "
                f"hardware limit is {SCRATCHPAD_ROWS} rows ({SCRATCHPAD_ROWS * LANES} INT4 values)"
            )
        previous_width = len(rows)
    return len(network.layers[0].weights[0])


def run_golden(network: Network, inputs: Sequence[int]) -> dict:
    input_values = _validate_int4(inputs, "inputs")
    expected_width = validate_network(network)
    if len(input_values) != expected_width:
        raise ValueError(f"input width {len(input_values)} does not match network input width {expected_width}")
    current = input_values
    layer_results = []
    for layer_index, layer in enumerate(network.layers):
        raw = tuple(sum(w * x for w, x in zip(row, current)) for row in layer.weights)
        activations = tuple(requantize_int4(value, layer.multiplier, layer.shift, layer.relu) for value in raw)
        layer_results.append({
            "layer_index": layer_index,
            "layer_name": layer.name,
            "raw_accumulators": list(raw),
            "activations": list(activations),
        })
        current = activations
    return {"layers": layer_results, "final_outputs": list(current)}


def _word_chunks(values: Sequence[int]) -> list[int]:
    return [pack_int4(values[offset:offset + LANES]) for offset in range(0, len(values), LANES)]


def compile_network(network: Network, samples: Sequence[Sequence[int]], source_commit: str = "") -> dict:
    """Compile a network and a batch into deterministic packed images and command IR."""
    input_width = validate_network(network)
    if not samples:
        raise ValueError("at least one input sample is required")
    if len(samples) > 65535:
        raise ValueError("batch exceeds the 16-bit command-tag space")
    normalized_samples = [_validate_int4(sample, f"samples[{i}]") for i, sample in enumerate(samples)]
    if any(len(sample) != input_width for sample in normalized_samples):
        raise ValueError(f"every sample must contain exactly {input_width} input values")

    golden = [run_golden(network, sample) for sample in normalized_samples]
    weight_groups = []
    for layer_index, layer in enumerate(network.layers):
        k_rows = (len(layer.weights[0]) + LANES - 1) // LANES
        for group_index, first_output in enumerate(range(0, len(layer.weights), TILE_COUNT)):
            tiles = []
            for tile_id in range(TILE_COUNT):
                output_index = first_output + tile_id
                words = _word_chunks(layer.weights[output_index]) if output_index < len(layer.weights) else []
                tiles.append({"tile_id": tile_id, "output_index": output_index if words else None, "words": words})
            weight_groups.append({
                "layer_index": layer_index,
                "group_index": group_index,
                "active_tile_mask": (1 << min(TILE_COUNT, len(layer.weights) - first_output)) - 1,
                "k_length": k_rows,
                "tiles": tiles,
            })

    schedule = []
    next_tag = 1
    for layer_index, layer in enumerate(network.layers):
        current_width = len(layer.weights[0])
        k_rows = (current_width + LANES - 1) // LANES
        for group_index, first_output in enumerate(range(0, len(layer.weights), TILE_COUNT)):
            active_count = min(TILE_COUNT, len(layer.weights) - first_output)
            active_mask = (1 << active_count) - 1
            for tile_id in range(TILE_COUNT):
                output_index = first_output + tile_id
                if output_index >= len(layer.weights):
                    continue
                for row, word in enumerate(_word_chunks(layer.weights[output_index])):
                    schedule.append({
                        "op": "LOAD_A",
                        "layer": layer_index,
                        "group": group_index,
                        "tile_mask": 1 << tile_id,
                        "tile": tile_id,
                        "memory": "A",
                        "row": row,
                        "word": word,
                    })
            for sample_index in range(len(normalized_samples)):
                if next_tag > 65535:
                    raise ValueError("compiled schedule exceeds the 16-bit command-tag space")
                tag = next_tag
                next_tag += 1
                # Hidden activations are host-produced from the preceding layer's golden result.
                activation = normalized_samples[sample_index] if layer_index == 0 else tuple(
                    golden[sample_index]["layers"][layer_index - 1]["activations"]
                )
                for row, word in enumerate(_word_chunks(activation)):
                    schedule.append({
                        "op": "BROADCAST_B",
                        "layer": layer_index,
                        "group": group_index,
                        "sample": sample_index,
                        "tile_mask": 0xF,
                        "memory": "B",
                        "row": row,
                        "word": word,
                    })
                schedule.append({
                    "op": "DISPATCH",
                    "layer": layer_index,
                    "group": group_index,
                    "sample": sample_index,
                    "tile_mask": active_mask,
                    "command_tag": tag,
                    "base_addr": 0,
                    "k_length": k_rows,
                    "expected_output_indices": list(range(first_output, first_output + active_count)),
                })
                schedule.append({
                    "op": "COLLECT",
                    "layer": layer_index,
                    "group": group_index,
                    "sample": sample_index,
                    "command_tag": tag,
                    "expected_raw_accumulators": golden[sample_index]["layers"][layer_index]["raw_accumulators"][first_output:first_output + active_count],
                })
                schedule.append({
                    "op": "HOST_REQUANTIZE",
                    "layer": layer_index,
                    "group": group_index,
                    "sample": sample_index,
                    "multiplier": layer.multiplier,
                    "shift": layer.shift,
                    "relu": layer.relu,
                })

    model_record = {
        "name": network.name,
        "layers": [
            {
                "name": layer.name,
                "input_width": len(layer.weights[0]),
                "output_width": len(layer.weights),
                "multiplier": layer.multiplier,
                "shift": layer.shift,
                "relu": layer.relu,
                "weights": [list(row) for row in layer.weights],
            }
            for layer in network.layers
        ],
    }
    canonical_model = json.dumps(model_record, sort_keys=True, separators=(",", ":"))
    package = {
        "schema": "orcus-m6-compiler-package-v1",
        "source_commit": source_commit,
        "model": model_record,
        "input_samples": [list(sample) for sample in normalized_samples],
        "golden": golden,
        "weight_groups": weight_groups,
        "schedule": schedule,
        "metrics": {
            "sample_count": len(normalized_samples),
            "layer_count": len(network.layers),
            "weight_group_count": len(weight_groups),
            "schedule_operation_count": len(schedule),
            "a_weight_load_words": sum(len(tile["words"]) for group in weight_groups for tile in group["tiles"]),
            "b_activation_broadcast_words": sum(1 for item in schedule if item["op"] == "BROADCAST_B"),
            "dispatch_count": sum(1 for item in schedule if item["op"] == "DISPATCH"),
            "input_width": input_width,
            "max_k_rows": max((len(layer.weights[0]) + LANES - 1) // LANES for layer in network.layers),
        },
        "model_sha256": hashlib.sha256(canonical_model.encode("utf-8")).hexdigest(),
    }
    package["memory_plan"] = analyze_package(package)
    package["metrics"].update({
        "host_write_transactions": package["memory_plan"]["host_write_transactions"],
        "result_pops": package["memory_plan"]["result_pops"],
        "tile_slot_utilization": package["memory_plan"]["tile_slot_utilization"],
        "max_scratchpad_row_utilization": package["memory_plan"]["max_scratchpad_row_utilization"],
    })
    return package


def write_package(package: dict, output_dir: str | Path) -> dict:
    """Write deterministic JSON artifacts and return a SHA-256 manifest."""
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    files = {
        "model.json": package["model"],
        "inputs.json": package["input_samples"],
        "golden.json": package["golden"],
        "weight_groups.json": package["weight_groups"],
        "schedule.json": package["schedule"],
        "metrics.json": package["metrics"],
        "memory_plan.json": package["memory_plan"],
    }
    hashes = {}
    for filename, value in files.items():
        payload = json.dumps(value, indent=2, sort_keys=True) + "\n"
        (root / filename).write_text(payload, encoding="utf-8")
        hashes[filename] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    manifest = {
        "schema": package["schema"],
        "source_commit": package.get("source_commit", ""),
        "model_sha256": package["model_sha256"],
        "files": hashes,
        "metrics": package["metrics"],
        "memory_plan": package["memory_plan"],
    }
    manifest_payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (root / "manifest.json").write_text(manifest_payload, encoding="utf-8")
    manifest["manifest_sha256"] = hashlib.sha256(manifest_payload.encode("utf-8")).hexdigest()
    return manifest


def compile_attention_block(block, tokens, source_commit: str = "") -> dict:
    """Compile an M7 quantized self-attention block using the ORCUS attention compiler."""
    from orcus.attention_kernel import compile_attention_block as compile_attention
    return compile_attention(block, tokens, source_commit=source_commit)

def compile_transformer_block(block, tokens, source_commit: str = "") -> dict:
    """Compile an M8 tiled multi-head quantized Transformer block."""
    from orcus.transformer_block import compile_transformer_block as compile_block
    return compile_block(block, tokens, source_commit=source_commit)

