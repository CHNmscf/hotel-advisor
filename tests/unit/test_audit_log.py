"""审计日志单元测试 (Phase H)"""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict
from pathlib import Path

import pytest

from src.pipeline.audit_log import AuditEntry, AuditLogger


class TestAuditEntry:
    def test_create_entry(self):
        entry = AuditEntry(
            run_id="run_001",
            evidence_id="ev_001",
            hotel_uid="h1",
            hotel_name="测试酒店",
            city="杭州",
            provider="serpapi",
            query_template="brand",
            source_url="https://example.com",
            prompt_version="v1",
        )
        assert entry.run_id == "run_001"
        assert entry.evidence_id == "ev_001"
        assert entry.created_at is not None

    def test_to_dict(self):
        entry = AuditEntry(
            run_id="run_001",
            evidence_id="ev_001",
            hotel_uid="h1",
            hotel_name="测试酒店",
            city="杭州",
            provider="serpapi",
            query_template="brand",
            source_url="https://example.com",
            prompt_version="v1",
        )
        d = asdict(entry)
        assert isinstance(d, dict)
        assert d["run_id"] == "run_001"
        assert "created_at" in d


class TestAuditLogger:
    def test_new_run(self):
        logger = AuditLogger()
        run_id = logger.new_run()
        assert run_id
        assert logger.run_id == run_id

    def test_log_entry(self):
        logger = AuditLogger()
        logger.new_run()
        logger.log(
            evidence_id="ev_001",
            hotel_uid="h1",
            hotel_name="测试酒店",
            city="杭州",
            provider="serpapi",
            query_template="brand",
            source_url="https://example.com",
            prompt_version="v1",
        )
        assert logger.entry_count == 1

    def test_multiple_entries(self):
        logger = AuditLogger()
        logger.new_run()
        for i in range(5):
            logger.log(
                evidence_id=f"ev_{i:03d}",
                hotel_uid="h1",
                hotel_name="测试酒店",
                city="杭州",
                provider="serpapi",
                query_template="brand",
                source_url=f"https://example.com/{i}",
                prompt_version="v1",
            )
        assert logger.entry_count == 5

    def test_flush_to_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = AuditLogger(log_dir=tmpdir)
            run_id = logger.new_run()
            logger.log(
                evidence_id="ev_001",
                hotel_uid="h1",
                hotel_name="测试酒店",
                city="杭州",
                provider="serpapi",
                query_template="brand",
                source_url="https://example.com",
                prompt_version="v1",
            )
            logger.flush()

            # Check file was created
            log_files = list(Path(tmpdir).glob("*.jsonl"))
            assert len(log_files) == 1

            # Check content
            lines = log_files[0].read_text(encoding="utf-8").strip().split("\n")
            assert len(lines) == 1
            entry = json.loads(lines[0])
            assert entry["evidence_id"] == "ev_001"
            assert entry["run_id"] == run_id

    def test_entries_retained_after_flush(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = AuditLogger(log_dir=tmpdir)
            logger.new_run()
            logger.log(
                evidence_id="ev_001",
                hotel_uid="h1",
                hotel_name="测试酒店",
                city="杭州",
                provider="serpapi",
                query_template="brand",
                source_url="https://example.com",
                prompt_version="v1",
            )
            logger.flush()
            # entries are retained in memory for potential querying
            assert logger.entry_count == 1

    def test_no_crash_without_log_dir(self):
        logger = AuditLogger()
        logger.new_run()
        logger.log(
            evidence_id="ev_001",
            hotel_uid="h1",
            hotel_name="测试酒店",
            city="杭州",
            provider="serpapi",
            query_template="brand",
            source_url="https://example.com",
            prompt_version="v1",
        )
        # flush without dir should not crash
        logger.flush()
