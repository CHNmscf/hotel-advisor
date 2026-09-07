"""证据管道执行脚本 (Phase H)

命令行入口，用于手动或定时运行离线证据管道。

Usage:
    python scripts/run_evidence_pipeline.py
    python scripts/run_evidence_pipeline.py --seed-path ./data/evidence/seed_hotels/
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

# 确保项目根目录在 sys.path 中
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.core.settings import get_settings
from src.pipeline.run_offline import (
    OfflinePipeline,
    load_seed_hotels,
    offline_config_from_settings,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def main(args: argparse.Namespace) -> None:
    """运行离线证据管道"""
    cfg = get_settings()

    # 初始化搜索引擎（复用现有抽象）
    search_provider = cfg.search.provider.lower()
    if search_provider == "tavily":
        from src.libs.search.tavily_search import TavilySearch
        search_engine = TavilySearch()
    else:
        from src.libs.search.serpapi_search import SerpAPISearch
        search_engine = SerpAPISearch()

    # 初始化 LLM
    from src.libs.llm.qwen_llm import QwenLLM
    llm = QwenLLM()

    # 构建管道配置：统一复用 settings，并把相对路径解析到项目根目录
    pipeline_cfg = offline_config_from_settings()
    if args.seed_path:
        pipeline_cfg.seed_hotels_path = args.seed_path

    # 加载种子酒店
    seed_hotels = None
    if args.seed_path:
        seed_hotels = load_seed_hotels(args.seed_path)

    # 运行管道
    pipeline = OfflinePipeline(
        search_engine=search_engine,
        llm=llm,
        config=pipeline_cfg,
    )

    report = await pipeline.run(seed_hotels=seed_hotels, resume=not args.no_resume)

    # 输出报告
    print("\n" + "=" * 60)
    print("Evidence Pipeline Report")
    print("=" * 60)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行离线证据管道")
    parser.add_argument(
        "--seed-path",
        type=str,
        default=None,
        help="种子酒店 JSON 文件目录路径",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        default=False,
        help="不使用断点续传，从头开始全量采集",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(main(args))
