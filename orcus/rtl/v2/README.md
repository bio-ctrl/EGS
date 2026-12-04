<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation. No open-source or public redistribution license. -->

# ORCUS v2 RTL — Candidate E-8KiB (M11.1 initial subsystem)

Implemented:
- orcus_v2_sram_kv.sv — four independent 2-KiB banks, each with one synchronous read port and one synchronous write port, 32-bit words, 512 rows, registered read output, read-hold behavior, no memory reset, and same-address read/write collision rejection.
- tests/test_orcus_v2_sram_rtl.py — Icarus regression for all-bank writes/reads, output hold, independent-address 1R1W overlap and prohibited same-address collision.

The wrapper preserves the exact M4.2 single-client simple-dual-port behavior. It does NOT yet implement multi-client arbitration, request queues, a linear address-to-bank mapping, or KV region placement. M4.2 did not validate those policies; they remain open in docs/ORCUS_M11_0_CONTRACT_FREEZE.md. No starvation-free arbiter is claimed.

Planned next modules:
- orcus_v2_activation_ring.sv — ready/valid ring with bounded elastic buffers.
- orcus_v2_vector.sv — integer Softmax/RMSNorm with bit-exact Python golden.
- orcus_v2_microsequencer.sv — bounded descriptor queues and autonomous issue.
- orcus_v2_top.sv — integration and explicit host boundary.

Capacity:
- Four logical banks × 2,048 bytes = 8,192 bytes.
- Each bank is represented as 512 × 32-bit words, matching the existing eight-INT4-lane packing width.
- This is a logical RTL array declaration, not a claim of exact DP16KD mapping or successful ECP5 P&R.

Open interface blockers:
1. Exact activation-flit and DMA-descriptor field widths/positions.
2. Multi-client bank arbitration and starvation policy.
3. Global address interleave and region allocation.
4. Operation-specific finite accumulator range proofs.
5. Reset/epoch semantics for the new ring and sequencer.
