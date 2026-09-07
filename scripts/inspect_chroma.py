"""Inspect ChromaDB collections and output summary."""
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import chromadb
from chromadb.config import Settings as ChromaSettings

PERSIST_PATH = PROJECT_ROOT / "data" / "chroma"
OUTPUT_FILE = PROJECT_ROOT / "docs" / "reports" / "chroma_inspection.txt"


def main():
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(
        path=str(PERSIST_PATH),
        settings=ChromaSettings(anonymized_telemetry=False),
    )

    collections = client.list_collections()
    lines = []
    lines.append("=" * 70)
    lines.append("ChromaDB Inspection Report")
    lines.append(f"Persist path: {PERSIST_PATH}")
    lines.append(f"Total collections: {len(collections)}")
    lines.append("=" * 70)

    for col in collections:
        col_obj = client.get_collection(col.name)
        count = col_obj.count()
        lines.append(f"\n{'─' * 70}")
        lines.append(f"Collection: {col.name}")
        lines.append(f"Document count: {count}")
        lines.append(f"{'─' * 70}")

        if count == 0:
            lines.append("  (empty)")
            continue

        # Get sample documents (up to 10)
        sample_limit = min(count, 10)
        results = col_obj.get(
            limit=sample_limit,
            include=["documents", "metadatas"],
        )

        if results and results.get("ids"):
            for i, (doc_id, doc, meta) in enumerate(zip(
                results["ids"],
                results.get("documents", []),
                results.get("metadatas", []),
            )):
                lines.append(f"\n  [{i+1}] ID: {doc_id}")
                if meta:
                    lines.append(f"      Metadata: {json.dumps(meta, ensure_ascii=False, default=str)[:500]}")
                if doc:
                    preview = doc[:200].replace("\n", " ")
                    lines.append(f"      Text: {preview}...")

            if count > sample_limit:
                lines.append(f"\n  ... and {count - sample_limit} more documents")

    report = "\n".join(lines)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"Report saved to {OUTPUT_FILE}")
    print(report)


if __name__ == "__main__":
    main()
