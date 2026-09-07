"""外部链接离线健康检查；失败只隐藏链接，不影响酒店质量分。"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urljoin

import httpx

from src.outbound.repository import OutboundLinkRecord, OutboundLinkRepository
from src.security.url_policy import URLPolicy


async def check_record(
    record: OutboundLinkRecord,
    *,
    client: httpx.AsyncClient,
    hide_after_failures: int = 2,
    url_policy: URLPolicy | None = None,
    max_redirects: int = 3,
) -> OutboundLinkRecord:
    ok = False
    policy = url_policy or URLPolicy()
    current_url = record.link.url
    try:
        for redirect_count in range(max_redirects + 1):
            url_decision = policy.evaluate(current_url)
            if not url_decision.allowed or not url_decision.normalized_url:
                break
            response = await client.head(url_decision.normalized_url, follow_redirects=False)
            if response.status_code in {403, 405}:
                response = await client.get(
                    url_decision.normalized_url,
                    follow_redirects=False,
                )
            if 300 <= response.status_code < 400:
                location = response.headers.get("location")
                if not location or redirect_count >= max_redirects:
                    break
                current_url = urljoin(url_decision.normalized_url, location)
                continue
            ok = 200 <= response.status_code < 300
            break
    except (httpx.HTTPError, ValueError):
        ok = False

    failures = 0 if ok else record.consecutive_failures + 1
    status = "active" if ok or failures < hide_after_failures else "inactive"
    return record.model_copy(
        update={
            "consecutive_failures": failures,
            "last_checked_at": datetime.now(),
            "link": record.link.model_copy(
                update={
                    "status": status,
                    "verified_at": datetime.now() if ok else record.link.verified_at,
                }
            ),
        }
    )


async def check_all(repository: OutboundLinkRepository) -> dict[str, int]:
    checked = active = inactive = 0
    async with httpx.AsyncClient(timeout=10) as client:
        for record in repository.records():
            updated = await check_record(record, client=client)
            repository.save(updated)
            checked += 1
            if updated.link.status == "active":
                active += 1
            else:
                inactive += 1
    return {"checked": checked, "active": active, "inactive": inactive}
