"""
Phase 0 Startup Script.
Initialises all infrastructure services and verifies readiness.
Run once after `docker-compose up -d`:
    python startup.py
"""

from __future__ import annotations

import sys
import structlog

log = structlog.get_logger()


def check_all() -> bool:
    results: dict[str, dict] = {}

    print("\n── SAR System Phase 0 — Startup Checks ──────────────────────\n")

    # 1. PostgreSQL
    from SAR_System.database.connection import check_postgres_health
    results["PostgreSQL"] = check_postgres_health()

    # 2. Redis
    from SAR_System.memory.hot import check_redis_health
    results["Redis"] = check_redis_health()

    # 3. SQLite metrics.db (optional — AML system may not be running)
    from SAR_System.database.connection import check_metrics_db_health
    results["SQLite metrics.db"] = check_metrics_db_health()

    # 4. AML API health
    try:
        from SAR_System.middleware.model_version import AMLAPIClient
        client = AMLAPIClient("STARTUP-CHECK")
        results["AML API"] = client.health_check()
    except Exception as exc:
        results["AML API"] = {"status": "error", "detail": str(exc)}

    # 5. Event bus — ensure consumer groups exist
    try:
        from SAR_System.event_bus.streams import ensure_all_consumer_groups
        ensure_all_consumer_groups()
        results["Event Bus"] = {"status": "ok", "consumer_group": "sar_agents"}
    except Exception as exc:
        results["Event Bus"] = {"status": "error", "detail": str(exc)}

    # 6. LangGraph checkpoint store
    from SAR_System.orchestration.runtime import check_langgraph_health
    results["LangGraph"] = check_langgraph_health()

    # ── Print results ────────────────────────────────────────────────
    all_ok = True
    for service, result in results.items():
        status = result.get("status", "unknown")
        icon = "✓" if status == "ok" else ("⚠" if status == "unavailable" else "✗")
        detail = ""
        if status != "ok":
            detail = f"  → {result.get('detail', result.get('note', ''))}"
        print(f"  {icon}  {service:<25} {status.upper()}{detail}")
        if status == "error":
            all_ok = False

    print()
    if all_ok:
        print("  All checks passed. Starting SLA watchdog...\n")
        from SAR_System.sync_engine.sla_watchdog import start_watchdog
        start_watchdog()
        print("  SLA watchdog running.\n")
        print("  Launch HIL dashboard: streamlit run SAR_System/hil/dashboard.py\n")
    else:
        print("  Some services are not available. Check docker-compose and config.\n")
        print("  Run: docker-compose up -d\n")

    return all_ok


if __name__ == "__main__":
    ok = check_all()
    sys.exit(0 if ok else 1)
