# EGS-0187 — Civilian Seed Target List and Introductory Outreach

**Source checkpoint:** main commit `80f5c4061af6761fa5b5aab0286432805cd7323a`; STATUS.md blob `61320394131e904c6bf3599d273ea73233b0bc0f`.  
**Read first:** `docs/fundraising/EGS-0185_SESSION_DELIVERABLE_INDEX.md` (blob `6343b0ec4183d35ba0a569981f9da32b4435e4bc`) and the EGS-0186 index (blob `89fd86d8c42b6a347027b15558447b19b5cc33b0`).

## EGS evidence statement

> ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.

Preserve the following labels in every investor conversation:
- The 8,192-byte map is logical. Specified allocation is 5,696 bytes: Bank 0 576 B weights, Bank 1 1,024 B working allocation, and Banks 2/3 2,048 B each for K/V.
- The sequence-256 KV result is a Python/model outcome under the documented 16 B/token representation, not physical SRAM proof.
- The 19 PASS / 0 FAIL local CI and the standalone PCIM bridge test remain founder-reported receipts. They were not independently rerun in this session.
- Latest recorded PR #64 workflow Run 51260705989 failed on PR #64 head 6cf2f1c741a69acb4cd184ea5c723c2eacd60d41. Do not say current CI is green.
- No sub-milliwatt power, live FPGA inference, live throughput, silicon PPA, qualified drop-in IP, filed patent, or customer revenue is claimed.
- The Python workflow is currently a compiler-development direction supported by model preparation, quantized packing, command generation, memory planning and RTL-simulation work; the complete commercial SDK remains to be productized.

## Financing target and ownership arithmetic

Target: $5M–$6M Seed. Target valuation: $35M–$40M+ post-money, subject to a credible lead.

| Scenario | New money / post-money | New-money dilution | Existing-holder retention before option pool |
|---|---:|---:|---:|
| Lower target | $5M / $35M | 14.29% | 85.71% |
| Upper target | $6M / $40M | 15.00% | 85.00% |
| Do not use this pairing for an 85% target | $6M / $35M | 17.14% | 82.86% |

These are simple post-money calculations assuming the existing founder group owns 100% immediately before the financing and excluding option-pool expansion, SAFEs/notes, warrants, and other dilution. A $6M raise needs at least $40M post-money to leave 85% for existing holders before the option pool.

## 20 target firms

**How to read check sizes:** “Published range” means a public source states it. Where a fund does not publish a typical check, the amount below is EGS's proposed ask—not a claim about its average or maximum check. These asks are alternative syndicate targets, not 20 simultaneous checks; the financing plan is one lead plus a small number of co-investors/strategic participants. No personal email pattern is inferred. Use the public inbox, official submission page, or partner profile listed.

| # | Firm and target partner | Public contact route | Public stage / check evidence | Proposed EGS ask | Why EGS fits |
|---:|---|---|---|---:|---|
| 1 | **Samsung Catalyst Fund — Raghu Madabushi, Investment Director** | catalyst@samsung.com; [partner profile](https://samsungcatalyst.com/team/raghu-madabushi/) | Multi-stage deep-tech AI infrastructure investor; no standard check size publicly stated. | **$1.5M strategic participant** | Raghu's remit includes AI infrastructure, semiconductors and industrial systems; Samsung's portfolio includes AI-compute and semiconductor infrastructure. |
| 2 | **Playground Global — Pat Gelsinger, General Partner** | info@playground.global; [firm](https://www.playground.vc/) | Early-stage Seed/Series A focus in next-gen compute and automation; no standard check size publicly stated. | **$3.0M lead target** | Direct fit across compute architectures, AI acceleration, automation and technical company formation. |
| 3 | **Lux Capital — Shahin Farshchi, Partner** | info@luxcapital.com; [partner profile](https://www.luxcapital.com/people/shahin-farshchi) | Early-stage science/technology investor; no standard check size publicly stated. | **$2.5M co-lead target** | Shahin's background spans chip/system design, semiconductors, compute, automation and robotics; Lux has backed Physical Intelligence and other frontier-compute companies. |
| 4 | **Eclipse Ventures — Seth Winterroth, Partner** | seth@eclipse.vc; [partner profile](https://eclipse.capital/team/seth-winterroth) | Early-stage, including day-zero/pre-product; no standard check size publicly stated. | **$2.5M lead/co-lead target** | Seth focuses on autonomy, robotics, industrial software, logistics and next-generation compute; Eclipse works on full-stack technology for the real economy. |
| 5 | **Matter Venture Partners — Wen Hsieh, Founding Managing Partner** | [official contact form](https://www.mattervp.com/contact); [team](https://www.mattervp.com/team) | HardTech-focused early-stage investor; no standard check size publicly stated. | **$2.5M co-lead target** | Matter explicitly focuses on semiconductors, robotics and manufacturing, with deep semiconductor company-building experience. |
| 6 | **Walden Catalyst — Shankar Chandran, Partner** | office@waldencatalyst.com; [team/about](https://waldencatalyst.com/about) | Early-stage and growth deep-tech investments; no standard check size publicly stated. | **$2.0M co-lead target** | Walden's stated focus includes semiconductors, data/AI and cloud; its historic portfolio includes semiconductor and AI-compute businesses. |
| 7 | **Root Ventures — Avidan Ross, Managing Partner** | hello@root.vc; [team](https://root.vc/); [fund details](https://root.vc/about/) | Officially states initial investments typically range $3M–$5M, up to $5M; Seed fund that usually leads. | **$3.5M lead target** | One of the clearest check-size and thesis matches: engineering-led seed investing across semiconductors, robotics, hardware, developer tools and automation. |
| 8 | **Sierra Ventures — Vignesh Ravikumar, Partner** | info@sierraventures.com; [team](https://www.sierraventures.com/team); [Physical AI thesis](https://www.sierraventures.com/physical-ai) | Inception through Series A; no standard check size publicly stated. | **$1.5M co-investment target** | Sierra explicitly backs AI infrastructure, physical intelligence, robotics, chip design, manufacturing and frontier deep tech. |
| 9 | **Toyota Ventures — Chris Abshire, Partner, Frontier Fund** | [official startup pitch form](https://toyota.ventures/submit-pitch.html); [team/pitch page](https://www.toyota.ventures/) | Early-stage deep tech and climate tech; no standard check size publicly stated. | **$1.0M strategic participant** | Toyota Ventures lists AI, robotics and next-generation computing and has relevant robotics/efficient-computing portfolio exposure. |
| 10 | **Bosch Ventures — Hongquan Zhang, automation/electrification investor** | Info.RBVC@de.bosch.com; [team](https://bosch.ventures/team/) | Corporate venture investing; no standard check size publicly stated. | **$1.0M strategic participant** | Bosch's automation/electrification remit covers semiconductors, MEMS, sensors, electronics, robotics and autonomous/cognitive systems. |
| 11 | **Qualcomm Ventures — Varsha Tagare, Senior Director** | [investment team](https://www.qualcommventures.com/team/); [Varsha profile](https://www.qualcommventures.com/team/varsha-tagare/) | Corporate venture investor; no standard check size publicly stated. | **$1.5M strategic participant** | Varsha's areas include enterprise and mobility; Qualcomm Ventures' team covers AI, automotive, consumer, IoT and connected edge systems. |
| 12 | **TDK Ventures — Nicolas Sauvage, President and Partner** | contact@tdk-ventures.com; [project submission](https://tdk-ventures.com/contact/); [team](https://tdk-ventures.com/team/) | Early-stage deep-tech CVC; no standard check size publicly stated. | **$1.0M strategic participant** | TDK's stated markets include robotics, industrial systems and IoT/IIoT; it has invested in EdgeCortix's edge-AI processing platform. |
| 13 | **Celesta Capital — Nicholas Brathwaite, Founding Managing Partner** | [official contact page](https://www.celesta.vc/contact); [investment team](https://www.celesta.vc/people) | Seed through Series C; Celesta says it often leads and usually takes a board seat; check amount not publicly stated. | **$3.0M lead/co-lead target** | Celesta's semiconductor and intelligent-hardware theses explicitly cover compute, connectivity, memory, power and AI infrastructure; portfolio includes Eliyan and SambaNova. |
| 14 | **Construct Capital — Dayna Grayson, Co-Founder and Managing Partner** | d@constructcap.com; [firm/team](https://www.constructcap.com/) | Early-stage foundational-industry investing; no standard check size publicly stated. | **$1.5M co-investment target** | Construct backs technology transforming industrial sectors and manufacturing; EGS is aimed at the computing layer for automation and physical-industry products. |
| 15 | **AlleyCorp — Abe Murray, General Partner, Deep Tech/Robotics** | [official Deep Tech page](https://alleycorp.com/verticals/deep-tech/); [Abe profile](https://alleycorp.com/companies/abe-murray/) | Officially states $500K–$2M checks, pre-seed through Series A. | **$1.0M participant target** | AlleyCorp specifically invests in early-stage robotics and automation across hardware and software. |
| 16 | **First Star Ventures — Drew Volpe, Founding Partner** | talktodrew@firststar.vc; [firm/about](https://firststar.vc/about) | Pre-seed/Seed; a third-party investor profile reports $500K–$1M checks (not a firm-published range). | **$750K participant target** | First Star backs new computing technologies, AI/ML, connected sensors, IoT and robotics, often pre-traction. |
| 17 | **Schematic Ventures — Julian Counihan, General Partner** | hello@schematicventures.com; [firm](https://www.schematicventures.com/) | Official site describes early-stage pre-seed/seed and average checks of $1M–$2M. | **$1.25M participant target** | Schematic invests in manufacturing, supply-chain and software infrastructure; its portfolio includes robot-software infrastructure and robotics programming tools. |
| 18 | **Dynamo Ventures — Santosh Sankar, Co-Founder and Managing Partner** | hello@dynamo.vc; [team/thesis](https://www.dynamo.vc/about) | Official firm materials state first checks of $500K–$2.5M from inception through Seed. | **$1.5M participant target** | Dynamo backs technology for the physical economy, including manufacturing, infrastructure, logistics and transportation. |
| 19 | **Mayfield — Vijay Reddy, Partner, AI Start** | aistart@mayfield.com; [partner profile](https://www.mayfield.com/team/vijay-reddy/) | Officially states the $250M AI Start fund likes to be the first institutional check for $1M–$4M, including semiconductor/system layers. | **$2.5M lead/co-lead target** | Vijay's investing spans silicon, AI infrastructure, middleware and AI-first applications; prior investments include SambaNova and other AI infrastructure companies. |
| 20 | **HCVC — Aymerik Renard, General Partner** | aymerik@hcvc.co (publicly listed partner contact); [firm/team](https://www.hcvc.co/) | Pre-seed/Seed hard-tech investor; a third-party investor profile reports $100K–$1M checks (not an official firm range). | **$750K participant target** | HCVC's team has chip-design and hardware-company experience and backs hard-tech founders across Europe and the US. |

## Four-sentence cold emails

Each body is exactly four sentences. The messages request an introductory meeting and do not state SAFE terms, valuation, round size, or an investment commitment. Keep the subject line separate from the four-sentence body.

### 1. Samsung Catalyst Fund — Raghu Madabushi

**Subject:** EGS × Samsung Catalyst — edge inference architecture

Your work financing AI infrastructure and semiconductor platforms makes Samsung Catalyst a relevant strategic partner for EGS's civilian edge-inference effort.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to assess fit with your AI-infrastructure and semiconductor thesis.

### 2. Playground Global — Pat Gelsinger

**Subject:** EGS × Playground — next-generation compute for edge systems

Playground's next-generation compute and automation thesis is closely aligned with EGS's effort to develop reusable inference architecture and compiler tooling for civilian edge devices.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would welcome 15 minutes on Zoom to discuss whether the architecture fits Playground's compute and automation portfolio.

### 3. Lux Capital — Shahin Farshchi

**Subject:** EGS × Lux — signed-INT4 edge inference IP

Your investments across compute, automation and Physical Intelligence show Lux's interest in technically difficult platforms with broad commercial potential.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to test fit with your compute and robotics interests.

### 4. Eclipse Ventures — Seth Winterroth

**Subject:** EGS × Eclipse — computing infrastructure for industrial robotics

Your work across robotics, industrial software and next-generation compute for the real economy aligns with EGS's civilian edge-inference focus.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would appreciate 15 minutes on Zoom to assess fit with Eclipse's robotics and industrial-technology thesis.

### 5. Matter Venture Partners — Wen Hsieh

**Subject:** EGS × Matter — semiconductor IP for edge AI

Matter's focus on semiconductors, robotics and manufacturing makes your team a strong match for EGS's path from architecture research to reusable integration IP.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to get your view on the semiconductor productization path.

### 6. Walden Catalyst — Shankar Chandran

**Subject:** EGS × Walden Catalyst — AI compute and semiconductor infrastructure

Walden's semiconductor and data/AI investment focus maps directly to EGS's combination of inference architecture and compiler infrastructure.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would welcome 15 minutes on Zoom to assess fit with Walden's semiconductor and AI thesis.

### 7. Root Ventures — Avidan Ross

**Subject:** EGS × Root — engineering-led seed opportunity in edge inference

Root's engineer-led seed strategy across semiconductors, robotics, hardware and developer tools is one of the closest matches to EGS's technical profile.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to discuss whether Root would consider leading a technically demanding Seed.

### 8. Sierra Ventures — Vignesh Ravikumar

**Subject:** EGS × Sierra — physical AI and edge inference infrastructure

Sierra's Physical AI and AI-infrastructure focus, including robotics, chip design and manufacturing, matches the infrastructure layer EGS is developing for civilian edge devices.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would appreciate 15 minutes on Zoom to get your perspective on the physical-AI infrastructure opportunity.

### 9. Toyota Ventures — Chris Abshire

**Subject:** EGS × Toyota Ventures — AI compute for industrial and mobile systems

Toyota Ventures' AI, robotics and next-generation-computing investments make the Frontier Fund relevant to EGS's industrial and mobile edge-inference direction.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to discuss relevance to robotics and next-generation computing.

### 10. Bosch Ventures — Hongquan Zhang

**Subject:** EGS × Bosch Ventures — efficient inference for automation systems

Bosch Ventures' automation-and-electrification remit across semiconductors, MEMS, sensors, electronics and robotics aligns with the civilian edge-SoC markets EGS is targeting.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would appreciate 15 minutes on Zoom to assess fit with Bosch's industrial and automation investment themes.

### 11. Qualcomm Ventures — Varsha Tagare

**Subject:** EGS × Qualcomm Ventures — edge AI compiler and silicon architecture

Qualcomm Ventures' AI, mobility, automotive and IoT portfolio is directly adjacent to the low-footprint inference workloads EGS is developing toward.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to explore fit with Qualcomm Ventures' edge, mobility and connected-device interests.

### 12. TDK Ventures — Nicolas Sauvage

**Subject:** EGS × TDK Ventures — edge inference for industrial devices

TDK Ventures' robotics, industrial and IoT/IIoT focus, together with its EdgeCortix edge-AI investment, makes your team highly relevant to EGS's civilian edge-compute direction.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would appreciate 15 minutes on Zoom to discuss whether this architecture fits TDK's industrial edge thesis.

### 13. Celesta Capital — Nicholas Brathwaite

**Subject:** EGS × Celesta — memory-local inference IP and compiler infrastructure

Celesta's semiconductor and intelligent-hardware focus across compute, connectivity, memory, power and AI infrastructure is a direct fit for EGS's silicon-plus-compiler direction.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to discuss Celesta's potential role in a Seed financing.

### 14. Construct Capital — Dayna Grayson

**Subject:** EGS × Construct — compute infrastructure for foundational industries

Construct's focus on technology transforming foundational industries and manufacturing makes your team relevant to EGS's industrial-robotics and edge-automation path.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would welcome 15 minutes on Zoom to assess fit with Construct's manufacturing and industrial-technology thesis.

### 15. AlleyCorp — Abe Murray

**Subject:** EGS × AlleyCorp — robotics inference infrastructure

AlleyCorp's dedicated robotics-and-automation practice across hardware and software closely matches EGS's proposed inference infrastructure for civilian robots and industrial systems.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to hear how AlleyCorp evaluates enabling technology for robotics companies.

### 16. First Star Ventures — Drew Volpe

**Subject:** EGS × First Star — new computing infrastructure for edge devices

First Star's pre-traction computing thesis across AI, connected sensors, IoT and robotics is a close match for EGS's early semiconductor and compiler development.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would appreciate 15 minutes on Zoom to assess fit with First Star's early computing thesis.

### 17. Schematic Ventures — Julian Counihan

**Subject:** EGS × Schematic — the compute layer for industrial robotics

Schematic's manufacturing and software-infrastructure focus, including its robot-software infrastructure portfolio, makes EGS relevant to the industrial technology stack.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would welcome 15 minutes on Zoom to discuss how the architecture could support industrial automation products.

### 18. Dynamo Ventures — Santosh Sankar

**Subject:** EGS × Dynamo — AI compute for the physical economy

Dynamo's early-stage focus on manufacturing, infrastructure, logistics and the physical economy aligns with the edge-compute layer increasingly needed by industrial automation systems.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to get your view on the industrial edge opportunity.

### 19. Mayfield — Vijay Reddy

**Subject:** EGS × Mayfield AI Start — silicon and compiler infrastructure

Mayfield's AI Start fund backs day-zero founders across the AI stack, including silicon and infrastructure, which is exactly where EGS is positioning its architecture and compiler workflow.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would appreciate 15 minutes on Zoom to assess fit with Mayfield's AI infrastructure and semiconductor thesis.

### 20. HCVC — Aymerik Renard

**Subject:** EGS × HCVC — hard-tech edge inference IP

HCVC's hard-tech investing focus and team experience in chip design and hardware commercialization align with EGS's path from architecture research toward licensable civilian edge-silicon IP.  
The 45-second overview is here: [Loom Link], and the supporting materials are here: [Attached 8-Slide PDF].  
ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.  
We are translating this documented logical-model work into a qualified civilian silicon-IP package and compiler SDK, and would value 15 minutes on Zoom to discuss HCVC's interest in early semiconductor and hardware platforms.

## Execution order

1. Build one lead conversation first: Root Ventures, Playground Global, Celesta Capital, or Mayfield.
2. Run parallel co-lead conversations with Matter, Eclipse, Lux and Walden only after the lead narrative and diligence room are consistent.
3. Use strategic CVCs (Samsung, Toyota, Bosch, Qualcomm and TDK) for product-channel, integration and commercialization feedback as well as possible capital.
4. Use AlleyCorp, First Star, Schematic, Dynamo and HCVC for focused syndicate participation where their disclosed or indicated first-check sizes fit.
5. Obtain securities counsel's approval for the outreach channel and exact attachments before sending cold fundraising material under a Rule 506(b) plan. These four-sentence notes are introductory meeting requests, not assurance of securities-law compliance.

## Source register

- Samsung Catalyst team and public deck-submission inbox: https://samsungcatalyst.com/team/raghu-madabushi/ and https://samsungcatalyst.com/
- Playground thesis, team and contact: https://www.playground.vc/ and https://www.playground.vc/playground-blogs/pat-gelsinger-joins-playground-global-as-general-partner
- Lux partner and contact: https://www.luxcapital.com/people/shahin-farshchi and https://www.luxcapital.com/contact
- Eclipse partner and public direct contact: https://eclipse.capital/team/seth-winterroth and https://eclipse.capital/blog/investing-in-technology-for-a-new-era-of-transit
- Matter team and contact: https://www.mattervp.com/team and https://www.mattervp.com/contact
- Walden team, thesis and contact: https://waldencatalyst.com/about, https://waldencatalyst.com/blog/our-team and https://waldencatalyst.com/legal-privacy
- Root Ventures check size, stage, thesis and inbox: https://root.vc/about/ and https://root.vc/
- Sierra team, Physical AI thesis and inbox: https://www.sierraventures.com/team, https://www.sierraventures.com/physical-ai and https://www.sierraventures.com/
- Toyota partner and pitch form: https://www.toyota.ventures/submit-pitch.html
- Bosch team and contact: https://bosch.ventures/team/ and https://bosch.ventures/legal/
- Qualcomm team and Varsha profile: https://www.qualcommventures.com/team/ and https://www.qualcommventures.com/team/varsha-tagare/
- TDK team, contact and EdgeCortix investment: https://tdk-ventures.com/team/, https://tdk-ventures.com/contact/ and https://tdk-ventures.com/news/announcements/tdk-ventures-invests-in-edgecortix-to-accelerate-global-expansion-and-edge-ai-processing-platform/
- Celesta semiconductor focus, team and contact: https://www.celesta.vc/focus-areas/semiconductors, https://www.celesta.vc/people and https://www.celesta.vc/contact
- Construct team and public partner emails: https://www.constructcap.com/
- AlleyCorp robotics thesis and check size: https://alleycorp.com/verticals/deep-tech/ and https://alleycorp.com/companies/abe-murray/
- First Star thesis and Drew Volpe public contact/check profile: https://firststar.vc/about and https://mercury.com/investor-database/drew-volpe
- Schematic thesis and average check: https://www.schematicventures.com/
- Dynamo thesis, first-check range and inbox: https://www.dynamo.vc/about
- Mayfield AI Start partner and first-check range: https://www.mayfield.com/team/vijay-reddy/ and https://www.mayfield.com/ai-start-pathfinders/
- HCVC team and partner contact: https://www.hcvc.co/ and https://fundraisingfox.com/people/aymerik-renard-hcvc
- Rule 506(b) reference: https://www.sec.gov/resources-small-businesses/exempt-offerings/private-placements-rule-506b

**Status:** This package is a research and drafting artifact. No investor was contacted, no pitch was sent, and no financing transaction was initiated.
