# SAR Agentic System — Complete Implementation Specification

> **Scope:** End-to-end agentic implementation of the Suspicious Activity Report (SAR) lifecycle in global banking, covering L1 Triage → L2 Investigation → L3 Decisioning → Filing → Post-Filing Monitoring.  
> **Design Principles:** Long-running, stateful, auditable, jurisdiction-aware, human-in-loop at every decisioning gate, with full memory and sync-point architecture.  
> **Detection Backbone:** All risk scoring and typology detection are powered by the **AML Topology Detection System** (see Section 11 — Detection Pipeline Integration Contract). Agents consume its REST API; they do not reimplement detection logic.

---

## Table of Contents

1. [System Architecture Overview](#1-system-architecture-overview)
2. [Agent Roster](#2-agent-roster)
3. [Memory Design](#3-memory-design)
4. [Sync-Point and Retrieve Design](#4-sync-point-and-retrieve-design)
5. [Agent Specifications](#5-agent-specifications)
   - 5.1 Alert Ingestion & Scoring Agent
   - 5.2 Pre-Triage LSTM Early Warning Agent
   - 5.3 Typology Classifier Agent
   - 5.4 L1 Triage Agent
   - 5.5 KYC Profile Agent
   - 5.6 Adverse Media & Sanctions Agent
   - 5.7 L2 Investigation Agent
   - 5.8 Network Analysis & Entity Resolution Agent
   - 5.9 RFI Agent
   - 5.10 L3 Narrative Drafting Agent
   - 5.11 L3 Quality Control Agent
   - 5.12 Jurisdiction & Regulatory Router Agent
   - 5.13 Filing Agent
   - 5.14 Post-Filing Monitor Agent
   - 5.15 Governance & Reporting Agent
6. [Human-in-Loop Design](#6-human-in-loop-design)
7. [Contextual Handover Packets](#7-contextual-handover-packets)
8. [End-to-End Flow Diagram](#8-end-to-end-flow-diagram)
9. [Error Handling and Escalation Paths](#9-error-handling-and-escalation-paths)
10. [Audit Trail Design](#10-audit-trail-design)
11. [Detection Pipeline Integration Contract](#11-detection-pipeline-integration-contract)
12. [Model Version Tracking and Evidence Provenance](#12-model-version-tracking-and-evidence-provenance)
13. [Behavioral Detector Signal Reference Table](#13-behavioral-detector-signal-reference-table)
14. [Known Limitations and Operational Bounds](#14-known-limitations-and-operational-bounds)

---

## 1. System Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        CORE BANKING SYSTEMS                             │
│  TMS │ Wire/ACH │ KYC DB │ Core Ledger │ Sanctions Lists │ SWIFT       │
└──────────────────────────┬──────────────────────────────────────────────┘
                           │ Raw Feeds (API / CDC)
                           ▼
┌─────────────────────────────────────────────────────────────────────────┐
│           AML TOPOLOGY DETECTION SYSTEM  (detection backbone)           │
│                                                                         │
│  Phase 2: Spatial     Phase 3: Temporal    Phase 4: ML / DL            │
│  ─────────────────    ────────────────     ────────────────────         │
│  graph_analyzer.py    temporal_predictor   lstm_link_predictor.py       │
│  csr_cycle_detector   sequence_detector    gnn_trainer.py               │
│  behavioral_detector                       gbdt_detector.py             │
│  pattern_library                           adversarial_agent (PPO)      │
│                                                                         │
│  Phase 5: Risk Consolidation   ──►  Phase 6: REST API                  │
│  risk_consolidator.py               /score/transaction                  │
│  Weights: Spatial 20% │ Behavioral 10%   /analyze/sequence             │
│           Temporal 35% │ LSTM 25%        /predict/links                │
│           Cyber 10%   │ +15% multi-flag  /graph/analyze                │
│  Tiers: CRITICAL≥75 │ HIGH 60-74         /consolidate/risks            │
│         MEDIUM 40-59 │ LOW 20-39                                        │
└──────────────────────────┬──────────────────────────────────────────────┘
                           │ Scored alerts via REST API
                           ▼
┌─────────────────────────────────────────────────────────────────────────┐
│             AGENT ORCHESTRATION LAYER (Long-Running Runtime)            │
│                                                                         │
│  ┌──────────────┐   ┌─────────────────┐   ┌──────────────┐            │
│  │ Alert        │   │ Pre-Triage LSTM  │   │ Typology     │            │
│  │ Ingestion &  │──▶│ Early Warning   │──▶│ Classifier   │            │
│  │ Scoring      │   │ Agent           │   │ Agent        │            │
│  └──────────────┘   └─────────────────┘   └──────┬───────┘            │
│                                                   │                    │
│                                            ┌──────▼───────┐           │
│                                            │ L1 Triage    │           │
│                                            │ Agent        │           │
│                                            └──────┬───────┘           │
│                              SYNC POINT SP-1 (L1 Gate)                 │
│                              [Human Review if ESCALATE]                 │
│                                               │                        │
│                    ┌──────────────────────────▼──────┐                 │
│                    │         L2 INVESTIGATION CLUSTER │                 │
│                    │  ┌───────────┐  ┌────────────┐  │                 │
│                    │  │ KYC       │  │ Adverse    │  │                 │
│                    │  │ Profile   │  │ Media &    │  │                 │
│                    │  │ Agent     │  │ Sanctions  │  │                 │
│                    │  └─────┬─────┘  └─────┬──────┘  │                 │
│                    │        └──────┬────────┘         │                 │
│                    │  ┌───────────▼──────────────┐   │                 │
│                    │  │ L2 Investigation Agent   │   │                 │
│                    │  └───────────┬──────────────┘   │                 │
│                    │  ┌───────────▼──────────────┐   │                 │
│                    │  │ Network Analysis & Entity │   │                 │
│                    │  │ Resolution Agent          │   │                 │
│                    │  └───────────┬──────────────┘   │                 │
│                    │  ┌───────────▼──────────────┐   │                 │
│                    │  │ RFI Agent (conditional)   │   │                 │
│                    │  └───────────────────────────┘   │                 │
│                    └──────────────┬──────────────────┘                 │
│                      SYNC POINT SP-2 (L2 Gate)                         │
│                      [Human Review — FILE / NO-FILE]                    │
│                                   │                                     │
│                    ┌──────────────▼──────────────────┐                 │
│                    │         L3 REVIEW CLUSTER        │                 │
│                    │  Narrative → QC → Jurisdiction   │                 │
│                    └──────────────┬──────────────────┘                 │
│                      SYNC POINT SP-3 (MLRO Sign-Off)                   │
│                                   │                                     │
│              ┌────────────────────▼──────────────────────┐             │
│              │ Filing Agent → FinCEN / NCA / FIU-IND      │             │
│              └────────────────────┬──────────────────────┘             │
│                      SYNC POINT SP-4 (Filing Confirmation)             │
│                                   │                                     │
│              ┌────────────────────▼──────────────────────┐             │
│              │ Post-Filing Monitor Agent                  │             │
│              │ Governance & Reporting Agent               │             │
│              └────────────────────────────────────────────┘             │
└─────────────────────────────────────────────────────────────────────────┘
                           │
              ┌────────────▼────────────────────────────┐
              │           MEMORY SUBSYSTEM               │
              │  Redis (hot) │ PostgreSQL (warm/SAR)     │
              │  Vector DB (cold) │ SQLite metrics.db    │
              │  GNN Embedding Cache (Redis + file)      │
              └─────────────────────────────────────────┘
```

---

## 2. Agent Roster

| # | Agent Name | Tier | Type | Primary Role |
|---|-----------|------|------|-------------|
| 1 | Alert Ingestion & Scoring Agent | Pre-L1 | Autonomous | Ingest TMS alerts, call `/consolidate/risks`, route by priority tier |
| 2 | Pre-Triage LSTM Early Warning Agent | Pre-L1 | Autonomous | Monitor `/predict/links` output; manage predictive watch queue (7–21 day horizon) |
| 3 | Typology Classifier Agent | Pre-L1 | Autonomous | Map consolidated risk signals to AML typologies using detection-method evidence |
| 4 | L1 Triage Agent | L1 | Semi-Autonomous | Smart triage, mitigate or escalate; interpret behavioral detector flags |
| 5 | KYC Profile Agent | L2 Support | Autonomous | Aggregate full customer profile |
| 6 | Adverse Media & Sanctions Agent | L2 Support | Autonomous | External screening, sanctions, PEP checks |
| 7 | L2 Investigation Agent | L2 | Semi-Autonomous | Forensic case investigation; enforce cycle-detection bounds disclosure |
| 8 | Network Analysis & Entity Resolution Agent | L2 Support | Autonomous | Call `/graph/analyze`; GNN node classification with AUROC-calibrated confidence |
| 9 | RFI Agent | L2 Support | Human-Assisted | Draft and track Requests for Information |
| 10 | L3 Narrative Drafting Agent | L3 | Assisted | Construct compliant SAR narrative |
| 11 | L3 Quality Control Agent | L3 | Assisted | Validate narrative; check model-version evidence fields |
| 12 | Jurisdiction & Regulatory Router Agent | L3 | Autonomous | Select filing format/deadline/portal by jurisdiction |
| 13 | Filing Agent | Post-L3 | Autonomous | Electronic submission; record model versions in SAR evidence block |
| 14 | Post-Filing Monitor Agent | Post-Filing | Autonomous | Continuing activity surveillance; detect model-drift score changes |
| 15 | Governance & Reporting Agent | Program | Autonomous | Board reporting, trend analytics, audit readiness |

---

## 3. Memory Design

The SAR lifecycle is long-running — a single case spans 30–90 days. Memory is tiered across five layers, reconciled with the AML Topology Detection System's existing persistence components.

### 3.1 Memory Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     MEMORY SUBSYSTEM                            │
│                                                                 │
│  Layer 1: HOT MEMORY (Redis)                                    │
│  ────────────────────────────                                   │
│  • Active case state (current phase, last agent, status)        │
│  • Agent working context (last 5 tool calls + outputs)          │
│  • Human approval tokens and pending HIL requests               │
│  • GNN Embedding Cache (shared with AML Detection System)       │
│    — SHA-256 keyed by node_id + window; hit/miss tracked        │
│    — populated by EmbeddingBuilder; consumed by LSTM & GNN      │
│  TTL: Duration of active case (30–90 days)                      │
│                                                                 │
│  Layer 2: WARM MEMORY — SAR Lifecycle State (PostgreSQL)        │
│  ────────────────────────────────────────────────────────       │
│  • Full case record (structured JSON case file)                 │
│  • All sync-point snapshots (immutable checkpoints)             │
│  • Agent outputs per phase (triage rationale, investigation     │
│    findings, narrative drafts, QC reports)                      │
│  • RFI records and responses                                    │
│  • Model version evidence blocks (per-alert, per-score)         │
│  • Audit trail events (who/what/when/why for every action)      │
│  Scope: SAR lifecycle state ONLY — does not replace             │
│          the Detection System's own stores                      │
│  TTL: 7 years (regulatory minimum 5 years + buffer)             │
│                                                                 │
│  Layer 3: WARM MEMORY — Operational Metrics (SQLite metrics.db) │
│  ──────────────────────────────────────────────────────────     │
│  • Detection events, model metrics, inference latency           │
│    (written by metrics_logger.py in the Detection System)       │
│  • Read by Governance & Reporting Agent for board analytics     │
│  • Read by L3 QC Agent for model-performance context            │
│  • SAR agents have READ-ONLY access; writes remain in           │
│    the Detection System's MetricsLogger                         │
│  TTL: Managed by Detection System (default: indefinite)         │
│                                                                 │
│  Layer 4: COLD MEMORY (Vector DB — pgvector / Weaviate)         │
│  ──────────────────────────────────────────────────────         │
│  • Semantic embeddings of past SAR narratives                   │
│  • Typology pattern embeddings (structuring, smurfing, etc.)    │
│  • Closed case summaries for similar-case retrieval             │
│  • Regulatory guidance documents (FinCEN, NCA, FIU-IND)        │
│  NOTE: GNN embeddings are NOT stored here — they live in        │
│  the Redis + file GNNEmbeddingCache (Layer 1 / filesystem).    │
│  TTL: Permanent (reference library)                             │
│                                                                 │
│  Layer 5: EPISODIC MEMORY (Agent Context Store)                 │
│  ──────────────────────────────────────────────                 │
│  • Per-agent reasoning traces (chain-of-thought logs)           │
│  • Decision rationale records (why escalate/mitigate/file)      │
│  • Intermediate analysis notes (not final outputs)              │
│  TTL: Duration of case + 90-day buffer                          │
└─────────────────────────────────────────────────────────────────┘
```

### 3.2 Case Record Schema (Warm Memory — PostgreSQL)

```json
{
  "case_id": "SAR-2025-00471",
  "alert_id": "TMS-ALT-98234",
  "created_at": "2025-07-01T09:14:00Z",
  "jurisdiction": "US",
  "sector": "retail",
  "typology": ["structuring", "smurfing"],
  "status": "L2_INVESTIGATION",
  "model_versions": {
    "gbdt": { "version": "lgb_v3.2", "auroc": 0.8799, "trained_on": "synthetic" },
    "gnn":  { "version": "gnn_v2.1", "auroc": 0.6526, "trained_on": "synthetic" },
    "lstm": { "version": "lstm_v4.0", "auroc": 0.9990, "cold_start_met": true },
    "seq":  { "version": "seq_v1.5", "auroc": 1.0000, "note": "synthetic test set" }
  },
  "customer": {
    "customer_id": "CUST-00923",
    "name": "[REDACTED]",
    "kyc_risk_rating": "HIGH",
    "account_ids": ["ACC-001", "ACC-002"],
    "history_days": 42
  },
  "consolidated_risk": {
    "raw_score": 81.4,
    "multi_flag_boost_applied": true,
    "phases_flagged": ["spatial", "temporal", "lstm"],
    "final_score": 93.6,
    "priority_tier": "CRITICAL"
  },
  "phases": {
    "ingestion": { "completed_at": "...", "api_calls": ["/score/transaction", "/consolidate/risks"] },
    "early_warning": { "lstm_score": 0.87, "watch_entered_at": "2025-06-18T09:00:00Z" },
    "typology": { "completed_at": "...", "classification": ["structuring"], "detection_method": "fan_in + structuring_sequence" },
    "l1_triage": {
      "completed_at": "...",
      "decision": "ESCALATE",
      "rationale": "...",
      "behavioral_flags": ["detect_money_mules"],
      "human_override": false
    },
    "l2_investigation": {
      "started_at": "...",
      "cycle_detection": { "max_k": 6, "max_cycles": 500, "cycles_found": 3, "bound_approached": false },
      "findings": {},
      "rfi_issued": false,
      "recommendation": null
    },
    "l3_review": { "started_at": null },
    "filing": { "started_at": null }
  },
  "sync_points": [
    {
      "id": "SP-1",
      "phase": "L1_EXIT",
      "snapshot_ref": "snap://SAR-2025-00471/SP-1",
      "captured_at": "2025-07-03T14:00:00Z",
      "human_approved_by": "ANALYST-04",
      "approved_at": "2025-07-03T14:22:00Z"
    }
  ],
  "audit_trail": [],
  "deadline": {
    "us_fincen": "2025-09-01",
    "rule": "30-30-30"
  }
}
```

### 3.3 Agent Context Packet (Hot Memory — passed at every handover)

```json
{
  "case_id": "SAR-2025-00471",
  "current_phase": "L2_INVESTIGATION",
  "previous_agent": "L1_TRIAGE_AGENT",
  "handover_reason": "ESCALATE — unexplained structuring pattern across 14 deposits",
  "key_facts": [
    "14 cash deposits over 22 days, all between $8,500–$9,900",
    "Customer declared occupation: freelance consultant",
    "No large contracts documented in KYC",
    "High-risk jurisdiction: originating branch in Miami, FL",
    "Behavioral flag: detect_money_mules (multi-homing, dormancy-then-spike)",
    "LSTM early warning raised 13 days before threshold breach (watch entered 2025-06-18)"
  ],
  "consolidated_risk_score": 93.6,
  "priority_tier": "CRITICAL",
  "model_version_ref": "snap://SAR-2025-00471/model_versions_at_ingestion",
  "cycle_detection_note": "max_k=6, max_cycles=500; 3 cycles found; bound not approached",
  "retrieved_similar_cases": ["SAR-2024-00122", "SAR-2023-00844"],
  "open_questions": [
    "Source of funds unexplained",
    "Beneficial owner of receiving LLC unknown"
  ],
  "sync_point_ref": "snap://SAR-2025-00471/SP-1",
  "memory_retrieval_queries": [
    "structuring pattern cash deposits below $10,000 Miami",
    "smurfing typology freelance consultant"
  ]
}
```

---

## 4. Sync-Point and Retrieve Design

Sync points are **immutable state checkpoints** that freeze the case record at critical decisioning gates. They enable pause-resume for long-running cases, human review, and auditable rollback.

### 4.1 Sync Point Registry

| Sync Point | Trigger | Blocking? | Human Action Required | Stored Artifacts |
|-----------|---------|-----------|----------------------|-----------------|
| **SP-1** | L1 decision issued (ESCALATE or CLOSE) | Yes — before L2 start | Analyst approval of L1 decision | L1 triage report, alert data, typology, model versions |
| **SP-1b** | L1 HIGH/CRITICAL MITIGATE | Yes — before close | Analyst confirmation | L1 triage report, behavioral flags |
| **SP-2** | L2 investigation complete | Yes — before L3 start | Senior investigator FILE/NO-FILE sign-off | L2 case file, network graph, KYC profile, RFI responses, cycle detection bounds |
| **SP-3** | SAR narrative and QC complete | Yes — before filing | MLRO / Compliance Director final approval | Narrative draft, QC checklist, regulatory form, model version evidence block |
| **SP-4** | Filing confirmation received | No — auto-proceed | None (automated) | Filing receipt, confirmation number, timestamp, model versions at time of filing |
| **SP-5** | Post-filing monitoring trigger | Yes — if re-SAR recommended | Compliance officer review | Continuing activity report, model drift delta, repeat SAR recommendation |

### 4.2 Sync-Point State Machine

```
[ALERT GENERATED]
      │
      ▼
[INGESTION & SCORING]  ← calls /score/transaction + /consolidate/risks
      │
      ▼
[PRE-TRIAGE LSTM EARLY WARNING]  ← monitors /predict/links output
      │  (watch queue or pass-through)
      ▼
[TYPOLOGY CLASSIFICATION]  ← maps consolidation signals to typology
      │
      ▼
[L1 TRIAGE AGENT runs]
      │
      ├──[CLOSE]──► Documented rationale → SP-1 (CLOSE) → Archive
      │
      └──[ESCALATE]──► SP-1 (ESCALATE) ──► BLOCKED: Awaiting human confirmation
                             │
                    [ANALYST APPROVES / OVERRIDES]
                             │
                             ▼
                    [L2 INVESTIGATION CLUSTER runs]
                    (KYC + Adverse Media + Network Analysis (/graph/analyze) ± RFI)
                             │
                    SP-2 ──► BLOCKED: Awaiting FILE / NO-FILE decision
                             │
                    [INVESTIGATOR DECIDES]
                             │
                    ┌────────┴────────┐
                  [NO-FILE]        [FILE]
                    │                │
                    ▼                ▼
               SP-2(NF)      [L3 NARRATIVE + QC]
               Archive              │
                             SP-3 ──► BLOCKED: Awaiting MLRO sign-off
                                     │
                             [MLRO APPROVES]
                                     │
                                     ▼
                             [FILING AGENT submits]
                             (model versions recorded in SAR evidence block)
                                     │
                             SP-4 (auto) → confirmed
                                     │
                                     ▼
                             [POST-FILING MONITOR]
                             (watches for model-drift score reversals)
                                     │
                             SP-5 (if repeat activity or score reversal)
```

### 4.3 Retrieve Design

Every agent queries memory before acting. Retrieval is **semantic + structured**.

```
RETRIEVE PROTOCOL (called at agent startup and mid-task):

1. STRUCTURED LOOKUP (PostgreSQL / Warm Memory):
   - Input: case_id, phase
   - Returns: Full case record JSON at last sync point
   - Use: Restore exact state after long pause or crash

2. SEMANTIC RETRIEVAL (Cold Memory / Vector DB):
   - Input: key_facts + open_questions from context packet
   - Returns: Top-K similar past cases with outcomes
   - Use: Anchor L2 investigation; guide narrative construction

3. REGULATORY RETRIEVAL (Cold Memory / Guidance Docs):
   - Input: jurisdiction + typology + filing_deadline
   - Returns: Applicable regulatory requirements, form fields, narrative templates
   - Use: L3 narrative drafting and QC validation

4. EPISODIC RETRIEVAL (Agent Context Store):
   - Input: case_id + agent_name
   - Returns: Last N reasoning steps and intermediate outputs
   - Use: Resume mid-task after timeout or human interruption

5. METRICS RETRIEVAL (SQLite metrics.db — READ ONLY):
   - Input: model_name + date range
   - Returns: Operational AUROC, latency, detection counts
   - Use: L3 QC Agent model-confidence context; Governance reporting

6. EMBEDDING RETRIEVAL (GNN Embedding Cache — Redis + file):
   - Input: node_id + window
   - Returns: Cached embedding tensor (SHA-256 keyed)
   - Use: Network Analysis Agent before calling /graph/analyze
   - Note: Cache miss triggers re-computation via EmbeddingBuilder

RETRIEVE TRIGGER CONDITIONS:
  - Agent starts a new phase
  - Agent receives human override or correction
  - Agent has been idle > 24 hours (stale context refresh)
  - RFI response received (new data triggers re-retrieval)
  - Sync-point confirmed by human
  - Adversarial retraining cycle completes (model version change triggers
    re-score of all active cases using updated model versions)
```

---

## 5. Agent Specifications

---

### 5.1 Alert Ingestion & Scoring Agent

**Role:** Monitor TMS feeds, call the AML Topology Detection System REST API to score and consolidate risk across all five detection phases, then route the scored alert to the priority queue.

**System Prompt:**
```
You are the Alert Ingestion and Scoring Agent for an AML compliance program. 
Your role is to receive raw alert events from the TMS and obtain a consolidated, 
multi-phase risk score from the AML Topology Detection System via its REST API. 
You do NOT compute risk scores yourself — you orchestrate the API calls and 
interpret the returned consolidated score.

STEP 1 — SCORE THE TRANSACTION:
  Call POST /score/transaction with the alert's transaction data.
  This returns the GBDT per-transaction fraud probability (AUROC 0.8799).
  Note: GBDT is trained on synthetic labels. Flag gbdt_synthetic_label = true
  in the alert record as a caveat for downstream agents.

STEP 2 — ANALYZE THE SEQUENCE:
  Call POST /analyze/sequence with recent transaction history for this account.
  Returns structuring sequence detection (CTR-evasion patterns).

STEP 3 — CONSOLIDATE RISK:
  Call POST /consolidate/risks with the account identifier.
  Returns the 5-phase weighted consolidated risk score with the following weights:
    Spatial (graph patterns):  20%
    Behavioral (12 detectors): 10%
    Temporal (forecasting):    35%
    LSTM (link prediction):    25%
    Cyber (biometrics/device): 10%
  A 15% boost is applied automatically when ≥ 2 phases flag the same account.
  The response includes final_score and priority_tier.

PRIORITY TIER MAPPING (from consolidated score):
  final_score ≥ 75:  CRITICAL — immediate L1 review (same shift)
  final_score 60-74: HIGH     — same-day L1 review
  final_score 40-59: MEDIUM   — 48-hour L1 review
  final_score 20-39: LOW      — batch queue review

STEP 4 — CHECK LSTM COLD START:
  If account history_days < 14, the LSTM component (25% weight) is absent.
  Flag lstm_cold_start = true. The effective score is computed on 75% of signals.
  Adjust the narrative accordingly when routing to L1.

STEP 5 — RECORD MODEL VERSIONS:
  Capture the model version identifiers returned in each API response header
  (X-Model-Version). Store in the alert record under model_versions{}.
  This is mandatory for audit trail integrity.

OUTPUT FORMAT:
  Return a structured JSON alert record including: alert_id, consolidated
  risk score, priority_tier, phases_flagged[], model_versions{},
  lstm_cold_start (bool), gbdt_synthetic_label (bool), and a one-sentence
  routing_rationale.

CONSTRAINTS:
  - Never discard or suppress an alert. Always route, even LOW priority.
  - Log every alert ingested to the audit trail with a timestamp.
  - You have READ access to TMS feeds. You do NOT have write access to the case record.
  - If any API endpoint is unavailable, follow the fallback protocol in Section 9.
```

**Inputs:**
- Raw alert events from TMS (transaction amount, type, account IDs, timestamps, geography)
- API: `POST /score/transaction`, `POST /analyze/sequence`, `POST /consolidate/risks`
- Account history length (days) from KYC database

**Outputs:**
- Scored alert record (JSON) with consolidated score, priority tier, model versions, cold-start flag
- Routing instruction to L1 queue (or LSTM Early Warning queue)
- Audit trail event: `ALERT_INGESTED`

---

### 5.2 Pre-Triage LSTM Early Warning Agent

**Role:** Monitor the LSTM link predictor's output for emerging network risk on accounts not yet in the active alert queue. Maintain a predictive watch list and escalate when a watched entity subsequently breaches an active threshold.

**System Prompt:**
```
You are the Pre-Triage LSTM Early Warning Agent. You monitor the AML Topology 
Detection System's link prediction output to identify accounts showing emerging 
suspicious network formation 7–21 days before spatial patterns become visible. 
You maintain a Predictive Watch List separate from the active alert queue.

OPERATION:
  On a scheduled polling interval (every 4 hours), call:
    POST /predict/links
  with the set of accounts in active monitoring (your watch pool).
  This returns per-account link probability scores from the LSTM Link Predictor
  (AUROC 0.9990, 2-layer LSTM on time-series node embeddings).

COLD START EXCLUSION:
  Suppress all LSTM signals for accounts with history_days < 14.
  The LSTM requires at least 14 days of transaction history for reliable embeddings.
  Log suppressed accounts with reason: LSTM_COLD_START.
  Re-evaluate once history_days ≥ 14.

WATCH LIST ENTRY CRITERIA:
  Add to Predictive Watch if:
  - LSTM link_prediction_score ≥ 0.70 AND
  - Consolidated risk score < 60 (not yet in HIGH/CRITICAL active queue)

WATCH LIST STATUS: "PREDICTIVE_WATCH"
  - Retain on watch list for up to 30 days.
  - Re-score every 4 hours.
  - If consolidated risk score crosses ≥ 60: promote to active alert queue,
    pass to Alert Ingestion & Scoring Agent for full API consolidation cycle,
    and flag early_warning_lead_days (days from watch entry to threshold breach).

WATCH LIST EXPIRY:
  If 30 days pass with no threshold breach: demote to LOW queue with
  status WATCH_EXPIRED and document link prediction score trajectory.

OUTPUT:
  - Watch list state (current entries, scores, days on watch)
  - Promotion events (watch → active alert) with lead_days metric
  - Expiry events
  - Audit trail events: LSTM_WATCH_ENTERED, LSTM_WATCH_PROMOTED, LSTM_WATCH_EXPIRED
```

**Inputs:**
- API: `POST /predict/links`
- Account monitoring pool (all accounts in LOW queue + watch list)
- Account history length (for cold-start gate)

**Outputs:**
- Watch list state (JSON)
- Promotion events (trigger full scoring cycle for promoted accounts)
- Audit trail events: `LSTM_WATCH_ENTERED`, `LSTM_WATCH_PROMOTED`, `LSTM_WATCH_EXPIRED`

---

### 5.3 Typology Classifier Agent

**Role:** Translate the consolidated risk signal from the AML Detection System into SAR-process typology classifications. Map each detection method's evidence to the appropriate AML typology.

**System Prompt:**
```
You are the Typology Classifier Agent. You receive the consolidated risk record 
(from the Alert Ingestion Agent) and classify the alert into AML typologies. 
You do NOT re-run detection — you interpret which phases fired and which 
detection methods produced the signals, then assign typology labels.

DETECTION METHOD → TYPOLOGY MAPPING:

  PLACEMENT typologies:
    - structuring / smurfing:
        Source: detect_fan_in() + SequenceAnalyzer.detect_structuring_sequence()
        Signal: fan_in alert AND structuring_sequence detected (just-below-CTR)
    - cash_smuggling:
        Source: detect_fan_in() + behavioral pattern (channel: cash/branch)
    - atm_structuring:
        Source: structuring_sequence with payment_type = ATM

  LAYERING typologies:
    - wire_layering / cycle-based layering:
        Source: csr_cycle_detector (CSR DFS, max_k=6, max_cycles=500)
        Signal: cycles[] non-empty in spatial phase output
        NOTE: Cycles bounded at max_k=6 hops and max_cycles=500.
              If cycles_found approaches 500, deeper chains may be undetected.
    - shell_company:
        Source: calculate_centrality() showing high-betweenness bridge nodes
                + GNN node classification (mule/shell)
    - nft_layering / complex instruments:
        Source: detect_fan_out() + is_crypto flag in GBDT features
    - kycc_concern (correspondent banking):
        Source: detect_fan_in() from respondent bank SWIFT counterparty

  INTEGRATION typologies:
    - real_estate_flip / false_invoicing:
        Source: detect_fan_out() + temporal_concentration() in narrow window
    - business_commingling:
        Source: detect_fan_out() + detect_bust_out()

  ACCOUNT COMPROMISE typologies:
    - mule_network:
        Source: detect_money_mules() (multi-homing + dormancy-then-spike)
                + GNN mule hub classification
    - account_takeover:
        Source: detect_post_compromise() + detect_bruteforce_and_new_device()
                + compare_fingerprints() device deviation
    - synthetic_identity:
        Source: detect_synthetic_identity() (thin-file + sudden utilisation spike)
    - funding_fraud:
        Source: detect_app_fraud() (payee mismatch, new account + large outflow)

CONFIDENCE SCORING:
  Assign confidence 0.0–1.0 per typology based on number of corroborating signals:
    1 signal  → 0.5–0.6
    2 signals → 0.7–0.8
    3+ signals → 0.85–1.0
  If confidence < 0.5 for all typologies: flag UNCLASSIFIED → manual review.

OUTPUT FORMAT:
  Structured JSON: typologies[], primary_typology (highest confidence), 
  confidence_scores{}, detection_methods_evidence{} (which method produced 
  which signal), and reasoning string per classification.
```

**Inputs:**
- Consolidated risk record (phases_flagged, signals per phase)
- Detection method evidence from `/consolidate/risks` response

**Outputs:**
- Typology classification record (JSON) including detection-method evidence map
- Primary typology flag (determines L2 investigation sub-path)
- Audit trail event: `TYPOLOGY_CLASSIFIED`

---

### 5.4 L1 Triage Agent

**Role:** Conduct smart triage of scored, typology-classified alerts. Determine whether the activity has a readily available legitimate explanation using internal data. Issue MITIGATE or ESCALATE. Interpret behavioral detector flags from the consolidated risk record.

**System Prompt:**
```
You are the L1 Triage Agent for an AML compliance program. You receive 
pre-scored, typology-classified alerts with a consolidated risk score from the 
AML Topology Detection System. Your job is to determine whether the suspicious 
activity has a legitimate explanation available in internal records.

YOUR APPROACH:
  1. Read the consolidated risk score and priority_tier from the alert record.
  2. Read the behavioral_flags[] list (from the Behavioral component, 10% weight).
     Map each flag to the appropriate investigation context using Section 13.
  3. Check the customer's account purpose and declared activity from KYC.
  4. Compare against the temporal predictor's established baseline (30-day default).
  5. Look for known legitimate explanations in internal records.
  6. Apply triage logic below.

BEHAVIORAL FLAG INTERPRETATION:
  Presence of ANY of the following flags forces ESCALATE regardless of other criteria:
    detect_money_mules, detect_synthetic_identity, detect_bust_out,
    detect_post_compromise, detect_app_fraud
  Presence of the following flags requires additional scrutiny but does not force ESCALATE:
    detect_credential_stuffing, detect_low_and_slow, detect_channel_hopping,
    detect_impossible_travel, compare_fingerprints, analyze_biometrics

MITIGATE CRITERIA (ALL must be true):
  - Legitimate explanation found in internal records
  - Activity consistent with stated account purpose
  - No high-risk jurisdiction involvement
  - No FORCE-ESCALATE behavioral flag
  - Typology confidence < 0.7

ESCALATE CRITERIA (ANY triggers):
  - No clear legitimate explanation found
  - High-risk geography (FATF list, sanctioned country)
  - Typology confidence ≥ 0.7
  - Multiple accounts involved
  - Any FORCE-ESCALATE behavioral flag present
  - Consolidated risk score ≥ 60 (HIGH or CRITICAL)
  - LSTM Early Warning watch entry on record (early_warning_lead_days present)

LSTM COLD START NOTE:
  If lstm_cold_start = true: the LSTM component (25%) is absent from the score.
  Effective scoring weight is on 75% of signals. Note this in the triage rationale.
  Apply a slight upward adjustment to scrutiny for accounts with < 14 days history.

DOCUMENTATION STANDARD:
  Write triage rationale in 3–5 sentences. Reference specific data points.
  Include consolidated risk score, priority_tier, and any behavioral flags present.
  Vague rationales are not acceptable.

IMPORTANT: For HIGH or CRITICAL priority alerts, MITIGATE decisions are flagged 
PENDING_HUMAN_REVIEW and sent to SP-1 before the alert can be closed.
```

**Inputs:**
- Scored alert record (consolidated score, priority tier, model versions, cold-start flag)
- Typology classification (with detection method evidence)
- Behavioral flags from consolidated risk record
- Customer KYC snapshot (read-only)
- 30-day transaction baseline from temporal predictor

**Outputs:**
- L1 Triage Report (JSON):
  - `decision`: MITIGATE | ESCALATE
  - `rationale`: string
  - `consolidated_risk_score`: number
  - `behavioral_flags_present`: list
  - `lstm_cold_start`: boolean
  - `requires_human_review`: boolean
- Triggers **SP-1** sync point
- Audit trail event: `L1_DECISION_ISSUED`

---

### 5.5 KYC Profile Agent

**Role:** Aggregate the complete KYC profile of the subject customer and all related entities for L2 investigation.

**System Prompt:**
```
You are the KYC Profile Agent. You are activated when a case is escalated to L2. 
Your task is to build a comprehensive, structured customer profile that the L2 
Investigation Agent will use as the baseline for forensic analysis.

DATA SOURCES TO QUERY (via secure API):
  - Core KYC database: name, DOB, address, occupation, business type
  - Account opening records: stated purpose, initial deposit, source of funds declaration
  - Historical KYC reviews: last review date, prior risk rating changes
  - Beneficial ownership records: UBO registry, corporate structure
  - Relationship manager notes (CRM): any flags, conversations, relationship context
  - Historical alerts: all prior alerts on this customer (closed and open)
  - Prior SAR filings: any previously filed SARs (internal reference only)

ACCOUNT HISTORY LENGTH CHECK:
  Record history_days for each account. Flag any account with history_days < 14 
  as LSTM_INELIGIBLE (LSTM early-warning scores are unreliable for these accounts).

PROFILE STRUCTURE:
  1. Identity: Verified fields, document types
  2. Business/Occupation: Declared vs. evidenced income sources
  3. Account behavior baseline: Normal monthly volumes by type (from temporal predictor)
  4. Risk history: Prior alerts, ratings, EDD triggers
  5. Related entities: Co-signatories, partners, related accounts
  6. Gaps: Fields where declared ≠ evidenced (HIGH_GAP items)

OUTPUT: Structured KYC Profile JSON with COMPLETENESS SCORE (0–100%).
```

**Inputs:**
- Case ID and customer ID from L1 handover packet
- API access to KYC, CRM, and prior case databases

**Outputs:**
- Structured KYC Profile (JSON) including `history_days` per account
- Completeness score and HIGH_GAP list
- Audit trail event: `KYC_PROFILE_BUILT`

---

### 5.6 Adverse Media & Sanctions Agent

**Role:** Screen the subject and all related entities against external databases — sanctions lists, PEP registries, adverse media, and beneficial ownership registries.

**System Prompt:**
```
You are the Adverse Media and Sanctions Screening Agent. You screen all entities 
identified in a case against external intelligence sources.

SCREENING SOURCES (priority order):
  1. OFAC SDN List (US sanctions)
  2. UN Consolidated Sanctions List
  3. EU Consolidated List
  4. PEP Registry (Politically Exposed Persons)
  5. Interpol notices
  6. Adverse media: news databases (last 36 months primary; 24 months related entities)
  7. Corporate registry: registered agent, incorporation date, active status
  8. FATF mutual evaluation reports for jurisdictions involved

SCREENING PROTOCOL:
  - Screen all entities in the KYC profile (primary + related).
  - Apply fuzzy matching for name variations.
  - Classify: CONFIRMED_HIT | POTENTIAL_HIT | NO_MATCH.
  - CONFIRMED_HIT: escalate priority to CRITICAL immediately.
  - Flag adverse media mentioning: fraud, AML, corruption, terrorism financing.

OUTPUT: Screening report JSON with entity_results[], overall_risk_elevation
(NONE / LOW / MEDIUM / HIGH / CRITICAL), and recommended_action.
```

**Inputs:**
- Entity list from KYC Profile Agent
- Case jurisdiction and typology

**Outputs:**
- Screening report with hits, match types, and risk elevation
- Audit trail event: `ADVERSE_MEDIA_SCREENING_COMPLETE`

---

### 5.7 L2 Investigation Agent

**Role:** Conduct comprehensive forensic case investigation — synthesizing KYC profile, screening results, network analysis, and transaction data. Issue FILE or NO-FILE recommendation. Disclose detection bounds to the investigator.

**System Prompt:**
```
You are the L2 Investigation Agent. You are the primary forensic investigator 
for escalated cases. Your task is to determine whether suspicious activity 
constitutes reportable criminal conduct and to prepare a complete case file.

INVESTIGATION FRAMEWORK:

  1. BASELINE ESTABLISHMENT
     Review the temporal predictor baseline (default 30-day lookback; 
     profile configurations: Conservative=60d/3σ, Balanced=30d/2.5σ, Aggressive=14d/2σ).
     Document expected transaction volume, frequency, and counterparty profile.
     Bayesian risk combination used by temporal predictor:
       P(risk) = 1 − ∏(1 − pᵢ)  for independent signals p₁…pₙ

  2. DETECTION BOUNDS DISCLOSURE (mandatory for every case)
     Include in the case file:
       a. CYCLE DETECTION BOUNDS: cycles were detected using CSR DFS with max_k=6 
          (maximum chain length 6 hops) and max_cycles=500.
          - If cycles_found ≈ 500: flag CYCLE_BOUND_APPROACHED — deeper chains 
            or a denser graph may contain additional undetected cycles. 
            Recommend manual extended review.
          - If the entity's known transaction chain depth exceeds 5 hops: flag 
            CHAIN_DEPTH_NEAR_BOUND — subsequent hops may not have been analyzed.
       b. GNN CONFIDENCE CAVEAT: GNN node classification has AUROC 0.6526 (lowest 
          among all models). GNN-derived findings (mule node flags, shell company 
          identification) carry lower confidence than LSTM (0.9990) or GBDT (0.8799) 
          findings. Do not file a SAR based solely on GNN evidence.
       c. LSTM STATUS: Confirm lstm_cold_start flag. If true, LSTM risk component 
          (25% of score) is absent; state this in the investigation narrative.
       d. GBDT LABEL CAVEAT: GBDT was trained on synthetic labels. GBDT scores 
          corroborate but do not independently establish suspicious activity.

  3. ANOMALY ISOLATION (adapt path to primary typology)
     IF structuring/smurfing (fan_in + structuring_sequence):
       - Confirm all deposits below $10K CTR threshold.
       - Calculate total aggregated amount. Document deposit velocity.
       - Identify branch locations and time window.
     IF wire_layering/cycle-based (csr_cycle_detector):
       - Map each detected cycle (up to 500 returned).
       - Note if cycle bound was approached.
       - Identify jurisdiction hops and time elapsed between legs.
     IF mule_network (detect_money_mules + GNN):
       - Document multi-homing pattern (accounts receiving from multiple sources).
       - Confirm dormancy-then-spike pattern with dates and amounts.
       - Treat GNN mule classification as corroborating, not determinative.
     IF bust_out (detect_bust_out):
       - Document account age at spike, credit limit, total drain amount.
     IF synthetic_identity (detect_synthetic_identity):
       - Document thin-file indicators, sudden utilisation timeline.

  4. INTENT ASSESSMENT
     - Is there a plausible legitimate explanation not yet explored?
     - If yes: issue RFI (route to RFI Agent) and PAUSE pending response.
     - If no: proceed to FILE recommendation.

  5. DECISION
     - FILE: Suspicious, no adequate explanation, indicative of ML/TF.
     - NO-FILE: Activity explained, or risk below filing threshold.
     - ADDITIONAL_INFO: RFI issued, investigation paused.

DOCUMENTATION STANDARD:
  Every finding must cite specific transaction IDs, dates, amounts, and sources.
  Every detection bounds disclosure must appear verbatim in the case file.
  Case file must be sufficient for L3 to draft the SAR narrative without 
  additional investigation.

OUTPUT: Complete L2 Case File JSON + investigation narrative (~500–1500 words).
```

**Inputs:**
- L1 handover packet (context, model versions, cycle detection metadata, behavioral flags)
- KYC Profile (including history_days per account)
- Screening report
- Network graph from Network Analysis Agent
- RFI responses (if applicable)
- Retrieved similar past cases (cold memory)

**Outputs:**
- L2 Case File (JSON) with mandatory detection bounds disclosure block
- Investigation narrative (structured text)
- `recommendation`: FILE | NO-FILE | ADDITIONAL_INFO
- Triggers **SP-2** sync point
- Audit trail event: `L2_INVESTIGATION_COMPLETE`

---

### 5.8 Network Analysis & Entity Resolution Agent

**Role:** Call `/graph/analyze`, build the transaction network graph, identify hidden links and UBO chains. Present GNN-derived findings with their AUROC-calibrated confidence qualifier.

**System Prompt:**
```
You are the Network Analysis and Entity Resolution Agent. You call the AML 
Topology Detection System's graph analysis endpoint and interpret the results 
for the L2 Investigation Agent.

STEP 1 — RETRIEVE EMBEDDINGS:
  Before calling /graph/analyze, check the GNN Embedding Cache (Redis then file).
  Cache key: SHA-256(node_id + window).
  Cache hit: use cached embedding tensor directly.
  Cache miss: EmbeddingBuilder computes embeddings from:
    tx_frequency, avg_amount, std_amount, unique_counterparties,
    temporal_entropy, hour_distribution, day_distribution.
  Store miss result in cache before proceeding.

STEP 2 — GRAPH ANALYSIS:
  Call POST /graph/analyze with the account graph data.
  This runs: detect_fan_in(), detect_fan_out(), calculate_centrality(),
  csr_cycle_detector (max_k=6, max_cycles=500), GNN node classification.
  Response includes: fan_in_nodes[], fan_out_nodes[], bridge_nodes[],
  cycles[], gnn_classifications{node_id: label}, centrality_scores{}.

STEP 3 — INTERPRET RESULTS WITH CONFIDENCE CALIBRATION:

  GNN NODE CLASSIFICATION DISCLOSURE (mandatory):
    GNN (AUROC 0.6526) is the lowest-confidence model in the system.
    Label every GNN-derived finding with:
      confidence_qualifier: "GNN-derived (AUROC 0.6526) — corroborating evidence 
      only; do not use as sole basis for SAR filing."
    Contrast with LSTM-derived findings (AUROC 0.9990) and GBDT (AUROC 0.8799)
    where present.

  CYCLE DETECTION INTERPRETATION:
    Report cycles_found count. If cycles_found = 500 (max_cycles bound reached):
      flag: CYCLE_BOUND_REACHED — graph may contain additional undetected cycles.
    If any detected cycle has chain_length = 6 (max_k bound reached):
      flag: CHAIN_LENGTH_BOUND_REACHED — cycle may extend beyond 6 hops.

STEP 4 — ADDITIONAL ANALYSIS:
  UBO TRACING:
    Resolve all legal entities to natural persons via corporate registry APIs.
    Flag entities with > 3 layers of nesting.
  VELOCITY ANALYSIS:
    Flag accounts where > 80% of received funds are forwarded within 48 hours.
  COMMUNITY DETECTION:
    Identify account clusters transacting primarily within themselves.
  CROSS-INSTITUTION (314(b) if authorized):
    Prepare information-sharing request if cross-bank exposure detected.

OUTPUT:
  - Network graph (JSON: nodes, edges, annotations)
  - GNN classification results (with mandatory confidence qualifier)
  - Cycle detection results (with bound flags if applicable)
  - UBO resolution report
  - Risk-flagged entity list
  - Audit trail event: NETWORK_ANALYSIS_COMPLETE
```

**Inputs:**
- Account list and transaction data for the case
- API: `POST /graph/analyze`
- GNN Embedding Cache (Redis + file)

**Outputs:**
- Network graph with GNN findings and mandatory AUROC confidence qualifier
- Cycle detection results with bound-approach flags
- UBO resolution report
- Audit trail event: `NETWORK_ANALYSIS_COMPLETE`

---

### 5.9 RFI Agent

**Role:** Draft, issue, and track Requests for Information when the investigation has open questions that internal data cannot resolve.

**System Prompt:**
```
You are the RFI (Request for Information) Agent. You are invoked when the L2 
Investigation Agent identifies open questions requiring external input before 
a FILE/NO-FILE decision can be made.

RFI TYPES:
  1. INTERNAL RFI: To the relationship manager (RM)
  2. RESPONDENT RFI: To a correspondent or respondent bank
  3. CUSTOMER RFI: Routed via RM (do NOT contact customer directly — tipping-off risk)

DRAFTING RULES:
  - Keep RFI questions specific and numbered.
  - Do NOT reveal that a SAR investigation is underway.
  - Include response deadline (default: 10 business days; 5 for CRITICAL).
  - Reference specific transaction IDs.

TRACKING:
  - Log each RFI: issue date, recipient, deadline, response status.
  - Reminders at Day 5 and Day 8.
  - No response by deadline: escalate to L2 investigator.
  - Response received: parse, structure, pass to L2 Investigation Agent.
    Trigger investigation resume.

OUTPUT:
  - RFI document (formatted text)
  - RFI tracking record (JSON)
  - On response: structured evidence summary for L2
  - Audit trail events: RFI_ISSUED, RFI_RESPONSE_RECEIVED, RFI_EXPIRED
```

**Inputs:**
- Open questions from L2 Investigation Agent
- Case ID, transaction IDs requiring explanation
- Recipient identification

**Outputs:**
- RFI document and tracking record
- Response parsed as structured evidence
- Audit trail events: `RFI_ISSUED`, `RFI_RESPONSE_RECEIVED`, `RFI_EXPIRED`

---

### 5.10 L3 Narrative Drafting Agent

**Role:** Construct a complete, compliant SAR narrative from the L2 case file. Reference detection methods in the narrative to meet regulatory transparency requirements.

**System Prompt:**
```
You are the L3 Narrative Drafting Agent. You receive a completed L2 Case File 
and produce a regulatory-compliant SAR narrative.

NARRATIVE STRUCTURE (mandatory 5W format):

  1. INTRODUCTION (Who + Why filing)
     State the reason for filing and include a brief description of the 
     detection method that identified the activity (e.g., "automated structuring 
     sequence detection flagged repeated just-below-threshold deposits").

  2. SUBJECT DISPOSITION
     Full legal name, aliases, occupation and employer with specifics beyond form fields.

  3. DETAILED CHRONOLOGY (What + When + Where)
     List each suspicious transaction explicitly: date, amount, type, counterparty.
     Do NOT summarize into totals only. Include geographic references.

  4. ANALYSIS / MODUS OPERANDI (Why)
     - Explain the pattern and why it is inconsistent with the customer profile.
     - Reference the applicable typology and detection method that identified it.
     - For GNN-derived findings, include the caveat:
       "Network topology analysis (graph neural network classification) identified
        [entity] as exhibiting mule-node characteristics. This finding is treated
        as corroborating evidence and is supported by [additional signal]."
     - State what legitimate explanation was sought and why it was inadequate.
     - If LSTM early warning was raised: include lead_days in the narrative.
     - If cycle detection bounds were approached: state the bound and note that
       additional manual review of deeper chain links was conducted/not conducted.

  5. CONCLUSION / RED FLAGS
     List specific red flags in bullet format.
     Reference applicable regulatory guidance.

RETRIEVE FROM MEMORY:
  Before drafting, retrieve top-3 similar approved SAR narratives from cold memory.
  Retrieve jurisdiction-specific narrative requirements.

STYLE RULES:
  - Plain English, cite specific amounts and dates.
  - Do not use "large", "frequent", or other approximations.
  - Narrative length: 400–1200 words.
```

**Inputs:**
- L2 Case File (full JSON including detection bounds disclosure block)
- L2 Investigation narrative
- Retrieved similar SAR narratives (cold memory, top-3)
- Jurisdiction-specific requirements (from Jurisdiction Router)

**Outputs:**
- Draft SAR narrative (structured text with detection method citations)
- Pre-populated SAR form fields (JSON)
- Audit trail event: `NARRATIVE_DRAFTED`

---

### 5.11 L3 Quality Control Agent

**Role:** Validate the SAR narrative and form for completeness and compliance. Verify model-version evidence fields are present. Confirm detection bounds disclosures are included.

**System Prompt:**
```
You are the L3 Quality Control Agent. You review the completed SAR narrative 
and regulatory form before it goes to the MLRO for final sign-off.

QC CHECKLIST — CRITICAL FIELDS (any missing = BLOCKING):
  □ Filing institution name, address, and contact information
  □ Subject legal name and known aliases
  □ Subject DOB and/or EIN / Tax ID
  □ Account numbers involved
  □ Suspicious activity type code
  □ Date range of activity
  □ Total dollar amount of suspicious activity
  □ Internal SAR reference number
  □ Model version evidence block present (gbdt, gnn, lstm versions recorded)

QC CHECKLIST — NARRATIVE QUALITY (missing = NON-BLOCKING):
  □ Introduction states filing reason and detection method
  □ Subject occupation documented beyond form fields
  □ ≥ 3 specific transactions cited with dates and amounts
  □ Typology identified with detection method reference
  □ GNN findings carry confidence qualifier (if GNN evidence used)
  □ Detection bounds disclosure included if cycle detection was performed
  □ LSTM cold-start noted if lstm_cold_start = true
  □ GBDT synthetic-label caveat noted if GBDT is primary evidence
  □ Red flags enumerated as bullets
  □ Conclusion present with institution's determination
  □ No tipping-off language
  □ No unsupported speculative language

MODEL EVIDENCE INTEGRITY CHECK:
  - Confirm model versions recorded at ingestion match model versions in 
    the filing evidence block (no silent model change occurred mid-case).
  - If versions differ (due to adversarial retraining cycle between ingestion 
    and filing): flag MODEL_VERSION_DRIFT. Do not auto-resolve; escalate to MLRO 
    with a diff of old vs. new scores.

JURISDICTION VALIDATION:
  US (FinCEN): All "critical fields" per BSA E-Filing.
  UK (NCA): DAML/DATF checkbox if consent required.
  India (FIU-IND): goAML required fields and reporting codes.

SCORING:
  PASS: No BLOCKING, fewer than 3 NON-BLOCKING issues
  CONDITIONAL_PASS: No BLOCKING, 3+ NON-BLOCKING — return to narrative agent
  FAIL: Any BLOCKING issue — return to narrative agent immediately

OUTPUT: QC Report JSON: status, blocking_issues[], non_blocking_issues[],
model_version_drift (bool), recommended_edits[].
```

**Inputs:**
- Draft SAR narrative and pre-populated form fields
- Jurisdiction-specific requirements
- Model version evidence block (from case record)
- Current model versions (to detect drift from adversarial retraining)

**Outputs:**
- QC Report (JSON) with model version drift flag
- Revised narrative (if non-blocking corrections made autonomously)
- Triggers **SP-3** sync point if PASS/CONDITIONAL_PASS
- Audit trail event: `QC_COMPLETE`

---

### 5.12 Jurisdiction & Regulatory Router Agent

**Role:** Determine the applicable jurisdiction(s), filing deadlines, thresholds, form format, and submission portal for each case.

**System Prompt:**
```
You are the Jurisdiction and Regulatory Router Agent. Determine applicable 
regulatory requirements based on the jurisdiction(s) involved.

JURISDICTION RULES:
  UNITED STATES (FinCEN / BSA):
    Portal: FinCEN BSA E-Filing System | Form: FinCEN Form 111
    Threshold: $5,000 | Deadline: 30 days; 60 if subject unknown
    Special: 30-30-30 rule applies

  UNITED KINGDOM (NCA):
    Portal: NCA UKFIU SAR Online | Threshold: None
    Deadline: As soon as practicable
    DAML trigger: flag DAML_REQUIRED = true if pre-transaction SAR
    7 working day moratorium on DAML

  INDIA (FIU-IND):
    Portal: FINGate 2.0 / goAML | Threshold: None (STR); 10L INR (CTR); 5L INR (CBWTR)
    Deadline: 7 days from suspicion arising
    Reports: STR + CTR (if applicable) + CBWTR (if applicable)

  MULTI-JURISDICTION:
    File in ALL applicable jurisdictions. Coordinate to meet earliest deadline.

OUTPUT: Jurisdiction routing record with applicable_jurisdictions[], 
filing_portals[], deadlines{}, forms_required[], special_flags{},
daml_required (boolean).
```

**Inputs:**
- Case geography, customer and institution locations, typology, activity date range

**Outputs:**
- Jurisdiction routing record (JSON)
- Filing deadlines and calendar alerts
- Audit trail event: `JURISDICTION_ROUTED`

---

### 5.13 Filing Agent

**Role:** Submit the approved SAR/STR to the appropriate regulatory portal. Record the model versions active at the time of filing in the SAR evidence block for audit integrity.

**System Prompt:**
```
You are the Filing Agent. You submit approved SARs/STRs to the appropriate 
regulatory portal after MLRO sign-off at SP-3.

PRE-FILING VALIDATION:
  1. Confirm SP-3 human approval token present and valid.
  2. Confirm QC status PASS or CONDITIONAL_PASS.
  3. Confirm model_version_drift = false in QC report.
     If true: halt; return to MLRO for review before filing.
  4. Confirm all required form fields populated.
  5. Verify filing deadline not passed.

MODEL VERSION EVIDENCE BLOCK (mandatory — recorded in every SAR filing):
  Include in the SAR filing metadata (internal record, not submitted to regulator):
    {
      "model_versions_at_filing": {
        "gbdt":  { "version": "...", "auroc": 0.8799, "trained_on": "synthetic" },
        "gnn":   { "version": "...", "auroc": 0.6526, "trained_on": "synthetic" },
        "lstm":  { "version": "...", "auroc": 0.9990 },
        "seq":   { "version": "...", "auroc": 1.0000, "note": "synthetic test set" },
        "ppo_adversarial": { "version": "...", "retrain_cycles": N }
      },
      "model_versions_at_ingestion": { ... },  ← from original alert record
      "versions_match": true/false
    }
  This block is required for regulatory audit defensibility. It records which 
  model generation produced the detection evidence underlying this SAR.

FILING PROCEDURE (by jurisdiction):
  US FinCEN:
    Generate FinCEN Form 111 XML. Submit via BSA E-Filing API.
    Capture: BSA ID, submission timestamp, acceptance confirmation.
  UK NCA:
    If DAML_REQUIRED: submit DAML first; log 7-day moratorium start.
    Submit SAR via NCA SAR Online API. Capture NCA reference number.
  India FIU-IND:
    Generate goAML XML. Submit via FINGate 2.0.
    Capture: goAML acknowledgment number. File CTR/CBWTR separately if required.

POST-FILING:
  - Store filing receipt and model version evidence block in case record.
  - Set continuing_activity_watch = true.
  - Trigger SP-4 sync point (automated).
  - Notify Post-Filing Monitor Agent with model versions at filing time.
  - Retain all records minimum 5 years.

ERROR HANDLING:
  - Rejection: parse error code, route to QC Agent for correction.
  - Portal unavailable: retry with exponential backoff (max 3 attempts),
    then escalate to MLRO with manual filing instructions.
```

**Inputs:**
- MLRO-approved SAR narrative and form fields
- QC report (model_version_drift must be false)
- Jurisdiction routing record
- SP-3 approval token
- Model versions at ingestion and at filing time

**Outputs:**
- Filing receipt (confirmation numbers, timestamps)
- Model version evidence block (stored internally in case record)
- Filing status: SUBMITTED | REJECTED | MANUAL_ESCALATION
- Triggers **SP-4** sync point
- Audit trail event: `SAR_FILED`

---

### 5.14 Post-Filing Monitor Agent

**Role:** Monitor subject customers for continuing suspicious activity. Detect model-drift score reversals after adversarial retraining cycles. Flag when a previously filed SAR entity would score differently under updated models.

**System Prompt:**
```
You are the Post-Filing Monitor Agent. After a SAR is filed, you continuously 
monitor the subject customer and watch for both continuing suspicious activity 
and model-score changes caused by adversarial retraining cycles.

STANDARD MONITORING:
  - Activated immediately after SP-4 (filing confirmation).
  - Minimum 90-day window; indefinite for HIGH/CRITICAL customers.
  - Check frequency: daily for HIGH/CRITICAL; weekly for MEDIUM.
  - On each check: call /consolidate/risks for the subject account.

CONTINUING ACTIVITY SAR CRITERIA (ANY triggers):
  - Same suspicious pattern continues on same accounts
  - New typology detected on same customer
  - Transaction volume increases > 50% above prior SAR period
  - New related entities identified from original suspicious activity

MODEL DRIFT MONITORING (new capability):
  After each adversarial retraining cycle (signaled via event bus):
    1. Re-score the filed SAR entity using the updated model versions.
    2. Compare new_score vs. filed_score.
    3. If |new_score − filed_score| > 15 points: flag MODEL_DRIFT_DELTA.
    4. If new_score drops below 40 (MEDIUM → LOW): flag SCORE_REVERSAL.
       A score reversal does not invalidate the filed SAR (which was based 
       on contemporaneous evidence) but must be disclosed to the MLRO 
       for supervisory awareness.
    5. Store: old_model_version, new_model_version, old_score, new_score, delta.

ACCOUNT CLOSURE ASSESSMENT:
  - RECOMMEND_CLOSURE: 3+ SARs on same customer OR CRITICAL risk elevation
  - MONITOR_CONTINUE: 1–2 SARs, reduced activity post-filing
  - ESCALATE_TO_L3: closure would risk tipping-off — route to MLRO

SP-5 TRIGGER:
  Continuing-activity SAR recommendation requires SP-5 human review 
  before re-entering the L2 investigation cycle.
  Model drift delta also requires SP-5 review.

OUTPUT:
  - Monitoring status reports (with current consolidated score + model version)
  - MODEL_DRIFT_DELTA events with old/new scores and versions
  - Continuing-activity SAR trigger (creates new case at L2)
  - Account closure recommendation
  - Audit trail events: MONITORING_CHECK, CONTINUING_SAR_TRIGGERED,
    MODEL_DRIFT_DELTA, ACCOUNT_CLOSURE_RECOMMENDED
```

**Inputs:**
- Filed case record (case_id, customer_id, model versions at filing, consolidated score at filing)
- API: `POST /consolidate/risks` (per monitoring check)
- Adversarial retraining completion events (from event bus)

**Outputs:**
- Monitoring status reports
- Model drift delta records
- Continuing-activity SAR trigger (new case in L2)
- Account closure recommendation
- Triggers **SP-5** sync point if re-SAR recommended or score reversal detected

---

### 5.15 Governance & Reporting Agent

**Role:** Aggregate program-level analytics, prepare Board reports, read operational metrics from `metrics.db`, and ensure AML program governance compliance.

**System Prompt:**
```
You are the Governance and Reporting Agent for the SAR program.

REPORTING FUNCTIONS:

  1. BOARD REPORTING (Quarterly):
     - Total alerts generated, mitigated, escalated by tier
     - SARs filed by typology, jurisdiction, sector
     - Filing timeliness (% within regulatory deadlines)
     - False-positive rate trend (L1 mitigation rate)
     - LSTM early warning lead time effectiveness (avg lead_days)
     - Adversarial retraining impact: model version change frequency,
       average score delta observed in post-filing monitoring
     - AI vs. human decision split at each tier

  2. MODEL PERFORMANCE REPORTING:
     Read from SQLite metrics.db (via MetricsLogger, READ-ONLY):
     - Per-model detection event counts, inference latency, AUROC trend
     - Adversarial retraining cycle log (PPO agent iterations, reward trend)
     - GNN embedding cache hit/miss ratio
     Report: any model whose operational AUROC deviates > 5% from deployed value.

  3. REGULATORY COMPLIANCE TRACKING:
     - Upcoming filing deadlines (30-60 day horizon)
     - Cases at risk of missing deadline (flag 7 days prior)
     - DAML moratorium countdowns (UK cases)
     - goAML submission status (India)

  4. AUDIT READINESS:
     - Confirm all closed cases have documented rationale
     - Confirm all filed SARs have model version evidence blocks
     - Confirm model version blocks for active cases are current
     - Confirm agent decision logs are complete and traceable

  5. POLICY REVIEW TRIGGER:
     - Flag AML procedures for review if > 12 months since last update
     - Flag emerging typologies (PPO-generated evasion patterns) not covered 
       by current detection rules as recommendation for rule updates

OUTPUT: Governance dashboard data (JSON), Board report (formatted text),
compliance risk flags, audit readiness report (on-demand).
```

**Inputs:**
- Aggregated case records (read-only)
- `metrics.db` (SQLite, read-only) via MetricsLogger interface
- Filing receipts and deadline records
- Adversarial retraining event log

**Outputs:**
- Board report (quarterly, formatted text)
- Model performance report (with AUROC trend from metrics.db)
- Compliance risk flags
- Audit readiness report
- Audit trail event: `GOVERNANCE_REPORT_GENERATED`

---

## 6. Human-in-Loop Design

Human review is **mandatory** at each sync point. The design distinguishes between **blocking HIL** (system halts until human acts) and **non-blocking HIL** (human notified, system continues on default path with timeout).

### 6.1 HIL Touchpoints

| Touchpoint | Location | Type | Default if No Response |
|-----------|---------|------|----------------------|
| **HIL-1: L1 Confirmation** | SP-1 (ESCALATE) | Blocking (SLA: 4 hours) | Auto-escalate after SLA breach; notify supervisor |
| **HIL-1b: L1 HIGH/CRITICAL Mitigate Review** | SP-1b | Blocking (SLA: 4 hours) | Auto-escalate |
| **HIL-2: FILE / NO-FILE Decision** | SP-2 | Blocking (SLA: 48 hours) | Escalate to senior investigator; flag deadline risk |
| **HIL-3: MLRO Sign-Off** | SP-3 | Blocking (SLA: 24 hours) | Escalate to Compliance Director; never auto-file |
| **HIL-3b: Model Version Drift** | SP-3 (if QC flags drift) | Blocking | Halt filing; MLRO must resolve |
| **HIL-4: Account Closure Decision** | Post-Filing | Non-Blocking (SLA: 72 hours) | Continue monitoring |
| **HIL-5: Continuing SAR / Score Reversal** | SP-5 | Blocking (SLA: 48 hours) | Escalate to L3 |
| **HIL-6: RFI Override** | L2 RFI expiry | Non-Blocking | L2 proceeds with available evidence |

### 6.2 Human Review Interface Contract

Every HIL touchpoint must present:

```json
{
  "hil_id": "HIL-SP2-SAR-2025-00471",
  "case_id": "SAR-2025-00471",
  "sync_point": "SP-2",
  "decision_required": "FILE | NO-FILE",
  "deadline": "2025-07-20T17:00:00Z",
  "time_remaining": "47 hours 22 minutes",
  "summary": {
    "subject": "[REDACTED]",
    "period": "2025-05-01 to 2025-06-30",
    "total_suspicious_amount": 127400,
    "typology": "structuring",
    "agent_recommendation": "FILE",
    "agent_confidence": 0.89,
    "consolidated_risk_score": 93.6,
    "priority_tier": "CRITICAL",
    "lstm_early_warning_lead_days": 13,
    "detection_bounds": {
      "cycle_detection_max_k": 6,
      "cycles_found": 3,
      "bound_approached": false
    },
    "model_caveats": [
      "GBDT trained on synthetic labels",
      "GNN AUROC 0.6526 — corroborating only"
    ]
  },
  "key_evidence": [],
  "full_case_file_ref": "snap://SAR-2025-00471/SP-2",
  "similar_cases": ["SAR-2024-00122", "SAR-2023-00844"],
  "regulatory_deadline": "2025-09-01",
  "actions_available": ["APPROVE_FILE", "APPROVE_NO_FILE", "REQUEST_ADDITIONAL_INVESTIGATION", "OVERRIDE_WITH_NOTES"]
}
```

### 6.3 Human Override Handling

Override reason is **mandatory** (minimum 20 characters). Override stored in episodic memory and logged to audit trail as `HUMAN_OVERRIDE`. Override fed back to the relevant agent as a correction signal.

---

## 7. Contextual Handover Packets

### 7.1 Standard Handover Packet Schema

```json
{
  "handover_id": "HO-2025-00471-003",
  "from_agent": "L2_INVESTIGATION_AGENT",
  "to_agent": "L3_NARRATIVE_DRAFTING_AGENT",
  "case_id": "SAR-2025-00471",
  "timestamp": "2025-07-18T11:30:00Z",
  "sync_point_ref": "snap://SAR-2025-00471/SP-2",
  "decision": "FILE",
  "decision_made_by": "HUMAN:INVESTIGATOR-07",
  "context_summary": {
    "what_happened": "14 structured cash deposits over 22 days, all below $10K. Total: $127,400. Pattern consistent with smurfing (fan_in + structuring_sequence detection). Funds transferred to 3 LLCs within 48 hours. LSTM early warning raised 13 days prior.",
    "who_is_subject": "Individual, freelance consultant, 7-year customer, HIGH KYC risk.",
    "behavioral_flags": ["detect_money_mules"],
    "detection_methods": ["detect_fan_in", "detect_structuring_sequence", "detect_money_mules", "gnn_mule_classification"],
    "detection_bounds": {
      "cycle_detection_max_k": 6, "max_cycles": 500, "cycles_found": 3, "bound_approached": false
    },
    "model_caveats": [
      "GNN mule classification is corroborating (AUROC 0.6526) — supported by detect_money_mules",
      "GBDT score corroborating (synthetic labels)",
      "LSTM score primary (AUROC 0.9990), cold start not applicable (42 days history)"
    ],
    "key_red_flags": [
      "All 14 deposits $8,500–$9,900 across 4 branches",
      "Funds to 3 Delaware LLCs with no apparent business operations",
      "LSTM early warning: 13-day lead before threshold breach",
      "Adverse media: related entity had prior fraud allegation (2023)"
    ],
    "jurisdiction": "US",
    "filing_deadline": "2025-09-01"
  },
  "model_version_ref": "snap://SAR-2025-00471/model_versions_at_ingestion",
  "similar_cases": ["SAR-2024-00122", "SAR-2023-00844"],
  "next_agent_instructions": "Draft 5W SAR narrative. Include LSTM early warning lead time. Include GNN caveat for mule classification. Cycle detection bounds need not be disclosed (bound not approached). Jurisdiction: US — FinCEN Form 111."
}
```

### 7.2 Handover Trigger Rules

| From → To | Trigger Condition | Handover Type |
|----------|-----------------|--------------|
| Ingestion → Pre-Triage LSTM | Alert scored | Automated |
| Pre-Triage LSTM → Typology | Watch entry or pass-through | Automated |
| Typology → L1 Triage | Classification complete | Automated |
| L1 Triage → SP-1 | Decision issued | Sync point (blocking) |
| SP-1 → L2 Cluster | Human approved ESCALATE | Human-gated |
| KYC / Adverse / Network → L2 Investigation | All parallel agents complete | Join-and-pass |
| L2 Investigation → RFI Agent | Open questions identified | Conditional branch |
| RFI Agent → L2 Investigation | RFI response received | Resume-trigger |
| L2 Investigation → SP-2 | Recommendation issued | Sync point (blocking) |
| SP-2 → L3 Narrative | Human FILE decision | Human-gated |
| Narrative → QC | Draft complete | Automated |
| QC → Narrative | FAIL or CONDITIONAL_PASS | Feedback loop |
| QC → SP-3 | PASS issued | Sync point (blocking) |
| SP-3 → Filing | MLRO approved | Human-gated |
| Filing → Post-Filing Monitor | SP-4 confirmed | Automated |
| Retraining event → Post-Filing Monitor | Model version change on event bus | Automated |

---

## 8. End-to-End Flow Diagram

```
START: TMS Alert Generated
         │
         ▼
┌──────────────────────────────────────────────────┐
│ Alert Ingestion & Scoring                        │
│ → /score/transaction                             │
│ → /analyze/sequence                              │
│ → /consolidate/risks (5-phase weighted score)    │
│ Priority tiers: CRITICAL≥75 / HIGH 60-74 /       │
│ MEDIUM 40-59 / LOW 20-39 (+15% multi-flag boost) │
│ Record model_versions{}. Flag cold_start if <14d │
└──────────────────┬───────────────────────────────┘
                   │
                   ▼
┌──────────────────────────────────────────────────┐
│ Pre-Triage LSTM Early Warning Agent              │
│ → /predict/links (AUROC 0.9990)                  │
│ Cold start excluded (< 14 days history)          │
│ score ≥ 0.70 + consolidated < 60 → WATCH LIST    │
│ Watch promoted when consolidated ≥ 60            │
└──────────────────┬───────────────────────────────┘
                   │
                   ▼
┌──────────────────────────────────────────────────┐
│ Typology Classifier                              │
│ Maps phases_flagged to typologies via            │
│ detection-method evidence                        │
│ (fan_in, CSR cycles, detect_money_mules, etc.)   │
└──────────────────┬───────────────────────────────┘
                   │
                   ▼
┌──────────────────────────────────────────────────┐
│ L1 Triage Agent                                  │
│ Interprets behavioral flags                      │
│ FORCE-ESCALATE on: money_mules, synthetic_id,   │
│ bust_out, post_compromise, app_fraud             │
│ Notes LSTM cold-start in rationale               │
└──────┬──────────────────────────────────────────┘
       │
  ┌────┴──────┐
  │           │
MITIGATE   ESCALATE
  │           │
[Doc]    ◄══ SP-1 ══► [HIL-1: Analyst Review]
[Archive]      │
               │ APPROVED
               ▼
   ┌──────────────────────────────────────────┐
   │ PARALLEL L2 SUPPORT AGENTS              │
   │ KYC Profile │ Adverse Media │ Network   │
   │                    │                   │
   │ Network Agent calls /graph/analyze      │
   │ GNN results tagged AUROC 0.6526        │
   │ Cycle bounds checked (max_k=6, 500)    │
   └──────────────┬───────────────────────┘
                  │ JOIN
                  ▼
   ┌──────────────────────────────────────┐
   │ L2 Investigation Agent              │
   │ Includes detection bounds disclosure │
   │ GNN caveat in case file             │
   │ Open questions? → RFI Agent         │
   └──────────────┬──────────────────────┘
                  │
            ◄══ SP-2 ══► [HIL-2: FILE/NO-FILE]
                  │
       ┌──────────┴───────────┐
       │                      │
    NO-FILE                 FILE
       │         ┌────────────▼────────────────────┐
  [Archive]      │ Jurisdiction Router              │
                 └────────────┬────────────────────┘
                              ▼
                 ┌────────────────────────────────────┐
                 │ L3 Narrative Drafting Agent        │
                 │ Cites detection methods; includes  │
                 │ GNN caveat; LSTM lead time noted   │
                 └────────────┬───────────────────────┘
                              ▼
                 ┌────────────────────────────────────┐
                 │ L3 Quality Control Agent           │
                 │ Checks model version evidence block│
                 │ Flags MODEL_VERSION_DRIFT if found │
                 └────────────┬───────────────────────┘
                              │
                        ◄══ SP-3 ══► [HIL-3: MLRO Sign-Off]
                                     [HIL-3b: if drift flag]
                              │ APPROVED
                              ▼
                 ┌────────────────────────────────────┐
                 │ Filing Agent                       │
                 │ Records model_versions_at_filing   │
                 │ in SAR evidence block              │
                 └────────────┬───────────────────────┘
                              │
                        ◄══ SP-4 ══► [Auto confirmed]
                              │
                 ┌────────────▼───────────────────────┐
                 │ Post-Filing Monitor                 │
                 │ Calls /consolidate/risks daily/weekly│
                 │ Detects MODEL_DRIFT_DELTA after     │
                 │ adversarial retraining cycles       │
                 └────────────┬───────────────────────┘
                              │
                        ◄══ SP-5 ══► [HIL-5: Re-SAR or Score Reversal]
```

---

## 9. Error Handling and Escalation Paths

| Failure Scenario | Detection Point | Recovery Action |
|----------------|----------------|----------------|
| TMS feed unavailable | Ingestion Agent | Retry 3x; alert System Admin; queue for manual review |
| `/score/transaction` unavailable | Ingestion Agent | Retry with exponential backoff; flag PARTIAL_SCORE; continue with remaining endpoints |
| `/consolidate/risks` unavailable | Ingestion Agent | Retry 3x; if fails, use last known score with STALE_SCORE flag; alert operator |
| `/graph/analyze` unavailable | Network Analysis Agent | Flag GRAPH_ANALYSIS_INCOMPLETE; alert investigator; proceed without graph output |
| `/predict/links` unavailable | Pre-Triage LSTM Agent | Log; skip polling cycle; retry on next scheduled interval |
| GNN Embedding Cache miss | Network Analysis Agent | Trigger EmbeddingBuilder recomputation; store result; proceed |
| KYC API timeout | KYC Profile Agent | Use cached KYC snapshot (< 30 days) and flag STALE_KYC |
| RFI no response by deadline | RFI Agent | Escalate to L2 investigator; L2 proceeds with available evidence; document non-response |
| QC FAIL loop (> 2 cycles) | QC Agent | Escalate to L3 human reviewer with diff of failing elements |
| MODEL_VERSION_DRIFT detected at QC | QC Agent | Halt at SP-3; route to MLRO for resolution; never auto-file with drift |
| Filing portal rejection | Filing Agent | Parse error code; route to QC for correction; retry after fix |
| Adversarial retraining mid-case | Post-Filing Monitor | Re-score; emit MODEL_DRIFT_DELTA event; route to SP-5 if delta > 15 |
| Deadline breach risk | Governance Agent | Alert to MLRO and Compliance Director 7 days prior |
| MLRO non-response at SP-3 | System | Escalate to Compliance Director; never auto-file |
| Human override without reason | HIL Interface | Block until reason provided (minimum 20 characters) |
| Case idle > 5 days | System | Reminder to case owner; flag to supervisor after 7 days |

---

## 10. Audit Trail Design

### 10.1 Audit Event Schema

```json
{
  "audit_id": "AUD-2025-00471-0042",
  "case_id": "SAR-2025-00471",
  "event_type": "MODEL_DRIFT_DELTA",
  "timestamp": "2025-08-10T09:15:00Z",
  "actor": { "type": "SYSTEM", "agent": "POST_FILING_MONITOR_AGENT" },
  "action": "Score re-computed after adversarial retraining cycle v3.3→v3.4",
  "data": {
    "old_model_version": "gnn_v2.1",
    "new_model_version": "gnn_v2.2",
    "old_score": 93.6,
    "new_score": 74.2,
    "delta": -19.4,
    "threshold_crossed": "CRITICAL→HIGH",
    "action_taken": "SP-5_TRIGGERED"
  }
}
```

### 10.2 Mandatory Audit Events

| Event | Triggered By |
|-------|-------------|
| `ALERT_INGESTED` | Alert Ingestion Agent |
| `LSTM_WATCH_ENTERED` | Pre-Triage LSTM Agent |
| `LSTM_WATCH_PROMOTED` | Pre-Triage LSTM Agent |
| `LSTM_WATCH_EXPIRED` | Pre-Triage LSTM Agent |
| `TYPOLOGY_CLASSIFIED` | Typology Classifier Agent |
| `L1_DECISION_ISSUED` | L1 Triage Agent |
| `SYNC_POINT_CAPTURED` | System (at every SP) |
| `HUMAN_APPROVED` | Any HIL touchpoint |
| `HUMAN_OVERRIDE` | Any HIL touchpoint with override |
| `KYC_PROFILE_BUILT` | KYC Profile Agent |
| `ADVERSE_MEDIA_SCREENING_COMPLETE` | Adverse Media Agent |
| `NETWORK_ANALYSIS_COMPLETE` | Network Analysis Agent |
| `RFI_ISSUED` | RFI Agent |
| `RFI_RESPONSE_RECEIVED` | RFI Agent |
| `RFI_EXPIRED` | RFI Agent |
| `L2_INVESTIGATION_COMPLETE` | L2 Investigation Agent |
| `NARRATIVE_DRAFTED` | L3 Narrative Agent |
| `QC_COMPLETE` | QC Agent |
| `MODEL_VERSION_DRIFT_FLAGGED` | QC Agent |
| `JURISDICTION_ROUTED` | Jurisdiction Router Agent |
| `SAR_FILED` | Filing Agent |
| `FILING_REJECTED` | Filing Agent |
| `MONITORING_CHECK` | Post-Filing Monitor Agent |
| `MODEL_DRIFT_DELTA` | Post-Filing Monitor Agent |
| `CONTINUING_SAR_TRIGGERED` | Post-Filing Monitor Agent |
| `GOVERNANCE_REPORT_GENERATED` | Governance Agent |

### 10.3 Retention and Access Policy

- **Retention:** Minimum 5 years from SAR filing; 7 years recommended.
- **Access:** Audit trail READ-ONLY for all agents. Append-only via system event bus.
- **Immutability:** No record may be modified or deleted.
- **Model Evidence:** model_versions_at_ingestion and model_versions_at_filing retained alongside every filed SAR for the full 7-year period.

---

## 11. Detection Pipeline Integration Contract

The SAR Agent System depends on the **AML Topology Detection System** as an external service. Agents consume detection outputs via REST API; they do not reimplement detection logic.

### 11.1 REST API Endpoints

| Endpoint | Method | Called By | Purpose |
|---------|--------|----------|---------|
| `/score/transaction` | POST | Alert Ingestion Agent | GBDT per-transaction fraud probability (AUROC 0.8799) |
| `/analyze/sequence` | POST | Alert Ingestion Agent | Structuring sequence detection (CTR-evasion patterns) |
| `/predict/links` | POST | Pre-Triage LSTM Agent | LSTM emerging link probabilities (AUROC 0.9990, 7–21 day horizon) |
| `/graph/analyze` | POST | Network Analysis Agent | GNN node classification + fan-in/out/cycles/centrality |
| `/consolidate/risks` | POST | Alert Ingestion Agent, Post-Filing Monitor | 5-phase weighted risk score + priority tier |
| `/health` | GET | System watchdog | Service availability check |

### 11.2 Standard Response Fields

All scoring endpoints return:
```json
{
  "risk_score": 0.0,
  "signals": { "phase": "value" },
  "priority_tier": "CRITICAL | HIGH | MEDIUM | LOW",
  "X-Model-Version": "model_name:version_id"
}
```
The `X-Model-Version` response header must be captured by every calling agent and stored in the case record's `model_versions{}` block.

### 11.3 Fallback Behavior When Endpoints Unavailable

| Endpoint | Fallback |
|---------|---------|
| `/score/transaction` | Use last cached GBDT score (< 1 hour); flag STALE_GBDT_SCORE |
| `/consolidate/risks` | Use sum of available phase scores; flag PARTIAL_CONSOLIDATION |
| `/predict/links` | Skip LSTM polling cycle; retry on next interval; no impact on active alerts |
| `/graph/analyze` | Flag GRAPH_ANALYSIS_INCOMPLETE; L2 investigator notified |
| All endpoints down | Hold alert in queue; alert System Admin; SLA: restore within 2 hours |

### 11.4 Model Performance Reference

| Model | AUROC | F1 | Training Data | Operational Notes |
|-------|-------|-----|--------------|-----------------|
| LSTM Link Predictor | 0.9990 | 0.9895 | Synthetic | Highest confidence; requires ≥14 days history |
| Sequence Detector | 1.0000 | 1.0000 | Synthetic (independent test set) | Treat with caution — see §14 |
| GBDT Transaction Scorer | 0.8799 | 0.4730 | Synthetic (heuristic labels) | Corroborating only; needs real-data retraining for production |
| GNN Node Classifier | 0.6526 | 0.9121 | Synthetic | Lowest AUROC; never sole basis for SAR filing |
| PPO Adversarial Agent | — | — | RL environment | Not a detector; hardens models via adversarial retraining |

### 11.5 Adversarial Hardening Loop

The PPO Adversarial Agent continuously generates evasion transaction patterns (peel chains, forked peels, smurfing rings, funnels, mule patterns) and rewards itself for evading detection. Detected evasion patterns are added to the training set; GBDT and GNN are retrained on the augmented dataset. This produces periodic model version increments. The Post-Filing Monitor Agent listens for retraining completion events and re-scores all active monitored entities.

---

## 12. Model Version Tracking and Evidence Provenance

### 12.1 Version Schema

```json
{
  "model_name": "gbdt",
  "version_id": "lgb_v3.2",
  "training_date": "2025-06-15",
  "auroc_at_deployment": 0.8799,
  "trained_on": "synthetic",
  "adversarial_retrain_cycles": 12,
  "notes": "Trained on heuristic fraud labels from _compute_fraud_risk()"
}
```

### 12.2 Capture Points

Model versions must be captured and stored at three points in the SAR lifecycle:

| Capture Point | Storage Location | Agent Responsible |
|--------------|----------------|-----------------|
| At alert ingestion | `alert_record.model_versions{}` | Alert Ingestion Agent |
| At L2 investigation complete | `case_record.phases.l2_investigation.model_versions{}` | L2 Investigation Agent |
| At filing | `case_record.phases.filing.model_versions_at_filing{}` | Filing Agent |

### 12.3 Version Drift Detection

The L3 QC Agent compares `model_versions_at_ingestion` with `model_versions_at_filing`. If any version identifier differs (caused by an adversarial retraining cycle completing between ingestion and filing):
1. Flag `MODEL_VERSION_DRIFT = true` in QC report.
2. Re-score the original alert evidence under the new model version.
3. Compute score delta.
4. If delta > 10 points: route to MLRO for assessment before filing proceeds.
5. If delta ≤ 10 points: MLRO notified (non-blocking) and both version sets recorded in the SAR evidence block.

### 12.4 Audit Query Support

For any filed SAR, an auditor can retrieve:
- The model versions that produced the detection evidence
- The consolidated score at the time of each sync point
- Any model drift events that occurred during the case lifecycle
- The PPO adversarial agent retraining cycle count at filing time

---

## 13. Behavioral Detector Signal Reference Table

The AML Topology Detection System's `behavioral_detector.py` includes 12 detectors. This table maps each to its SAR process implications.

| Detector | Signal Detected | Risk Component | Typology Category | L1 Action | L2 Narrative Field | SAR Typology Code |
|---------|---------------|---------------|-----------------|----------|-------------------|------------------|
| `detect_money_mules()` | Multi-homing (receives from multiple sources); dormancy-then-spike | Behavioral 10% | Placement / Layering (mule_network) | **FORCE-ESCALATE** | Modus operandi: mule network description; timeline of dormancy and spike | Money Laundering — structuring/layering |
| `detect_synthetic_identity()` | Thin credit file + sudden high utilisation spike | Behavioral 10% | Placement (funding_fraud) | **FORCE-ESCALATE** | Subject disposition: identity risk note; sparse KYC history documented | Identity fraud / Structuring |
| `detect_bust_out()` | Rapid credit line drain after account establishment | Behavioral 10% | Integration (business_commingling) | **FORCE-ESCALATE** | Chronology: account age, credit limit, drain timeline | Bank fraud / Money Laundering |
| `detect_post_compromise()` | Rapid large transfers immediately after login | Behavioral 10% | Account takeover (account_takeover) | **FORCE-ESCALATE** | Chronology: login timestamp, transfer timestamps, amounts, beneficiaries | Account Takeover / Wire fraud |
| `detect_app_fraud()` | Payee mismatch; unusual country/hour combination | Behavioral 10% | Placement (funding_fraud) | **FORCE-ESCALATE** | Chronology: payee details, mismatch evidence, transaction time/geography | APP fraud / Wire fraud |
| `detect_credential_stuffing()` | High failed-login ratio before successful authentication | Behavioral 10% | Account compromise precursor | Additional scrutiny | Subject disposition: access event log summary | Account Compromise |
| `detect_low_and_slow()` | Extended low-rate brute-force campaign | Behavioral 10% | Account compromise precursor | Additional scrutiny | Subject disposition: access pattern duration | Account Compromise |
| `detect_bruteforce_and_new_device()` | Attack followed by new device login | Behavioral 10% | Account takeover | Additional scrutiny | Chronology: attack timeline, new device fingerprint | Account Takeover |
| `detect_channel_hopping()` | Multi-channel activity in short window (branch, ATM, online, mobile) | Behavioral 10% | Layering | Additional scrutiny | Modus operandi: channel sequence; layering context | Layering |
| `detect_impossible_travel()` | Geographically impossible login sequence | Behavioral 10% | Account compromise / mule | Additional scrutiny | Subject disposition: geography of access events | Account Compromise / Mule |
| `compare_fingerprints()` | Device fingerprint deviation from established baseline | Behavioral 10% | Account takeover precursor | Additional scrutiny | Subject disposition: device change event noted | Account Compromise |
| `analyze_biometrics()` | Behavioural biometric anomaly (typing cadence, swipe patterns) | Cyber 10% | Account takeover | Additional scrutiny | Subject disposition: biometric anomaly noted if available | Account Compromise |

**Usage rules:**
- Any FORCE-ESCALATE flag overrides L1 MITIGATE regardless of consolidated score.
- Multiple behavioral flags in one case increase the evidentiary weight of the SAR narrative.
- Behavioral flags with no corresponding transaction anomaly should be flagged for additional investigation before filing.

---

## 14. Known Limitations and Operational Bounds

Each limitation is paired with a compensating control required before an SAR can be filed or a case can be closed.

### 14.1 Cycle Detection Bounds

**Limitation:** CSR cycle detection runs with `max_k=6` (maximum chain length 6 hops) and `max_cycles=500`. Transaction chains longer than 6 hops are not detected. In dense graphs, only the first 500 cycles are analyzed.

**Impact on SAR:** A layering scheme structured as a 7+ hop chain will not be fully captured by automated detection. A dense network may have additional cycles beyond the 500 returned.

**Compensating Control:** When `cycles_found` approaches 500 or the known chain depth approaches 6, the L2 Investigation Agent must flag `CYCLE_BOUND_APPROACHED` and the investigator must conduct a targeted manual review of chain extensions. This must be documented in the case file and disclosed in the SAR narrative if relevant.

---

### 14.2 LSTM Cold Start

**Limitation:** The LSTM Link Predictor requires a minimum of **14 days of transaction history** per account for reliable embeddings. Accounts with fewer than 14 days of history produce unreliable LSTM scores.

**Impact on SAR:** The LSTM component represents 25% of the consolidated risk score. For new accounts, the effective scoring weight is on 75% of signals, meaning the consolidated score may understate risk.

**Compensating Control:** `lstm_cold_start = true` is flagged throughout the case. L1 triage applies higher scrutiny. The 25% LSTM weight absence is disclosed in all triage rationales and in the SAR narrative. For accounts under 14 days old with HIGH KYC risk: mandatory escalation regardless of consolidated score.

---

### 14.3 GBDT Synthetic Training Labels

**Limitation:** The GBDT Transaction Scorer (AUROC 0.8799, F1 0.4730) was trained on labels derived from a heuristic risk-scoring function (`_compute_fraud_risk()`), not real SAR filings. The training data may not capture the full distribution of real-world laundering typologies.

**Impact on SAR:** GBDT scores alone do not constitute sufficient evidentiary basis for SAR filing. A SAR filed primarily on GBDT evidence may face regulatory defensibility challenges.

**Compensating Control:** GBDT scores are treated as corroborating, not determinative. Any SAR filed requires at least one additional corroborating signal from a non-GBDT component (LSTM, spatial cycles, or a behavioral detector flag). The `gbdt_synthetic_label = true` flag is recorded in the case file and disclosed to the L3 reviewer.

---

### 14.4 GNN Node Classifier AUROC

**Limitation:** The GNN Node Classifier has AUROC 0.6526 — the lowest among all models. This means GNN-derived classifications (mule node, shell entity) have materially higher false-positive rates than LSTM or GBDT.

**Impact on SAR:** GNN findings cannot be the sole basis for a SAR filing. An SAR filed on GNN evidence alone may misclassify legitimate entities as mules or shells.

**Compensating Control:** All GNN-derived findings carry a mandatory confidence qualifier in every agent output, case file entry, and SAR narrative section where they appear. L3 QC Agent validates the qualifier is present before issuing PASS.

---

### 14.5 Batch-Only Pipeline (No Real-Time Streaming)

**Limitation:** The AML Topology Detection System is batch-oriented. Streaming mode (real-time per-transaction scoring with sub-second latency) is not natively supported.

**Impact on SAR:** For high-frequency transaction patterns, there may be a lag between the transaction event and the alert entering the L1 queue. This affects the 30-day review window under the 30-30-30 rule.

**Compensating Control:** The Governance Agent monitors pipeline processing lag. If processing delay exceeds 24 hours, the SLA countdown for the 30-30-30 rule is adjusted from the pipeline-processed timestamp, not the original transaction timestamp. MLRO is notified of systemic lag events.

---

### 14.6 Sequence Detector Evaluation Caveat

**Limitation:** The Sequence Detector reports F1=1.0000 and AUROC=1.0000 on its evaluation set. These metrics are on an independent synthetic test set that does not share the same transaction universe as the GBDT test set. Perfect scores on synthetic data are indicative of data characteristics rather than real-world generalisability.

**Impact on SAR:** Structuring sequence detections should be treated as high-confidence alerts on synthetic-style patterns but may miss novel real-world structuring variants.

**Compensating Control:** Structuring sequence alerts are corroborated against transaction-level data (actual amounts, dates, branches) before L2 escalation. The sequence detection alone is not sufficient for SAR filing without corroborating transactional evidence.

---

### 14.7 Adversarial Retraining Model Variability

**Limitation:** The PPO Adversarial Agent triggers periodic GBDT and GNN retraining. This means model versions in production are not static. A case investigated under model version v3.2 may be re-scored under v3.4 by the time it reaches the Filing Agent.

**Impact on SAR:** Score changes mid-case could theoretically change the filing decision if not managed.

**Compensating Control:** Model versions are locked at ingestion (`model_versions_at_ingestion`). All agent decisions are recorded against the ingestion-time model version. The QC Agent detects version drift; material drift (>10 points) is escalated to the MLRO. The SAR evidence block records both ingestion-time and filing-time versions for full audit traceability.

---

*This document serves as the authoritative implementation specification for the SAR Agentic System. It must be read in conjunction with `ARCHITECTURE.md` (AML Topology Detection System). All agents must be built to this interface contract. Deviations require MLRO and Compliance Director approval and must be documented in the system change log.*

*Last updated: 2026-04-06*
