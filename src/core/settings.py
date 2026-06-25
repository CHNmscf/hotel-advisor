"""配置加载与校验 — 智能酒店甄选系统

将 config/settings.yaml 与环境变量合并为强类型 Pydantic 模型，
支持 ${ENV_VAR} 占位符自动替换和默认值 ${ENV_VAR:default} 语法。
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# 项目根目录：hotel-advisor/
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = PROJECT_ROOT / "config" / "settings.yaml"

# 加载 .env — 按优先级从多个候选位置查找（第一个存在的生效）
_ENV_CANDIDATES = [
    PROJECT_ROOT / ".env",              # hotel-advisor/.env (推荐)
    PROJECT_ROOT.parent / ".env",       # e:\agent\test\.env (兼容)
    Path.cwd() / ".env",                # 当前工作目录
]
for _env_path in _ENV_CANDIDATES:
    if _env_path.exists():
        # override=True：.env 优先于 shell 环境变量，避免被旧的同名变量遮盖
        load_dotenv(_env_path, override=True)
        print(f"[settings] .env loaded from: {_env_path} (override=True)")
        break
else:
    print("[settings] WARNING: 未找到 .env 文件，环境变量可能缺失")

# ── 环境变量占位符解析 ────────────────────────────────────────────────────────

_ENV_PATTERN = re.compile(r"\$\{(\w+)(?::([^}]*))?\}")


def _resolve_env_vars(value: Any) -> Any:
    """递归解析 YAML 值中的 ${VAR} / ${VAR:default} 占位符"""
    if isinstance(value, str):
        def _replacer(m: re.Match) -> str:
            var_name, default = m.group(1), m.group(2)
            return os.environ.get(var_name, default if default is not None else "")
        return _ENV_PATTERN.sub(_replacer, value)
    if isinstance(value, dict):
        return {k: _resolve_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_env_vars(v) for v in value]
    return value


# ── 配置子模型 ────────────────────────────────────────────────────────────────


class LLMConfig(BaseModel):
    provider: str = "dashscope"
    text_model: str = "qwen3-max"
    fast_model: str = "qwen3-max"
    vision_model: str = "qwen-vl-max"
    embedding_model: str = "text-embedding-v3"
    api_key: str = ""
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=4096, ge=1)


class ScoreWeightsConfig(BaseModel):
    price: float = Field(default=0.4, ge=0, le=1)
    review: float = Field(default=0.3, ge=0, le=1)
    visual: float = Field(default=0.3, ge=0, le=1)


class AgentsConfig(BaseModel):
    score_weights: ScoreWeightsConfig = Field(default_factory=ScoreWeightsConfig)
    max_candidates: int = Field(default=30, ge=1)
    top_k: int = Field(default=10, ge=1)


class SearchConfig(BaseModel):
    provider: str = "serpapi"
    api_key: str = ""
    max_results: int = Field(default=20, ge=1)


class RAGConfig(BaseModel):
    vector_store: str = "chroma"
    persist_path: str = "./data/chroma"
    chunk_size: int = Field(default=500, ge=50)
    chunk_overlap: int = Field(default=50, ge=0)
    top_k: int = Field(default=5, ge=1)


class RAGHybridConfig(BaseModel):
    """RAG 混合检索配置 (Phase G 新增)"""
    enabled: bool = False
    dense_top_k: int = Field(default=20, ge=1)
    sparse_top_k: int = Field(default=20, ge=1)
    fusion_top_k: int = Field(default=20, ge=1)
    rerank_top_k: int = Field(default=5, ge=1)
    rrf_k: int = Field(default=60, ge=1)


class RerankerConfig(BaseModel):
    """Reranker 精排配置 (Phase G 新增)"""
    enabled: bool = False
    provider: str = "dashscope"
    model: str = "qwen3-rerank"
    fallback_to_rrf: bool = True


class DatabaseConfig(BaseModel):
    host: str = "localhost"
    port: int = Field(default=3306, ge=1, le=65535)
    name: str = "hotel_advisor"
    user: str = "root"
    password: str = ""

    @property
    def async_url(self) -> str:
        """SQLAlchemy async 连接字符串"""
        return (
            f"mysql+aiomysql://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.name}?charset=utf8mb4"
        )

    @property
    def sync_url(self) -> str:
        """SQLAlchemy sync 连接字符串"""
        return (
            f"mysql+pymysql://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.name}?charset=utf8mb4"
        )


class MCPConfig(BaseModel):
    transport: str = "stdio"
    server_name: str = "hotel-advisor"


class EvidenceCollectorConfig(BaseModel):
    """Phase H 采集器配置"""
    provider_concurrency: int = Field(default=3, ge=1)
    city_concurrency: int = Field(default=2, ge=1)
    max_retry: int = Field(default=3, ge=0)
    base_backoff_ms: int = Field(default=800, ge=100)
    jitter: float = Field(default=0.2, ge=0, le=1)
    candidates_per_hotel: int = Field(default=30, ge=1)


class EvidenceExtractorConfig(BaseModel):
    """Phase H 提炼器配置"""
    model: str = "qwen3-max"
    prompt_template: str = "evidence_extract.txt"
    max_retry: int = Field(default=2, ge=0)
    evidence_text_min: int = Field(default=25, ge=1)
    evidence_text_max: int = Field(default=90, ge=1)


class EvidenceCleanerConfig(BaseModel):
    """Phase H 清洗配置"""
    min_chinese_chars: int = Field(default=12, ge=1)
    ad_keywords: list[str] = Field(
        default_factory=lambda: ["加微信", "优惠券", "代理", "引流"]
    )


class EvidenceIngestionConfig(BaseModel):
    """Phase H 入库配置"""
    chunk_size: int = Field(default=380, ge=50)
    chunk_overlap: int = Field(default=60, ge=0)
    skip_chunk_below: int = Field(default=90, ge=1)
    collection_reviews: str = "hotel_review_evidence"
    collection_guides: str = "travel_guide_evidence"
    collection_audit: str = "audit_shadow_corpus"


class EvidenceExpirationConfig(BaseModel):
    """Phase H 过期配置"""
    search_api_soft_days: int = Field(default=30, ge=1)
    search_api_hard_days: int = Field(default=90, ge=1)
    manual_soft_days: int = Field(default=60, ge=1)
    manual_hard_days: int = Field(default=180, ge=1)
    guide_soft_days: int = Field(default=180, ge=1)
    guide_hard_days: int = Field(default=365, ge=1)


class EvidencePipelineConfig(BaseModel):
    """Phase H 离线证据管道总配置"""
    enabled: bool = False
    seed_hotels_path: str = "./data/evidence/seed_hotels/"
    audit_log_path: str = "./data/evidence/audit_logs/"
    collector: EvidenceCollectorConfig = Field(default_factory=EvidenceCollectorConfig)
    extractor: EvidenceExtractorConfig = Field(default_factory=EvidenceExtractorConfig)
    cleaner: EvidenceCleanerConfig = Field(default_factory=EvidenceCleanerConfig)
    ingestion: EvidenceIngestionConfig = Field(default_factory=EvidenceIngestionConfig)
    expiration: EvidenceExpirationConfig = Field(default_factory=EvidenceExpirationConfig)


class ObservabilityConfig(BaseModel):
    """Local diagnostics and lightweight observability configuration."""

    enabled: bool = True
    event_store_path: str = "./data/diagnostics/events.jsonl"
    test_report_path: str = "./reports/diagnostics"
    retention_days: int = Field(default=7, ge=1)
    redact_user_input: bool = True
    cost_estimation_enabled: bool = True


# ── 顶层 Settings ────────────────────────────────────────────────────────────


class Settings(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    search: SearchConfig = Field(default_factory=SearchConfig)
    rag: RAGConfig = Field(default_factory=RAGConfig)
    rag_hybrid: RAGHybridConfig = Field(default_factory=RAGHybridConfig)
    reranker: RerankerConfig = Field(default_factory=RerankerConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    evidence_pipeline: EvidencePipelineConfig = Field(default_factory=EvidencePipelineConfig)
    observability: ObservabilityConfig = Field(default_factory=ObservabilityConfig)


def _load_yaml(path: Path) -> dict:
    """读取并解析 YAML 配置文件"""
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return _resolve_env_vars(raw)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取全局配置单例（首次调用时加载 YAML + 环境变量）"""
    data = _load_yaml(CONFIG_PATH)
    return Settings(**data)

