"""RAG metadata permission helpers.

This module keeps RAG access rules in one place so dense retrieval, sparse
retrieval, and in-memory defensive filtering evaluate the same metadata.
"""

from __future__ import annotations

from typing import Any


PUBLIC_RAG_METADATA_DEFAULTS: dict[str, Any] = {
    "status": "active",
    "visibility": "public",
    "visible_to_user": True,
    "visible_to_admin": True,
}


def normalize_rag_role(role: str | None) -> str:
    """Normalize untrusted role strings to the supported RAG roles."""
    return "admin" if str(role or "").lower() == "admin" else "user"


def build_rag_filter(
    *,
    role: str | None = "user",
    rag_scope: str | None = None,
    city: str | None = None,
    hotel_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a flat Chroma-compatible metadata filter for RAG retrieval."""
    normalized_role = normalize_rag_role(role)
    clauses: dict[str, Any] = {"status": "active"}

    if normalized_role == "admin":
        clauses["visible_to_admin"] = True
    else:
        clauses["visible_to_user"] = True

    if rag_scope:
        clauses["rag_scope"] = rag_scope
    if city:
        clauses["city"] = city
    if hotel_id:
        clauses["hotel_id"] = hotel_id
    if extra:
        clauses.update({k: v for k, v in extra.items() if v is not None})

    if len(clauses) == 1:
        return clauses
    return {"$and": [{key: value} for key, value in clauses.items()]}


def ensure_rag_metadata_defaults(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Fill missing RAG permission metadata for newly ingested public chunks."""
    return {**PUBLIC_RAG_METADATA_DEFAULTS, **(metadata or {})}


def metadata_matches_filter(
    metadata: dict[str, Any] | None,
    where: dict[str, Any] | None,
) -> bool:
    """Return whether metadata satisfies a Chroma-like where filter.

    Missing fields fail closed, which is the intended permission behavior for
    RAG chunks without explicit visibility metadata.
    """
    if not where:
        return True
    meta = metadata or {}

    for key, expected in where.items():
        if key == "$and":
            return all(metadata_matches_filter(meta, item) for item in expected)
        if key == "$or":
            return any(metadata_matches_filter(meta, item) for item in expected)

        if key not in meta:
            return False

        actual = meta[key]
        if isinstance(expected, dict):
            matched_operator = False
            if "$eq" in expected and actual != expected["$eq"]:
                return False
            matched_operator = matched_operator or "$eq" in expected
            if "$ne" in expected and actual == expected["$ne"]:
                return False
            matched_operator = matched_operator or "$ne" in expected
            if "$in" in expected and actual not in expected["$in"]:
                return False
            matched_operator = matched_operator or "$in" in expected
            if "$nin" in expected and actual in expected["$nin"]:
                return False
            matched_operator = matched_operator or "$nin" in expected
            if not matched_operator:
                return False
            continue

        if actual != expected:
            return False

    return True


def filter_documents_by_metadata(
    documents: list[dict],
    where: dict[str, Any] | None,
) -> list[dict]:
    """Filter retrieved documents by metadata in memory."""
    if not where:
        return documents
    return [
        doc
        for doc in documents
        if metadata_matches_filter(doc.get("metadata", {}), where)
    ]
