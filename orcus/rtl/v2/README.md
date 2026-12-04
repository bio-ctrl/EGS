# ORCUS v2 RTL — Candidate E-8KiB (M11 scaffold)

This directory is the planned RTL boundary for M11. No subsystem RTL is
implemented by this scaffold commit.

Planned modules:
- orcus_v2_sram_kv.sv — four logical banks, bounded deterministic arbitration,
  explicit read/write collision contract, KV append/prefix-read.
- orcus_v2_activation_ring.sv — ready/valid ring with bounded elastic buffers.
- orcus_v2_vector.sv — integer Softmax/RMSNorm with bit-exact Python golden.
- orcus_v2_microsequencer.sv — bounded descriptor queues and autonomous issue.
- orcus_v2_top.sv — integration and explicit host boundary.

M11.0 freeze blockers from the current M10.6 spec:
1. Exact binary widths/bit positions for activation flits and DMA descriptors.
2. Canonical INT4 nibble order, sign extension, accumulator widths and overflow.
3. Exact 4-bank byte/word address map and bank interleave/region allocation.
4. SRAM read-during-write semantics and arbitration priority/aging policy.
5. Integer Softmax/RMSNorm intermediate widths, approximation, rounding,
   saturation and exceptional-value behavior.

Do not implement guessed contracts. Resolve each item in a versioned interface
document and Python tests first. The 8,192-byte total and 6,208-byte seq=256
working-set figures are logical model quantities, not inferred BRAM or physical
capacity receipts.
