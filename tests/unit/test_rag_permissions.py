"""RAG metadata permission helper tests."""

from src.rag.permissions import (
    build_rag_filter,
    ensure_rag_metadata_defaults,
    metadata_matches_filter,
)


def test_build_rag_filter_user_uses_visible_to_user():
    where = build_rag_filter(role="user", city="上海", rag_scope="review")

    assert metadata_matches_filter(
        {
            "status": "active",
            "visible_to_user": True,
            "city": "上海",
            "rag_scope": "review",
        },
        where,
    )
    assert not metadata_matches_filter(
        {
            "status": "active",
            "visible_to_admin": True,
            "city": "上海",
            "rag_scope": "review",
        },
        where,
    )


def test_build_rag_filter_admin_uses_visible_to_admin():
    where = build_rag_filter(role="admin")

    assert metadata_matches_filter(
        {"status": "active", "visible_to_admin": True},
        where,
    )
    assert not metadata_matches_filter(
        {"status": "active", "visible_to_user": True},
        where,
    )


def test_missing_permission_metadata_fails_closed():
    where = build_rag_filter(role="user")

    assert not metadata_matches_filter({}, where)
    assert not metadata_matches_filter({"visible_to_user": True}, where)


def test_ensure_rag_metadata_defaults_preserves_explicit_admin_only():
    metadata = ensure_rag_metadata_defaults(
        {"visible_to_user": False, "visible_to_admin": True}
    )

    assert metadata["status"] == "active"
    assert metadata["visible_to_user"] is False
    assert metadata["visible_to_admin"] is True
