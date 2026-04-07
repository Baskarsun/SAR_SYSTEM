"""
Layer 2 — Warm Memory (PostgreSQL).
Case records, sync-point snapshots, model version blocks, RFI tracking.
SAR lifecycle state only — does not replace AML system stores.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..database.connection import get_db_session


# ── Case CRUD ────────────────────────────────────────────────────────

def create_case(case_id: str, alert_id: str, customer_id: str, raw_alert: dict) -> None:
    sql = text("""
        INSERT INTO cases (case_id, alert_id, customer_id, raw_alert)
        VALUES (:case_id, :alert_id, :customer_id, :raw_alert::jsonb)
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "case_id": case_id,
            "alert_id": alert_id,
            "customer_id": customer_id,
            "raw_alert": json.dumps(raw_alert),
        })


def get_case(case_id: str) -> dict[str, Any] | None:
    sql = text("SELECT * FROM cases WHERE case_id = :case_id")
    with get_db_session() as session:
        row = session.execute(sql, {"case_id": case_id}).mappings().first()
    return dict(row) if row else None


def update_case(case_id: str, **fields) -> None:
    """Dynamically update any subset of case fields."""
    if not fields:
        return
    set_clauses = ", ".join(f"{k} = :{k}" for k in fields)
    sql = text(f"UPDATE cases SET {set_clauses} WHERE case_id = :case_id")
    with get_db_session() as session:
        session.execute(sql, {"case_id": case_id, **fields})


def update_case_status(case_id: str, new_status: str) -> None:
    update_case(case_id, status=new_status)


# ── Sync-Point Snapshots ──────────────────────────────────────────────

def create_sync_point(
    case_id: str,
    sp_id: str,
    snapshot_data: dict,
    sla_hours: int | None = None,
) -> tuple[int, str]:
    """
    Create a new sync-point record. Returns (id, hil_token).
    sla_hours=None means auto-proceed (SP-4 pattern).
    """
    sla_deadline = None
    if sla_hours:
        from datetime import timedelta
        sla_deadline = datetime.now(timezone.utc) + timedelta(hours=sla_hours)

    sql = text("""
        INSERT INTO sync_points (case_id, sp_id, snapshot_data, sla_deadline)
        VALUES (:case_id, :sp_id, :snapshot_data::jsonb, :sla_deadline)
        RETURNING id, hil_token
    """)
    with get_db_session() as session:
        row = session.execute(sql, {
            "case_id": case_id,
            "sp_id": sp_id,
            "snapshot_data": json.dumps(snapshot_data),
            "sla_deadline": sla_deadline,
        }).first()

    return row[0], str(row[1])


def resolve_sync_point(
    sp_row_id: int,
    status: str,
    decision: str,
    resolved_by: str,
    override_reason: str | None = None,
) -> None:
    sql = text("""
        UPDATE sync_points
        SET status = :status,
            decision = :decision,
            resolved_by = :resolved_by,
            resolved_at = NOW(),
            override_reason = :override_reason
        WHERE id = :id
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "id": sp_row_id,
            "status": status,
            "decision": decision,
            "resolved_by": resolved_by,
            "override_reason": override_reason,
        })


def get_sync_point_by_token(hil_token: str) -> dict[str, Any] | None:
    sql = text("""
        SELECT sp.*, c.priority_tier, c.consolidated_score, c.typology,
               c.customer_id, c.status AS case_status
        FROM sync_points sp
        JOIN cases c ON c.case_id = sp.case_id
        WHERE sp.hil_token = :token
    """)
    with get_db_session() as session:
        row = session.execute(sql, {"token": hil_token}).mappings().first()
    return dict(row) if row else None


def get_pending_hil_requests() -> list[dict[str, Any]]:
    sql = text("SELECT * FROM pending_hil_requests")
    with get_db_session() as session:
        rows = session.execute(sql).mappings().all()
    return [dict(r) for r in rows]


def get_overdue_hil_requests() -> list[dict[str, Any]]:
    sql = text("SELECT * FROM overdue_hil_requests")
    with get_db_session() as session:
        rows = session.execute(sql).mappings().all()
    return [dict(r) for r in rows]


# ── Model Version Blocks ──────────────────────────────────────────────

def record_model_versions(case_id: str, capture_point: str, versions: dict) -> None:
    sql = text("""
        INSERT INTO model_versions
            (case_id, capture_point, gbdt_version, gbdt_auroc, gbdt_trained_on,
             gnn_version, gnn_auroc, gnn_trained_on, lstm_version, lstm_auroc,
             seq_version, seq_auroc, ppo_version, ppo_retrain_cycles, raw_headers)
        VALUES
            (:case_id, :capture_point, :gbdt_version, :gbdt_auroc, :gbdt_trained_on,
             :gnn_version, :gnn_auroc, :gnn_trained_on, :lstm_version, :lstm_auroc,
             :seq_version, :seq_auroc, :ppo_version, :ppo_retrain_cycles,
             :raw_headers::jsonb)
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "case_id": case_id,
            "capture_point": capture_point,
            "gbdt_version":   versions.get("gbdt", {}).get("version"),
            "gbdt_auroc":     versions.get("gbdt", {}).get("auroc"),
            "gbdt_trained_on": versions.get("gbdt", {}).get("trained_on", "synthetic"),
            "gnn_version":    versions.get("gnn", {}).get("version"),
            "gnn_auroc":      versions.get("gnn", {}).get("auroc"),
            "gnn_trained_on": versions.get("gnn", {}).get("trained_on", "synthetic"),
            "lstm_version":   versions.get("lstm", {}).get("version"),
            "lstm_auroc":     versions.get("lstm", {}).get("auroc"),
            "seq_version":    versions.get("seq", {}).get("version"),
            "seq_auroc":      versions.get("seq", {}).get("auroc"),
            "ppo_version":    versions.get("ppo_adversarial", {}).get("version"),
            "ppo_retrain_cycles": versions.get("ppo_adversarial", {}).get("retrain_cycles", 0),
            "raw_headers":    json.dumps(versions),
        })


def get_model_versions(case_id: str, capture_point: str) -> dict | None:
    sql = text("""
        SELECT * FROM model_versions
        WHERE case_id = :case_id AND capture_point = :capture_point
        ORDER BY captured_at DESC LIMIT 1
    """)
    with get_db_session() as session:
        row = session.execute(sql, {
            "case_id": case_id,
            "capture_point": capture_point,
        }).mappings().first()
    return dict(row) if row else None


# ── RFI Records ───────────────────────────────────────────────────────

def create_rfi(
    rfi_id: str,
    case_id: str,
    rfi_type: str,
    recipient_id: str,
    rfi_document: str,
    deadline_days: int = 10,
) -> None:
    from datetime import timedelta
    deadline = datetime.now(timezone.utc) + timedelta(days=deadline_days)
    sql = text("""
        INSERT INTO rfi_records
            (rfi_id, case_id, rfi_type, recipient_id, rfi_document, deadline)
        VALUES
            (:rfi_id, :case_id, :rfi_type, :recipient_id, :rfi_document, :deadline)
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "rfi_id": rfi_id,
            "case_id": case_id,
            "rfi_type": rfi_type,
            "recipient_id": recipient_id,
            "rfi_document": rfi_document,
            "deadline": deadline,
        })


def update_rfi_response(rfi_id: str, response_text: str, structured: dict) -> None:
    sql = text("""
        UPDATE rfi_records
        SET response_status = 'RECEIVED',
            response_received_at = NOW(),
            response_text = :response_text,
            response_structured = :structured::jsonb
        WHERE rfi_id = :rfi_id
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "rfi_id": rfi_id,
            "response_text": response_text,
            "structured": json.dumps(structured),
        })


def get_overdue_rfis() -> list[dict]:
    sql = text("""
        SELECT * FROM rfi_records
        WHERE response_status = 'PENDING' AND deadline < NOW()
    """)
    with get_db_session() as session:
        rows = session.execute(sql).mappings().all()
    return [dict(r) for r in rows]
