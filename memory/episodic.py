"""
Layer 5 — Episodic Memory (PostgreSQL JSONB).
Per-agent reasoning traces, intermediate notes, suspension/resume state.
TTL: duration of case + 90-day buffer (enforced by a scheduled cleanup job).
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

from ..database.connection import get_db_session


def start_episode(case_id: str, agent_name: str, phase: str) -> str:
    """Create a new agent episode. Returns the episode_id."""
    episode_id = f"{case_id}:{agent_name}:{phase}"
    sql = text("""
        INSERT INTO agent_episodes (episode_id, case_id, agent_name, phase)
        VALUES (:episode_id, :case_id, :agent_name, :phase)
        ON CONFLICT (episode_id) DO UPDATE SET
            status = 'IN_PROGRESS',
            updated_at = NOW()
        RETURNING episode_id
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "episode_id": episode_id,
            "case_id": case_id,
            "agent_name": agent_name,
            "phase": phase,
        })
    return episode_id


def append_reasoning_step(episode_id: str, step: dict[str, Any]) -> None:
    """Append a reasoning step to the episode trace (JSONB array append)."""
    sql = text("""
        UPDATE agent_episodes
        SET reasoning_trace = reasoning_trace || :step::jsonb,
            updated_at = NOW()
        WHERE episode_id = :episode_id
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "episode_id": episode_id,
            "step": json.dumps([step]),
        })


def update_tool_calls(episode_id: str, tool_calls: list[dict]) -> None:
    """Replace the working tool calls buffer (last N calls)."""
    sql = text("""
        UPDATE agent_episodes
        SET tool_calls = :tool_calls::jsonb,
            updated_at = NOW()
        WHERE episode_id = :episode_id
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "episode_id": episode_id,
            "tool_calls": json.dumps(tool_calls),
        })


def suspend_episode(episode_id: str, reason: str) -> None:
    sql = text("""
        UPDATE agent_episodes
        SET status = 'SUSPENDED',
            suspension_reason = :reason,
            updated_at = NOW()
        WHERE episode_id = :episode_id
    """)
    with get_db_session() as session:
        session.execute(sql, {"episode_id": episode_id, "reason": reason})


def complete_episode(episode_id: str, final_output: dict) -> None:
    sql = text("""
        UPDATE agent_episodes
        SET status = 'COMPLETE',
            final_output = :final_output::jsonb,
            suspension_reason = NULL,
            updated_at = NOW()
        WHERE episode_id = :episode_id
    """)
    with get_db_session() as session:
        session.execute(sql, {
            "episode_id": episode_id,
            "final_output": json.dumps(final_output),
        })


def get_episode(episode_id: str) -> dict[str, Any] | None:
    sql = text("SELECT * FROM agent_episodes WHERE episode_id = :episode_id")
    with get_db_session() as session:
        row = session.execute(sql, {"episode_id": episode_id}).mappings().first()
    return dict(row) if row else None


def get_suspended_episodes(case_id: str) -> list[dict]:
    sql = text("""
        SELECT * FROM agent_episodes
        WHERE case_id = :case_id AND status = 'SUSPENDED'
        ORDER BY updated_at DESC
    """)
    with get_db_session() as session:
        rows = session.execute(sql, {"case_id": case_id}).mappings().all()
    return [dict(r) for r in rows]
