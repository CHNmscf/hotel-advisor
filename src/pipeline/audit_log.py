"""审计日志 (Phase H)

记录每次证据管道运行的完整审计信息，
支持按 run_id / source_url 回溯任意证据的采集链路。
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class AuditEntry:
    """单条审计记录"""

    run_id: str
    evidence_id: str
    hotel_uid: str
    hotel_name: str
    city: str
    provider: str
    query_template: str
    source_url: str
    prompt_version: str
    request_hash: str = ""
    search_archive_ref: str = ""
    model: str = ""
    qa_status: str = "auto"  # auto / manual_review / rejected
    operator_id: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    @property
    def created_at(self) -> str:
        """兼容旧调用方的创建时间字段。"""
        return self.timestamp

    def to_dict(self) -> dict:
        """转换为可 JSON 序列化的字典。"""
        return asdict(self)


class AuditLogger:
    """审计日志管理器

    支持内存记录和文件持久化。
    """

    def __init__(self, log_dir: str | Path | None = None):
        self._entries: list[AuditEntry] = []
        self._log_dir = Path(log_dir) if log_dir else None
        self._run_id = str(uuid.uuid4())[:8]

    @property
    def run_id(self) -> str:
        """当前运行批次 ID"""
        return self._run_id

    def new_run(self) -> str:
        """开始新的运行批次"""
        self._run_id = str(uuid.uuid4())[:8]
        return self._run_id

    def log(
        self,
        evidence_id: str,
        hotel_uid: str,
        hotel_name: str,
        city: str,
        provider: str,
        query_template: str,
        source_url: str,
        prompt_version: str = "v1",
        request_hash: str = "",
        search_archive_ref: str = "",
        model: str = "",
        qa_status: str = "auto",
        operator_id: str = "",
    ) -> AuditEntry:
        """记录一条审计日志"""
        entry = AuditEntry(
            run_id=self._run_id,
            evidence_id=evidence_id,
            hotel_uid=hotel_uid,
            hotel_name=hotel_name,
            city=city,
            provider=provider,
            query_template=query_template,
            source_url=source_url,
            prompt_version=prompt_version,
            request_hash=request_hash,
            search_archive_ref=search_archive_ref,
            model=model,
            qa_status=qa_status,
            operator_id=operator_id,
        )
        self._entries.append(entry)
        return entry

    def flush(self) -> None:
        """将内存中的审计日志持久化到文件"""
        if not self._log_dir or not self._entries:
            return

        self._log_dir.mkdir(parents=True, exist_ok=True)
        filename = f"audit_{self._run_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl"
        filepath = self._log_dir / filename

        with open(filepath, "w", encoding="utf-8") as f:
            for entry in self._entries:
                f.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")

        logger.info("Audit log flushed: %d entries → %s", len(self._entries), filepath)
        self._entries.clear()

    def get_entries(self, run_id: str | None = None) -> list[AuditEntry]:
        """查询审计记录"""
        if run_id is None:
            return list(self._entries)
        return [e for e in self._entries if e.run_id == run_id]

    @property
    def entry_count(self) -> int:
        """当前审计记录总数"""
        return len(self._entries)
