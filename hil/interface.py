"""
Human-in-Loop Interface — Approval Token Management.
Manages the full HIL lifecycle: token issuance, approval, rejection, and override.
The Streamlit dashboard (hil/dashboard.py) calls these functions.
"""

from __future__ import annotations

from typing import Any

from ..configs.loader import get_config
from ..memory.hot import peek_hil_token
from ..memory.warm import get_sync_point_by_token, get_pending_hil_requests
from ..sync_engine.sync_points import resolve_hil


# ── Token Inspection ──────────────────────────────────────────────────

def get_hil_request_detail(hil_token: str) -> dict[str, Any] | None:
    """
    Return full detail for a pending HIL request, combining:
    - Token payload (from Redis)
    - Sync-point record (from PostgreSQL, includes case snapshot and priority)
    """
    token_payload = peek_hil_token(hil_token)
    if not token_payload:
        return None

    sp_record = get_sync_point_by_token(hil_token)
    if not sp_record:
        return None

    cfg = get_config()
    from datetime import datetime, timezone
    sla_deadline = sp_record.get("sla_deadline")
    hours_remaining = None
    if sla_deadline:
        if hasattr(sla_deadline, "replace"):
            sla_deadline_aware = sla_deadline.replace(tzinfo=timezone.utc)
        else:
            sla_deadline_aware = sla_deadline
        delta = sla_deadline_aware - datetime.now(timezone.utc)
        hours_remaining = round(delta.total_seconds() / 3600, 1)

    return {
        "hil_token": hil_token,
        "case_id": sp_record["case_id"],
        "sp_id": sp_record["sp_id"],
        "sp_row_id": sp_record["id"],
        "status": sp_record["status"],
        "hours_remaining": hours_remaining,
        "sla_deadline": str(sla_deadline) if sla_deadline else None,
        "priority_tier": sp_record.get("priority_tier"),
        "consolidated_score": sp_record.get("consolidated_score"),
        "typology": sp_record.get("typology"),
        "customer_id": sp_record.get("customer_id"),
        "case_status": sp_record.get("case_status"),
        "snapshot_data": sp_record.get("snapshot_data"),
        "available_decisions": _available_decisions(sp_record["sp_id"]),
    }


def _available_decisions(sp_id: str) -> list[str]:
    """Return valid decision options for a given sync point."""
    decision_map = {
        "SP1":  ["APPROVE_ESCALATE", "APPROVE_MITIGATE", "OVERRIDE_WITH_NOTES"],
        "SP1B": ["APPROVE_MITIGATE", "OVERRIDE_WITH_NOTES"],
        "SP2":  ["APPROVE_FILE", "APPROVE_NO_FILE", "REQUEST_MORE_INFO", "OVERRIDE_WITH_NOTES"],
        "SP3":  ["APPROVE_FILING", "OVERRIDE_WITH_NOTES"],
        "SP5":  ["APPROVE_FILE", "APPROVE_NO_FILE", "OVERRIDE_WITH_NOTES"],
    }
    return decision_map.get(sp_id, ["OVERRIDE_WITH_NOTES"])


# ── Approval Actions ─────────────────────────────────────────────────

def approve(
    hil_token: str,
    decision: str,
    user_id: str,
    override_reason: str | None = None,
) -> dict[str, Any]:
    """
    Process a human approval action.
    Returns the resolved sync-point record.
    Raises ValueError for invalid inputs (expired token, bad override reason, etc.).
    """
    cfg = get_config()

    # Validate override reason before any DB writes
    if "OVERRIDE" in decision.upper():
        min_chars = cfg["hil"]["min_override_reason_chars"]
        if not override_reason or len(override_reason.strip()) < min_chars:
            raise ValueError(
                f"Override reason must be at least {min_chars} characters. "
                f"Received: {len(override_reason or '')} characters."
            )

    resolved = resolve_hil(
        hil_token=hil_token,
        decision=decision,
        resolved_by=user_id,
        override_reason=override_reason,
    )

    return resolved


# ── Dashboard Data ────────────────────────────────────────────────────

def list_pending_approvals() -> list[dict[str, Any]]:
    """
    Return all pending HIL requests sorted by SLA deadline (most urgent first).
    Used by the Streamlit dashboard to populate the approval queue.
    """
    return get_pending_hil_requests()


def get_hil_stats() -> dict[str, Any]:
    """Return summary statistics for the HIL dashboard header."""
    from sqlalchemy import text
    from ..database.connection import get_db_session

    with get_db_session() as session:
        stats = session.execute(text("""
            SELECT
                COUNT(*) FILTER (WHERE status = 'PENDING') AS pending,
                COUNT(*) FILTER (WHERE status = 'PENDING'
                    AND sla_deadline < NOW()) AS overdue,
                COUNT(*) FILTER (WHERE status = 'APPROVED'
                    AND resolved_at > NOW() - INTERVAL '24 hours') AS approved_24h,
                COUNT(*) FILTER (WHERE status = 'APPROVED'
                    AND decision LIKE '%OVERRIDE%'
                    AND resolved_at > NOW() - INTERVAL '24 hours') AS overrides_24h
            FROM sync_points
        """)).mappings().first()

    return dict(stats) if stats else {}
