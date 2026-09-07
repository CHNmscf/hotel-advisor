"""配置加载与校验 — 智能酒店甄选系统

将 config/settings.yaml 与环境变量合并为强类型 Pydantic 模型，
支持 ${ENV_VAR} 占位符自动替换和默认值 ${ENV_VAR:default} 语法。
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# 项目根目录：hotel-advisor/
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = PROJECT_ROOT / "config" / "settings.yaml"

# 加载 .env — 按优先级从多个候选位置查找（第一个存在的生效）
_ENV_CANDIDATES = [
    PROJECT_ROOT / ".env",  # hotel-advisor/.env (推荐)
    PROJECT_ROOT.parent / ".env",  # e:\agent\test\.env (兼容)
    Path.cwd() / ".env",  # 当前工作目录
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


class ReleaseScopeConfig(BaseModel):
    """Phase J 当前发布范围与 Feature Flags。"""

    launch_city: str = "南昌"
    launch_hotel_min: int = Field(default=60, ge=1)
    launch_hotel_max: int = Field(default=100, ge=1)
    price_aggregation: bool = False
    community: bool = False
    outbound_links: bool = True
    outbound_links_path: str = "./data/outbound/outbound_links.jsonl"


class DecisionQualityWeightsConfig(BaseModel):
    dynamic_reputation: float = Field(default=0.75, ge=0, le=1)
    visual_quality: float = Field(default=0.25, ge=0, le=1)


class RecommendationWeightsConfig(BaseModel):
    hotel_quality: float = Field(default=0.60, ge=0, le=1)
    personal_match: float = Field(default=0.40, ge=0, le=1)


class ExplorationSlotsConfig(BaseModel):
    main: int = Field(default=8, ge=0)
    new_hotel: int = Field(default=1, ge=0)
    improving_hotel: int = Field(default=1, ge=0)


class DecisionConfig(BaseModel):
    quality_weights: DecisionQualityWeightsConfig = Field(
        default_factory=DecisionQualityWeightsConfig
    )
    recommendation_weights: RecommendationWeightsConfig = Field(
        default_factory=RecommendationWeightsConfig
    )
    exploration_slots: ExplorationSlotsConfig = Field(default_factory=ExplorationSlotsConfig)
    confidence_shrink_center: float = Field(default=50.0, ge=0, le=100)
    quality_snapshot_path: str = "./data/decisions/quality_snapshots.jsonl"
    decision_audit_path: str = "./data/decisions/recommendation_decisions.jsonl"
    feedback_audit_path: str = "./data/decisions/recommendation_feedback.jsonl"
    information_review_queue_path: str = "./data/decisions/information_review_queue.jsonl"


class ReputationConfig(BaseModel):
    prior_weight: float = Field(default=3.0, ge=0)
    recent_window_days: int = Field(default=60, ge=1)
    baseline_window_days: int = Field(default=180, ge=2)
    max_recovery_points_per_week: float = Field(default=5.0, ge=0)
    snapshot_path: str = "./data/reputation/reputation_snapshots.jsonl"
    evidence_history_path: str = "./data/reputation/evidence_history.jsonl"
    half_life_days: dict[str, int] = Field(
        default_factory=lambda: {
            "hygiene": 90,
            "noise": 120,
            "service": 180,
            "facility": 180,
            "breakfast": 180,
            "location": 365,
            "traffic": 365,
        }
    )


class VisualV2Config(BaseModel):
    offline_only: bool = True
    min_images_medium_confidence: int = Field(default=4, ge=1)
    min_images_high_confidence: int = Field(default=6, ge=1)
    min_scenes_high_confidence: int = Field(default=3, ge=1)
    assessment_ttl_days: int = Field(default=30, ge=1)
    max_claim_mismatch_penalty: float = Field(default=12.0, ge=0, le=100)
    assets_path: str = "./data/visual/image_assets.jsonl"
    image_assessments_path: str = "./data/visual/image_assessments.jsonl"
    assessment_path: str = "./data/visual/visual_assessments.jsonl"


class PhaseKConfig(BaseModel):
    """Phase K rollout mode. Shadow is deliberately the safe default."""

    enabled: bool = True
    mode: Literal["off", "shadow", "enforce", "replay"] = "shadow"
    config_version: str = "phase_k_v1"
    graph_version: str = "recommendation_graph_k1"


class IntentV3Config(BaseModel):
    enabled: bool = True
    min_auto_apply_confidence: float = Field(default=0.85, ge=0, le=1)
    min_clarify_confidence: float = Field(default=0.55, ge=0, le=1)
    max_operations_per_turn: int = Field(default=12, ge=1, le=50)
    max_input_chars: int = Field(default=2000, ge=1, le=20000)


class ConstraintsConfig(BaseModel):
    enabled: bool = True
    policy_version: str = "constraint_v1"
    strict_required_unknown_policy: Literal[
        "exclude", "exclude_from_main", "allow_with_warning", "ignore_for_ranking"
    ] = "exclude_from_main"
    profile_can_create_hard_constraint: bool = False
    max_constraints_per_request: int = Field(default=20, ge=1, le=100)
    show_unverified_candidates: bool = True


class SecurityConfig(BaseModel):
    enabled: bool = True
    environment: Literal["development", "test", "staging", "production"] = "development"
    max_input_chars: int = Field(default=2000, ge=1, le=20000)
    max_model_output_chars: int = Field(default=20000, ge=100, le=200000)
    block_private_network_urls: bool = True
    allow_http_urls: bool = False
    allow_user_supplied_role: bool = False
    allowed_outbound_domains: list[str] = Field(
        default_factory=lambda: [
            "ctrip.com",
            "trip.com",
            "meituan.com",
            "dianping.com",
            "douyin.com",
            "fliggy.com",
            "alitrip.com",
            "booking.com",
        ]
    )
    diagnostics_public: bool = False
    diagnostics_admin_token: str = ""


class HarnessConfig(BaseModel):
    enabled: bool = True
    total_deadline_ms: int = Field(default=15000, ge=100)
    text_model_calls: int = Field(default=2, ge=0)
    embedding_calls: int = Field(default=2, ge=0)
    search_calls: int = Field(default=3, ge=0)
    online_vision_calls: int = Field(default=0, ge=0)
    max_input_tokens: int = Field(default=6000, ge=1)
    max_output_tokens: int = Field(default=6000, ge=1)
    estimated_cost_limit: float = Field(default=0.2, ge=0)
    max_node_attempts: int = Field(default=3, ge=1, le=10)
    checkpoint_enabled: bool = True
    checkpoint_path: str = "./data/checkpoints/phase_k.sqlite3"
    release_report_path: str = "./reports/phase_k/latest.json"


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
    ad_keywords: list[str] = Field(default_factory=lambda: ["加微信", "优惠券", "代理", "引流"])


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
    release_scope: ReleaseScopeConfig = Field(default_factory=ReleaseScopeConfig)
    decision: DecisionConfig = Field(default_factory=DecisionConfig)
    reputation: ReputationConfig = Field(default_factory=ReputationConfig)
    visual_v2: VisualV2Config = Field(default_factory=VisualV2Config)
    phase_k: PhaseKConfig = Field(default_factory=PhaseKConfig)
    intent_v3: IntentV3Config = Field(default_factory=IntentV3Config)
    constraints: ConstraintsConfig = Field(default_factory=ConstraintsConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    harness: HarnessConfig = Field(default_factory=HarnessConfig)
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
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return _resolve_env_vars(raw)


def validate_phase_k_release_mode(
    settings: Settings,
    *,
    project_root: Path = PROJECT_ROOT,
) -> None:
    """Fail closed when enforce is configured without an approved release report."""
    if not settings.phase_k.enabled or settings.phase_k.mode != "enforce":
        return
    report_path = Path(settings.harness.release_report_path)
    if not report_path.is_absolute():
        report_path = project_root / report_path
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("phase_k_enforce_requires_valid_release_report") from exc
    if report.get("can_enforce") is not True:
        raise RuntimeError("phase_k_enforce_blocked_by_release_gate")
    if report.get("live_contract_status") != "passed":
        raise RuntimeError("phase_k_enforce_requires_passed_live_contract")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取全局配置单例（首次调用时加载 YAML + 环境变量）"""
    data = _load_yaml(CONFIG_PATH)
    settings = Settings(**data)
    validate_phase_k_release_mode(settings)
    return settings
