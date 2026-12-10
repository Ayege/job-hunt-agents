"""Outbound URL policy for every fetch whose URL comes from untrusted input (job feeds, a model's
fetch_url call): http(s) only, and only to public internet addresses.

The policy is enforced as httpx event hooks, so it holds on every hop:
  * request hook   runs before each request, redirects included: the scheme must be http(s) and
                   every address the host resolves to must be public (no loopback, private LAN,
                   link-local / cloud metadata, carrier-grade NAT, reserved or multicast ranges)
  * response hook  checks the address the socket actually connected to, so a DNS answer that
                   changes between the check and the connection (DNS rebinding) is still refused

A host that doesn't resolve is left to fail at connect time as an ordinary network error, so a
DNS hiccup is never mistaken for a policy violation.
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.request

import httpx

ALLOWED_SCHEMES = ("http", "https")


class BlockedURL(httpx.RequestError):
    """A URL outside the outbound policy. Subclasses httpx's error so existing handlers catch it."""


def is_public_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])     # drop an IPv6 zone id
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped                                     # ::ffff:127.0.0.1 is loopback
    return ip.is_global and not ip.is_multicast


def _resolved(host: str) -> list[str] | None:
    """Every address the host resolves to; None when it doesn't resolve at all."""
    try:
        return [str(info[4][0]) for info in socket.getaddrinfo(host, None)]
    except (OSError, UnicodeError):
        return None


def check_url(url: str | httpx.URL, request: httpx.Request | None = None) -> None:
    """Raise BlockedURL unless the URL is http(s) to a host whose addresses are all public."""
    u = url if isinstance(url, httpx.URL) else httpx.URL(str(url))
    if u.scheme not in ALLOWED_SCHEMES or not u.host:
        raise BlockedURL(f"only public http(s) URLs are allowed, not {u.scheme or 'a relative'} URL", request=request)
    addresses = _resolved(u.host)
    if addresses is not None and not all(is_public_ip(a) for a in addresses):
        raise BlockedURL(f"{u.host} resolves to a non-public address", request=request)


def _via_env_proxy(url: httpx.URL) -> bool:
    """httpx sends the request through an HTTP(S)_PROXY from the environment, so the connected
    peer is the proxy, not the target."""
    proxies = urllib.request.getproxies_environment()
    # proxy_bypass() honours NO_PROXY from the environment whenever environment proxies are set.
    return bool(proxies.get(url.scheme) or proxies.get("all")) and not urllib.request.proxy_bypass(url.host)


def _check_request(request: httpx.Request) -> None:
    check_url(request.url, request)


def _check_peer(response: httpx.Response) -> None:
    stream = response.extensions.get("network_stream")
    peer = stream.get_extra_info("server_addr") if stream is not None else None
    if peer and not _via_env_proxy(response.request.url) and not is_public_ip(str(peer[0])):
        response.close()
        raise BlockedURL(f"{response.request.url.host} connected to a non-public address", request=response.request)


def event_hooks() -> dict[str, list]:
    """httpx Client(event_hooks=...) that enforce the policy on every request and redirect."""
    return {"request": [_check_request], "response": [_check_peer]}
