"""
Layer 4 — Cold Memory (pgvector inside PostgreSQL).
Semantic retrieval of past SAR narratives and regulatory guidance documents.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from ..configs.loader import get_config
from ..database.connection import get_db_session


def _get_embedding(text_input: str) -> list[float]:
    """
    Generate a Mistral embedding for the given text.
    Returns a 1536-dimensional float vector.
    """
    from mistralai import Mistral

    cfg = get_config()
    client = Mistral(api_key=cfg["mistral"]["api_key"])
    response = client.embeddings.create(
        model=cfg["mistral"]["embedding_model"],
        inputs=[text_input],
    )
    return response.data[0].embedding


# ── SAR Narrative Retrieval ───────────────────────────────────────────

def search_similar_narratives(
    query: str,
    jurisdiction: str | None = None,
    typology: list[str] | None = None,
    top_k: int | None = None,
) -> list[dict[str, Any]]:
    """
    Semantic search over past SAR narrative embeddings.
    Returns top-K similar cases ranked by cosine similarity.
    """
    cfg = get_config()
    k = top_k or cfg["vector_db"]["top_k_default"]
    embedding = _get_embedding(query)

    filters = []
    params: dict[str, Any] = {"embedding": str(embedding), "k": k}

    if jurisdiction:
        filters.append("jurisdiction = :jurisdiction")
        params["jurisdiction"] = jurisdiction
    if typology:
        filters.append("typology && :typology")
        params["typology"] = typology

    where = ("WHERE " + " AND ".join(filters)) if filters else ""

    sql = text(f"""
        SELECT
            id, source_case_id, jurisdiction, typology,
            summary, narrative_excerpt, outcome, filing_date,
            1 - (embedding <=> :embedding::vector) AS similarity
        FROM sar_narrative_embeddings
        {where}
        ORDER BY embedding <=> :embedding::vector
        LIMIT :k
    """)

    with get_db_session() as session:
        rows = session.execute(sql, params).mappings().all()

    return [dict(row) for row in rows]


def upsert_narrative_embedding(
    source_case_id: str,
    jurisdiction: str,
    typology: list[str],
    summary: str,
    narrative_excerpt: str,
    outcome: str,
    filing_date: str | None = None,
) -> int:
    """Insert a de-identified SAR narrative into the cold memory store."""
    embedding = _get_embedding(f"{summary}\n\n{narrative_excerpt}")

    sql = text("""
        INSERT INTO sar_narrative_embeddings
            (source_case_id, jurisdiction, typology, summary, narrative_excerpt,
             outcome, filing_date, embedding)
        VALUES
            (:source_case_id, :jurisdiction, :typology, :summary, :narrative_excerpt,
             :outcome, :filing_date, :embedding::vector)
        RETURNING id
    """)

    with get_db_session() as session:
        row = session.execute(sql, {
            "source_case_id": source_case_id,
            "jurisdiction": jurisdiction,
            "typology": typology,
            "summary": summary,
            "narrative_excerpt": narrative_excerpt,
            "outcome": outcome,
            "filing_date": filing_date,
            "embedding": str(embedding),
        }).scalar_one()

    return row


# ── Regulatory Document Retrieval ─────────────────────────────────────

def search_regulatory_guidance(
    query: str,
    jurisdiction: str | None = None,
    doc_type: str | None = None,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """
    Retrieve relevant regulatory guidance chunks for a given query.
    Used by L3 Narrative Drafting Agent and L3 QC Agent.
    """
    embedding = _get_embedding(query)

    filters = ["(expires_date IS NULL OR expires_date > NOW())"]
    params: dict[str, Any] = {"embedding": str(embedding), "k": top_k}

    if jurisdiction:
        filters.append("jurisdiction = :jurisdiction")
        params["jurisdiction"] = jurisdiction
    if doc_type:
        filters.append("doc_type = :doc_type")
        params["doc_type"] = doc_type

    where = "WHERE " + " AND ".join(filters)

    sql = text(f"""
        SELECT
            doc_id, jurisdiction, source, doc_type, effective_date,
            chunk_index, chunk_text,
            1 - (embedding <=> :embedding::vector) AS similarity
        FROM regulatory_doc_embeddings
        {where}
        ORDER BY embedding <=> :embedding::vector
        LIMIT :k
    """)

    with get_db_session() as session:
        rows = session.execute(sql, params).mappings().all()

    return [dict(row) for row in rows]


def upsert_regulatory_doc(
    doc_id: str,
    jurisdiction: str,
    source: str,
    doc_type: str,
    chunk_text: str,
    chunk_index: int = 0,
    effective_date: str | None = None,
    expires_date: str | None = None,
) -> None:
    """Upsert a regulatory guidance document chunk into the cold memory store."""
    embedding = _get_embedding(chunk_text)

    sql = text("""
        INSERT INTO regulatory_doc_embeddings
            (doc_id, jurisdiction, source, doc_type, chunk_index, chunk_text,
             effective_date, expires_date, embedding)
        VALUES
            (:doc_id, :jurisdiction, :source, :doc_type, :chunk_index, :chunk_text,
             :effective_date, :expires_date, :embedding::vector)
        ON CONFLICT (doc_id) DO UPDATE SET
            chunk_text = EXCLUDED.chunk_text,
            embedding  = EXCLUDED.embedding,
            last_reviewed_at = NOW()
    """)

    with get_db_session() as session:
        session.execute(sql, {
            "doc_id": doc_id, "jurisdiction": jurisdiction,
            "source": source, "doc_type": doc_type,
            "chunk_index": chunk_index, "chunk_text": chunk_text,
            "effective_date": effective_date, "expires_date": expires_date,
            "embedding": str(embedding),
        })
