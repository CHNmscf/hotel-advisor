"""文档摄取 Pipeline — 评价/攻略文档 → ChromaDB

流程：读取文件 → 切分 → Embedding → 存入 ChromaDB
"""

from __future__ import annotations

import logging
from pathlib import Path

from src.rag.chunker import split_text
from src.rag.retriever import ChromaRetriever

logger = logging.getLogger(__name__)


async def ingest_file(
    file_path: str | Path,
    collection_name: str = "hotel_reviews",
    metadata: dict | None = None,
) -> int:
    """摄取单个文件到向量库

    Args:
        file_path: 文件路径（支持 .txt, .md）
        collection_name: ChromaDB 集合名称
        metadata: 附加 metadata（平台、时间、来源等）

    Returns:
        摄取的 chunk 数量
    """
    path = Path(file_path)
    if not path.exists():
        logger.error("File not found: %s", path)
        return 0

    text = path.read_text(encoding="utf-8")
    if not text.strip():
        logger.warning("Empty file: %s", path)
        return 0

    base_meta = {
        "source_file": path.name,
        "file_type": path.suffix,
        **(metadata or {}),
    }

    chunks = split_text(text, metadata=base_meta)
    if not chunks:
        return 0

    retriever = ChromaRetriever(collection_name=collection_name)
    texts = [c["text"] for c in chunks]
    metadatas = [c["metadata"] for c in chunks]

    await retriever.add_documents(texts=texts, metadatas=metadatas)
    logger.info("Ingested %d chunks from %s into '%s'", len(chunks), path.name, collection_name)
    return len(chunks)


async def ingest_directory(
    dir_path: str | Path,
    collection_name: str = "hotel_reviews",
    metadata: dict | None = None,
    extensions: tuple[str, ...] = (".txt", ".md"),
) -> int:
    """批量摄取目录下的所有文档

    Returns:
        总共摄取的 chunk 数量
    """
    directory = Path(dir_path)
    if not directory.is_dir():
        logger.error("Directory not found: %s", directory)
        return 0

    total = 0
    for ext in extensions:
        for file_path in directory.glob(f"*{ext}"):
            count = await ingest_file(file_path, collection_name, metadata)
            total += count

    logger.info("Ingested %d total chunks from %s", total, directory)
    return total
