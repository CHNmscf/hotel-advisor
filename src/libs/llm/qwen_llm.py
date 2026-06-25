"""通义千问 LLM 实现 — 基于 DashScope SDK

覆盖文本对话（Qwen3-Max）、文本向量化（text-embedding-v3）
和视觉分析（Qwen-VL-Max）三种能力。
"""

from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import dashscope
from dashscope import Generation, MultiModalConversation, TextEmbedding
from tenacity import retry, stop_after_attempt, wait_exponential

from src.core.observability import estimate_cost, estimate_tokens, record_event, text_digest
from src.core.settings import get_settings
from src.libs.llm.base_llm import BaseLLM, BaseVisionLLM

logger = logging.getLogger(__name__)

# 线程池：将 DashScope 同步阻塞调用卸载到线程，避免阻塞事件循环
_executor = ThreadPoolExecutor(max_workers=10)


class QwenLLM(BaseLLM):
    """通义千问文本 LLM 实现"""

    def __init__(self) -> None:
        self._settings = get_settings().llm
        dashscope.api_key = self._settings.api_key

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        model = model or self._settings.text_model
        temperature = temperature if temperature is not None else self._settings.temperature
        max_tokens = max_tokens or self._settings.max_tokens

        loop = asyncio.get_event_loop()
        start = time.perf_counter()
        input_tokens = estimate_tokens(messages)
        response = await loop.run_in_executor(
            _executor,
            lambda: Generation.call(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                result_format="message",
            ),
        )

        if response.status_code != 200:
            record_event(
                component="llm",
                operation="chat",
                status="error",
                duration_ms=(time.perf_counter() - start) * 1000,
                summary="Qwen text chat failed",
                error_type=str(response.code),
                error_message=str(response.message),
                metrics={"model": model, "provider": "dashscope", "input_tokens": input_tokens},
            )
            logger.error(
                "DashScope API error: code=%s, message=%s",
                response.code,
                response.message,
            )
            raise RuntimeError(
                f"DashScope API error: {response.code} - {response.message}"
            )

        content = response.output.choices[0].message.content
        output_tokens = estimate_tokens(content)
        record_event(
            component="llm",
            operation="chat",
            duration_ms=(time.perf_counter() - start) * 1000,
            summary="Qwen text chat completed",
            metrics={
                "model": model,
                "provider": "dashscope",
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_estimate": estimate_cost(input_tokens + output_tokens),
                "output": text_digest(content),
            },
        )
        return content

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def embed(self, texts: list[str]) -> list[list[float]]:
        loop = asyncio.get_event_loop()
        start = time.perf_counter()
        input_tokens = sum(estimate_tokens(text) for text in texts)
        response = await loop.run_in_executor(
            _executor,
            lambda: TextEmbedding.call(
                model=self._settings.embedding_model,
                input=texts,
            ),
        )

        if response.status_code != 200:
            record_event(
                component="llm",
                operation="embedding",
                status="error",
                duration_ms=(time.perf_counter() - start) * 1000,
                summary="Qwen embedding failed",
                error_type=str(response.code),
                error_message=str(response.message),
                metrics={
                    "model": self._settings.embedding_model,
                    "provider": "dashscope",
                    "input_count": len(texts),
                    "input_tokens": input_tokens,
                },
            )
            logger.error(
                "DashScope Embedding error: code=%s, message=%s",
                response.code,
                response.message,
            )
            raise RuntimeError(
                f"DashScope Embedding error: {response.code} - {response.message}"
            )

        embeddings = [item["embedding"] for item in response.output["embeddings"]]
        record_event(
            component="llm",
            operation="embedding",
            duration_ms=(time.perf_counter() - start) * 1000,
            summary="Qwen embedding completed",
            metrics={
                "model": self._settings.embedding_model,
                "provider": "dashscope",
                "input_count": len(texts),
                "input_tokens": input_tokens,
                "cost_estimate": estimate_cost(input_tokens, per_1k=0.0002),
            },
        )
        return embeddings


class QwenVisionLLM(BaseVisionLLM):
    """通义千问视觉 LLM 实现 (Qwen-VL-Max)"""

    def __init__(self) -> None:
        self._settings = get_settings().llm
        dashscope.api_key = self._settings.api_key

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def analyze_image(
        self,
        image_url: str,
        prompt: str,
        *,
        model: str | None = None,
    ) -> str:
        model = model or self._settings.vision_model

        messages = [
            {
                "role": "user",
                "content": [
                    {"image": image_url},
                    {"text": prompt},
                ],
            }
        ]

        loop = asyncio.get_event_loop()
        start = time.perf_counter()
        input_tokens = estimate_tokens(prompt)
        response = await loop.run_in_executor(
            _executor,
            lambda: MultiModalConversation.call(
                model=model,
                messages=messages,
            ),
        )

        if response.status_code != 200:
            record_event(
                component="llm",
                operation="vision",
                status="error",
                duration_ms=(time.perf_counter() - start) * 1000,
                summary="Qwen vision analysis failed",
                error_type=str(response.code),
                error_message=str(response.message),
                metrics={"model": model, "provider": "dashscope", "input_tokens": input_tokens},
            )
            logger.error(
                "DashScope Vision error: code=%s, message=%s",
                response.code,
                response.message,
            )
            raise RuntimeError(
                f"DashScope Vision error: {response.code} - {response.message}"
            )

        content = response.output.choices[0].message.content[0]["text"]
        output_tokens = estimate_tokens(content)
        record_event(
            component="llm",
            operation="vision",
            duration_ms=(time.perf_counter() - start) * 1000,
            summary="Qwen vision analysis completed",
            metrics={
                "model": model,
                "provider": "dashscope",
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_estimate": estimate_cost(input_tokens + output_tokens, per_1k=0.004),
            },
        )
        return content

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def analyze_images(
        self,
        image_urls: list[str],
        prompt: str,
        *,
        model: str | None = None,
    ) -> str:
        model = model or self._settings.vision_model

        content: list[dict[str, str]] = [{"image": url} for url in image_urls]
        content.append({"text": prompt})

        messages = [{"role": "user", "content": content}]

        loop = asyncio.get_event_loop()
        start = time.perf_counter()
        input_tokens = estimate_tokens(prompt)
        response = await loop.run_in_executor(
            _executor,
            lambda: MultiModalConversation.call(
                model=model,
                messages=messages,
            ),
        )

        if response.status_code != 200:
            record_event(
                component="llm",
                operation="vision_batch",
                status="error",
                duration_ms=(time.perf_counter() - start) * 1000,
                summary="Qwen batch vision analysis failed",
                error_type=str(response.code),
                error_message=str(response.message),
                metrics={
                    "model": model,
                    "provider": "dashscope",
                    "image_count": len(image_urls),
                    "input_tokens": input_tokens,
                },
            )
            logger.error(
                "DashScope Vision error: code=%s, message=%s",
                response.code,
                response.message,
            )
            raise RuntimeError(
                f"DashScope Vision error: {response.code} - {response.message}"
            )

        content = response.output.choices[0].message.content[0]["text"]
        output_tokens = estimate_tokens(content)
        record_event(
            component="llm",
            operation="vision_batch",
            duration_ms=(time.perf_counter() - start) * 1000,
            summary="Qwen batch vision analysis completed",
            metrics={
                "model": model,
                "provider": "dashscope",
                "image_count": len(image_urls),
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_estimate": estimate_cost(input_tokens + output_tokens, per_1k=0.004),
            },
        )
        return content
