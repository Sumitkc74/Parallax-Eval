"""Validation for user-supplied OpenAI-compatible endpoint URLs.

Custom endpoints are a legitimate local-model feature (for example Ollama),
but an unrestricted URL turns the API into a server-side request forgery
primitive.  Metadata endpoints are always blocked.  In production, private
and loopback destinations are blocked unless the exact host is allowlisted.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Iterable, Optional
from urllib.parse import urlparse

from app.core.config import settings

_METADATA_HOSTS = {
    "metadata.google.internal",
    "metadata.goog",
}
_METADATA_IPS = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("100.100.100.200"),
    ipaddress.ip_address("fd00:ec2::254"),
}
_PRODUCTION_ENVIRONMENTS = {"production", "prod", "staging"}


def _is_production(environment: Optional[str] = None) -> bool:
    return (environment or settings.ENVIRONMENT).strip().lower() in _PRODUCTION_ENVIRONMENTS


def _parse_ip(host: str):
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def _resolved_ips(host: str):
    """Resolve a hostname for SSRF checks.

    A DNS failure is not treated as proof of safety in production; callers
    reject the URL there.  In development, a not-yet-running local service may
    legitimately use a name that only resolves inside a container network.
    """

    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return None
    ips = set()
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            ip = _parse_ip(str(sockaddr[0]))
            if ip is not None:
                ips.add(ip)
    return ips


def validate_custom_base_url(
    url: Optional[str],
    *,
    environment: Optional[str] = None,
    allowed_hosts: Optional[Iterable[str]] = None,
) -> Optional[str]:
    """Return a normalized custom endpoint URL or raise ``ValueError``."""

    if url is None:
        return None
    candidate = url.strip()
    if not candidate:
        return None
    if len(candidate) > 2048:
        raise ValueError("custom_base_url is too long")

    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("custom_base_url must use http or https")
    if not parsed.hostname:
        raise ValueError("custom_base_url must include a hostname")
    if parsed.username or parsed.password:
        raise ValueError("custom_base_url must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("custom_base_url must not contain a query string or fragment")
    try:
        # Accessing .port validates malformed/out-of-range ports.
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("custom_base_url contains an invalid port") from exc

    host = parsed.hostname.rstrip(".").lower()
    allowlist = {
        item.strip().rstrip(".").lower()
        for item in (allowed_hosts if allowed_hosts is not None else settings.CUSTOM_LLM_ALLOWED_HOSTS)
        if item and item.strip()
    }
    host_allowlisted = host in allowlist

    if host in _METADATA_HOSTS:
        raise ValueError("custom_base_url points to a cloud metadata service")

    literal_ip = _parse_ip(host)
    ips = {literal_ip} if literal_ip is not None else _resolved_ips(host)
    if ips and ips & _METADATA_IPS:
        raise ValueError("custom_base_url points to a cloud metadata service")

    if _is_production(environment):
        if parsed.scheme != "https" and not host_allowlisted:
            raise ValueError("custom_base_url must use https in production")
        if ips is None and not host_allowlisted:
            raise ValueError("custom_base_url hostname could not be resolved")
        if ips and not host_allowlisted:
            for ip in ips:
                # Unwrap IPv4-mapped/6to4/Teredo forms so an embedded
                # private IPv4 cannot hide inside an IPv6 literal.
                candidates = [ip]
                for attr in ("ipv4_mapped", "sixtofour", "teredo"):
                    embedded = getattr(ip, attr, None)
                    if embedded is not None:
                        # teredo returns (server, client)
                        if isinstance(embedded, tuple):
                            candidates.extend(embedded)
                        else:
                            candidates.append(embedded)
                # is_global is the authoritative check: it also covers
                # CGNAT shared address space 100.64.0.0/10, which
                # ipaddress does NOT flag as is_private.
                if any(not candidate.is_global for candidate in candidates):
                    raise ValueError(
                        "custom_base_url resolves to a non-public address; "
                        "allowlist the exact host to use a private endpoint"
                    )
        if host in {"localhost", "host.docker.internal"} and not host_allowlisted:
            raise ValueError("custom_base_url points to a local service")

    return candidate.rstrip("/")
