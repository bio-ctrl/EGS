# EGS-0186 — Edge IP Commercial Pivot Deliverable Index

**Date:** 2026-12-24 local (Central)  
**Starting main commit:** `e749191ce0dbe4c8af8a9bb52b3848b87ca8cced`  
**Starting main STATUS.md blob:** `3cea67ab2adb017bd3c1d6e2dd4e6987d936229c`  
**Prior session index:** `docs/fundraising/EGS-0185_SESSION_DELIVERABLE_INDEX.md`, blob `6343b0ec4183d35ba0a569981f9da32b4435e4bc`.

This is a documentation-only commercial-positioning update. The EGS-0185 keynote HUD is preserved unchanged; no RTL, tests, compiler implementation, benchmark harness, source branch, or prior receipt was modified.

## Three deliverables

1. **`EGS_45_Second_Loom_Voiceover_Edge_IP.md`** — 88-word, word-for-word Loom voiceover with screen-action cues for the existing HUD: full view, SEQ 10, SEQ 64, then SEQ 256. SHA-256: `51ed488d4cc9790f4f1b47dc86ddb0984b0db76c11fd2a590581ac665e7be942`.
2. **`EGS_8_Slide_Seed_Pitch_Copy_EDGE_IP_Updated.md`** — updated Slides 1–3 for edge silicon IP + compiler licensing; Slides 4–8 are preserved byte-for-byte from the prior EGS-0185 deck. SHA-256: `011f204298324878450ebb24e6e673b4c0319c9d0915062975168282e2189689`.
3. **`EGS_4_Sentence_Investor_Intro_Templates_Edge_IP.md`** — six four-sentence templates: cold email and DM variants for robotics/industrial edge, non-weaponized defense-adjacent edge, and semiconductor/AI-infrastructure investors. Each template was checked to contain exactly four sentences. SHA-256: `afe0538413cdeb307e8b51a4c790d5cacee7577d349347c9bddc85f82e2328a8`.

## Existing EGS-0185 HUD preservation

- `EGS_Studio_Keynote_Visualizer_HUD.html` was not edited, regenerated, or repackaged.
- Its unchanged local SHA-256 is `34c20784a0bd34ba66d43b3c924b1e8cf6f41612bfd2b082ec98cfdfee4286d5`.
- The voiceover retains the existing HUD's SEQ selector and evidence/status panels; it does not change the HUD's behavior or labels.

## Commercial positioning and claims controls

- New positioning: **EGS is developing edge-inference silicon IP and a Python-based compiler workflow** for robotics, industrial automation, wearables, and secure / defense-adjacent edge electronics.
- Defense-adjacent examples are limited to non-weaponized sensing, secure communications, logistics, and inspection. No weapons, targeting, or autonomous-engagement positioning is included.
- The proposed business model is an **upfront per-program IP license / NRE plus per-chip royalties**. The founder's $2M–$20M upfront-license ambition and 90%+ gross-margin ambition are unvalidated internal hypotheses, not quotes, contracts, revenue, or a costed forecast. No ARM/Ceva-equivalent maturity or economics are claimed.
- Do not call ORCUS a qualified "drop-in" product, production-ready IP, or a shipped compiler SDK. M6–M8 evidence describes model preparation, quantized packing, command generation, memory planning, and RTL-simulation support; a complete qualified Python-to-RTL SDK is a productization target.
- The four-bank design is an 8,192-byte **logical** map: Bank 0 (576 B specified weights), Bank 1 (1,024 B specified working allocation), Bank 2 (2,048 B K), Bank 3 (2,048 B V); total specified allocation 5,696 B. Sequence 256 requires 4,096 B K+V at 16 B/token and shows 0 B **modeled** KV spill under the stated representation. This is not physical SRAM proof or a live inference result.
- The local `bash scripts/run_local_ci.sh` receipt remains **founder-reported**: 19 PASS / 0 FAIL, 279 seconds, at source commit `6f4c598aa44779c2d5787a3f41950e0d4b79cdc5`. The standalone PCIM 32-to-512-bit bridge Icarus receipt remains **founder-reported**: one test, 0.052 seconds, marker `PASS_PCIM_BRIDGE_32_TO_512`. Neither was independently rerun in this session.
- Latest recorded ORCUS PR validation remains failure: Run `51260705989`, on PR #64 head `6cf2f1c741a69acb4cd184ea5c723c2eacd60d41`. Do not describe latest CI as green.
- No live AWS F2 / AFI, physical FPGA inference, measured edge power, latency, throughput, tokens/sec, silicon PPA, customer LOI, license revenue, filed patent, or completed product qualification is claimed.

## Securities / communications control

The six templates are informational meeting requests, not SAFE terms or investment offers; that wording does **not** guarantee Rule 506(b) compliance. SEC guidance says Rule 506(b) prohibits general solicitation and that whether a communication is a solicitation is fact-specific. Securities counsel must approve the contact strategy and each communication before use. Do not mass-send or publish an offering CTA under a presumed 506(b) path.

Official SEC references:
- Rule 506(b): https://www.sec.gov/resources-small-businesses/exempt-offerings/private-placements-rule-506b
- General solicitation: https://www.sec.gov/resources-small-businesses/capital-raising-building-blocks/general-solicitation
- Rule 506(c): https://www.sec.gov/resources-small-businesses/exempt-offerings/general-solicitation-rule-506c

No investor outreach, investor solicitation, offering, SAFE issuance, or financing action occurred in this session. No public Loom fundraising CTA is included.

## Validation performed on generated assets

- Slides 4–8 of the updated deck compare byte-for-byte equal to the EGS-0185 source deck.
- The existing HUD file SHA-256 matches the EGS-0185 preserved digest.
- All six outreach bodies contain exactly four sentences each.
- Loom script contains 88 spoken words and four screen-action/time blocks.
- These are document-integrity checks only; no hardware, RTL, compiler, performance, or CI test was run.

## Preservation / project boundaries

- ORCUS source branch remains `research/orcus-m11-e8k-implementation` at `6cf2f1c741a69acb4cd184ea5c723c2eacd60d41`; no source or RTL was changed.
- PR #64 remains OPEN / Draft / unmerged.
- PR #50 remains untouched.
- NEM remains isolated.
- Ceres remains strictly off-limits and was not accessed or inspected.
- Fulmen development remains paused.
- No force-push, rebase, history rewrite, merge of either protected PR, Actions retry, paid cloud spend, patent filing, incorporation, hiring commitment, investor outreach, or financing action occurred.

**Status: EDGE-IP COMMERCIAL POSITIONING MATERIALS GENERATED; HUD AND TECHNICAL SOURCE PRESERVED; LEGAL, CUSTOMER, INTEGRATION, INDEPENDENT VALIDATION, AND FINANCING GATES REMAIN OPEN.**
