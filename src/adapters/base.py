"""BaseAdapter: shared httpx client, timing and error capture."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Optional

import httpx

from src.models import RawFetchResult

DEFAULT_TIMEOUT = 60.0


def to_float(value: object) -> Optional[float]:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def to_int(value: object) -> Optional[int]:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


class BaseAdapter(ABC):
    vendor: str = ""

    def __init__(
        self,
        api_key: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.timeout = timeout
        self._transport = transport
        self._client = client
        self._owns_client = client is None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            # trust_env=True (httpx default) honours HTTP_PROXY / HTTPS_PROXY.
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                http2=True,
                trust_env=True,
                follow_redirects=True,
                transport=self._transport,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "BaseAdapter":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def fetch(self, url: str, profile: str) -> RawFetchResult:
        """Fetch `url` via the vendor API; never raises for network-level failures."""
        start = time.perf_counter()
        try:
            result = await self._fetch(url, profile)
        except (httpx.HTTPError, ValueError) as exc:
            result = RawFetchResult(
                vendor=self.vendor, profile=profile, error=f"{type(exc).__name__}: {exc}"
            )
        result.latency_ms = (time.perf_counter() - start) * 1000
        return result

    @abstractmethod
    async def _fetch(self, url: str, profile: str) -> RawFetchResult: ...
