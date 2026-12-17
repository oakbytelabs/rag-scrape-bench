"""ScraperAPI adapter: real cost from the `sa-credit-cost` response header."""

from __future__ import annotations

from src.adapters.base import BaseAdapter, to_float, to_int
from src.models import RawFetchResult

ENDPOINT = "https://api.scraperapi.com/"
BILLING_HEADERS = ("sa-credit-cost", "sa-statuscode")


class ScraperAPIAdapter(BaseAdapter):
    vendor = "scraperapi"

    def build_params(self, url: str, profile: str) -> dict[str, str]:
        params = {"api_key": self.api_key, "url": url}
        if profile in ("js_render", "stealth_js"):
            params["render"] = "true"
        if profile == "stealth_js":
            params["premium"] = "true"
        return params

    async def _fetch(self, url: str, profile: str) -> RawFetchResult:
        resp = await self.client.get(ENDPOINT, params=self.build_params(url, profile))
        cost = to_float(resp.headers.get("sa-credit-cost"))
        target_status = to_int(resp.headers.get("sa-statuscode"))
        return RawFetchResult(
            vendor=self.vendor,
            profile=profile,
            api_http_status=resp.status_code,
            target_http_status=target_status if target_status is not None else resp.status_code,
            raw_body=resp.text,
            billed_credits=cost,
            cost_source="header" if cost is not None else None,
            raw_billing_headers={
                h: resp.headers[h] for h in BILLING_HEADERS if h in resp.headers
            },
        )
