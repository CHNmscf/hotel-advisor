"""Central URL/SSRF policy with injectable DNS resolution for deterministic tests."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit, urlunsplit

from src.core.settings import SecurityConfig, get_settings
from src.security.models import URLDecision

Resolver = Callable[[str], Iterable[str]]


def _obfuscated_ipv4(host: str) -> ipaddress.IPv4Address | None:
    try:
        if host.lower().startswith("0x"):
            return ipaddress.IPv4Address(int(host, 16))
        if host.isdigit():
            return ipaddress.IPv4Address(int(host, 10))
        parts = host.split(".")
        if len(parts) == 4 and all(parts):
            numbers = []
            for part in parts:
                base = (
                    16
                    if part.lower().startswith("0x")
                    else 8
                    if len(part) > 1 and part.startswith("0")
                    else 10
                )
                numbers.append(int(part, base))
            if all(0 <= item <= 255 for item in numbers):
                return ipaddress.IPv4Address(bytes(numbers))
    except (ValueError, OverflowError):
        return None
    return None


def _unsafe_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not address.is_global


class URLPolicy:
    def __init__(self, config: SecurityConfig | None = None) -> None:
        self.config = config or get_settings().security

    def evaluate(
        self,
        url: str,
        *,
        resolve_dns: bool = False,
        resolver: Resolver | None = None,
        allowed_domains: list[str] | None = None,
    ) -> URLDecision:
        if not isinstance(url, str) or not url or len(url) > 2048:
            return URLDecision(allowed=False, reason_code="invalid_or_oversized_url")
        try:
            parsed = urlsplit(url.strip())
            port = parsed.port
        except ValueError:
            return URLDecision(allowed=False, reason_code="invalid_url")
        schemes = {"https"} | ({"http"} if self.config.allow_http_urls else set())
        if parsed.scheme.lower() not in schemes:
            return URLDecision(allowed=False, reason_code="scheme_not_allowed")
        if not parsed.hostname:
            return URLDecision(allowed=False, reason_code="missing_hostname")
        if parsed.username or parsed.password:
            return URLDecision(allowed=False, reason_code="userinfo_not_allowed")
        host = parsed.hostname.rstrip(".").lower()
        if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
            return URLDecision(allowed=False, reason_code="local_hostname", hostname=host)

        domains = (
            allowed_domains if allowed_domains is not None else self.config.allowed_outbound_domains
        )
        if domains and not any(host == domain or host.endswith(f".{domain}") for domain in domains):
            return URLDecision(allowed=False, reason_code="domain_not_allowed", hostname=host)

        address = None
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = _obfuscated_ipv4(host)
        if address and self.config.block_private_network_urls and _unsafe_address(address):
            return URLDecision(allowed=False, reason_code="non_public_ip", hostname=host)

        if resolve_dns:
            try:
                addresses = list((resolver or self._resolve)(host))
            except (OSError, ValueError):
                return URLDecision(
                    allowed=False, reason_code="dns_resolution_failed", hostname=host
                )
            if not addresses:
                return URLDecision(allowed=False, reason_code="dns_resolution_empty", hostname=host)
            for item in addresses:
                try:
                    resolved = ipaddress.ip_address(item)
                except ValueError:
                    return URLDecision(
                        allowed=False, reason_code="dns_invalid_address", hostname=host
                    )
                if self.config.block_private_network_urls and _unsafe_address(resolved):
                    return URLDecision(
                        allowed=False, reason_code="dns_non_public_ip", hostname=host
                    )

        normalized_host = f"[{host}]" if ":" in host else host
        netloc = normalized_host if port is None else f"{normalized_host}:{port}"
        normalized = urlunsplit(
            (parsed.scheme.lower(), netloc, parsed.path or "/", parsed.query, "")
        )
        return URLDecision(allowed=True, normalized_url=normalized, hostname=host)

    @staticmethod
    def _resolve(host: str) -> Iterable[str]:
        return {item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
