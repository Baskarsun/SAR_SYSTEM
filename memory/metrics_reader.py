"""
Layer 3 — Operational Metrics Reader (SQLite metrics.db — READ-ONLY).
SAR agents read model performance data written by the AML system's MetricsLogger.
This module NEVER writes to metrics.db.
"""

from __future__ import annotations

from typing import Any

from ..database.connection import get_metrics_reader


def get_model_auroc_trend(model_name: str, days: int = 30) -> list[dict[str, Any]]:
    """
    Fetch AUROC trend for a given model over the last N days.
    model_name: 'gbdt' | 'gnn' | 'lstm' | 'sequence_detector'
    """
    with get_metrics_reader() as conn:
        rows = conn.execute("""
            SELECT recorded_at, model_name, auroc, f1, precision_score, recall_score
            FROM model_metrics
            WHERE model_name = ?
              AND recorded_at >= datetime('now', ? || ' days')
            ORDER BY recorded_at ASC
        """, (model_name, f"-{days}")).fetchall()
    return [dict(r) for r in rows]


def get_detection_event_counts(days: int = 7) -> list[dict[str, Any]]:
    """Fetch detection event counts by type over the last N days."""
    with get_metrics_reader() as conn:
        rows = conn.execute("""
            SELECT event_type, COUNT(*) AS count,
                   AVG(latency_ms) AS avg_latency_ms
            FROM detection_events
            WHERE recorded_at >= datetime('now', ? || ' days')
            GROUP BY event_type
            ORDER BY count DESC
        """, (f"-{days}",)).fetchall()
    return [dict(r) for r in rows]


def get_latest_model_versions() -> dict[str, Any]:
    """
    Fetch the most recently recorded version for each model.
    Used by the QC Agent and Governance Agent to detect version drift.
    """
    with get_metrics_reader() as conn:
        rows = conn.execute("""
            SELECT model_name, version_id, auroc, recorded_at
            FROM model_versions
            WHERE (model_name, recorded_at) IN (
                SELECT model_name, MAX(recorded_at)
                FROM model_versions
                GROUP BY model_name
            )
        """).fetchall()
    return {r["model_name"]: dict(r) for r in rows}


def check_auroc_deviation(model_name: str, deployed_auroc: float, threshold: float = 0.05) -> dict:
    """
    Check if the operational AUROC deviates more than threshold from deployed value.
    Returns: {'deviated': bool, 'current_auroc': float, 'delta': float}
    """
    trend = get_model_auroc_trend(model_name, days=7)
    if not trend:
        return {"deviated": False, "current_auroc": None, "delta": None,
                "note": "No recent metrics found"}

    recent_auroc = trend[-1]["auroc"]
    if recent_auroc is None:
        return {"deviated": False, "current_auroc": None, "delta": None}

    delta = abs(float(recent_auroc) - deployed_auroc)
    return {
        "deviated": delta > threshold,
        "current_auroc": float(recent_auroc),
        "deployed_auroc": deployed_auroc,
        "delta": round(delta, 4),
    }
