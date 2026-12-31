# Energy Edge — Tier-1 Enterprise Target Account Thesis

**Purpose:** Prioritized discovery hypotheses for a future Energy Edge enterprise licensing motion. This is not a customer list, lead qualification record, or claim of buyer interest. No organization below has been contacted, endorsed EGS, approved a pilot, or supplied data.

**Ranking method:** Combine (1) Permian / U.S. land drilling exposure, (2) multi-rig or multi-asset operating scale, (3) ability to distribute through a drilling contractor or service platform, and (4) potential fit for independent offline telemetry quality, continuity, audit, and fleet reporting. The order is a strategic starting hypothesis, not a financial ranking.

## Target list

### 1. ExxonMobil — integrated operator / Permian scale
**Why it belongs:** ExxonMobil reported record 2025 Permian production of 1.6 million oil-equivalent barrels per day; its current Permian page describes a footprint expanded by the Pioneer acquisition, 3,000+ employees and contractors in the basin, and an ambition to double 2024 Permian production by 2030. [Official 2025 results](https://corporate.exxonmobil.com/news/news-releases/2026/0130-exxonmobil-announces-2025-results) · [Permian operations](https://corporate.exxonmobil.com/locations/united-states/permian-basin)
**Initial buyer map:** Permian drilling engineering / operations technology; enterprise data quality; digital drilling; OT cybersecurity; asset-level data owners.
**Technical / operational value hypothesis:** Use an offline historical multi-well replay to normalize the audit trail across drilling exports, detect missing / malformed channels, timestamp and packet discontinuities, compare configurable sensor-pattern candidates across wells, and produce deterministic receipts for cross-asset data review. The wedge is **independent retrospective evidence and fleet data quality**, not an alternative drilling automation system.
**First pilot question:** Can a small, anonymized, historical set from one Permian asset be replayed in an offline enclave to reveal data-quality gaps that the existing workflow does not already surface?
**Entry friction:** Mature in-house digital and automation capabilities; rigorous OT security, data rights, vendor qualification, and IP gates. Do not imply Exxon needs the product or that a deployment is contemplated.

### 2. Chevron — integrated operator / Permian and global operations
**Why it belongs:** Chevron's 2025 reporting states Permian output reached approximately one million barrels of oil-equivalent per day, up more than 10% from the prior year. [2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/93410/000009341026000078/cvx-20251231.htm)
**Initial buyer map:** Permian development / drilling operations; digital and data architecture; drilling performance; corporate technology assurance.
**Technical / operational value hypothesis:** Cross-run telemetry integrity checks on historical pad-development exports: continuity gaps, missing sensor values, unit ambiguity, out-of-order data, and repeated configured drilling-pattern candidates. A consistent report schema and SHA-256 receipt could support reproducible review across a defined group of wells.
**First pilot question:** Which historical file formats and data-quality checks are most difficult to compare consistently across multiple wells or drilling teams?
**Entry friction:** Existing engineering and digital systems may already solve much of this. The proposition must be tested against current internal capability and never sold as an operational alarm or safety tool.

### 3. Occidental (Oxy) — Permian-heavy operator
**Why it belongs:** Oxy's 2025 Form 10-K reports Permian production of approximately 786 thousand barrels of oil-equivalent per day and approximately $3.4 billion of 2025 Permian development capital. [2025 Form 10-K](https://occidentalpetroleum.gcs-web.com/static-files/5ac6c2f4-4cff-4517-bd87-82058ca27c97)
**Initial buyer map:** Permian Resources drilling / completions engineering; asset performance; digital transformation; data governance.
**Technical / operational value hypothesis:** Batch replay of historical drilling data with configurable, customer-reviewed thresholds and fleet-level summaries, with special focus on provenance and comparability across wells / runs. Separate quality anomalies from drilling-pattern candidates so engineering SMEs can disposition them independently.
**First pilot question:** Is there a recurring manual effort to reconcile data continuity, sensor completeness, or export differences across historical Permian wells?
**Entry friction:** A focused, evidence-led pilot is more credible than a broad enterprise pitch. Oxy's EOR and unconventional assets can have different measurement systems and unit contracts; one asset's policy must not be assumed portable to another.

### 4. ConocoPhillips — large independent E&P / Delaware Basin
**Why it belongs:** ConocoPhillips reports approximately 782,000 net acres in the Delaware Basin and, during 2025, averaged ten operated rigs and three frac crews, drilling 176 operated wells and bringing 161 online. [Lower 48 operations](https://www.conocophillips.com/operations/lower48/) · [2025 Form 10-K](https://conocophillips.gcs-web.com/static-files/98997d78-c5f6-409b-8237-55378c51e025)
**Initial buyer map:** Lower 48 drilling engineering; Delaware Basin asset leadership; enterprise data / analytics; well construction technology.
**Technical / operational value hypothesis:** A compact Delaware Basin historical cohort could test the full chain: CSV / JSON / exported WITSML-style / LAS parsing, source-unit review, data continuity, configured channel rules, cross-run rollups, and stable evidence receipts. The value hypothesis is less time spent reconciling inconsistent exports and a more reproducible engineering review pack—not a promised drilling performance gain.
**First pilot question:** Can the asset team identify a repeatable historical dataset and a trusted SME label / reconciliation baseline for evaluating candidate findings?
**Entry friction:** Carefully separate wall-clock time-series from LAS depth-index data. Drift analysis is not evaluated on index-only data.

### 5. bp / bpx energy — multi-basin U.S. onshore operator
**Why it belongs:** bp reports that bpx energy operates in the Permian, Eagle Ford, and Haynesville and produced more than 460,000 boe/d in 2025. bp also describes a centralized cloud-based data lake and an automated drilling system within bpx. [bpx energy](https://www.bp.com/en-US/about-us/what-we-do/oil-and-gas/bpx-energy)
**Initial buyer map:** bpx drilling / operations technology; digital data platform owners; asset data governance; OT cybersecurity.
**Technical / operational value hypothesis:** An **offline complementary assurance pack** for historical exported data: independent parser QA, explicit unit / index provenance, deterministic replay, packet continuity review, and repeatable fleet aggregation. It must complement the existing data lake and automated drilling program, not duplicate or seek to control them.
**First pilot question:** Is there a narrow export-quality or independent audit problem that is not already covered by bpx's central platform?
**Entry friction:** The company already advertises mature digital capabilities. Demonstrate a precise gap; don't pitch a replacement for its data lake or automation.

### 6. Nabors Industries — global drilling contractor / fleet distribution
**Why it belongs:** Nabors' September 30, 2026 SEC filing reports operations in approximately 20 countries, 240 actively marketed land rigs, and 26 actively marketed offshore platform rigs. [2026 Q3 Form 10-Q](https://www.sec.gov/Archives/edgar/data/1163739/000110465926122505/nbr-20260930x10q.htm)
**Initial buyer map:** Drilling solutions / rig technology; digital products; operations performance; fleet engineering; technology partnerships.
**Technical / operational value hypothesis:** A contractor-side data assurance and reporting layer for authorized historical rig exports, with per-rig / per-run receipts and cross-fleet aggregation. Potential packaging hypothesis: optional software capability for contractor customers who want reproducible data-quality evidence independent of the rig's control and automation stack.
**First pilot question:** Could one approved rig / historical data cohort be replayed locally to compare data-quality findings across vendor and rig export formats?
**Entry friction:** Contractor-customer data rights are especially important. Nabors must confirm ownership and customer permissions for any source files; no client data is presumed available for reuse. Avoid any coupling to rig automation or control.

### 7. Helmerich & Payne (H&P) — U.S. and international drilling contractor
**Why it belongs:** H&P's September 30, 2026 Form 10-K reports 202 North America Solutions rigs, 95 International Solutions rigs, and four offshore platform rigs; 151 of its 202 U.S. marketed rigs were active under contract. It notes strong presence in the Permian and Eagle Ford. [2026 Form 10-K](https://www.sec.gov/Archives/edgar/data/46765/000004676526000064/hp-20260930.htm)
**Initial buyer map:** North America Solutions technology; digital operations; rig performance; automation engineering; customer technology partnerships.
**Technical / operational value hypothesis:** Rig-fleet reporting consistency across historical exports: normalized file intake, missing-channel / continuity analysis, configured non-control pattern candidates, and deterministic per-well / per-rig / fleet reports. A contractor distribution model could scale more efficiently than selling isolated analyses to each operator.
**First pilot question:** Which historic data products can H&P lawfully expose in a read-only sandbox to assess cross-rig export consistency?
**Entry friction:** H&P already sells performance-driven drilling technology. Establish complementarity and value in independent validation / audit, not an alternative to its automation, directional drilling, or rig systems.

### 8. Halliburton — global oilfield-services contractor
**Why it belongs:** Halliburton reports more than 46,000 employees across more than 70 countries and is headquartered in Houston; its businesses span the energy lifecycle. [2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/45012/000004501226000015/hal-20251231.htm) · [2026 Q3 Form 10-Q](https://www.sec.gov/Archives/edgar/data/45012/000004501226000074/hal-20260930.htm)
**Initial buyer map:** Landmark / digital product leadership; drilling and evaluation technology; data management; product partnerships; regional well construction leaders.
**Technical / operational value hypothesis:** A partner or embedded analytics assurance module that validates customer-authorized exported log files and reports data completeness, packet continuity, unit/index provenance, and configured candidate events. The strongest wedge is software validation and auditability alongside service-provider workflows.
**First pilot question:** Is there an independent offline QA/reporting component that could complement existing digital products without duplicating their product roadmaps?
**Entry friction:** Halliburton has extensive digital and drilling technology capabilities. It may be an OEM / channel / integration partner, a competitor, or not a buyer; confirm through discovery before tailoring a proposal.

### 9. SLB — global energy technology / digital platform (partner-or-competitor target)
**Why it belongs:** SLB describes operations in more than 100 countries with 900+ facilities. Its DrillOps portfolio already includes multiwell monitoring, predictive analytics, data aggregation, reporting, and fleet performance insights. [Global presence](https://www.slb.com/about/who-we-are/our-global-presence) · [DrillOps](https://www.slb.com/products-and-services/delivering-digital-at-scale/software/delfi/delfi-solutions/drillops) · [DrillOps Performance Insights](https://www.slb.com/products-and-services/delivering-digital-at-scale/software/delfi/delfi-solutions/drillops/drillops-performance-insights)
**Initial buyer map:** Digital drilling product management; data interoperability; technology partnerships; drilling domain / product assurance.
**Technical / operational value hypothesis:** Not "we replace DrillOps." Explore an independent offline file-conformance and deterministic audit harness, narrow LAS / CSV / JSON export validation, or a possible OEM / interoperability partnership only if SLB identifies a real gap. The existing DrillOps feature set means EGS must prove differentiated value or walk away.
**First pilot question:** Is there a narrowly scoped export-integrity, provenance, offline evidence, or third-party validation use case outside existing DrillOps capabilities?
**Entry friction:** Highest overlap in this list. A generic multiwell dashboard pitch will be undifferentiated. Expect technical scrutiny and potentially a partnership discussion rather than a direct license sale.

### 10. Baker Hughes — global oilfield-services and equipment provider
**Why it belongs:** Baker Hughes reported 2025 Oilfield Services & Equipment revenue of approximately $14.3 billion in its 2025 annual report; the segment includes Well Construction, drilling services, logging-while-drilling, surface logging, and remote operations. [2025 results](https://investors.bakerhughes.com/news/press-releases/news-details/2026/Baker-Hughes-Announces-Fourth-Quarter-and-Full-Year-2025-Results/default.aspx) · [2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/1701605/000170160526000007/bkr-20251231.htm)
**Initial buyer map:** OFSE Well Construction leadership; digital product management; drilling services technology; measurements / logging data platforms; technology partnerships.
**Technical / operational value hypothesis:** Independent offline validation of historical well-construction and measurement exports, with explicit channel-unit mapping, missingness / continuity analysis, configurable non-control sensor-trend candidates, and per-well / fleet evidence receipts. Consider a data-quality / audit feature that complements service-line tools.
**First pilot question:** Is there a permitted historical export cohort where independent parsing and repeatable evidence receipts would add value to an existing customer workflow?
**Entry friction:** Existing integrated service, measurement, and digital platforms. EGS must map to a distinct workflow and avoid any unsupported claim that Baker's own measurements or services have data-quality deficiencies.

## Commercial sequencing recommendation

**Wave 1 — prove the problem:** ConocoPhillips, Oxy, or Chevron as operator discovery candidates; and H&P or Nabors as contractor distribution candidates. Seek one narrow, counsel-cleared historical data evaluation, not a multi-rig enterprise purchase on first contact.

**Wave 2 — expand the validated wedge:** ExxonMobil and bp/bpx after the product demonstrates a specific gap and a credible security / IP / data-rights posture.

**Wave 3 — service-platform channel or competition:** Halliburton, Baker Hughes, and SLB. Pitch a complementary offline assurance layer or interoperability capability; qualify whether a partner, customer, or competitor conversation makes sense.

### Qualification framework for each account

Before investing in a full enterprise proposal, validate:
1. A named operational sponsor and an authorized technical data owner.
2. A specific recurring reconciliation / quality / provenance problem with an existing baseline.
3. A lawful historical data cohort and a usable label/adjudication process.
4. A clear gap versus incumbent digital systems.
5. A customer-approved isolated replay environment and defined acceptance criteria.
6. A credible procurement, legal, security, and budget owner.
7. A business case grounded in measured workflow time or verified operational outcomes—not speculative NPT savings.

**No target in this document is represented as a lead, customer, pilot prospect that has agreed to engage, or source of data. The value propositions are testable hypotheses.**
