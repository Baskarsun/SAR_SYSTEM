"""
Sync-Point Engine — SP-1 through SP-5 State Machine.
Each sync point is a blocking checkpoint that freezes the case state
and waits for human approval before the next agent phase begins.

SP-1  : L1 gate — ESCALATE decisions (SLA: 4h, blocks)
SP-1B : L1 gate — HIGH/CRITICAL MITIGATE (SLA: 4h, blocks)
SP-2  : L2 gate — FILE / NO-FILE (SLA: 48h, blocks)
SP-3  : MLRO sign-off — NEVER auto-proceeds (SLA: 24h, blocks forever)
SP-4  : Filing confirmation — auto-proceeds immediately (no SLA)
SP-5  : Re-SAR / score reversal review (SLA: 48h, blocks)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from ..audit.trail import log_sync_point_captured, log_event
from ..event_bus.streams import publish_case_event, publish_hil_request
from ..memory.warm import (
    create_sync_point,
    get_pending_hil_requests,
    get_sync_point_by_token,
    resolve_sync_point,
    update_case_status,
)
from ..memory.hot import store_hil_token, peek_hil_token
from ..configs.loader import get_config


class SPStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    AUTO_COMPLETED = "AUTO_COMPLETED"


@dataclass(frozen=True)
class SyncPointConfig:
    sp_id: str
    sla_hours: int | None          # None = auto-proceed immediately
    auto_proceed: bool             # SP-4 only; SP-3 always False
    description: str


SP_CONFIGS: dict[str, SyncPointConfig] = {
    "SP1": SyncPointConfig("SP1",  sla_hours=4,  auto_proceed=False, description="L1 ESCALATE decision"),
    "SP1B": SyncPointConfig("SP1B", sla_hours=4, auto_proceed=False, description="L1 HIGH/CRITICAL MITIGATE review"),
    "SP2": SyncPointConfig("SP2",  sla_hours=48, auto_proceed=False, description="L2 FILE / NO-FILE decision"),
    "SP3": SyncPointConfig("SP3",  sla_hours=24, auto_proceed=False, description="MLRO final sign-off"),
    "SP4": SyncPointConfig("SP4",  sla_hours=None, auto_proceed=True, description="Filing confirmation (auto)"),
    "SP5": SyncPointConfig("SP5",  sla_hours=48, auto_proceed=False, description="Re-SAR / score reversal review"),
}


def capture_sync_point(
    case_id: str,
    sp_id: str,
    snapshot_data: dict[str, Any],
    hil_summary: dict[str, Any] | None = None,
    next_case_status: str | None = None,
) -> dict[str, Any]:
    """
    Capture a sync-point snapshot. For blocking SPs, publishes a HIL request
    and returns a token. For auto-proceed SPs (SP-4), resolves immediately.

    Returns a result dict with: sp_row_id, hil_token, auto_completed.
    """
    cfg = SP_CONFIGS[sp_id]
    sar_cfg = get_config()

    sp_row_id, hil_token = create_sync_point(
        case_id=case_id,
        sp_id=sp_id,
        snapshot_data=snapshot_data,
        sla_hours=cfg.sla_hours,
    )

    snapshot_ref = f"snap://{case_id}/{sp_id}"
    log_sync_point_captured(case_id, sp_id, snapshot_ref)

    # Update case status if specified
    if next_case_status:
        update_case_status(case_id, next_case_status)

    # Auto-proceed (SP-4 only)
    if cfg.auto_proceed:
        resolve_sync_point(
            sp_row_id=sp_row_id,
            status=SPStatus.AUTO_COMPLETED,
            decision="AUTO_APPROVED",
            resolved_by="SYSTEM",
        )
        publish_case_event("SYNC_POINT_AUTO_COMPLETED", case_id,
                           {"sp_id": sp_id, "sp_row_id": sp_row_id})
        return {"sp_row_id": sp_row_id, "hil_token": hil_token, "auto_completed": True}

    # Blocking SP — store HIL token and publish request
    token_ttl = sar_cfg["hil"]["token_ttl_seconds"]
    token_payload = {
        "case_id": case_id,
        "sp_id": sp_id,
        "sp_row_id": sp_row_id,
        "snapshot_ref": snapshot_ref,
    }
    store_hil_token(hil_token, token_payload, token_ttl)

    publish_hil_request(
        case_id=case_id,
        sp_id=sp_id,
        hil_token=hil_token,
        sp_row_id=sp_row_id,
        summary=hil_summary or {},
    )

    publish_case_event("SYNC_POINT_PENDING_HIL", case_id,
                       {"sp_id": sp_id, "sp_row_id": sp_row_id, "token": hil_token})

    return {"sp_row_id": sp_row_id, "hil_token": hil_token, "auto_completed": False}


def resolve_hil(
    hil_token: str,
    decision: str,
    resolved_by: str,
    override_reason: str | None = None,
) -> dict[str, Any]:
    """
    Resolve a pending HIL request via its token.
    Validates override reason length if applicable.
    Returns the resolved sync_point record.

    decision: one of hil_decision ENUM values (e.g. 'APPROVE_FILE', 'OVERRIDE_WITH_NOTES')
    """
    sar_cfg = get_config()
    min_chars = sar_cfg["hil"]["min_override_reason_chars"]

    # Validate override reason
    if "OVERRIDE" in decision.upper():
        if not override_reason or len(override_reason) < min_chars:
            raise ValueError(
                f"Override reason must be at least {min_chars} characters. "
                f"Provided: {len(override_reason or '')} characters."
            )

    sp_record = get_sync_point_by_token(hil_token)
    if not sp_record:
        raise ValueError(f"HIL token {hil_token!r} not found or already consumed.")

    if sp_record["status"] != "PENDING":
        raise ValueError(
            f"Sync point {sp_record['sp_id']} is not PENDING "
            f"(current status: {sp_record['status']})."
        )

    # Enforce SP-3 cannot be auto-approved
    if sp_record["sp_id"] == "SP3" and decision == "AUTO_APPROVED":
        raise ValueError("SP-3 (MLRO sign-off) cannot be auto-approved. Human approval required.")

    resolve_sync_point(
        sp_row_id=sp_record["id"],
        status=SPStatus.APPROVED,
        decision=decision,
        resolved_by=resolved_by,
        override_reason=override_reason,
    )

    is_override = "OVERRIDE" in decision.upper()
    if is_override:
        log_event(
            event_type="HUMAN_OVERRIDE",
            actor_type="HUMAN",
            actor_id=resolved_by,
            action=f"Override at {sp_record['sp_id']}: {decision}",
            case_id=sp_record["case_id"],
            rationale=override_reason,
            data={"sp_id": sp_record["sp_id"], "decision": decision},
        )
    else:
        log_event(
            event_type="HUMAN_APPROVED",
            actor_type="HUMAN",
            actor_id=resolved_by,
            action=f"Approved {sp_record['sp_id']}: {decision}",
            case_id=sp_record["case_id"],
            data={"sp_id": sp_record["sp_id"], "decision": decision},
        )

    publish_case_event(
        "SYNC_POINT_RESOLVED",
        sp_record["case_id"],
        {"sp_id": sp_record["sp_id"], "decision": decision, "resolved_by": resolved_by},
    )

    return {**sp_record, "status": "APPROVED", "decision": decision}


def get_pending_approvals() -> list[dict[str, Any]]:
    """Return all pending HIL requests (used by the Streamlit dashboard)."""
    return get_pending_hil_requests()
