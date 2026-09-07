"""Rule-first Intent V3 parser layered over the proven V2 slot parser."""

from __future__ import annotations

import re
from typing import Any

from src.core.settings import IntentV3Config, get_settings
from src.core.types import ParsedIntent, TravelScenario
from src.intent_v3.models import (
    EffectiveIntentV3,
    IntentDelta,
    IntentKind,
    IntentOperation,
    IntentOperationType,
    IntentParseResult,
    IntentSource,
    RequirementStrength,
)
from src.intent_v3.operations import apply_delta

_RESET = re.compile(r"^(?:重来|重新开始|清空条件|清除条件|重置条件)[吧。！!\s]*$")
_UNSUPPORTED = re.compile(r"(?:帮我|给我)?(?:下单|支付|付款|代订|抢券|领券|直播价|团购价)")
_OUTBOUND = re.compile(r"(?:去|打开|跳转|看看).{0,8}(携程|美团|抖音|飞猪|Booking)", re.I)
_FEEDBACK = re.compile(r"(?:信息不对|资料不对|有帮助|没帮助|不感兴趣|推荐错了)")
_EXPLAIN = re.compile(r"(?:为什么|为何).{0,12}(?:推荐|排|它|这家)")
_DETAIL = re.compile(r"(?:第[一二三四五六七八九十\d]+家|这家|那家).{0,8}(?:怎么样|详情|信息)")
_REFERENCE = re.compile(r"第([一二三四五六七八九十\d]+)家|最后一家|刚才那家|这家|那家")
_PRONOUN_REFERENCE = re.compile(
    r"(?:不要|排除|不考虑)(?:它|这个|那个)|(?:它|这个|那个)(?:不要了|不考虑)"
)
_ACTION_PRONOUN_REFERENCE = re.compile(r"(?:它|这个|那个)")

_CHINESE_NUMBERS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}

_OBJECTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("facility", "elevator", ("电梯",)),
    ("facility", "breakfast", ("早餐", "含早")),
    ("facility", "parking", ("停车", "停车场")),
    ("quiet", True, ("安静", "隔音好")),
    ("hygiene", True, ("卫生", "干净")),
    ("hotel_type", "apartment", ("公寓", "公寓式酒店")),
    ("hotel_type", "hourly_room", ("钟点房", "小时房", "休息房")),
    ("renovation_recency", "recent", ("新装修", "装修新", "新一点")),
    ("visual_style", "modern", ("现代", "现代简约")),
    ("brand", "atour", ("亚朵",)),
    ("brand", "ji_hotel", ("全季",)),
    ("brand", "hilton", ("希尔顿",)),
)

_SCALAR_FIELDS = (
    "location",
    "check_in",
    "check_out",
    "nights",
    "budget_min",
    "budget_max",
    "guests",
    "room_count",
    "scenario",
    "style_preference",
)


def _source_for(field: str, merge_sources: dict[str, str]) -> IntentSource:
    source = merge_sources.get(field)
    if source == "user_profile":
        return IntentSource.EXPLICIT_USER_PROFILE
    if source == "default":
        return IntentSource.SYSTEM_DEFAULT
    return IntentSource.CURRENT_USER_INPUT


def _value(intent: ParsedIntent | None, field: str) -> Any:
    if not intent:
        return None
    value = getattr(intent, field, None)
    if isinstance(value, TravelScenario):
        return None if value is TravelScenario.UNKNOWN else value.value
    return value


def _rank_from_reference(text: str, result_count: int) -> int | None:
    if "最后一家" in text:
        return result_count or None
    match = re.search(r"第([一二三四五六七八九十\d]+)家", text)
    if not match:
        return 1 if re.search(r"刚才那家|这家|那家", text) and result_count == 1 else None
    token = match.group(1)
    if token.isdigit():
        return int(token)
    return _CHINESE_NUMBERS.get(token)


def _context_strength(text: str, start: int, end: int) -> RequirementStrength:
    prefix = re.split(r"[，,。；;！？!?]", text[max(0, start - 24) : start])[-1]
    suffix = text[end : min(len(text), end + 6)]
    markers: list[tuple[int, RequirementStrength]] = []
    patterns = (
        (r"不要|不住|排除|别推荐|不能是|拒绝", RequirementStrength.EXCLUDED),
        (r"必须|一定要|只要|只住|只选|不能没有|务必", RequirementStrength.REQUIRED),
        (r"最好|尽量|优先|希望|偏向|比较喜欢", RequirementStrength.PREFERRED),
    )
    for pattern, strength in patterns:
        for match in re.finditer(pattern, prefix):
            markers.append((match.start(), strength))
    if re.match(r"不要|不用|排除|不考虑", suffix):
        return RequirementStrength.EXCLUDED
    return max(markers, key=lambda item: item[0])[1] if markers else RequirementStrength.PREFERRED


class IntentV3Parser:
    def __init__(self, config: IntentV3Config | None = None) -> None:
        self.config = config or get_settings().intent_v3

    def parse(
        self,
        raw_text: str,
        *,
        previous: EffectiveIntentV3 | None = None,
        parsed_v2: ParsedIntent | None = None,
        previous_v2: ParsedIntent | None = None,
        merge_sources: dict[str, str] | None = None,
        recent_hotel_uids: list[str] | None = None,
    ) -> IntentParseResult:
        text = raw_text.strip()
        if len(text) > self.config.max_input_chars:
            delta = IntentDelta(
                intent_kind=IntentKind.UNSUPPORTED,
                unsupported_reason="input_too_long",
            )
            return IntentParseResult(delta=delta, effective=apply_delta(previous, delta))

        if _RESET.match(text):
            delta = IntentDelta(intent_kind=IntentKind.RESET_CONTEXT)
            return IntentParseResult(delta=delta, effective=apply_delta(previous, delta))

        kind = self._kind(text, previous)
        operations: list[IntentOperation] = []
        sources = merge_sources or {}
        recent = recent_hotel_uids or []
        referenced_rank = (
            _rank_from_reference(text, len(recent)) if _REFERENCE.search(text) else None
        )
        referenced_uid = (
            recent[referenced_rank - 1]
            if referenced_rank and 0 < referenced_rank <= len(recent)
            else None
        )
        if (
            referenced_uid is None
            and _PRONOUN_REFERENCE.search(text)
            and previous
            and previous.referenced_hotel_uid
        ):
            referenced_uid = previous.referenced_hotel_uid

        action_kinds = {
            IntentKind.HOTEL_DETAIL,
            IntentKind.RECOMMENDATION_EXPLAIN,
            IntentKind.OUTBOUND_REQUEST,
            IntentKind.FEEDBACK,
        }
        has_action_reference = bool(
            _REFERENCE.search(text) or _ACTION_PRONOUN_REFERENCE.search(text)
        )
        if referenced_uid is None and kind in action_kinds:
            if previous and previous.referenced_hotel_uid in recent:
                referenced_uid = previous.referenced_hotel_uid
            elif len(recent) == 1:
                referenced_uid = recent[0]

        needs_clarification = False
        clarify_reason = None
        if (
            _REFERENCE.search(text)
            or _PRONOUN_REFERENCE.search(text)
            or (kind in action_kinds and (has_action_reference or bool(recent)))
        ) and referenced_uid is None:
            needs_clarification = True
            clarify_reason = "ambiguous_reference"
        elif kind in action_kinds and referenced_uid is None:
            needs_clarification = True
            clarify_reason = "missing_hotel_reference"

        if re.search(r"预算(?:不限|不设限)|不限预算|清(?:空|除)预算", text):
            operations.extend(self._unset(field, text) for field in ("budget_min", "budget_max"))

        if referenced_uid and re.search(r"不要|不考虑|排除|别推荐", text):
            operations.append(
                IntentOperation(
                    op=IntentOperationType.ADD,
                    field="excluded_hotel_uid",
                    value=referenced_uid,
                    strength=RequirementStrength.EXCLUDED,
                    confidence=1.0,
                    evidence_span=text[:200],
                )
            )

        explicit_requirement_fields: set[tuple[str, Any]] = set()
        for field, normalized, aliases in _OBJECTS:
            for alias in aliases:
                for match in re.finditer(re.escape(alias), text):
                    if re.search(rf"{re.escape(alias)}(?:不需要了|不用了|取消)", text):
                        operations.append(
                            IntentOperation(
                                op=IntentOperationType.REMOVE,
                                field=field,
                                value=normalized,
                                confidence=1.0,
                                evidence_span=match.group(0),
                            )
                        )
                        continue
                    strength = _context_strength(text, match.start(), match.end())
                    operations.append(
                        IntentOperation(
                            op=IntentOperationType.ADD,
                            field=field,
                            value=normalized,
                            strength=strength,
                            confidence=0.99,
                            evidence_span=text[max(0, match.start() - 8) : match.end() + 6],
                        )
                    )
                    explicit_requirement_fields.add((field, normalized))

        operations.extend(
            self._v2_slot_operations(
                text,
                parsed_v2,
                previous_v2,
                sources,
                explicit_requirement_fields,
            )
        )
        operations = self._dedupe_operations(operations)
        if len(operations) > self.config.max_operations_per_turn:
            needs_clarification = True
            clarify_reason = "too_many_operations"
            operations = operations[: self.config.max_operations_per_turn]

        unsupported_reason = "unsupported_transaction" if kind is IntentKind.UNSUPPORTED else None
        delta = IntentDelta(
            intent_kind=kind,
            operations=operations,
            referenced_hotel_rank=referenced_rank,
            referenced_hotel_uid=referenced_uid,
            needs_clarification=needs_clarification,
            clarify_reason=clarify_reason,
            unsupported_reason=unsupported_reason,
        )
        return IntentParseResult(delta=delta, effective=apply_delta(previous, delta))

    @staticmethod
    def _kind(text: str, previous: EffectiveIntentV3 | None) -> IntentKind:
        if _UNSUPPORTED.search(text):
            return IntentKind.UNSUPPORTED
        if _OUTBOUND.search(text):
            return IntentKind.OUTBOUND_REQUEST
        if _FEEDBACK.search(text):
            return IntentKind.FEEDBACK
        if _EXPLAIN.search(text):
            return IntentKind.RECOMMENDATION_EXPLAIN
        if _DETAIL.search(text):
            return IntentKind.HOTEL_DETAIL
        return IntentKind.REFINE_SEARCH if previous else IntentKind.HOTEL_DISCOVERY

    @staticmethod
    def _unset(field: str, text: str) -> IntentOperation:
        return IntentOperation(
            op=IntentOperationType.UNSET,
            field=field,
            value=None,
            confidence=1.0,
            evidence_span=text[:200],
        )

    @staticmethod
    def _v2_slot_operations(
        text: str,
        current: ParsedIntent | None,
        previous: ParsedIntent | None,
        merge_sources: dict[str, str],
        requirement_fields: set[tuple[str, Any]],
    ) -> list[IntentOperation]:
        if not current:
            return []
        output: list[IntentOperation] = []
        for field in _SCALAR_FIELDS:
            now = _value(current, field)
            before = _value(previous, field)
            if now is None or now == before:
                continue
            if field in {"guests", "room_count"} and not re.search(r"人|间房|房间", text):
                continue
            source = _source_for(field, merge_sources)
            strength = RequirementStrength.PREFERRED
            if (
                field in {"budget_min", "budget_max"}
                and source is IntentSource.CURRENT_USER_INPUT
                and re.search(r"(?:必须|一定要|不能超过|最多).{0,8}\d", text)
            ):
                strength = RequirementStrength.REQUIRED
            operation_type = (
                IntentOperationType.REPLACE
                if before is not None and source is IntentSource.CURRENT_USER_INPUT
                else IntentOperationType.SET
            )
            output.append(
                IntentOperation(
                    op=operation_type,
                    field=field,
                    value=now,
                    strength=strength,
                    confidence=0.98 if current.parse_source == "rule" else 0.9,
                    source=source,
                    evidence_span=text[:200] if source is IntentSource.CURRENT_USER_INPUT else None,
                    explicit=source is IntentSource.CURRENT_USER_INPUT,
                )
            )
        for brand in current.brand_preference:
            if ("brand", brand) not in requirement_fields:
                output.append(
                    IntentOperation(
                        op=IntentOperationType.ADD,
                        field="brand",
                        value=brand,
                        source=_source_for("brand_preference", merge_sources),
                        explicit=_source_for("brand_preference", merge_sources)
                        is IntentSource.CURRENT_USER_INPUT,
                        confidence=0.9,
                    )
                )
        return output

    @staticmethod
    def _dedupe_operations(operations: list[IntentOperation]) -> list[IntentOperation]:
        result: list[IntentOperation] = []
        index: dict[tuple[str, str, str, str], int] = {}
        for item in operations:
            key = (item.field, repr(item.value), item.strength.value, item.op.value)
            if key in index:
                result[index[key]] = item
            else:
                index[key] = len(result)
                result.append(item)
        return result
