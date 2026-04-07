"""
Layer 1 — Hot Memory (Redis).
Stores active case state, agent working context, HIL tokens, and LSTM watch list.
SAR agents use the 'sar:' key prefix. The GNN embedding cache ('gnn_embed:') is READ-ONLY.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

import redis

from ..configs.loader import get_config


@lru_cache(maxsize=1)
def get_redis() -> redis.Redis:
    cfg = get_config()
    return redis.Redis.from_url(
        cfg["redis"]["url"],
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
        retry_on_timeout=True,
    )


def _sar_key(key: str) -> str:
    """Prefix all SAR keys to avoid collision with AML embedding cache."""
    cfg = get_config()
    prefix = cfg["redis"]["key_prefix"]      # 'sar:'
    if key.startswith(prefix):
        return key
    return f"{prefix}{key}"


# ── Active Case State ─────────────────────────────────────────────────

def set_case_state(case_id: str, state: dict[str, Any], ttl_seconds: int | None = None) -> None:
    """Write the active case state dict to Redis."""
    r = get_redis()
    key = _sar_key(f"case:{case_id}:state")
    ttl = ttl_seconds or get_config()["redis"]["default_ttl_seconds"]
    r.setex(key, ttl, json.dumps(state))


def get_case_state(case_id: str) -> dict[str, Any] | None:
    """Read the active case state from Redis. Returns None if not found."""
    r = get_redis()
    raw = r.get(_sar_key(f"case:{case_id}:state"))
    return json.loads(raw) if raw else None


def delete_case_state(case_id: str) -> None:
    r = get_redis()
    r.delete(_sar_key(f"case:{case_id}:state"))


# ── Agent Working Context ─────────────────────────────────────────────

def set_agent_context(case_id: str, agent_name: str, context: dict[str, Any]) -> None:
    """Store the last-N tool calls and working context for an agent."""
    r = get_redis()
    key = _sar_key(f"case:{case_id}:agent:{agent_name}:ctx")
    ttl = get_config()["redis"]["default_ttl_seconds"]
    r.setex(key, ttl, json.dumps(context))


def get_agent_context(case_id: str, agent_name: str) -> dict[str, Any] | None:
    r = get_redis()
    raw = r.get(_sar_key(f"case:{case_id}:agent:{agent_name}:ctx"))
    return json.loads(raw) if raw else None


# ── HIL Approval Tokens ───────────────────────────────────────────────

def store_hil_token(token: str, payload: dict[str, Any], ttl_seconds: int) -> None:
    """Store a HIL approval token with its associated payload."""
    r = get_redis()
    key = _sar_key(f"hil:token:{token}")
    r.setex(key, ttl_seconds, json.dumps(payload))


def consume_hil_token(token: str) -> dict[str, Any] | None:
    """Atomically read and delete a HIL token. Returns None if expired/invalid."""
    r = get_redis()
    key = _sar_key(f"hil:token:{token}")
    pipe = r.pipeline()
    pipe.get(key)
    pipe.delete(key)
    results = pipe.execute()
    raw = results[0]
    return json.loads(raw) if raw else None


def peek_hil_token(token: str) -> dict[str, Any] | None:
    """Read a HIL token without consuming it (for dashboard display)."""
    r = get_redis()
    raw = r.get(_sar_key(f"hil:token:{token}"))
    return json.loads(raw) if raw else None


# ── GNN Embedding Cache (READ-ONLY) ──────────────────────────────────

def get_gnn_embedding(cache_key: str) -> list[float] | None:
    """
    Read a GNN embedding from the shared AML embedding cache.
    SAR agents MUST NOT write to this cache — that is the AML system's responsibility.
    """
    r = get_redis()
    cfg = get_config()
    prefix = cfg["redis"]["gnn_cache_prefix"]          # 'gnn_embed:'
    raw = r.get(f"{prefix}{cache_key}")
    return json.loads(raw) if raw else None


# ── Health Check ──────────────────────────────────────────────────────

def check_redis_health() -> dict:
    try:
        r = get_redis()
        r.ping()
        info = r.info("server")
        return {
            "status": "ok",
            "version": info.get("redis_version"),
            "used_memory_human": info.get("used_memory_human"),
        }
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}
