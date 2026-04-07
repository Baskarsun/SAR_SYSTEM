"""
SLA Watchdog — APScheduler jobs for sync-point and RFI deadline monitoring.
Runs as a background service. Fires alerts when SLAs are breached.
"""

from __future__ import annotations

import structlog
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from ..audit.trail import log_event
from ..event_bus.streams import publish_case_event
from ..memory.warm import (
    get_overdue_hil_requests,
    get_overdue_rfis,
    update_rfi_response,
)

log = structlog.get_logger()

_scheduler: BackgroundScheduler | None = None


# ── SLA Jobs ─────────────────────────────────────────────────────────

def _check_overdue_hil() -> None:
    """
    Fires every 15 minutes. Detects overdue HIL requests and publishes
    escalation events. SP-3 never auto-proceeds — it escalates to Compliance Director.
    """
    overdue = get_overdue_hil_requests()
    for req in overdue:
        sp_id = req["sp_id"]
        case_id = req["case_id"]
        hours_overdue = abs(req.get("hours_remaining", 0))

        log.warning("hil_sla_breached", case_id=case_id, sp_id=sp_id,
                    hours_overdue=round(hours_overdue, 1))

        escalation_target = "COMPLIANCE_DIRECTOR" if sp_id == "SP3" else "SUPERVISOR"

        publish_case_event(
            "HIL_SLA_BREACHED",
            case_id,
            {
                "sp_id": sp_id,
                "hours_overdue": round(hours_overdue, 1),
                "escalate_to": escalation_target,
            },
        )

        log_event(
            event_type="HIL_SLA_BREACHED",
            actor_type="SYSTEM",
            actor_id="SLA_WATCHDOG",
            action=f"{sp_id} SLA breached by {hours_overdue:.1f}h; escalating to {escalation_target}",
            case_id=case_id,
            data={"sp_id": sp_id, "hours_overdue": round(hours_overdue, 1)},
        )


def _check_rfi_reminders() -> None:
    """
    Fires every hour. Sends Day-5 and Day-8 reminders for pending RFIs.
    Marks expired RFIs (past deadline with no response).
    """
    from datetime import datetime, timezone
    from sqlalchemy import text
    from ..database.connection import get_db_session

    now = datetime.now(timezone.utc)

    with get_db_session() as session:
        # Fetch pending RFIs
        rows = session.execute(text("""
            SELECT rfi_id, case_id, issued_at, deadline,
                   reminder_day5_sent, reminder_day8_sent
            FROM rfi_records
            WHERE response_status = 'PENDING'
        """)).mappings().all()

        for r in rows:
            days_since_issue = (now - r["issued_at"].replace(tzinfo=timezone.utc)).days

            # Day-5 reminder
            if days_since_issue >= 5 and not r["reminder_day5_sent"]:
                publish_case_event("RFI_REMINDER_DAY5", r["case_id"],
                                   {"rfi_id": r["rfi_id"]})
                session.execute(text(
                    "UPDATE rfi_records SET reminder_day5_sent = TRUE WHERE rfi_id = :id"
                ), {"id": r["rfi_id"]})
                log.info("rfi_reminder_sent", rfi_id=r["rfi_id"], day=5)

            # Day-8 reminder
            if days_since_issue >= 8 and not r["reminder_day8_sent"]:
                publish_case_event("RFI_REMINDER_DAY8", r["case_id"],
                                   {"rfi_id": r["rfi_id"]})
                session.execute(text(
                    "UPDATE rfi_records SET reminder_day8_sent = TRUE WHERE rfi_id = :id"
                ), {"id": r["rfi_id"]})
                log.info("rfi_reminder_sent", rfi_id=r["rfi_id"], day=8)

            # Mark expired
            if now > r["deadline"].replace(tzinfo=timezone.utc):
                session.execute(text(
                    "UPDATE rfi_records SET response_status = 'EXPIRED' WHERE rfi_id = :id"
                ), {"id": r["rfi_id"]})
                publish_case_event("RFI_EXPIRED", r["case_id"],
                                   {"rfi_id": r["rfi_id"]})
                log_event(
                    event_type="RFI_EXPIRED",
                    actor_type="SYSTEM",
                    actor_id="SLA_WATCHDOG",
                    action=f"RFI {r['rfi_id']} expired without response",
                    case_id=r["case_id"],
                    data={"rfi_id": r["rfi_id"]},
                )


def _check_filing_deadlines() -> None:
    """
    Fires daily. Flags cases within 7 days of filing deadline.
    """
    from sqlalchemy import text
    from ..database.connection import get_db_session

    with get_db_session() as session:
        rows = session.execute(text("""
            SELECT case_id, filing_deadline, priority_tier, status
            FROM cases
            WHERE filing_deadline IS NOT NULL
              AND filing_deadline BETWEEN NOW()::date AND (NOW() + INTERVAL '7 days')::date
              AND status NOT IN ('FILED', 'CLOSED_NO_FILE', 'CLOSED_ARCHIVED')
        """)).mappings().all()

        for r in rows:
            days_remaining = (r["filing_deadline"] - __import__("datetime").date.today()).days
            log.warning("filing_deadline_approaching",
                        case_id=r["case_id"],
                        days_remaining=days_remaining,
                        priority=r["priority_tier"])

            publish_case_event(
                "FILING_DEADLINE_WARNING",
                r["case_id"],
                {"filing_deadline": str(r["filing_deadline"]),
                 "days_remaining": days_remaining},
            )


# ── Scheduler Lifecycle ────────────────────────────────────────────────

def start_watchdog() -> BackgroundScheduler:
    """Start the SLA watchdog scheduler. Call once at application startup."""
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler

    _scheduler = BackgroundScheduler(timezone="UTC")

    _scheduler.add_job(
        _check_overdue_hil,
        trigger=IntervalTrigger(minutes=15),
        id="check_overdue_hil",
        replace_existing=True,
        max_instances=1,
    )

    _scheduler.add_job(
        _check_rfi_reminders,
        trigger=IntervalTrigger(hours=1),
        id="check_rfi_reminders",
        replace_existing=True,
        max_instances=1,
    )

    _scheduler.add_job(
        _check_filing_deadlines,
        trigger=IntervalTrigger(hours=24),
        id="check_filing_deadlines",
        replace_existing=True,
        max_instances=1,
    )

    _scheduler.start()
    log.info("sla_watchdog_started")
    return _scheduler


def stop_watchdog() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        log.info("sla_watchdog_stopped")
