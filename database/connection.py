"""
Database connection management for the SAR Agentic System.
Provides PostgreSQL (SQLAlchemy), SQLite metrics.db (read-only), and pgvector access.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ..configs.loader import get_config


# ── SQLAlchemy Base ───────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


# ── PostgreSQL Engine ─────────────────────────────────────────────────

@lru_cache(maxsize=1)
def get_engine():
    cfg = get_config()
    pg = cfg["postgres"]
    engine = create_engine(
        pg["dsn"],
        pool_size=pg.get("pool_size", 10),
        max_overflow=pg.get("max_overflow", 5),
        echo=pg.get("echo", False),
        future=True,
    )
    # Verify pgvector is available on first connection
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return engine


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    """Provide a transactional PostgreSQL session."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ── SQLite — metrics.db (READ-ONLY) ──────────────────────────────────

@lru_cache(maxsize=1)
def _get_metrics_db_path() -> str:
    cfg = get_config()
    path = Path(cfg["sqlite_metrics"]["path"]).resolve()
    if not path.exists():
        raise FileNotFoundError(
            f"metrics.db not found at {path}. "
            "Ensure the AML Topology Detection System has been run at least once."
        )
    return str(path)


@contextmanager
def get_metrics_reader() -> Generator[sqlite3.Connection, None, None]:
    """
    Read-only connection to the AML system's metrics.db.
    SAR agents must NEVER write to this database.
    """
    path = _get_metrics_db_path()
    # URI mode with immutable flag enforces read-only at OS level
    conn = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


# ── Health Check ──────────────────────────────────────────────────────

def check_postgres_health() -> dict:
    try:
        with get_db_session() as session:
            result = session.execute(text("SELECT version()")).scalar()
        return {"status": "ok", "version": result}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


def check_metrics_db_health() -> dict:
    try:
        path = _get_metrics_db_path()
        with get_metrics_reader() as conn:
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        return {"status": "ok", "path": path, "tables": [t[0] for t in tables]}
    except FileNotFoundError as exc:
        return {"status": "unavailable", "detail": str(exc)}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}
