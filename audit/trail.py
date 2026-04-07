"""
Audit Trail — Append-Only Event Writer.
Every agent action, human decision, and system event is logged here.
The audit_events table enforces immutability via PostgreSQL triggers
(UPDATE and DELETE raise exceptions — see 001_initial_schema.sql).
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import text

from ..database.connection import get_db_session


def _generate_audit_id(case_id: str | None) -> str:
    """Generate a unique audit ID: AUD-{case_id|SYS}-{timestamp_ms}."""
    prefix = case_id[:12] if case_id else "SYS"
    ts = int(time.time() * 1000)
    return f"AUD-{prefix}-{ts}"


def log_event(
    event_type: str,
    actor_type: str,
    actor_id: str,
    action: str,
    case_id: str | None = None,
    agent_name: str | None = None,
    rationale: str | None = None,
    previous_state: dict | None = None,
    new_state: dict | None = None,
    data: dict[str, Any] | None = None,
    data_ref: str | None = None,
) -> str:
    """
    Append a single audit event. Returns the generated audit_id.

    actor_type: 'AGENT' | 'HUMAN' | 'SYSTEM'
    event_type: one of the 26 mandatory event types defined in the spec (Section 10.2)
    """
    import json

    audit_id = _generate_audit_id(case_id)

    sql = text("""
        INSERT INTO audit_events
            (audit_id, case_id, event_type, actor_type, actor_id, agent_name,
             action, rationale, previous_state, new_state, data, data_ref)
        VALUES
            (:audit_id, :case_id, :event_type, :actor_type, :actor_id, :agent_name,
             :action, :rationale, :previous_state::jsonb, :new_state::jsonb,
             :data::jsonb, :data_ref)
    """)

    with get_db_session() as session:
        session.execute(sql, {
            "audit_id": audit_id,
            "case_id": case_id,
            "event_type": event_type,
            "actor_type": actor_type,
            "actor_id": actor_id,
            "agent_name": agent_name,
            "action": action,
            "rationale": rationale,
            "previous_state": json.dumps(previous_state) if previous_state else None,
            "new_state": json.dumps(new_state) if new_state else None,
            "data": json.dumps(data) if data else None,
            "data_ref": data_ref,
        })

    return audit_id


def get_case_audit_trail(case_id: str) -> list[dict[str, Any]]:
    """Retrieve the full ordered audit trail for a case."""
    sql = text("""
        SELECT * FROM audit_events
        WHERE case_id = :case_id
        ORDER BY timestamp ASC
    """)
    with get_db_session() as session:
        rows = session.execute(sql, {"case_id": case_id}).mappings().all()
    return [dict(r) for r in rows]


def verify_immutability(case_id: str) -> dict:
    """
    Attempt an UPDATE on an audit event and confirm it raises an exception.
    Used in acceptance testing to verify the immutability trigger works.
    Returns {'immutable': True} if the trigger correctly fires.
    """
    sql_find = text(
        "SELECT id FROM audit_events WHERE case_id = :case_id LIMIT 1"
    )
    sql_update = text(
        "UPDATE audit_events SET action = 'TAMPERED' WHERE id = :id"
    )
    with get_db_session() as session:
        row = session.execute(sql_find, {"case_id": case_id}).first()
        if not row:
            return {"immutable": None, "reason": "No events found for this case_id"}
        try:
            session.execute(sql_update, {"id": row[0]})
            session.commit()
            return {"immutable": False, "reason": "UPDATE succeeded — trigger not working"}
        except Exception as exc:
            session.rollback()
            if "append-only" in str(exc).lower():
                return {"immutable": True}
            return {"immutable": False, "reason": str(exc)}


# ── Convenience wrappers for common event types ────────────────────────

def log_alert_ingested(case_id: str, alert_id: str, score: float, tier: str) -> str:
    return log_event(
        event_type="ALERT_INGESTED",
        actor_type="AGENT",
        actor_id="ALERT_INGESTION_AGENT",
        agent_name="AlertIngestionAgent",
        case_id=case_id,
        action=f"Alert {alert_id} ingested with consolidated score {score} ({tier})",
        data={"alert_id": alert_id, "score": score, "tier": tier},
    )


def log_human_approved(case_id: str, sp_id: str, user_id: str, decision: str) -> str:
    return log_event(
        event_type="HUMAN_APPROVED",
        actor_type="HUMAN",
        actor_id=user_id,
        action=f"Human approved {sp_id} with decision: {decision}",
        case_id=case_id,
        data={"sp_id": sp_id, "decision": decision},
    )


def log_human_override(
    case_id: str, sp_id: str, user_id: str,
    original: str, override: str, reason: str
) -> str:
    return log_event(
        event_type="HUMAN_OVERRIDE",
        actor_type="HUMAN",
        actor_id=user_id,
        action=f"Human overrode {sp_id}: {original} → {override}",
        case_id=case_id,
        rationale=reason,
        previous_state={"recommendation": original},
        new_state={"decision": override},
        data={"sp_id": sp_id, "original": original, "override": override},
    )


def log_sync_point_captured(case_id: str, sp_id: str, snapshot_ref: str) -> str:
    return log_event(
        event_type="SYNC_POINT_CAPTURED",
        actor_type="SYSTEM",
        actor_id="SYNC_POINT_ENGINE",
        action=f"Sync point {sp_id} captured",
        case_id=case_id,
        data_ref=snapshot_ref,
    )


def log_sar_filed(case_id: str, jurisdiction: str, confirmation_number: str) -> str:
    return log_event(
        event_type="SAR_FILED",
        actor_type="AGENT",
        actor_id="FILING_AGENT",
        agent_name="FilingAgent",
        action=f"SAR filed with {jurisdiction}",
        case_id=case_id,
        new_state={"jurisdiction": jurisdiction, "confirmation": confirmation_number},
    )


def log_model_drift_delta(
    case_id: str, old_version: str, new_version: str,
    old_score: float, new_score: float
) -> str:
    delta = round(new_score - old_score, 2)
    return log_event(
        event_type="MODEL_DRIFT_DELTA",
        actor_type="SYSTEM",
        actor_id="POST_FILING_MONITOR_AGENT",
        agent_name="PostFilingMonitorAgent",
        action=f"Model drift detected: {old_version}→{new_version}, score delta {delta:+.1f}",
        case_id=case_id,
        previous_state={"model_version": old_version, "score": old_score},
        new_state={"model_version": new_version, "score": new_score},
        data={"delta": delta},
    )
