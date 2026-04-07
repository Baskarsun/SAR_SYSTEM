"""
LangGraph Orchestration Runtime — Phase 0 Foundation.
Defines the base graph state, checkpoint store, and interrupt/resume mechanism.
Agent nodes are added in later phases; this module provides the scaffolding.
"""

from __future__ import annotations

import json
from typing import Any, TypedDict

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph

from ..configs.loader import get_config
from ..event_bus.streams import publish_case_event


# ── Graph State Definition ────────────────────────────────────────────

class SARCaseState(TypedDict, total=False):
    """
    Shared state passed between all agent nodes in the LangGraph graph.
    Each field is populated by the agent responsible for it.
    Optional by default (total=False) — agents only write their own fields.
    """
    # Case identity
    case_id: str
    alert_id: str
    customer_id: str

    # Phase outputs
    alert_scored: dict           # Alert Ingestion Agent output
    lstm_watch: dict             # Pre-Triage LSTM Agent output
    typology: dict               # Typology Classifier output
    l1_decision: dict            # L1 Triage Agent output
    kyc_profile: dict            # KYC Profile Agent output
    adverse_media: dict          # Adverse Media Agent output
    network_graph: dict          # Network Analysis Agent output
    rfi_records: list            # RFI Agent output
    l2_case_file: dict           # L2 Investigation Agent output
    narrative_draft: str         # L3 Narrative Drafting Agent output
    qc_report: dict              # L3 QC Agent output
    jurisdiction: dict           # Jurisdiction Router output
    filing_receipt: dict         # Filing Agent output
    monitoring_status: dict      # Post-Filing Monitor output

    # Sync-point control
    current_sp: str | None       # Active sync point ID (SP1–SP5)
    sp_token: str | None         # HIL token for the active SP
    sp_resolved: bool            # True when HIL approved the current SP
    sp_decision: str | None      # Human's decision at the last SP

    # Model versions (accumulated throughout the run)
    model_versions: dict

    # Flags
    lstm_cold_start: bool
    gbdt_synthetic_label: bool
    cycle_bound_approached: bool
    model_version_drift: bool

    # Error tracking
    errors: list[str]


# ── Checkpoint Store ──────────────────────────────────────────────────

def get_checkpoint_store() -> PostgresSaver:
    """
    Returns a LangGraph PostgresSaver checkpoint store backed by the SAR database.
    Checkpoints enable suspend/resume across the long-running SAR lifecycle.
    """
    cfg = get_config()
    return PostgresSaver.from_conn_string(cfg["postgres"]["dsn"])


# ── Base Graph ────────────────────────────────────────────────────────

def build_base_graph() -> StateGraph:
    """
    Build the SAR LangGraph state graph skeleton.
    Agent nodes are registered by each phase module via register_node().
    This function defines the overall structure; edges are added progressively.
    """
    graph = StateGraph(SARCaseState)

    # Placeholder START — real nodes added in Phase 2+
    graph.add_node("__start__", _start_node)
    graph.add_edge(START, "__start__")
    graph.add_edge("__start__", END)

    return graph


def _start_node(state: SARCaseState) -> SARCaseState:
    """Initial no-op node. Replaced as agent nodes are registered."""
    return state


def compile_graph(graph: StateGraph):
    """Compile the graph with checkpoint store attached."""
    checkpointer = get_checkpoint_store()
    return graph.compile(checkpointer=checkpointer)


# ── Thread / Case Session Management ─────────────────────────────────

def make_thread_config(case_id: str) -> dict:
    """
    Generate a LangGraph thread configuration for a case.
    The thread_id maps to the LangGraph checkpoint key.
    """
    return {"configurable": {"thread_id": case_id}}


def get_case_checkpoint(compiled_graph, case_id: str) -> dict[str, Any] | None:
    """
    Retrieve the latest checkpoint state for a case.
    Returns None if no checkpoint exists (new case).
    """
    cfg = make_thread_config(case_id)
    state = compiled_graph.get_state(cfg)
    return state.values if state else None


def resume_case(compiled_graph, case_id: str, resume_input: dict | None = None) -> dict:
    """
    Resume a suspended case from its last checkpoint.
    Used after a HIL approval or RFI response is received.
    """
    cfg = make_thread_config(case_id)
    publish_case_event("CASE_RESUMED", case_id,
                       {"trigger": resume_input or "manual_resume"})
    result = compiled_graph.invoke(resume_input or {}, config=cfg)
    return result


# ── Interrupt Helpers ─────────────────────────────────────────────────

def interrupt_for_hil(state: SARCaseState, sp_id: str, token: str) -> SARCaseState:
    """
    Mark the graph state as waiting for HIL resolution.
    The LangGraph interrupt() call in the agent node will suspend execution.
    This helper updates state fields before the interrupt fires.
    """
    return {
        **state,
        "current_sp": sp_id,
        "sp_token": token,
        "sp_resolved": False,
    }


def mark_sp_resolved(state: SARCaseState, decision: str) -> SARCaseState:
    """Called when HIL resolution is received to clear the SP wait state."""
    return {
        **state,
        "sp_resolved": True,
        "sp_decision": decision,
        "current_sp": None,
        "sp_token": None,
    }


# ── Health Check ──────────────────────────────────────────────────────

def check_langgraph_health() -> dict:
    """Verify the checkpoint store is accessible."""
    try:
        store = get_checkpoint_store()
        # Attempt a no-op operation to confirm connectivity
        store.setup()
        return {"status": "ok", "checkpoint_store": "PostgresSaver"}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}
