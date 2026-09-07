"""In-memory and SQLite checkpoint repositories with schema/version checks."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from src.harness.models import CheckpointRecord

SCHEMA_VERSION = "phase_k_checkpoint_v1"


class CheckpointVersionError(RuntimeError):
    pass


class InMemoryCheckpointRepository:
    def __init__(self) -> None:
        self._records: list[CheckpointRecord] = []
        self._lock = threading.RLock()

    def save(self, record: CheckpointRecord) -> None:
        with self._lock:
            self._records.append(record)

    def latest_success(self, run_id: str, node_name: str) -> CheckpointRecord | None:
        with self._lock:
            matches = [
                item
                for item in self._records
                if item.run_id == run_id and item.node_name == node_name and item.successful
            ]
            return matches[-1] if matches else None

    def list_run(self, run_id: str) -> list[CheckpointRecord]:
        with self._lock:
            return [item for item in self._records if item.run_id == run_id]


class SQLiteCheckpointRepository:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS phase_k_checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    node_name TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    schema_version TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    successful INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_phase_k_run_node "
                "ON phase_k_checkpoints(run_id, node_name, created_at)"
            )

    def save(self, record: CheckpointRecord) -> None:
        payload = record.model_dump_json()
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO phase_k_checkpoints "
                "(checkpoint_id, run_id, node_name, stage, schema_version, payload, "
                "successful, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.checkpoint_id,
                    record.run_id,
                    record.node_name,
                    record.stage,
                    record.schema_version,
                    payload,
                    1 if record.successful else 0,
                    record.created_at.isoformat(),
                ),
            )

    def latest_success(self, run_id: str, node_name: str) -> CheckpointRecord | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT payload, schema_version FROM phase_k_checkpoints "
                "WHERE run_id=? AND node_name=? AND successful=1 ORDER BY created_at DESC LIMIT 1",
                (run_id, node_name),
            ).fetchone()
        if row is None:
            return None
        if row["schema_version"] != SCHEMA_VERSION:
            raise CheckpointVersionError("checkpoint_schema_mismatch")
        try:
            return CheckpointRecord.model_validate(json.loads(row["payload"]))
        except (json.JSONDecodeError, ValueError) as exc:
            raise CheckpointVersionError("checkpoint_corrupted") from exc

    def list_run(self, run_id: str) -> list[CheckpointRecord]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT payload, schema_version FROM phase_k_checkpoints "
                "WHERE run_id=? ORDER BY created_at",
                (run_id,),
            ).fetchall()
        records = []
        for row in rows:
            if row["schema_version"] != SCHEMA_VERSION:
                raise CheckpointVersionError("checkpoint_schema_mismatch")
            records.append(CheckpointRecord.model_validate_json(row["payload"]))
        return records
