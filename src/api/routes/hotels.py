"""酒店详情域路由 — GET /api/hotels/{id}, GET /api/hotels/{id}/prices, POST /api/hotels/compare"""

from __future__ import annotations

import json
import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from src.api.schemas.hotel_schema import (
    CompareHighlights,
    CompareRequest,
    CompareResponse,
    HotelDetailResponse,
    HotelScoreComparison,
    PriceSummary,
)
from src.core.memory import HISTORY_STORE_KEY, ConversationHistory
from src.core.session import SessionStore, get_or_create_session_id, get_store
from src.core.settings import get_settings
from src.decision.repository import get_quality_repository
from src.decision.scoring import build_quality_snapshot
from src.mcp_server.tools.compare_hotels import handle_compare_hotels
from src.outbound.repository import get_outbound_repository
from src.reputation.snapshot_repository import get_reputation_repository
from src.skills.fetch_platform_prices import FetchPlatformPrices
from src.visual.repository import get_visual_repository

logger = logging.getLogger(__name__)
router = APIRouter()
_public_hotel_cache: dict[str, dict] = {}
# Backward-compatible alias for existing tests/imports. Only public/static hotel
# data should be stored here; per-query hotel context belongs in SessionStore.
_hotel_cache = _public_hotel_cache


def _hotel_key(hotel_id: str) -> str:
    """规范化 session 内的 hotel cache key"""
    return f"hotel:{hotel_id}"


def cache_hotel(*args) -> None:
    """缓存酒店数据。

    新调用方使用 `(session_id, hotel_id, hotel_data)` 写入会话缓存；
    旧测试/调用方可继续使用 `(hotel_id, hotel_data)` 写入模块级缓存。
    """
    if len(args) == 3:
        session_id, hotel_id, hotel_data = args
        data = hotel_data.model_dump() if hasattr(hotel_data, "model_dump") else hotel_data
        get_store().set(session_id, _hotel_key(hotel_id), data)
        return

    if len(args) == 2:
        hotel_id, hotel_data = args
        data = hotel_data.model_dump() if hasattr(hotel_data, "model_dump") else hotel_data
        _public_hotel_cache[hotel_id] = data
        return

    raise TypeError(
        "cache_hotel expects (hotel_id, hotel_data) or (session_id, hotel_id, hotel_data)"
    )


def _load_hotel(store: SessionStore, sid: str, hotel_id: str):
    """从 session 缓存反序列化 Hotel 对象，未命中则返回 None"""
    cached = store.get(sid, _hotel_key(hotel_id))
    if not cached:
        cached = _public_hotel_cache.get(hotel_id)
    if not cached:
        return None
    from src.core.types import Hotel

    return Hotel(**cached) if isinstance(cached, dict) else cached


@router.get("/hotels/{hotel_id}")
async def get_hotel_detail(
    hotel_id: str,
    sid: str = Depends(get_or_create_session_id),
    store: SessionStore = Depends(get_store),
) -> HotelDetailResponse:
    """Phase J 酒店详情：质量、视觉、证据状态与外部链接。"""
    hotel = _load_hotel(store, sid, hotel_id)
    if not hotel:
        raise HTTPException(
            status_code=404,
            detail=f"Hotel {hotel_id} not found in this session. Please search first.",
        )
    reputation = get_reputation_repository().get_latest(hotel.id)
    visual = get_visual_repository().get_latest(hotel.id)
    quality_repository = get_quality_repository()
    quality = quality_repository.get_latest(hotel.id)
    if quality is None:
        quality = build_quality_snapshot(hotel.id, reputation, visual)
        quality_repository.save(quality)
    outbound_repository = get_outbound_repository()
    outbound_links = (
        outbound_repository.active_for_hotel(hotel.id)
        if outbound_repository.has_records_for_hotel(hotel.id)
        else hotel.outbound_links
    )
    return HotelDetailResponse(
        hotel=hotel,
        prices=[],
        price_summary=PriceSummary(),
        price_status="feature_disabled",
        reputation=reputation,
        quality=quality,
        visual_assessment=visual,
        outbound_links=outbound_links,
    )


@router.get("/hotels/{hotel_id}/reputation")
async def get_hotel_reputation(hotel_id: str) -> dict:
    snapshot = get_reputation_repository().get_latest(hotel_id)
    if not snapshot:
        return {
            "hotel_uid": hotel_id,
            "status": "insufficient_data",
            "dynamic_reputation_score": None,
            "reputation_confidence": 0.0,
        }
    return {"status": "available", **snapshot.model_dump(mode="json")}


@router.get("/hotels/{hotel_id}/visual-assessment")
async def get_visual_assessment(hotel_id: str) -> dict:
    assessment = get_visual_repository().get_latest(hotel_id)
    if not assessment:
        return {
            "hotel_uid": hotel_id,
            "status": "insufficient_data",
            "visual_quality_score": None,
            "visual_confidence": 0.0,
        }
    return {"status": "available", **assessment.model_dump(mode="json")}


@router.get("/hotels/{hotel_id}/quality")
async def get_hotel_quality(hotel_id: str) -> dict:
    repository = get_quality_repository()
    snapshot = repository.get_latest(hotel_id)
    if snapshot is None:
        reputation = get_reputation_repository().get_latest(hotel_id)
        visual = get_visual_repository().get_latest(hotel_id)
        if reputation is None and visual is None:
            return {
                "status": "insufficient_data",
                "hotel_uid": hotel_id,
                "hotel_quality_score": None,
                "quality_confidence": 0.0,
            }
        snapshot = build_quality_snapshot(hotel_id, reputation, visual)
        repository.save(snapshot)
    status = "available" if snapshot.hotel_quality_score is not None else "insufficient_data"
    return {"status": status, **snapshot.model_dump(mode="json")}


@router.get("/hotels/{hotel_id}/prices")
async def get_hotel_prices(
    hotel_id: str,
    check_in: str | None = Query(default=None, description="入住日期 YYYY-MM-DD"),
    check_out: str | None = Query(default=None, description="离店日期 YYYY-MM-DD"),
    sid: str = Depends(get_or_create_session_id),
    store: SessionStore = Depends(get_store),
) -> dict:
    """旧价格实验接口；Phase J 默认关闭。"""
    hotel = _load_hotel(store, sid, hotel_id)
    if not hotel:
        raise HTTPException(status_code=404, detail=f"Hotel {hotel_id} not found in this session")

    if not get_settings().release_scope.price_aggregation:
        return {
            "hotel_id": hotel_id,
            "hotel_name": hotel.name,
            "price_status": "feature_disabled",
            "prices": [],
            "price_summary": PriceSummary().model_dump(),
            "message": "当前版本不聚合实时价格，请通过酒店详情页前往目标平台确认。",
        }

    resolved_check_in, resolved_check_out, date_source = _resolve_price_dates(
        check_in, check_out, store, sid
    )
    if not resolved_check_in or not resolved_check_out:
        return {
            "hotel_id": hotel_id,
            "hotel_name": hotel.name,
            "price_status": "requires_dates",
            "check_in": None,
            "check_out": None,
            "date_source": "missing",
            "prices": [],
            "price_summary": PriceSummary().model_dump(),
            "message": "请提供入住/离店日期后再查询实时价格。",
        }

    try:
        skill = FetchPlatformPrices()
        updated_hotels = await skill.execute(
            hotels=[hotel],
            check_in=resolved_check_in,
            check_out=resolved_check_out,
        )
        hotel = updated_hotels[0] if updated_hotels else hotel
        cache_hotel(sid, hotel.id, hotel.model_dump(mode="json"))
    except Exception as e:
        logger.warning("Failed to fetch prices for %s: %s", hotel.name, e)
        return {
            "hotel_id": hotel_id,
            "hotel_name": hotel.name,
            "price_status": "fetch_failed",
            "check_in": resolved_check_in,
            "check_out": resolved_check_out,
            "date_source": date_source,
            "prices": [],
            "price_summary": PriceSummary().model_dump(),
            "message": "实时价格查询失败，请稍后重试。",
        }

    price_status = "available" if hotel.prices else "no_valid_prices"
    message = "已获取有效过夜住宿价格。" if hotel.prices else "未查询到可确认的过夜住宿价格。"

    return {
        "hotel_id": hotel_id,
        "hotel_name": hotel.name,
        "price_status": price_status,
        "check_in": resolved_check_in,
        "check_out": resolved_check_out,
        "date_source": date_source,
        "prices": [p.model_dump(mode="json") for p in hotel.prices],
        "price_summary": _build_price_summary_from_hotel(hotel).model_dump(mode="json"),
        "message": message,
    }


@router.post("/hotels/compare", response_model=CompareResponse)
async def compare_hotels(
    request: CompareRequest,
    sid: str = Depends(get_or_create_session_id),
    store: SessionStore = Depends(get_store),
) -> CompareResponse:
    """多家酒店横向对比"""
    hotels_data = request.hotels

    # 如果传了 hotel_ids，从当前 session 缓存取
    if request.hotel_ids and not hotels_data:
        for hid in request.hotel_ids:
            cached = store.get(sid, _hotel_key(hid))
            if cached:
                if isinstance(cached, dict):
                    hotels_data.append(cached)
                else:
                    hotels_data.append(cached.model_dump())
            else:
                raise HTTPException(
                    status_code=404,
                    detail=f"Hotel {hid} not found in this session",
                )

    if len(hotels_data) < 2:
        raise HTTPException(status_code=400, detail="至少需要 2 家酒店进行对比")

    # 调用 MCP Tool 的核心逻辑
    result_str = await handle_compare_hotels(
        {
            "hotels": hotels_data,
            "scenario": request.scenario,
            "budget_max": request.budget_max,
        }
    )
    result = json.loads(result_str)

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    return CompareResponse(
        scenario=result.get("scenario", "unknown"),
        weights=result.get("weights", {}),
        comparison=[HotelScoreComparison(**item) for item in result.get("comparison", [])],
        highlights=CompareHighlights(**result.get("highlights", {})),
    )


def _build_price_summary_from_hotel(hotel) -> PriceSummary:
    """从 Hotel 对象构建价格摘要"""
    if not hotel.prices:
        return PriceSummary()

    platforms: dict[str, list[float]] = {}
    for p in hotel.prices:
        platforms.setdefault(p.platform.value, []).append(p.price)

    all_min = [min(ps) for ps in platforms.values()]
    saving = max(all_min) - min(all_min) if len(all_min) >= 2 else None

    return PriceSummary(
        platform_count=len(platforms),
        min_price=hotel.min_price,
        best_platform=hotel.best_platform.value if hotel.best_platform else None,
        max_saving=saving,
        saving_tip=f"最多可省 ¥{saving:.0f}" if saving and saving > 0 else None,
    )


def _resolve_price_dates(
    check_in: str | None,
    check_out: str | None,
    store: SessionStore,
    sid: str,
) -> tuple[str | None, str | None, str]:
    """价格日期优先级：显式参数 > session latest_intent > 缺失。"""
    if _is_valid_date_pair(check_in, check_out):
        return check_in, check_out, "user_input"

    history = store.get(sid, HISTORY_STORE_KEY)
    if isinstance(history, dict):
        try:
            history = ConversationHistory.model_validate(history)
        except Exception:
            history = None

    latest_intent = history.latest_intent if isinstance(history, ConversationHistory) else None
    if latest_intent and _is_valid_date_pair(latest_intent.check_in, latest_intent.check_out):
        if latest_intent.date_source == "system_default_after_clarify_limit":
            return latest_intent.check_in, latest_intent.check_out, latest_intent.date_source
        return latest_intent.check_in, latest_intent.check_out, "session_intent"

    return None, None, "missing"


def _is_valid_date_pair(check_in: str | None, check_out: str | None) -> bool:
    if not check_in or not check_out:
        return False
    try:
        start = date.fromisoformat(check_in)
        end = date.fromisoformat(check_out)
    except ValueError:
        return False
    return end > start
