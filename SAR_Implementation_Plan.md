# SAR Agentic System — Implementation Plan

> **Based on:** `SAR_Agentic_System_Implementation.md` + `ARCHITECTURE.md`  
> **Governing constraint:** The SAR system is a **consumer** of the AML Topology Detection System — agents call its REST API; they never re-implement detection logic.  
> **LLM backbone:** Mistral (already in use in this project)  
> **Stack compatibility:** Python / Flask / Redis / PyTorch / LightGBM / PostgreSQL — consistent with the existing AML codebase.

---

## Table of Contents

1. [Critical Path Summary](#1-critical-path-summary)
2. [Agent Dependency Graph](#2-agent-dependency-graph)
3. [Technology Stack](#3-technology-stack)
4. [Team Structure](#4-team-structure)
5. [Implementation Phases](#5-implementation-phases)
   - Phase 0: Foundation Infrastructure
   - Phase 1: Detection Pipeline Integration Layer
   - Phase 2: Pre-L1 Agents (Tier 1)
   - Phase 3: L1 Triage + SP-1 Gate (Tier 2)
   - Phase 4: L2 Support Agents — Parallel (Tier 3)
   - Phase 5: L2 Core Investigation + SP-2 Gate (Tier 4)
   - Phase 6: L3 Review Cluster + SP-3 Gate (Tier 5)
   - Phase 7: Filing + Post-Filing + SP-4/SP-5 (Tier 6)
   - Phase 8: Governance & Reporting Agent (Tier 7)
   - Phase 9: Integration, Compliance & Regulatory Testing
   - Phase 10: Pilot Deployment & Go-Live
6. [Cross-Phase Concerns](#6-cross-phase-concerns)
7. [Testing Strategy](#7-testing-strategy)
8. [Go-Live Criteria & Rollback Plan](#8-go-live-criteria--rollback-plan)
9. [Risk Register](#9-risk-register)
10. [Milestone Summary](#10-milestone-summary)

---

## 1. Critical Path Summary

The following phases are **on the critical path** — delays here propagate to every subsequent phase:

```
Phase 0 (Infrastructure) ──► Phase 1 (API Integration) ──► Phase 2 (Pre-L1 Agents)
     │                              │
     │                    This is the longest single dependency chain.
     │                    Nothing in L1, L2, or L3 can proceed until
     │                    Phase 1 is stable and tested.
     ▼
Phase 3 (L1 + SP-1) ──► Phase 4 (L2 Support, parallel) ──► Phase 5 (L2 Core + SP-2)
                                                                   │
                                                            Phase 6 (L3 + SP-3)
                                                                   │
                                                            Phase 7 (Filing + Monitor)
                                                                   │
                                                            Phase 9 (Testing)
                                                                   │
                                                            Phase 10 (Go-Live)
```

**Non-critical path (can be built in parallel with Phases 3–7):**
- Phase 4 agents (KYC, Adverse Media, Network Analysis) are parallelisable with each other
- Phase 8 (Governance Agent) can be built in parallel with Phase 7
- Vector DB seeding (cold memory) can run concurrently with Phase 5

---

## 2. Agent Dependency Graph

Agents are grouped into build tiers. A tier cannot be released to staging until all tiers it depends on are stable.

```
TIER 0 — Infrastructure (no agents; pure platform)
  ├── Orchestration runtime
  ├── Memory subsystem (Redis + PostgreSQL + SQLite read + Vector DB + Episodic)
  ├── Sync-point engine (SP-1 through SP-5)
  ├── Human-in-Loop (HIL) interface
  ├── Audit trail writer (append-only event bus)
  ├── Model version capture middleware
  └── Event bus (Redis Streams)

TIER 1 — Pre-L1 Autonomous (consume AML REST API only)
  ├── Agent 1: Alert Ingestion & Scoring Agent
  ├── Agent 2: Pre-Triage LSTM Early Warning Agent
  └── Agent 3: Typology Classifier Agent

TIER 2 — L1 Gate (depends on Tier 1 output + SP-1 HIL)
  └── Agent 4: L1 Triage Agent

TIER 3 — L2 Support (parallel; depend on SP-1 approval)
  ├── Agent 5: KYC Profile Agent
  ├── Agent 6: Adverse Media & Sanctions Agent
  ├── Agent 8: Network Analysis & Entity Resolution Agent  ← calls /graph/analyze
  └── Agent 9: RFI Agent (conditional; invoked by L2 Investigation Agent)

TIER 4 — L2 Core (depends on all Tier 3 agents joining + SP-2 HIL)
  └── Agent 7: L2 Investigation Agent

TIER 5 — L3 Review (depends on SP-2 approval)
  ├── Agent 10: L3 Narrative Drafting Agent
  ├── Agent 11: L3 Quality Control Agent
  └── Agent 12: Jurisdiction & Regulatory Router Agent

TIER 6 — Filing & Monitoring (depends on SP-3 MLRO approval)
  ├── Agent 13: Filing Agent
  └── Agent 14: Post-Filing Monitor Agent

TIER 7 — Program Governance (depends on Tier 6; reads metrics.db)
  └── Agent 15: Governance & Reporting Agent
```

---

## 3. Technology Stack

All choices are consistent with the existing AML Topology Detection System codebase.

### 3.1 Core Runtime

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Language | Python 3.11+ | Consistent with AML system |
| Agent orchestration | LangGraph (stateful graph runtime) | Native support for long-running, resumable agent workflows; sync-point maps to LangGraph checkpoints |
| LLM backbone | Mistral API (already in use) | Project-standard; system prompts are already written for it |
| Agent communication | Redis Streams (event bus) | Already used for embedding cache; low-latency pub/sub for agent handovers |
| REST API (SAR service) | Flask | Consistent with `inference_api.py` in AML system |

### 3.2 Memory Subsystem

| Layer | Technology | Role |
|-------|-----------|------|
| Hot (Layer 1) | Redis | Active case state + GNN Embedding Cache (shared with AML system) |
| Warm SAR (Layer 2) | PostgreSQL + SQLAlchemy | Case records, sync-point snapshots, audit trail, model version blocks |
| Warm Metrics (Layer 3) | SQLite `metrics.db` | READ-ONLY access to AML system operational metrics |
| Cold (Layer 4) | pgvector (PostgreSQL extension) | Semantic embeddings of past SAR narratives + regulatory docs |
| Episodic (Layer 5) | PostgreSQL JSONB table | Per-agent reasoning traces, decision rationale, intermediate notes |

> **pgvector** is preferred over a separate Weaviate instance to avoid additional infrastructure; it runs inside the existing PostgreSQL deployment.

### 3.3 Human-in-Loop Interface

| Component | Technology |
|-----------|-----------|
| HIL dashboard | Streamlit (consistent with `dashboard.py`) |
| Approval workflow | Redis-backed token store + webhook notifications |
| SLA countdown | APScheduler (already in `requirements.txt`) |
| Notification | Email / Slack webhook (configurable) |

### 3.4 Filing Integration

| Jurisdiction | Integration Method |
|-------------|-------------------|
| US FinCEN | BSA E-Filing API (XML, FinCEN Form 111) |
| UK NCA | NCA SAR Online API |
| India FIU-IND | goAML REST API (FINGate 2.0), XML schema |

### 3.5 Testing

| Layer | Tool |
|-------|------|
| Unit tests | pytest + pytest-mock |
| Integration tests | pytest + Docker Compose (real Redis, PostgreSQL, AML API mock) |
| Agent behavior tests | LangSmith or custom trace evaluator |
| Regulatory compliance tests | Manual review checklist + automated field validators |
| Load tests | Locust |

---

## 4. Team Structure

| Role | Count | Responsibilities |
|------|-------|----------------|
| Tech Lead / Architect | 1 | Overall system design, phase gating, cross-phase integration decisions |
| Agent Engineers (Python/LLM) | 3 | Build agent system prompts, LangGraph nodes, tool integrations, memory read/write |
| Integration Engineer | 1 | AML REST API client, Redis Streams event bus, PostgreSQL schema, pgvector |
| DevOps / Infra Engineer | 1 | Docker Compose, environment management, Redis/PostgreSQL ops, APScheduler |
| Compliance / Regulatory SME | 1 | Validates SAR narratives, tests FinCEN/NCA/FIU-IND field compliance, reviews MITIGATE rationales |
| QA Engineer | 1 | Test plan execution, regression suite, sync-point failure scenarios |
| **Total** | **8** | |

---

## 5. Implementation Phases

---

### Phase 0 — Foundation Infrastructure

**Goal:** All platform services running; no agent logic yet. Every subsequent phase depends on this.

**Complexity:** HIGH

**Duration estimate:** 3–4 weeks

#### Components

| Component | Description |
|-----------|-------------|
| PostgreSQL schema | `cases`, `sync_points`, `audit_events`, `model_versions`, `rfi_records`, `agent_episodes` tables |
| pgvector extension | Install and configure; create `sar_narrative_embeddings` and `regulatory_docs` vector tables |
| Redis setup | Shared Redis instance; confirm GNN Embedding Cache namespace does not conflict with AML system |
| SQLite read path | Read-only SQLAlchemy connection to `metrics.db`; confirm file permissions with AML system team |
| LangGraph runtime | Base graph definition; checkpoint store wired to PostgreSQL |
| Sync-point engine | SP-1 through SP-5 state machine; blocking / non-blocking classification; SLA timers via APScheduler |
| HIL interface | Streamlit app skeleton; approval token flow; SP interrupt/resume mechanism |
| Audit trail writer | Append-only event publisher (Redis Streams → PostgreSQL consumer); immutability enforced at DB level |
| Model version middleware | Request/response interceptor to capture `X-Model-Version` headers from AML API calls |
| Event bus | Redis Streams channels: `aml.alerts`, `aml.model_retrain`, `sar.case_events`, `sar.hil_requests` |
| Config management | `configs/sar_config.yml` — AML API base URL, Redis URLs, PostgreSQL DSN, filing portal endpoints |

#### Acceptance Criteria

- [ ] All database tables created and migration scripts versioned
- [ ] LangGraph checkpoint round-trip verified (suspend → resume cycle produces identical state)
- [ ] SP-1 blocking interrupt tested: agent pauses, HIL interface shows approval request, resume on approval
- [ ] Audit trail: 3 consecutive events appended, no modification possible (immutability verified)
- [ ] Model version middleware: `X-Model-Version` header captured and stored from a mock AML API call
- [ ] Redis Streams: event published on `aml.alerts`, consumed by a test subscriber
- [ ] Streamlit HIL app loads with mock pending approval

#### Risks

| Risk | Mitigation |
|------|-----------|
| Redis namespace collision with AML system embedding cache | Agree key prefix convention with AML system team before Phase 0 starts |
| SQLite file locking (`metrics.db`) if AML system writes while SAR reads | Open `metrics.db` in read-only WAL mode; never acquire write lock |
| LangGraph version compatibility with Python 3.11 | Pin LangGraph version in `requirements.txt`; test in isolated venv |

---

### Phase 1 — Detection Pipeline Integration Layer

**Goal:** A stable, tested API client for all 5 AML REST endpoints with fallback handling, model version capture, and a contract test suite. This is the only external dependency shared by all 15 agents.

**Complexity:** MEDIUM

**Duration estimate:** 2 weeks

**Prerequisite:** Phase 0 complete (model version middleware, config management)

#### Components

| Component | Description |
|-----------|-------------|
| `aml_client.py` | Python client wrapping all 5 endpoints: `/score/transaction`, `/analyze/sequence`, `/predict/links`, `/graph/analyze`, `/consolidate/risks`, `/health` |
| Retry + fallback logic | Exponential backoff (max 3 retries); per-endpoint fallback behaviour from Section 9 of the spec |
| Response schema validators | Pydantic models for each endpoint response; reject malformed responses before they reach agents |
| Model version capture | Middleware extracts `X-Model-Version` header; writes to `alert_record.model_versions{}` |
| Contract test suite | Tests against a mock AML API (recorded responses from real AML system); covers happy path, timeout, rejection, version header absence |
| Health watchdog | APScheduler job calling `/health` every 60 seconds; publishes `AML_API_DEGRADED` to event bus if 2 consecutive failures |

#### Acceptance Criteria

- [ ] All 5 endpoint calls succeed against a running AML API instance
- [ ] Fallback behaviour verified for each endpoint (mock timeout → correct fallback flag set)
- [ ] Model version extracted and stored correctly from all 5 endpoints
- [ ] Pydantic validation rejects a malformed response (missing `risk_score` field) with a structured error
- [ ] Health watchdog fires `AML_API_DEGRADED` event after 2 simulated failures
- [ ] Contract test suite passes with 100% coverage of response variants

#### Risks

| Risk | Mitigation |
|------|-----------|
| AML API not available in development | Record real API responses into fixture files for contract testing |
| `X-Model-Version` header not present on all endpoints (spec assumption) | Verify with AML system team; add defensive handling (log warning, proceed without version) |

---

### Phase 2 — Pre-L1 Agents (Tier 1)

**Goal:** The three autonomous agents that consume the AML API and produce a scored, classified alert record ready for L1 triage.

**Complexity:** MEDIUM

**Duration estimate:** 3 weeks

**Prerequisite:** Phase 1 complete and tested

#### Agents Built

| Agent | Key Capability |
|-------|---------------|
| Alert Ingestion & Scoring Agent | Calls `/score/transaction` → `/analyze/sequence` → `/consolidate/risks`; assigns priority tier; records model versions; flags `lstm_cold_start` and `gbdt_synthetic_label` |
| Pre-Triage LSTM Early Warning Agent | Polls `/predict/links` every 4 hours; manages watch list (Redis); cold-start exclusion (< 14 days); promotes to active queue when consolidated ≥ 60 |
| Typology Classifier Agent | Maps `phases_flagged` from consolidated risk record to typology labels using detection-method evidence mapping (Section 5.3) |

#### Implementation Notes

- **Alert Ingestion Agent** is the highest-frequency agent (processes every TMS alert). Benchmark against 100k alerts/day throughput target.
- **LSTM Early Warning Agent** uses APScheduler for the 4-hour polling cycle. Watch list state lives in Redis with TTL = 30 days.
- **Typology Classifier Agent** is stateless — reads the consolidated risk record, applies the detection-method mapping table, returns a classification. No LLM call required for standard typologies; LLM is invoked only for `UNCLASSIFIED` cases.

#### Acceptance Criteria

- [ ] Alert Ingestion Agent processes a sample TMS alert and produces a valid scored record with all model versions populated
- [ ] `lstm_cold_start = true` correctly set for an account with 10 days of history
- [ ] `gbdt_synthetic_label = true` present in every alert record
- [ ] LSTM Early Warning Agent: watch list entry created when link_score ≥ 0.70 and consolidated < 60
- [ ] Watch list promotion event fires when promoted account crosses consolidated ≥ 60
- [ ] Watch list expiry fires after 30-day TTL (tested with time mock)
- [ ] Typology Classifier: `structuring` correctly assigned when `fan_in` + `structuring_sequence` both present in evidence
- [ ] `UNCLASSIFIED` flag set when no typology confidence ≥ 0.5

#### Risks

| Risk | Mitigation |
|------|-----------|
| High-volume alert throughput (100k/day) overloads the AML API | Implement request batching where API supports it; add queue depth monitoring |
| LSTM cold-start accounts may be high-risk (new mule accounts) | Mandatory escalation rule for accounts with history_days < 14 AND KYC risk = HIGH |

---

### Phase 3 — L1 Triage Agent + SP-1 Gate (Tier 2)

**Goal:** Implement smart triage with behavioral flag interpretation and the first human-in-loop gate.

**Complexity:** HIGH

**Duration estimate:** 3 weeks

**Prerequisite:** Phase 2 complete; HIL interface from Phase 0 operational

#### Components

| Component | Description |
|-----------|-------------|
| L1 Triage Agent | Implements MITIGATE / ESCALATE logic; interprets all 12 behavioral detector flags; enforces FORCE-ESCALATE rules; notes LSTM cold-start in rationale |
| SP-1 sync point | Blocking checkpoint: ESCALATE decisions AND HIGH/CRITICAL MITIGATE decisions pause for analyst approval |
| MITIGATE archive flow | Closed alerts documented with rationale, stored in PostgreSQL, searchable by case_id |
| ESCALATE handover | Produces SP-1 snapshot + contextual handover packet for L2 cluster |
| Behavioral flag lookup | Configuration-driven mapping of detector names to FORCE-ESCALATE vs. additional-scrutiny classification (Section 13) |
| SLA watchdog | SP-1 SLA = 4 hours; APScheduler alerts supervisor if breached |

#### Implementation Notes

- L1 Triage Agent uses an LLM call to generate the 3–5 sentence rationale. The behavioral flag lookup and MITIGATE/ESCALATE decision tree are **rule-based** (no LLM) for auditability — the LLM only drafts the natural-language rationale.
- The HIL interface must display: consolidated score, priority tier, behavioral flags present, LSTM cold-start status, and top 3 similar past cases (retrieved from cold memory).

#### Acceptance Criteria

- [ ] `detect_money_mules` flag forces ESCALATE even when consolidated score < 60
- [ ] MITIGATE on a CRITICAL alert correctly routes to SP-1b (human review) rather than direct archive
- [ ] SP-1 blocks: L2 cluster does not start until analyst approval token received
- [ ] SP-1 SLA alert fires after 4-hour mock timeout
- [ ] HIL interface displays all required fields (score, tier, behavioral flags, similar cases)
- [ ] MITIGATE rationale references specific data points (transaction IDs, amounts, dates)
- [ ] Human override requires ≥ 20-character reason; override logged to audit trail

#### Risks

| Risk | Mitigation |
|------|-----------|
| Analysts override ESCALATE to MITIGATE without adequate investigation | Override reason mandatory; override events trigger supervisory review queue |
| LLM rationale generation is vague (fails documentation standard) | Add automated rationale quality check: reject rationales < 50 words or missing required data points |

---

### Phase 4 — L2 Support Agents — Parallel (Tier 3)

**Goal:** Build the three parallel support agents that run concurrently after SP-1 approval, feeding the L2 Investigation Agent.

**Complexity:** HIGH

**Duration estimate:** 4 weeks

**Prerequisite:** Phase 3 SP-1 gate stable

#### Agents Built

**Agent 5: KYC Profile Agent**

| Sub-component | Detail |
|--------------|--------|
| KYC API client | Queries core KYC database, CRM, prior alert history, prior SAR filings |
| `history_days` calculation | Per-account; flags `LSTM_INELIGIBLE` for accounts < 14 days |
| Completeness scoring | 0–100%; identifies HIGH_GAP fields |
| Baseline extraction | Pulls 30-day behavioral baseline from temporal predictor output (via `/consolidate/risks` temporal component) |

**Agent 6: Adverse Media & Sanctions Agent**

| Sub-component | Detail |
|--------------|--------|
| Sanctions API clients | OFAC SDN, UN List, EU List — via licensed data providers |
| PEP registry client | Third-party PEP database API |
| Adverse media scraper | News database API (last 36 months primary; 24 months related entities) |
| Corporate registry | OpenCorporates API or equivalent for entity resolution |
| Fuzzy matching | Name-matching for transliterations and aliases (RapidFuzz library) |

**Agent 8: Network Analysis & Entity Resolution Agent**

| Sub-component | Detail |
|--------------|--------|
| Embedding cache check | SHA-256 lookup in GNN Embedding Cache (Redis) before calling `/graph/analyze` |
| `/graph/analyze` client | Calls AML API; parses fan-in/out, cycles, centrality, GNN classifications |
| GNN confidence qualifier | Mandatory AUROC 0.6526 tag on every GNN-derived finding |
| Cycle bound checker | Detects `cycles_found ≈ 500` → `CYCLE_BOUND_APPROACHED` flag |
| Chain depth checker | Detects cycle `chain_length = 6` → `CHAIN_LENGTH_BOUND_REACHED` flag |
| UBO resolution | Corporate registry API calls; flags entities with > 3 nesting layers |
| Velocity analysis | Calculates % of received funds forwarded within 48 hours |

**Agent 9: RFI Agent** (conditional — invoked by L2 Investigation Agent)

| Sub-component | Detail |
|--------------|--------|
| RFI drafter | LLM-generated RFI document; no tipping-off language enforced by prompt constraint |
| RFI tracker | PostgreSQL `rfi_records` table; APScheduler reminders at Day 5 and Day 8 |
| Response parser | Structures incoming RFI responses; publishes resume event to L2 Investigation Agent |

#### Join Logic

After SP-1 approval, KYC, Adverse Media, and Network Analysis agents run **in parallel**. The L2 Investigation Agent waits for a join signal — all three must complete (or timeout with error flag) before L2 starts. Implement as a LangGraph fan-out → fan-in pattern. Max join wait: 4 hours.

#### Acceptance Criteria

- [ ] KYC Profile Agent: completeness score correctly computed; HIGH_GAP items identified for a profile with missing UBO
- [ ] `history_days < 14` → `LSTM_INELIGIBLE` flag present
- [ ] Adverse Media Agent: CONFIRMED_HIT correctly elevates priority to CRITICAL; fuzzy match fires on 1-character name variation
- [ ] Network Analysis Agent: GNN confidence qualifier present on every node classification in output
- [ ] `cycles_found = 500` → `CYCLE_BOUND_APPROACHED = true`
- [ ] Embedding cache hit skips recomputation (verified via cache hit counter)
- [ ] RFI Agent: RFI document contains no language revealing SAR investigation (compliance review)
- [ ] RFI Day-5 reminder fires (tested with APScheduler time mock)
- [ ] Fan-out → fan-in join: L2 Investigation Agent does not start until all 3 agents signal complete

#### Risks

| Risk | Mitigation |
|------|-----------|
| Third-party sanctions/PEP APIs have rate limits | Implement rate limiter + request queue; cache results per entity per 24 hours |
| `/graph/analyze` slow for large graphs (500ms–2s per call) | Async call with timeout; cache network graph per case for duration of investigation |
| RFI tipping-off — LLM generates inappropriate language | Automated tipping-off classifier (keyword check + LLM judge) runs before every RFI is sent |

---

### Phase 5 — L2 Core Investigation + SP-2 Gate (Tier 4)

**Goal:** The central forensic investigation engine — synthesises all L2 support agent outputs into a case file with mandatory detection bounds disclosures and issues a FILE/NO-FILE recommendation.

**Complexity:** VERY HIGH

**Duration estimate:** 5 weeks

**Prerequisite:** Phase 4 complete; join logic verified

#### Components

| Component | Description |
|-----------|-------------|
| L2 Investigation Agent | Full forensic analysis per typology path (structuring, layering, mule network, bust-out, synthetic identity); enforces all 4 detection bounds disclosures |
| Typology investigation sub-flows | Separate LangGraph sub-graphs for each primary typology: structuring path, cycle-layering path, mule-network path, account-compromise path |
| Detection bounds enforcer | Validates that cycle detection disclosure block is present in case file before recommendation is issued |
| Similar case retrieval | pgvector semantic search on closed case summaries (top-3); passed to L2 agent in context |
| Bayesian baseline reference | Temporal predictor's per-account baseline (from KYC Profile Agent output); sigma-deviation calculation |
| RFI integration | L2 agent can invoke RFI Agent (Tier 3) mid-investigation; suspends and waits for resume event |
| SP-2 sync point | Blocking checkpoint: FILE/NO-FILE recommendation pauses for senior investigator approval |
| HIL-2 interface | Displays: consolidated score, typology, GNN caveats, cycle bound flags, detection bounds, model caveats, recommendation, similar cases, regulatory deadline |
| SP-2 SLA watchdog | 48-hour SLA; escalates to senior investigator on breach |

#### Implementation Notes

- The L2 Investigation Agent is the most complex agent. Use a **structured output schema** (Pydantic) for the case file — the LLM must populate every required field or the output is rejected and re-generated.
- Detection bounds disclosure is **mandatory and programmatically enforced** — a missing disclosure block causes the case file to be rejected before it reaches SP-2.
- The RFI suspension/resume cycle is a distinct LangGraph interrupt: the graph serialises to PostgreSQL, the RFI Agent runs, the resume event deserialises the graph and continues from the suspension point.

#### Acceptance Criteria

- [ ] Structuring path: 14-deposit structuring scenario produces correct case file with fan-in evidence, total amount, velocity, and branch locations
- [ ] Cycle-layering path: 3-cycle graph produces case file with all cycles listed + bound flags
- [ ] Mule-network path: GNN findings carry AUROC 0.6526 qualifier; not sole basis for recommendation
- [ ] All 4 detection bounds disclosures present in every case file (automated check)
- [ ] RFI suspension: L2 agent suspends, RFI sent, agent resumes after response, resumes from correct state
- [ ] Similar cases: top-3 semantic search results returned and cited in case file
- [ ] SP-2 blocks correctly: Filing Agent does not receive case until investigator approval
- [ ] GBDT-only evidence rejected: recommendation cannot be FILE if GBDT is the sole signal
- [ ] HIL-2 model caveats displayed for CRITICAL cases

#### Risks

| Risk | Mitigation |
|------|-----------|
| LLM hallucination in case file (fabricated transaction IDs or amounts) | Structured output with Pydantic validation against source transaction data; reject any field that cannot be traced to a source record |
| RFI suspension leaves case in limbo beyond 30-day review window | RFI max wait = 10 business days; if expired, L2 agent auto-resumes with non-response documented |
| Investigation exceeds 30-day L2 window (30-30-30 rule) | Governance Agent monitors deadline; alerts at Day 25 |

---

### Phase 6 — L3 Review Cluster + SP-3 Gate (Tier 5)

**Goal:** Build the three L3 agents that produce a compliant, quality-controlled SAR narrative and route to MLRO sign-off.

**Complexity:** HIGH

**Duration estimate:** 4 weeks

**Prerequisite:** Phase 5 complete; cold memory (pgvector) seeded with past SAR narratives and regulatory guidance documents

#### Agents Built

**Agent 12: Jurisdiction & Regulatory Router Agent**

Determines filing jurisdiction(s), deadlines, portals, and DAML flag. Runs first (output feeds Narrative Agent).

| Sub-component | Detail |
|--------------|--------|
| Jurisdiction classifier | Rule-based: maps transaction geography to applicable jurisdictions |
| Deadline calculator | Date arithmetic from suspicion date; outputs ISO 8601 deadline per jurisdiction |
| DAML flag | UK-specific: set `DAML_REQUIRED = true` if pre-transaction SAR |
| Multi-jurisdiction coordinator | Sequences filing order by earliest deadline |

**Agent 10: L3 Narrative Drafting Agent**

| Sub-component | Detail |
|--------------|--------|
| Cold memory retrieval | pgvector semantic search: top-3 similar approved SAR narratives |
| Regulatory guidance retrieval | pgvector search: jurisdiction-specific narrative requirements |
| 5W structure enforcer | LangGraph structured output validates presence of all 5 sections |
| GNN caveat injector | Automatically inserts AUROC 0.6526 qualifier when GNN evidence cited |
| LSTM lead-time injector | Inserts `early_warning_lead_days` in Introduction if LSTM watch was raised |
| Cycle bound injector | Inserts bound disclosure in Modus Operandi if `CYCLE_BOUND_APPROACHED = true` |
| Tipping-off checker | Automated scan of draft; rejects if SAR-revealing language detected |

**Agent 11: L3 Quality Control Agent**

| Sub-component | Detail |
|--------------|--------|
| Critical field validator | 9 BLOCKING fields checked; any missing → FAIL |
| Narrative quality checker | 12 NON-BLOCKING items; 3+ → CONDITIONAL_PASS |
| Model version drift detector | Compares `model_versions_at_ingestion` vs. `model_versions_at_filing`; flags drift > version |
| Score delta calculator | If drift detected: re-scores under new model version; computes delta |
| Jurisdiction field validator | US/UK/India specific critical field checks |
| QC feedback loop | FAIL → returns to Narrative Agent with structured diff; max 2 loop iterations before human escalation |

#### Cold Memory Seeding (prerequisite for this phase)

Before the Narrative Agent can operate, the Vector DB must be seeded:

| Dataset | Source | Volume |
|---------|--------|--------|
| Past SAR narratives | Historical SAR archive (de-identified) | Minimum 200 narratives |
| FinCEN narrative guidance | FinCEN SAR Activity Review publications | 5–10 documents |
| NCA narrative guidance | NCA SAR reporter's guide | 3–5 documents |
| FIU-IND guidance | goAML reporting guidelines | 3–5 documents |
| Typology guidance | FATF typology reports | 10–20 documents |

#### SP-3 Gate

SP-3 is the hardest human gate: MLRO or senior compliance officer must approve. The HIL-3 interface must display the full SAR narrative, QC report, model version drift status, and regulatory deadline. **The system can never auto-file — SP-3 is always blocking with no timeout auto-proceed.**

#### Acceptance Criteria

- [ ] Jurisdiction Router: US/UK/India routing correct for 3 test cases; DAML flag set correctly for UK pre-transaction case
- [ ] Narrative Agent: all 5W sections present in every draft
- [ ] GNN caveat present in narrative when GNN evidence cited (automated check)
- [ ] LSTM lead-time present in Introduction when `early_warning_lead_days` populated
- [ ] QC: BLOCKING field missing → FAIL; narrative correctly returned to Narrative Agent
- [ ] QC: model version drift detected when versions intentionally differ between ingestion and filing
- [ ] QC: score delta > 10 points → MODEL_VERSION_DRIFT escalated to MLRO (non-auto-resolve)
- [ ] Tipping-off checker: draft containing "SAR investigation" fails check
- [ ] SP-3 never auto-proceeds on timeout; Compliance Director escalation fires instead
- [ ] Cold memory retrieval: top-3 similar narratives returned in < 500ms for a test query

#### Risks

| Risk | Mitigation |
|------|-----------|
| Insufficient historical SAR narratives for cold memory seeding | Use regulatory typology case studies as supplementary seeding; quality over quantity |
| MLRO SLA (24 hours) breach in high-volume periods | Implement MLRO delegate escalation; allow pre-authorised Compliance Director to act as deputy |
| QC feedback loop infinite cycle | Hard limit: 2 QC-to-Narrative loops before mandatory human escalation; third loop blocked |

---

### Phase 7 — Filing + Post-Filing + SP-4/SP-5 (Tier 6)

**Goal:** Regulatory submission to FinCEN/NCA/FIU-IND; post-filing monitoring with model drift detection.

**Complexity:** HIGH

**Duration estimate:** 4 weeks

**Prerequisite:** Phase 6 complete; filing portal credentials and sandbox access obtained

#### Agents Built

**Agent 13: Filing Agent**

| Sub-component | Detail |
|--------------|--------|
| Pre-filing validation | SP-3 token, QC status, `model_version_drift = false`, deadline check |
| FinCEN XML generator | FinCEN Form 111 XML from form fields JSON; BSA E-Filing API client |
| NCA SAR submitter | NCA SAR Online API client; DAML request flow (7-day moratorium tracker) |
| FIU-IND goAML submitter | goAML XML schema generator; FINGate 2.0 API client; CTR/CBWTR conditional filing |
| Model version evidence block | Records `model_versions_at_ingestion` + `model_versions_at_filing` + PPO retrain cycle count |
| Rejection handler | Parses regulatory error codes; routes to QC Agent for correction; max 3 retry attempts |
| SP-4 trigger | Auto-fires after successful filing confirmation received |

**Agent 14: Post-Filing Monitor Agent**

| Sub-component | Detail |
|--------------|--------|
| Scheduled risk re-scoring | Calls `/consolidate/risks` daily (CRITICAL/HIGH) or weekly (MEDIUM) |
| Continuing activity detector | Checks against 5 criteria from spec (same pattern, new typology, 50% volume increase, new related entities) |
| Model drift monitor | Listens to `aml.model_retrain` event bus channel; re-scores on model version change |
| Delta calculator | Computes `|new_score − filed_score|`; flags `MODEL_DRIFT_DELTA` if > 15 points |
| Score reversal handler | If score drops below 40: SP-5 triggered; MLRO notified; SAR not invalidated |
| Account closure assessor | Applies RECOMMEND_CLOSURE / MONITOR_CONTINUE / ESCALATE_TO_L3 logic |
| SP-5 trigger | Fires on continuing activity recommendation or score reversal |

#### Filing Sandbox Testing

Before production filing, all three regulatory portal integrations must be tested in sandbox/UAT environments:

| Portal | Sandbox Environment |
|--------|-------------------|
| FinCEN BSA E-Filing | FinCEN BSA E-Filing test environment |
| NCA SAR Online | NCA UAT portal (request access from NCA UKFIU) |
| FIU-IND goAML | goAML UAT sandbox (FIU-IND test instance) |

#### Acceptance Criteria

- [ ] Filing Agent: successful FinCEN Form 111 XML submission in sandbox; BSA ID returned and stored
- [ ] Filing Agent: NCA DAML request submitted; 7-day moratorium timer starts
- [ ] Filing Agent: goAML XML submission in sandbox; acknowledgment number stored
- [ ] `model_version_drift = true` in QC report halts filing; MLRO notification sent
- [ ] Model version evidence block present in every SAR case record post-filing
- [ ] Post-Filing Monitor: MODEL_DRIFT_DELTA fired when model version changes and delta > 15 points
- [ ] Score reversal (CRITICAL → MEDIUM): SP-5 triggered; MLRO notified; case not auto-closed
- [ ] Continuing activity detected after 45-day wait: new L2 case created correctly
- [ ] SP-4 auto-fires on filing confirmation; no human approval required
- [ ] Rejection handler: FinCEN error code parsed; case routed to QC with structured error

#### Risks

| Risk | Mitigation |
|------|-----------|
| Regulatory sandbox access delays (NCA, FIU-IND) | Begin sandbox access requests at Phase 5 start; do not wait until Phase 7 |
| DAML 7-day moratorium not tracked correctly | APScheduler job with PostgreSQL-backed moratorium record; alert on Day 6 if no NCA response |
| Model drift mid-case invalidating filed SAR | Drift does not invalidate filed SAR (spec confirmed); evidence block records both version states |

---

### Phase 8 — Governance & Reporting Agent (Tier 7)

**Goal:** Program-level analytics, board reporting, metrics.db integration, and audit readiness.

**Complexity:** MEDIUM

**Duration estimate:** 2 weeks

**Prerequisite:** Phase 7 complete; at least one end-to-end case completed to generate data

#### Components

| Component | Description |
|-----------|-------------|
| `metrics.db` reader | Read-only SQLAlchemy connection; queries per-model detection counts, AUROC trend, latency |
| Board report generator | LLM-generated quarterly report from aggregated case data; structured sections per spec |
| Deadline dashboard | All active cases with filing deadlines; 7-day warning flags |
| Audit readiness checker | Validates: all closed cases have rationale; all filed SARs have model version blocks; all agent logs complete |
| Policy review trigger | Flags AML procedures > 12 months old; surfaces PPO-generated evasion patterns not in current rules |
| Model performance reporter | AUROC trend from metrics.db; flags > 5% deviation from deployed AUROC |

#### Acceptance Criteria

- [ ] `metrics.db` read succeeds; GBDT AUROC retrieved and displayed in board report
- [ ] Deadline dashboard shows correct days-remaining for 3 test cases
- [ ] Audit readiness report identifies a case with missing model version block
- [ ] Policy review trigger fires for a procedure with `last_reviewed > 12 months` ago
- [ ] Board report contains all required sections (alert volumes, typology breakdown, timeliness, AI/human split)

---

### Phase 9 — Integration, Compliance & Regulatory Testing

**Goal:** Full end-to-end testing of all 15 agents across the complete SAR lifecycle; regulatory compliance validation for all three jurisdictions.

**Complexity:** VERY HIGH

**Duration estimate:** 5 weeks

**Prerequisite:** All agents (Phases 0–8) complete

#### Test Scenarios

**Scenario 1 — US Structuring Case (30-30-30 compliance)**
- 14 structured deposits below $10K
- fan_in + structuring_sequence signals
- LSTM early warning raised 13 days prior
- GNN mule classification (must carry caveat)
- RFI issued and responded to
- FinCEN Form 111 filing in sandbox
- Validates: LSTM lead time in narrative, GNN caveat, detection bounds disclosure, 30-day deadline met

**Scenario 2 — UK Pre-Transaction DAML Case**
- Wire transfer to high-risk jurisdiction not yet executed
- NCA DAML request required before transaction proceeds
- 7-day moratorium timer
- Validates: DAML flag, moratorium countdown, NCA filing in sandbox

**Scenario 3 — India Multi-Report Case (STR + CTR + CBWTR)**
- Cash deposits > 10 lakh INR + cross-border wire > 5 lakh INR
- 7-day FIU-IND deadline
- goAML XML + CTR + CBWTR all generated
- Validates: multi-report filing, 7-day deadline, goAML sandbox

**Scenario 4 — LSTM Cold Start Account**
- Account < 14 days old, HIGH KYC risk
- LSTM component absent (25% of score missing)
- Validates: cold-start flag throughout, mandatory escalation, narrative disclosure

**Scenario 5 — Cycle Detection Bound Approached**
- Dense layering network producing 498+ cycles
- Chain length = 6 hops
- Validates: CYCLE_BOUND_APPROACHED flag, manual review recommendation in case file

**Scenario 6 — Model Version Drift Mid-Case**
- Adversarial retraining completes between ingestion and L3 review
- Score delta > 10 points
- Validates: QC drift detection, MLRO escalation, dual version block in evidence

**Scenario 7 — Continuing Activity SAR (Post-Filing)**
- First SAR filed; same pattern continues 60 days later
- New L2 case created; model drift delta checked
- Validates: SP-5 trigger, new case creation, audit trail continuity

**Scenario 8 — Human Override Cascade**
- L1 agent recommends MITIGATE; analyst overrides to ESCALATE
- Override reason < 20 characters → blocked
- Valid override reason → recorded; L2 investigation proceeds
- Validates: override flow, audit trail, minimum reason enforcement

#### Regulatory Compliance Checklist

| Requirement | Validated By |
|------------|-------------|
| FinCEN critical fields all populated | QC Agent automated check + Compliance SME manual review |
| SAR filed within 30/60-day window | Deadline tracker + Governance Agent |
| UK DAML 7-day moratorium respected | APScheduler timer + manual review |
| India STR filed within 7 days | Deadline tracker |
| No tipping-off language in any narrative | Automated tipping-off checker + Compliance SME review |
| 5W narrative structure complete | QC structured output validation |
| GNN caveat present when GNN evidence cited | Automated field check |
| GBDT synthetic label disclosed | Automated field check |
| Model versions recorded in every SAR | Post-filing audit check |
| Audit trail immutable (no edits) | DB constraint test: attempt UPDATE on audit_events → rejected |
| 5-year retention confirmed | PostgreSQL table TTL configuration review |

#### Performance Benchmarks

| Metric | Target |
|--------|--------|
| Alert ingestion throughput | ≥ 100,000 alerts/day |
| L1 triage latency (automated) | < 2 minutes per alert |
| L2 investigation completion | < 30 days (30-30-30 rule) |
| L3 narrative generation | < 5 minutes |
| SP-3 to filing | < 30 days from L3 completion |
| Filing submission latency | < 60 seconds per filing |
| Post-filing monitoring check | < 30 seconds per account per cycle |

---

### Phase 10 — Pilot Deployment & Go-Live

**Goal:** Controlled production rollout with a subset of real alerts; full go-live after pilot validation.

**Complexity:** HIGH

**Duration estimate:** 4 weeks (pilot) + 2 weeks (go-live)

**Prerequisite:** Phase 9 complete with all acceptance criteria met

#### Pilot Design

| Parameter | Setting |
|-----------|---------|
| Alert volume | 5% of production TMS alert feed |
| Jurisdictions in scope | US only (FinCEN) in pilot |
| Agents in scope | All 15 agents |
| Human review | All SP-1 through SP-5 gates manned by compliance team |
| Parallel run | Existing manual process runs in parallel; compare outcomes |
| Pilot duration | 30 days (captures at least one full 30-day review cycle) |

#### Pilot Success Criteria

- [ ] ≥ 95% of alerts processed without system error
- [ ] Zero missed filing deadlines in pilot period
- [ ] All SP-3 gates resolved by MLRO within 24-hour SLA
- [ ] Zero tipping-off incidents (adverse media or tipping-off checker firing in production)
- [ ] Model version blocks present in 100% of filed SARs
- [ ] Agent-vs-human agreement rate on FILE/NO-FILE ≥ 80% (used for calibration, not a hard gate)
- [ ] No MODEL_VERSION_DRIFT escalations unresolved > 48 hours

#### Go-Live Criteria

| Criterion | Threshold |
|-----------|---------|
| Pilot success criteria met | All of the above |
| Regulatory sandbox filing tested | All 3 jurisdictions (US, UK, India) |
| MLRO sign-off on system | Written approval from MLRO |
| Compliance Director sign-off | Written approval |
| Audit trail reviewed | Internal audit sign-off |
| Rollback plan documented and tested | Runbook executed in staging |

---

## 6. Cross-Phase Concerns

### 6.1 Tipping-Off Prevention (all phases)

Every agent that generates text output (RFI Agent, L1 Triage rationale, L3 Narrative Agent) must pass through the tipping-off classifier before any output leaves the SAR system boundary. Implement as a reusable middleware function applied at every agent output boundary.

### 6.2 Data Minimisation and PII (all phases)

Consistent with ARCHITECTURE.md's GDPR note: embeddings must not store raw PII. In the SAR context:
- Case records store customer_id (not name) as the primary key; name stored in an encrypted field
- Narrative text is never sent to external services in clear text
- pgvector embeddings are generated from anonymised case summaries

### 6.3 Adversarial Retraining Events (Phases 7+)

The event bus channel `aml.model_retrain` must be consumed by the Post-Filing Monitor Agent and the Governance Agent. Any new model version triggers:
1. Post-Filing Monitor: re-scores all active monitored entities
2. Governance Agent: logs new version to model performance report
3. QC Agent: updates its "current model versions" reference for drift detection

### 6.4 Regulatory Change Management

FinCEN, NCA, and FIU-IND guidance changes regularly. Implement a regulatory update process:
- Cold memory regulatory documents version-controlled in PostgreSQL with effective dates
- Jurisdiction Router Agent reads the version effective at case creation date
- Governance Agent flags when a guidance document is > 12 months old

---

## 7. Testing Strategy

### 7.1 Unit Tests (per agent, per phase)

- Each agent function tested in isolation with mocked dependencies
- LLM calls mocked with recorded responses (LangSmith trace fixtures)
- All rule-based decision trees (FORCE-ESCALATE, MITIGATE criteria) tested exhaustively
- Coverage target: ≥ 90% for rule-based logic; ≥ 75% for LLM-dependent paths

### 7.2 Integration Tests (per phase boundary)

- Real Redis and PostgreSQL in Docker Compose
- AML API mocked with fixture responses (real recorded API responses)
- Sync-point suspend/resume round-trip tested
- HIL approval flow tested (token issue → token consume → agent resume)

### 7.3 Contract Tests (Phase 1, maintained throughout)

- AML API contract pinned to recorded response fixtures
- Any AML API update triggers contract test re-run
- Failures block deployment of dependent agents

### 7.4 End-to-End Scenario Tests (Phase 9)

- 8 scenarios above, run against full agent stack
- Regulatory portal sandbox submissions validated
- Timing tested against 30-30-30 rule constraints

### 7.5 Adversarial / Chaos Tests (Phase 9)

- Kill the AML API mid-case; verify fallback flags set correctly; verify agent resumes after recovery
- Simulate model version change mid-case; verify drift detection and MLRO escalation
- Inject a tipping-off phrase into an LLM response; verify checker blocks it
- Attempt to modify an audit trail record; verify DB constraint rejects it

### 7.6 Load Tests (Phase 9)

- Locust test: 100,000 alerts/day throughput against Alert Ingestion Agent
- Concurrent SP-1 approvals: 50 simultaneous analyst approval sessions
- pgvector query latency: narrative similarity search < 500ms at 10,000 stored narratives

---

## 8. Go-Live Criteria & Rollback Plan

### 8.1 Go-Live Criteria (summary)

| Gate | Criterion |
|------|----------|
| Technical | All Phase 9 acceptance criteria met; all 8 scenarios pass |
| Regulatory | FinCEN, NCA, FIU-IND sandbox filings successful |
| Governance | MLRO and Compliance Director written sign-off |
| Audit | Internal audit sign-off on audit trail immutability and retention |
| Performance | All Phase 9 benchmarks met |
| Pilot | All pilot success criteria met |

### 8.2 Rollback Plan

| Trigger | Rollback Action |
|---------|----------------|
| > 2% of filing submissions rejected by regulator | Halt Filing Agent; route to manual filing process; investigate rejection pattern |
| MODEL_VERSION_DRIFT > 20 points on > 10% of active cases | Pause Post-Filing Monitor re-scoring; freeze model versions; alert AML system team |
| SP-3 gate failure (MLRO unable to access HIL interface) | Manual approval process: MLRO signs paper form; Compliance team triggers SP-3 manually via admin tool |
| Database corruption in audit trail | Restore from point-in-time backup (PostgreSQL WAL); replay events from Redis Streams archive |
| AML API down > 2 hours | Halt alert ingestion; queue TMS alerts in Redis; resume when API restored; SLA impact assessed by Governance Agent |
| Critical tipping-off incident | Immediately suspend all outbound communications (RFI Agent, HIL notifications); legal and compliance review; resume after remediation |

---

## 9. Risk Register

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|-----------|
| AML API breaking change invalidates integration | MEDIUM | HIGH | Contract test suite pinned to API version; change control agreement with AML team |
| Regulatory sandbox access delays (NCA, FIU-IND) | HIGH | HIGH | Start access requests at Phase 5; build mock filing clients for parallel development |
| LLM narrative hallucination reaching regulator | LOW | CRITICAL | Structured output validation; Compliance SME review at every SP-3; never auto-file |
| GBDT synthetic labels cause systematic false positives in production | MEDIUM | HIGH | Track real-world FILE/NO-FILE outcomes; trigger real-data retraining when 500 real cases accumulated |
| GNN low AUROC causes mule account misclassification | MEDIUM | MEDIUM | GNN never sole basis for SAR; mandatory corroborating signal required |
| Redis namespace collision with AML system | LOW | HIGH | Prefix agreement before Phase 0; namespace isolation enforced in config |
| Cycle detection bounds miss long-chain layering schemes | MEDIUM | MEDIUM | CYCLE_BOUND_APPROACHED flag triggers manual extended review; AML team informed to consider raising max_k |
| LSTM cold start for new mule accounts (highest risk) | HIGH | HIGH | Mandatory escalation for any account < 14 days + HIGH KYC risk |
| 30-30-30 deadline breach due to RFI delay | MEDIUM | HIGH | RFI max wait = 10 days; L2 proceeds without response if expired; deadline tracked by Governance Agent |
| Model version drift causes regulatory defensibility challenge | LOW | HIGH | Model version evidence block in every SAR; dual version recorded; MLRO notified of any drift |

---

## 10. Milestone Summary

| Milestone | Phase | Deliverable |
|-----------|-------|-------------|
| **M0** | Phase 0 complete | Infrastructure running; sync-point engine verified; HIL interface operational |
| **M1** | Phase 1 complete | AML API client stable; contract tests passing; fallback verified |
| **M2** | Phase 2 complete | 3 Pre-L1 agents operational; LSTM watch list functional |
| **M3** | Phase 3 complete | L1 Triage + SP-1 gate live; first human approval round-trip tested |
| **M4** | Phase 4 complete | All L2 support agents built; fan-out/fan-in join verified |
| **M5** | Phase 5 complete | L2 Investigation Agent operational; detection bounds disclosure enforced; RFI flow verified |
| **M6** | Phase 6 complete | L3 narrative + QC + jurisdiction routing live; cold memory seeded; SP-3 gate tested |
| **M7** | Phase 7 complete | Filing in all 3 jurisdiction sandboxes; post-filing monitoring with drift detection live |
| **M8** | Phase 8 complete | Governance Agent reporting; metrics.db integration verified |
| **M9** | Phase 9 complete | All 8 test scenarios pass; regulatory compliance checklist signed off; performance benchmarks met |
| **M10** | Phase 10 — Pilot end | Pilot success criteria met; MLRO and Compliance Director sign-off obtained |
| **M11** | Phase 10 — Go-Live | Full production deployment; all jurisdictions live; rollback plan tested |

---

### Approximate Timeline

```
Week  1–4:   Phase 0 — Foundation Infrastructure
Week  5–6:   Phase 1 — Detection Pipeline Integration
Week  7–9:   Phase 2 — Pre-L1 Agents
Week 10–12:  Phase 3 — L1 Triage + SP-1
Week 13–16:  Phase 4 — L2 Support Agents (parallel with cold memory seeding)
Week 17–21:  Phase 5 — L2 Core Investigation + SP-2
Week 22–25:  Phase 6 — L3 Review Cluster + SP-3
Week 26–29:  Phase 7 — Filing + Post-Filing + SP-4/SP-5
Week 30–31:  Phase 8 — Governance Agent
Week 32–36:  Phase 9 — Integration & Regulatory Testing
Week 37–40:  Phase 10 — Pilot (30 days)
Week 41–42:  Phase 10 — Go-Live hardening
Week 43:     Production Go-Live
```

**Total estimated duration: ~43 weeks from Phase 0 start**

*Actual timeline will depend on regulatory sandbox access lead times (NCA and FIU-IND can take 4–6 weeks to provision), availability of historical SAR narratives for cold memory seeding, and MLRO/Compliance Director availability for pilot review.*

---

*This implementation plan must be reviewed by the MLRO and Compliance Director before Phase 0 begins. Any changes to phase scope or acceptance criteria require written sign-off.*

*Last updated: 2026-04-06*
