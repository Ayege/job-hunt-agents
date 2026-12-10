"""One HTTP client policy for every source and the link checker: identifying User-Agent, timeouts,
retries with exponential backoff and jitter on transient failures (429/5xx/connection errors),
and a polite minimum interval per host so no site gets hammered."""
from __future__ import annotations

import logging
import random
import threading
import time
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "job-hunt-agents/1.0 (+personal job search; respects robots and rate limits)"
RETRY_STATUS = {429, 500, 502, 503, 504}
# robots.txt crawl delays we honour, per host (seconds between requests).
HOST_MIN_INTERVAL = {"www.jobbank.gc.ca": 5.0}


class _HostThrottle:
    def __init__(self, min_interval: float, overrides: dict[str, float] | None = None):
        self.min_interval = min_interval
        self.overrides = overrides if overrides is not None else HOST_MIN_INTERVAL
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str) -> None:
        interval = self.overrides.get(host, self.min_interval)
        with self._lock:
            now = time.monotonic()
            delay = self._last.get(host, 0.0) + interval - now
            self._last[host] = max(now, self._last.get(host, 0.0) + interval)
        if delay > 0:
            time.sleep(delay)


class RetryTransport(httpx.BaseTransport):
    """Wraps a transport with retries/backoff and a per-host throttle."""

    def __init__(self, inner: httpx.BaseTransport | None = None, retries: int = 3, backoff: float = 0.5,
                 min_interval: float = 0.2, sleep=time.sleep, host_intervals: dict[str, float] | None = None):
        self.inner = inner or httpx.HTTPTransport()
        self.retries, self.backoff, self.sleep = retries, backoff, sleep
        self.throttle = _HostThrottle(min_interval, host_intervals)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        attempt = 0
        while True:
            self.throttle.wait(urlparse(str(request.url)).netloc)
            try:
                response = self.inner.handle_request(request)
                if response.status_code not in RETRY_STATUS or attempt >= self.retries:
                    return response
                retry_after = response.headers.get("retry-after", "")
                response.close()
                wait = float(retry_after) if retry_after.isdigit() else self.backoff * 2 ** attempt
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError):
                if attempt >= self.retries:
                    raise
                wait = self.backoff * 2 ** attempt
            attempt += 1
            wait = min(wait, 30.0) * (0.5 + random.random())  # noqa: S311  # nosec B311 - jitter, not security
            log.info("retry %d for %s in %.1fs", attempt, request.url.host, wait)
            self.sleep(wait)

    def close(self) -> None:
        self.inner.close()


def client(timeout: float = 30.0, retries: int = 3, **kwargs) -> httpx.Client:
    """The project's standard HTTP client."""
    headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
    return httpx.Client(timeout=timeout, headers=headers, follow_redirects=True,
                        transport=RetryTransport(retries=retries), **kwargs)
