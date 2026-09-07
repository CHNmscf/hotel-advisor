import httpx
import pytest

from src.core.settings import SecurityConfig
from src.core.types import OutboundLink, Platform
from src.outbound.link_checker import check_record
from src.outbound.repository import OutboundLinkRecord, OutboundLinkRepository
from src.security.url_policy import URLPolicy


def test_outbound_link_rejects_non_http_and_private_hosts():
    with pytest.raises(ValueError):
        OutboundLink(platform=Platform.OTHER, url="javascript:alert(1)")
    with pytest.raises(ValueError):
        OutboundLink(platform=Platform.OTHER, url="http://127.0.0.1/internal")


@pytest.mark.asyncio
async def test_two_consecutive_failures_hide_link_without_touching_quality():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    record = OutboundLinkRecord(
        hotel_uid="h1",
        link=OutboundLink(platform=Platform.CTRIP, url="https://example.com/hotel/1"),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await check_record(record, client=client)
        second = await check_record(first, client=client)
    assert first.link.status == "active"
    assert second.link.status == "inactive"
    assert second.consecutive_failures == 2


@pytest.mark.asyncio
async def test_redirect_to_private_network_is_never_probed_or_marked_healthy():
    requested = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://127.0.0.1/internal"})

    record = OutboundLinkRecord(
        hotel_uid="h1",
        link=OutboundLink(platform=Platform.CTRIP, url="https://example.com/hotel/1"),
    )
    policy = URLPolicy(SecurityConfig(allowed_outbound_domains=["example.com"]))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        updated = await check_record(
            record,
            client=client,
            hide_after_failures=1,
            url_policy=policy,
        )

    assert requested == ["https://example.com/hotel/1"]
    assert updated.link.status == "inactive"


def test_identical_outbound_record_is_idempotent(tmp_path):
    path = tmp_path / "links.jsonl"
    repository = OutboundLinkRepository(path)
    record = OutboundLinkRecord(
        hotel_uid="h1",
        link=OutboundLink(platform=Platform.CTRIP, url="https://example.com/hotel/1"),
    )
    repository.save(record)
    repository.save(record)

    assert len(path.read_text(encoding="utf-8").splitlines()) == 1
