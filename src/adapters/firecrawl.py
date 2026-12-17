"""Firecrawl adapter: two-layer status codes and creditsUsed from the response body."""

from __future__ import annotations

from typing import Any

from src.adapters.base import BaseAdapter, to_float, to_int
from src.models import RawFetchResult

ENDPOINT = "https://api.firecrawl.dev/v2/scrape"  # /v1/ was shut down on 2026-12-10
FALLBACK_CREDITS = 1.0  # documented base cost of one /scrape


class FirecrawlAdapter(BaseAdapter):
    """Firecrawl has no render/stealth switch in the request body used here, so
    all profiles send the same request; `profile` is recorded for grouping only."""

    vendor = "firecrawl"

    async def _fetch(self, url: str, profile: str) -> RawFetchResult:
        resp = await self.client.post(
            ENDPOINT,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"url": url, "formats": ["markdown", "html"]},
        )
        try:
            body: dict[str, Any] = resp.json()
            if not isinstance(body, dict):
                body = {}
        except ValueError:
            body = {}

        data = body.get("data") or {}
        meta = data.get("metadata") or {}
        target_status = to_int(meta.get("statusCode"))

        credits = to_float(meta.get("creditsUsed"))
        if credits is None:
            credits = to_float(body.get("creditsUsed"))
        cost_source = "body_meta" if credits is not None else None
        if credits is None and body.get("success") is True:
            credits, cost_source = FALLBACK_CREDITS, "estimated_fallback"

        billing = {"creditsUsed": str(credits)} if credits is not None else {}
        return RawFetchResult(
            vendor=self.vendor,
            profile=profile,
            api_http_status=resp.status_code,
            target_http_status=target_status,
            raw_body=data.get("markdown") or data.get("html") or "",
            billed_credits=credits,
            cost_source=cost_source,  # type: ignore[arg-type]
            raw_billing_headers=billing,
            error=None,
        )
