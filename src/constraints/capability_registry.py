"""Registry preventing unsupported capabilities from masquerading as facts."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    name: str
    supported: bool
    partial: bool = False


CAPABILITIES = {
    "hotel_type": Capability("hotel_type", True),
    "location": Capability("location", True, partial=True),
    "facility": Capability("facility", True, partial=True),
    "quiet": Capability("quiet", True, partial=True),
    "hygiene": Capability("hygiene", True, partial=True),
    "visual_style": Capability("visual_style", True, partial=True),
    "renovation_recency": Capability("renovation_recency", True, partial=True),
    "brand": Capability("brand", True),
    "star": Capability("star", True),
    "hotel_uid": Capability("hotel_uid", True),
    "live_price": Capability("live_price", False),
    "availability": Capability("availability", False),
    "booking": Capability("booking", False),
}


def supports(capability: str) -> bool:
    item = CAPABILITIES.get(capability)
    return bool(item and item.supported)
