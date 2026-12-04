# ORCUS v2 M11.0 — Contract Freeze Register

**Status:** IN PROGRESS — requirements enumerated; exact binary/numeric contract not yet frozen.
**Parent specification:** docs/ORCUS_V2_ARCHITECTURE_SPEC.md (M10.6).

| Contract | Required decision | Current state |
|---|---|---|
| Activation flit | field widths, bit positions, reserved bits, versioning | OPEN |
| DMA descriptor | opcode/version, addresses, shapes, strides, tags, dependencies, length | OPEN |
| INT4 | nibble order, signed encoding, odd-element padding | OPEN |
| Accumulator | product width, accumulator width, overflow/saturation | OPEN |
| Memory map | four-bank address mapping, region bases, alignment, bounds | OPEN |
| SRAM behavior | read latency, read-during-write, arbitration fairness | OPEN |
| Softmax | exp approximation, intermediate widths, rounding, saturation | OPEN |
| RMSNorm | square/reduction widths, reciprocal/scale, rounding, saturation | OPEN |
| Epoch/reset | width, wrap behavior, stale request rejection | OPEN |

Acceptance: each decision must have a normative definition, reference-model tests,
and at least one boundary/negative test before RTL uses it. Do not describe the
contract as frozen until all rows are CLOSED and reviewed.
