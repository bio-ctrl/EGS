# Energy Edge Enterprise Shadow-Mode Pilot Checklist

**Document status:** Draft operating checklist for counsel, security, customer, and engineering review.  
**Product stage:** Offline software replay prototype; not a deployed edge appliance, drilling control system, safety system, or validated field product.  
**Default pilot mode:** Historical, customer-authorized files only; local processing; read-only outputs; no network connection to operational systems.

## 1. Purpose and non-negotiable boundary

The proposed first enterprise evaluation is a bounded replay of historical drilling telemetry from one business unit / asset group, with a small, agreed set of wells, runs, channels, and dates. Energy Edge validates file structure, units and data quality; identifies configured packet-continuity, anomaly, drilling-pattern, and sensor-drift *candidates*; then produces per-run, per-well, and fleet-level reports with SHA-256 provenance.

The current software path can ingest local CSV, JSON, WITSML-style exported `logData`, and a bounded subset of LAS 2.0 / LAS 3.0 log files. It does not connect to a WITSML store or live rig. LAS support is deliberately limited to one selected drilling log dataset per file; non-log LAS 3.0 datasets and vendor-specific extensions are not claimed as supported. The parser preserves index and curve-unit metadata; it does not convert units or fabricate timestamps from measured depth.

**Hard boundary:** outputs are retrospective analytical candidates for qualified human review. Existing drilling procedures, operator control systems, well-control processes, safety instrumented systems, and qualified personnel remain fully authoritative. No control, dispatch, setpoint, actuator, or safety decision is made by Energy Edge.

## 2. Gate 0 — Corporate, legal, and IP authorization (BLOCKING)

**Do not send code, disclose non-public implementation details, accept customer data, or begin external-data work until every applicable item below is cleared in writing by qualified counsel and an authorized company representative.**

### Entity and authority
- [ ] Establish the intended contracting entity (proposed Delaware C-Corporation) with qualified corporate counsel; verify formation, registered agent, governance, capitalization, tax matters, and authorized signatories.
- [ ] Obtain counsel's advice on Texas foreign qualification, registrations, tax, and any other operating-jurisdiction requirements.
- [ ] Confirm who may bind the entity, sign NDAs / data agreements / pilot documents, issue invoices, approve security commitments, and make external product claims.
- [ ] Do not make an unformed entity appear to be incorporated, insured, funded, or contractually authorized.

### Chain of title and invention protection
- [ ] Execute and collect legally effective IP assignments from every founder, employee, contractor, consultant, and contributor as applicable; verify chain of title for all pilot-relevant source, documentation, designs, datasets, and inventions.
- [ ] Review pre-existing obligations, third-party materials, school / employer / client restrictions where relevant, and any contribution made outside the company's authority.
- [ ] Create a software bill of materials (SBOM); inventory open-source dependencies, licenses, provenance, notices, and vulnerability status.
- [ ] Maintain dated invention disclosures, inventor/contributor records, architecture notes, and source-code provenance.
- [ ] Have qualified patent counsel assess invention ownership, novelty, filing strategy, provisional application timing, public-disclosure risk, and freedom-to-operate questions before technical disclosure. Do not describe an invention as patented or patent-pending without counsel confirming the filing and permitted wording.
- [ ] Determine whether a restricted technical briefing, demo, or source review is necessary. Default to a capabilities summary and synthetic demo; do not provide source code unless specifically approved by counsel.

### Contract and data rights
- [ ] Mutual NDA, signed by authorized representatives, with permitted recipients, affiliates, advisers, subcontractors, residual knowledge, compelled disclosure, term, exclusions, and return/destruction provisions reviewed by counsel.
- [ ] Written pilot agreement / MOU / SOW defining scope, duration, access, fees (if any), deliverables, acceptance, exclusions, liability allocation, insurance, warranties, disclaimers, termination, and no-production-use boundary.
- [ ] Data-use agreement and/or data-processing addendum confirming customer authority to provide each dataset and the permitted processing purpose.
- [ ] Define ownership and permitted use of source data, normalized records, labels, derived analytics, reports, feedback, and any improvements. No model training, reuse, benchmarking for other customers, publication, or publicity without explicit written rights.
- [ ] Confirm confidentiality, deletion/retention, incident notice, cross-border transfer, privacy, export-control, sanctions, and records requirements with counsel.
- [ ] No access to personal information, employee identifiers, credentials, proprietary third-party data, or restricted well information unless specifically approved and minimized.
- [ ] Customer's cybersecurity, third-party risk, procurement, vendor onboarding, insurance, and OT policies reviewed and accepted before access.
- [ ] All external claims and the outreach email reviewed by counsel and an authorized company representative before sending.

**Gate 0 release record:** counsel approval reference, entity/signatory authority, executed agreements, IP chain-of-title status, approved code package/version, and permitted dataset scope. If any item is absent, stop before code or data transfer.

## 3. Gate 1 — Customer scope and acceptance contract

- [ ] Name the sponsoring business unit, asset / basin, operator owner, technical lead, data custodian, drilling SME, cybersecurity reviewer, and procurement/legal contacts.
- [ ] Select one bounded evaluation cohort: agreed number of wells, runs, dates, channels, files, and source systems. Start with historical exports, not a live feed.
- [ ] Agree a data dictionary before ingestion: channel names, mnemonics, canonical units, time zone, timestamp meaning, sampling cadence, index basis, null sentinels, sequence numbers, and acceptable gaps.
- [ ] Identify whether each file's primary axis is true wall-clock time, measured depth, elapsed time, or another index. Do not infer time from numeric index values.
- [ ] Define use case in operational terms (for example: cross-file data quality, packet continuity, configured sensor-trend candidates, repeat-well comparison, or auditable fleet summaries).
- [ ] Freeze the policy configuration and thresholds before replay; identify who supplied and approved each threshold and unit.
- [ ] Pre-register success criteria, baseline comparator, holdout split, scoring methodology, acceptable false-positive burden, missing-data tolerance, and who adjudicates findings.
- [ ] Explicitly state that the pilot cannot direct drilling, alter a control setting, change a schedule, trigger a safety response, or substitute for a qualified decision-maker.
- [ ] Confirm no operational change will be made because of pilot output during evaluation.

## 4. Gate 2 — Data authority, intake, and provenance

### Approved inputs only
- [ ] Customer confirms in writing that it owns or is authorized to disclose the exact files and that the intended use is permitted.
- [ ] Collect only the minimum historical fields needed; pseudonymize well/run identifiers where practical.
- [ ] Reject credentials, access tokens, employee personal data, unnecessary location/security-sensitive fields, live setpoints, and unrelated records.
- [ ] Use customer-approved secure offline transfer; document custody, sender, receiver, time, media, encryption, and any permitted transfer method.
- [ ] Create a manifest with filename, file type, byte length, SHA-256, source system, export timestamp, well/run pseudonym, data period, owner, unit map, and approval reference.
- [ ] Verify hashes at receipt and before/after replay. Preserve an immutable original; process a separate working copy.
- [ ] Record every transformation, filter, row exclusion, timezone normalization, schema mapping, and configuration change.
- [ ] Keep the replay workstation disconnected from production networks and internet. No upload to a public cloud, SaaS endpoint, external model, telemetry store, or remote logging service.

### Format and quality checks
- [ ] CSV: header mapping, encoding, quoting, delimiters, duplicate columns, malformed rows, missing/extra fields.
- [ ] JSON: schema/version, record-array or row-object structure, valid numeric types, and timestamp parsing.
- [ ] WITSML-style exported `logData`: mnemonic list, row arity, block structure, units and index metadata. This is a file adapter only, not a WITSML API/store connector.
- [ ] LAS 2.0 / 3.0: version, Well section, curve / log-definition section, ASCII / Log_Data section, DLM, WRAP, NULL sentinel, unit labels, selected data-set identity, index mnemonic, and unsupported sections.
- [ ] Unknown mnemonics and curves are logged rather than guessed. No silent unit conversion or automatic scaling.
- [ ] Distinguish missing, null, sentinel, invalid, non-finite, duplicate, out-of-order, and out-of-envelope values.
- [ ] Separate packet gaps from invalid timestamps and sensor anomalies. A discontinuity resets temporal state; it does not prove the physical cause.
- [ ] Validate index-only LAS separately. Time-dependent drift is marked skipped without wall-clock time.
- [ ] Document unit and timestamp uncertainty as an explicit limitation rather than filling gaps with assumptions.

## 5. Gate 3 — Architecture, cybersecurity, and operational isolation

- [ ] Approved isolated machine / enclave with a named system owner. Offline by default; no inbound or outbound network route during replay.
- [ ] File-based intake only. No live WITSML, OPC-UA, MQTT, Modbus, DNP3, fieldbus, DCS, SCADA, PLC, rig-control, drive, valve, actuator, setpoint, dispatch, or SIS interfaces.
- [ ] No control commands, automatic remediation, operational recommendations, or control-system credentials in the software package.
- [ ] Verify the exact source commit, signed release artifact where available, SHA-256, dependency lock, SBOM, license list, and vulnerability scan.
- [ ] Use least privilege, named accounts, encryption at rest, removable-media controls, physical access controls, and local audit logging under customer policy.
- [ ] Disable crash uploads, remote diagnostics, cloud telemetry, package auto-updates, third-party APIs, and network name resolution for the pilot environment.
- [ ] Customer cybersecurity reviews threat model, data flow, trust boundaries, storage, data deletion, incident handling, and evidence export before ingest.
- [ ] Verify no writes are made to input files; run with read-only source mounts or equivalent controls where feasible.
- [ ] Document software limitations, known issues, unsupported formats, and recovery steps.

## 6. Gate 4 — Replay protocol and evaluation design

### Staged run
1. **Synthetic smoke test:** validate parser, configuration, output structure, and deterministic hash behavior using synthetic data only.
2. **Approved historical pilot files:** begin with a small non-production sample and customer-approved pseudonyms.
3. **Blind holdout replay:** reserve wells / runs / periods not used to tune policy thresholds; avoid train/test leakage between nearby or repeated wells where the use case would be distorted.
4. **Expanded batch replay:** only after the customer reviews first-stage outputs; add runs and wells within the signed scope.
5. **Independent adjudication:** customer drilling engineers or qualified SMEs disposition candidate flags without changing live operations.

### Measures to agree in advance
- [ ] Parsing coverage by file, curve, and row; percentage of recognized / unrecognized mnemonics.
- [ ] Missingness, invalid values, duplicate timestamps, cadence deviation, dropped/duplicate/out-of-order packet candidates.
- [ ] Reproducibility: same input bytes + same manifest + same configuration yield the same stable receipt hashes.
- [ ] Candidate burden: flags per 1,000 samples or per valid recorded hour (hourly normalization only where true wall-clock time exists).
- [ ] Precision / recall only where the customer provides a defensible label set and adjudication protocol.
- [ ] False-positive and false-negative review, label disagreement, coverage by well / run / rig / formation / data source.
- [ ] Sensor-drift candidate status, window coverage, slope units, missing-time skips, and known calibration events.
- [ ] Per-run, per-well, and fleet aggregation reconciles to source manifests and independently counted rows.
- [ ] CPU throughput and latency are clearly labeled host-software replay metrics; they are not rig-floor response, FPGA performance, or energy savings.
- [ ] Document baselines and uncertainties; do not convert flags into claimed NPT reduction, safety improvement, ROP gain, dollars saved, or production uplift without a later, separately designed causal study.

## 7. Gate 5 — Human oversight and stop conditions

- [ ] Named customer technical owner signs the replay plan and confirms that outputs are non-operational.
- [ ] Existing operating procedures, control systems, barriers, safety systems, drilling programs, and human authority remain unchanged.
- [ ] Candidate findings are never treated as a diagnosis, an alarm requiring action, or an instruction to change an operating parameter.
- [ ] Customer SMEs decide whether a finding is meaningful and record disposition, rationale, and evidence.
- [ ] Stop immediately for unauthorized data, unapproved personal/credential data, hash mismatch, unit ambiguity affecting interpretation, corrupted timestamps, out-of-scope files, unexpected network activity, unauthorized access, security incident, or any request to connect to a control path.
- [ ] Quarantine affected inputs and outputs, preserve logs, notify the designated security/legal contacts under the agreement, and resume only after written authorization.
- [ ] No changes to live operations, rig configuration, drilling parameters, or safety processes are part of this pilot.

## 8. Gate 6 — Deliverables and closeout

- [ ] Signed scope and evidence register.
- [ ] Input manifest and SHA-256 receipt; parser coverage and data-quality report.
- [ ] Per-run, per-well, and fleet-level replay summaries with deterministic hashes.
- [ ] Configured-policy file, version, thresholds, units, and approving owner.
- [ ] Candidate findings with row / time / index references and the source hash needed to reproduce them.
- [ ] Customer SME adjudication ledger and false-positive / false-negative review.
- [ ] Limitations, unknown mnemonics, skipped analyses, and unresolved data defects.
- [ ] Software commit / release identifier, SBOM, and execution environment manifest.
- [ ] Customer-approved final read-only evaluation report; no unsupported savings or safety claims.
- [ ] Confirm deletion / return of all customer data and working copies per agreement; issue a deletion certificate when contractually appropriate.
- [ ] Revoke temporary accounts, remove media, close access logs, and document any retained records allowed by contract.

## 9. Exit gates and enterprise expansion

A successful replay is evidence of a bounded software evaluation only. A subsequent paid evaluation or multi-rig enterprise license requires a separate commercial approval, legal scope, security assessment, customer procurement process, and technical acceptance.

Possible enterprise packaging hypotheses—not quoted prices—include:
- a platform license with named asset / business-unit scope;
- per-rig or per-fleet deployment tiers;
- private offline installation and update/support terms;
- optional adapters or customer-specific validation packs; and
- annual software assurance / version-support agreements.

Do not quote large enterprise values, claim savings, offer exclusivity, or commit to production support until cost-to-serve, security requirements, product scope, IP ownership, support obligations, and customer value are validated.

## 10. Current readiness statement

As of this document revision, Energy Edge has passed a dedicated synthetic / recorded-format software test workflow for its current code tree. The software is an offline replay prototype. It has **not** been validated on external operator data, deployed on an edge device or live rig, integrated into a customer OT environment, qualified as a safety system, or shown to reduce nonproductive time, cost, energy use, or improve production. The enterprise pilot remains **blocked on Gate 0** and customer-specific approvals.
