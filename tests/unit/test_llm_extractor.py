"""LLM 证据提炼器单元测试 (Phase H)"""

from __future__ import annotations

from src.libs.search.base_search import SearchResult
from src.pipeline.evidence_card import EvidenceCard
from src.pipeline.llm_extractor import LLMExtractor


def test_extract_json_array_from_extra_text():
    raw = '好的，以下是结果：\n[{"evidence_text":"该酒店位置便利，服务响应较快，房间整体整洁，适合商务短住","dimension":["location","service"],"sentiment":"positive","source_url":"https://example.com"}]\n请查收。'
    extracted = LLMExtractor._extract_json_array(raw)
    assert extracted.startswith("[")
    assert extracted.endswith("]")
    assert "请查收" not in extracted


def test_extract_json_array_from_code_fence():
    raw = '```json\n[{"evidence_text":"该酒店距离地铁较近，早餐选择尚可，但部分住客提到隔音一般","dimension":["traffic","breakfast","noise"],"sentiment":"mixed","source_url":"https://example.com"}]\n```'
    extracted = LLMExtractor._extract_json_array(raw)
    assert extracted.startswith("[")
    assert extracted.endswith("]")
    assert "```" not in extracted


def test_parse_response_accepts_extra_text_and_confidence():
    raw = """
以下是 JSON：
[
  {
    "evidence_text": "该酒店位置便利，步行到地铁较方便，房间整洁度反馈较好",
    "dimension": ["location", "traffic", "hygiene"],
    "sentiment": "positive",
    "source_url": "https://example.com/review",
    "confidence": 0.82
  }
]
"""
    result = LLMExtractor(llm=None)._parse_response(
        raw_response=raw,
        hotel_name="测试酒店",
        city="南昌",
        district="红谷滩",
        hotel_uid=EvidenceCard.generate_hotel_uid("测试酒店", "南昌"),
        source_platform="tavily",
        search_results=[
            SearchResult(
                title="测试酒店评价",
                link="https://example.com/review",
                snippet="位置便利，房间整洁。",
            )
        ],
    )

    assert len(result) == 1
    assert result[0].confidence == 0.82
    assert result[0].source_url == "https://example.com/review"
