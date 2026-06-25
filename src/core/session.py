"""Session state storage.

The store keeps short-lived per-session state such as conversation history,
query state, and session-local hotel data. It is intentionally abstract so a
Redis implementation can replace the in-process store later.
"""

from __future__ import annotations

import secrets
import threading
import time
from abc import ABC, abstractmethod
from typing import Any, Optional

from fastapi import Header, Request, Response

SESSION_HEADER = "X-Session-Id"
DEFAULT_TTL = 1800
DEFAULT_CLEANUP_INTERVAL = 60
DEFAULT_MAX_SESSIONS = 1000
DEFAULT_MAX_KEYS_PER_SESSION = 200
DEFAULT_MAX_QUERIES_PER_SESSION = 10
DEFAULT_MAX_HOTELS_PER_SESSION = 100


def new_session_id() -> str:
    """Generate a URL-safe session id with 256-bit entropy."""
    return secrets.token_urlsafe(32)


class SessionStore(ABC):
    """Session storage interface; replaceable by Redis later."""

    @abstractmethod
    def get(self, session_id: str, key: str) -> Optional[Any]: ...

    @abstractmethod
    def set(self, session_id: str, key: str, value: Any, ttl: int = DEFAULT_TTL) -> None: ...

    @abstractmethod
    def delete(self, session_id: str, key: str) -> None: ...

    @abstractmethod
    def touch(self, session_id: str, ttl: int = DEFAULT_TTL) -> None: ...

    def clear_session(self, session_id: str) -> None:
        """Delete all keys for a session."""
        raise NotImplementedError

    def delete_prefix(self, session_id: str, prefix: str) -> None:
        """Delete all keys under a prefix inside one session."""
        raise NotImplementedError


class InMemorySessionStore(SessionStore):
    """Thread-safe in-process implementation.

    Data shape:
        _data[session_id][key] = (value, expire_at_epoch)
    """

    def __init__(
        self,
        *,
        default_ttl: int = DEFAULT_TTL,
        cleanup_interval: int = DEFAULT_CLEANUP_INTERVAL,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
        max_keys_per_session: int = DEFAULT_MAX_KEYS_PER_SESSION,
        max_queries_per_session: int = DEFAULT_MAX_QUERIES_PER_SESSION,
        max_hotels_per_session: int = DEFAULT_MAX_HOTELS_PER_SESSION,
    ) -> None:
        self._data: dict[str, dict[str, tuple[Any, float]]] = {}
        self._lock = threading.RLock()
        self._default_ttl = default_ttl
        self._cleanup_interval = cleanup_interval
        self._max_sessions = max_sessions
        self._max_keys_per_session = max_keys_per_session
        self._max_queries_per_session = max_queries_per_session
        self._max_hotels_per_session = max_hotels_per_session
        self._last_cleanup = self._now()

    def _now(self) -> float:
        return time.time()

    def _purge_if_expired(self, sid: str, key: str) -> None:
        entry = self._data.get(sid, {}).get(key)
        if entry and entry[1] < self._now():
            self._data[sid].pop(key, None)
            if not self._data[sid]:
                self._data.pop(sid, None)

    def _cleanup_expired_locked(self) -> None:
        now = self._now()
        for sid, bucket in list(self._data.items()):
            for key, (_, expire_at) in list(bucket.items()):
                if expire_at < now:
                    bucket.pop(key, None)
            if not bucket:
                self._data.pop(sid, None)
        self._last_cleanup = now

    def _maybe_cleanup_locked(self) -> None:
        if self._now() - self._last_cleanup >= self._cleanup_interval:
            self._cleanup_expired_locked()

    def _drop_oldest_keys_locked(self, sid: str, keys: list[str], keep: int) -> None:
        if len(keys) <= keep:
            return
        bucket = self._data.get(sid, {})
        keys.sort(key=lambda key: bucket[key][1])
        for key in keys[: len(keys) - keep]:
            bucket.pop(key, None)

    def _enforce_session_limits_locked(self, sid: str) -> None:
        bucket = self._data.get(sid)
        if not bucket:
            return

        query_keys = [key for key in bucket if key.startswith("query:")]
        self._drop_oldest_keys_locked(sid, query_keys, self._max_queries_per_session)

        hotel_keys = [key for key in bucket if key.startswith("hotel:")]
        self._drop_oldest_keys_locked(sid, hotel_keys, self._max_hotels_per_session)

        self._drop_oldest_keys_locked(sid, list(bucket), self._max_keys_per_session)

    def _enforce_global_limits_locked(self) -> None:
        if len(self._data) <= self._max_sessions:
            return
        ordered_sessions = sorted(
            self._data,
            key=lambda sid: min(expire_at for _, expire_at in self._data[sid].values()),
        )
        for sid in ordered_sessions[: len(self._data) - self._max_sessions]:
            self._data.pop(sid, None)

    def get(self, session_id: str, key: str) -> Optional[Any]:
        with self._lock:
            self._maybe_cleanup_locked()
            self._purge_if_expired(session_id, key)
            entry = self._data.get(session_id, {}).get(key)
            return entry[0] if entry else None

    def set(self, session_id: str, key: str, value: Any, ttl: int = DEFAULT_TTL) -> None:
        with self._lock:
            self._maybe_cleanup_locked()
            ttl = self._default_ttl if ttl is None else ttl
            self._data.setdefault(session_id, {})[key] = (value, self._now() + ttl)
            self._enforce_session_limits_locked(session_id)
            self._enforce_global_limits_locked()

    def delete(self, session_id: str, key: str) -> None:
        with self._lock:
            bucket = self._data.get(session_id)
            if not bucket:
                return
            bucket.pop(key, None)
            if not bucket:
                self._data.pop(session_id, None)

    def touch(self, session_id: str, ttl: int = DEFAULT_TTL) -> None:
        with self._lock:
            bucket = self._data.get(session_id)
            if not bucket:
                return
            deadline = self._now() + ttl
            for key, (value, _) in list(bucket.items()):
                bucket[key] = (value, deadline)

    def clear_session(self, session_id: str) -> None:
        with self._lock:
            self._data.pop(session_id, None)

    def delete_prefix(self, session_id: str, prefix: str) -> None:
        with self._lock:
            bucket = self._data.get(session_id)
            if not bucket:
                return
            for key in list(bucket):
                if key.startswith(prefix):
                    bucket.pop(key, None)
            if not bucket:
                self._data.pop(session_id, None)


_store: SessionStore = InMemorySessionStore()


def get_store() -> SessionStore:
    return _store


def get_or_create_session_id(
    request: Request,
    response: Response,
    x_session_id: Optional[str] = Header(default=None, alias=SESSION_HEADER),
) -> str:
    """Read a session id from the request header or create a new one."""
    sid = (x_session_id or "").strip()
    if not sid or len(sid) < 16:
        sid = new_session_id()
    response.headers[SESSION_HEADER] = sid
    return sid
