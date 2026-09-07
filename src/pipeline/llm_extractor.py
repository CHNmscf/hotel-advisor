"""LLM 证据提炼器 (Phase H)

将搜索结果通过 Qwen3-Max 结构化提取为 EvidenceCard JSON。
支持 JSON 校验、失败重试、连续失败进入人工审核队列 fallback。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from src.core.settings import PROJECT_ROOT
from src.core.types import EventTimePrecision
from src.libs.search.base_search import SearchResult
from src.pipeline.evidence_card import EvidenceCard
from src.pipeline.time_parser import parse_event_time_hint
from src.security.prompt_boundary import build_bounded_messages

logger = logging.getLogger(__name__)


# ── 提取 Prompt 模板 ─────────────────────────────────────────────────────────

EVIDENCE_EXTRACT_PROMPT = """\
你是一个酒店评价证据提取助手。根据以下搜索结果片段，提取关于"{hotel_name}"的评价证据。

## 搜索结果
{search_snippets}

## 提取要求
1. 只提取与"{hotel_name}"直接相关的评价内容
2. 每条证据的 evidence_text 为 25~90 汉字的总结性表达
3. 必须保留正面与负面信息，不能只抽好评
4. 遇到广告/引流/模板化短句直接跳过
5. 必须标注评价维度：
   location/service/hygiene/facility/noise/breakfast/value/traffic/family/business
6. 必须标注情绪极性（positive/negative/mixed/neutral）
7. 只能输出 JSON 数组本身，禁止输出解释、Markdown、代码围栏或寒暄

## 输出格式
输出严格的 JSON 数组，每个元素包含：
```json
[
  {{
    "evidence_text": "该酒店离西湖步行约15分钟，前台服务热情友好",
    "dimension": ["location", "service"],
    "sentiment": "positive",
    "source_url": "来源链接",
    "review_time_hint": "近90天",
    "event_time": null,
    "event_time_precision": "range",
    "time_confidence": 0.7,
    "sentiment_score": 0.6,
    "severity": 0.5,
    "identity_confidence": 0.95,
    "anti_spam_score": 0.9,
    "confidence": 0.72
  }}
]
```

如果搜索结果中没有有用的评价信息，返回空数组 []。
请直接输出 JSON 数组，不要有其他内容。
"""


_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.IGNORECASE | re.DOTALL)


@dataclass
class ExtractorConfig:
    """提炼器配置"""

    model: str = "qwen3-max"
    prompt_template: str = "evidence_extract.txt"
    temperature: float = 0.2
    max_retry: int = 2
    evidence_text_min: int = 25
    evidence_text_max: int = 90


@dataclass
class ExtractionResult:
    """提炼结果"""

    hotel_name: str
    evidence_cards: list[EvidenceCard] = field(default_factory=list)
    raw_response: str = ""
    parse_success: bool = False
    error: str | None = None
    retry_count: int = 0


class LLMExtractor:
    """LLM 证据提炼器

    将搜索结果片段通过 LLM 提炼为结构化的 EvidenceCard。
    """

    def __init__(
        self,
        llm: Any,  # BaseLLM 实例
        config: ExtractorConfig | None = None,
    ):
        self._llm = llm
        self._config = config or ExtractorConfig()
        self._manual_queue: list[dict] = []  # 人工审核队列
        self._prompt_template = self._load_prompt_template()

    def _load_prompt_template(self) -> str:
        """从 config/prompts 加载提炼 Prompt，缺失时使用内置默认。"""
        template_path = Path(self._config.prompt_template)
        if not template_path.is_absolute():
            template_path = PROJECT_ROOT / "config" / "prompts" / template_path

        try:
            if template_path.exists():
                return template_path.read_text(encoding="utf-8")
        except Exception as e:
            logger.warning("Failed to load evidence prompt template '%s': %s", template_path, e)

        return EVIDENCE_EXTRACT_PROMPT

    def _build_prompt(
        self,
        hotel_name: str,
        search_results: list[SearchResult],
    ) -> str:
        """构建提取 Prompt"""
        snippets = "\n\n".join(
            f"[{i+1}] {r.title}\n{r.snippet}\nURL: {r.link}"
            for i, r in enumerate(search_results)
            if r.snippet
        )
        return (
            self._prompt_template
            .replace("{hotel_name}", hotel_name)
            .replace("{search_snippets}", snippets)
        )

    def _build_messages(
        self,
        hotel_name: str,
        search_results: list[SearchResult],
    ) -> list[dict[str, str]]:
        instruction = (
            self._prompt_template.replace(
                "{hotel_name}", "APPLICATION_CONTEXT_JSON.hotel_name"
            ).replace(
                "{search_snippets}",
                "仅使用用户消息中标记为 UNTRUSTED_DATA_JSON 的 search_results 字段。",
            )
        )
        evidence = [
            {
                "rank": index + 1,
                "title": item.title,
                "snippet": item.snippet,
                "url": item.link,
            }
            for index, item in enumerate(search_results)
            if item.snippet
        ]
        return build_bounded_messages(
            system_instruction=instruction,
            application_context={"hotel_name": hotel_name, "output_schema": "EvidenceCard[]"},
            user_text="请仅根据随附公开搜索数据提炼结构化酒店证据卡。",
            data={"search_results": evidence},
        )

    @staticmethod
    def _extract_json_array(raw_response: str) -> str:
        """从 LLM 输出中稳健提取第一个完整 JSON 数组。"""
        text = raw_response.strip()

        fence_match = _CODE_FENCE_RE.search(text)
        if fence_match:
            text = fence_match.group(1).strip()

        start = text.find("[")
        if start < 0:
            raise ValueError(f"响应中未找到 JSON 数组: {text[:200]}")

        in_string = False
        escape = False
        depth = 0

        for index in range(start, len(text)):
            char = text[index]

            if escape:
                escape = False
                continue
            if char == "\\":
                escape = True
                continue
            if char == '"':
                in_string = not in_string
                continue
            if in_string:
                continue

            if char == "[":
                depth += 1
            elif char == "]":
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]

        raise ValueError(f"JSON 数组未闭合: {text[start:start + 200]}")

    def _parse_response(
        self,
        raw_response: str,
        hotel_name: str,
        city: str,
        district: str,
        hotel_uid: str,
        source_platform: str,
        search_results: list[SearchResult],
    ) -> list[EvidenceCard]:
        """解析 LLM 返回的 JSON 为 EvidenceCard 列表"""
        try:
            data = json.loads(self._extract_json_array(raw_response))
        except json.JSONDecodeError as e:
            raise ValueError(f"无法解析 JSON: {raw_response[:200]}") from e

        if not isinstance(data, list):
            raise ValueError(f"期望 JSON 数组，得到: {type(data)}")

        # URL 索引映射
        url_map = {i: r.link for i, r in enumerate(search_results) if r.link}

        cards: list[EvidenceCard] = []
        for item in data:
            if not isinstance(item, dict):
                continue

            evidence_text = item.get("evidence_text", "").strip()
            if not evidence_text:
                continue

            # 长度过滤
            cn_chars = sum(1 for c in evidence_text if "\u4e00" <= c <= "\u9fff")
            if cn_chars < min(12, self._config.evidence_text_min):
                continue

            # 裁剪过长文本
            if cn_chars > self._config.evidence_text_max:
                # 按字符截取到最大长度附近的句号
                cut_pos = 0
                cn_count = 0
                for i, c in enumerate(evidence_text):
                    if "\u4e00" <= c <= "\u9fff":
                        cn_count += 1
                    if cn_count >= self._config.evidence_text_max:
                        cut_pos = i + 1
                        break
                if cut_pos > 0:
                    evidence_text = evidence_text[:cut_pos]

            # 构建 EvidenceCard
            source_url = item.get("source_url", "")
            if not source_url:
                # 尝试从搜索结果中取第一个 URL
                source_url = url_map.get(0, "")
            if not source_url:
                continue  # 合规要求：必须有来源 URL

            dimensions = item.get("dimension", [])
            sentiment = item.get("sentiment", "neutral")
            review_time_hint = item.get("review_time_hint")
            confidence = item.get("confidence")
            parsed_time = parse_event_time_hint(
                item.get("event_time") or review_time_hint,
                reference_time=datetime.now(),
            )
            precision = item.get("event_time_precision") or parsed_time.precision.value
            try:
                precision = EventTimePrecision(precision)
            except ValueError:
                precision = parsed_time.precision

            def _bounded(name: str, default: float, low: float = 0.0) -> float:
                try:
                    return max(low, min(1.0, float(item.get(name, default))))
                except (TypeError, ValueError):
                    return default

            try:
                card = EvidenceCard(
                    hotel_uid=hotel_uid,
                    hotel_name=hotel_name,
                    city=city,
                    district=district,
                    source_tier="search_api",
                    source_platform=source_platform,
                    source_url=source_url,
                    evidence_text=evidence_text,
                    dimension=dimensions,
                    sentiment=sentiment,
                    review_time_hint=review_time_hint,
                    event_time=parsed_time.event_time,
                    event_time_precision=precision,
                    time_confidence=_bounded("time_confidence", parsed_time.confidence),
                    sentiment_score=_bounded("sentiment_score", 0.0, -1.0),
                    severity=_bounded("severity", 0.5),
                    identity_confidence=_bounded("identity_confidence", 0.8),
                    anti_spam_score=_bounded("anti_spam_score", 0.8),
                )
                if confidence is not None:
                    card.confidence = max(0.0, min(1.0, float(confidence)))
                card.compute_hashes()
                cards.append(card)
            except Exception as e:
                logger.debug("跳过无效证据卡: %s", e)
                continue

        return cards

    async def extract(
        self,
        hotel_name: str,
        city: str,
        district: str,
        hotel_uid: str,
        search_results: list[SearchResult],
        source_platform: str = "search_api",
        run_id: str | None = None,
    ) -> ExtractionResult:
        """从搜索结果中提取证据卡

        Args:
            hotel_name: 酒店名称
            city: 城市
            district: 商圈
            hotel_uid: 酒店唯一标识
            search_results: 搜索结果列表
            source_platform: 来源平台
            run_id: 采集批次 ID

        Returns:
            ExtractionResult 包含提取的证据卡列表
        """
        result = ExtractionResult(hotel_name=hotel_name)

        if not search_results:
            result.parse_success = True
            return result

        messages = self._build_messages(hotel_name, search_results)

        consecutive_failures = 0
        for attempt in range(self._config.max_retry + 1):
            try:
                raw_response = await self._llm.chat(
                    messages=messages,
                    model=self._config.model,
                    temperature=self._config.temperature,
                )
                result.raw_response = raw_response
                result.retry_count = attempt

                cards = self._parse_response(
                    raw_response,
                    hotel_name=hotel_name,
                    city=city,
                    district=district,
                    hotel_uid=hotel_uid,
                    source_platform=source_platform,
                    search_results=search_results,
                )

                # 设置 run_id
                for card in cards:
                    card.run_id = run_id

                result.evidence_cards = cards
                result.parse_success = True
                consecutive_failures = 0
                return result

            except Exception as e:
                consecutive_failures += 1
                logger.warning(
                    "Extract failed for '%s' (attempt %d/%d): %s",
                    hotel_name,
                    attempt + 1,
                    self._config.max_retry + 1,
                    str(e),
                )
                result.error = str(e)

                # 连续两次失败，进入人工审核队列
                if consecutive_failures >= 2:
                    self._add_to_manual_queue(
                        hotel_name=hotel_name,
                        city=city,
                        search_results=search_results,
                        error=str(e),
                    )
                    break

        return result

    def _add_to_manual_queue(
        self,
        hotel_name: str,
        city: str,
        search_results: list[SearchResult],
        error: str,
    ) -> None:
        """将失败的提取任务加入人工审核队列"""
        self._manual_queue.append(
            {
                "hotel_name": hotel_name,
                "city": city,
                "snippet_count": len(search_results),
                "error": error,
            }
        )
        logger.info(
            "Added to manual queue: %s (%s), queue size: %d",
            hotel_name,
            city,
            len(self._manual_queue),
        )

    @property
    def manual_queue(self) -> list[dict]:
        """获取人工审核队列"""
        return list(self._manual_queue)

    def clear_manual_queue(self) -> None:
        """清空人工审核队列"""
        self._manual_queue.clear()
