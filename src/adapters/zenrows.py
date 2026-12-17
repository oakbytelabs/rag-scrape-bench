"""ZenRows adapter: real cost from response headers.

`X-Request-Credits` (credits) is preferred. Otherwise `X-Request-Cost` is USD-priced
(0.001 USD == 1 credit), so it is converted with * 1000. Raw header values are kept.
"""

from __future__ import annotations

from src.adapters.base import BaseAdapter, to_float
from src.models import RawFetchResult

ENDPOINT = "https://api.zenrows.com/v1/"
BILLING_HEADERS = ("X-Request-Credits", "X-Request-Cost", "X-Request-Id", "Zr-Final-Url")
USD_COST_TO_CREDITS = 1000.0


class ZenRowsAdapter(BaseAdapter):
    vendor = "zenrows"

    def build_params(self, url: str, profile: str) -> dict[str, str]:
        params = {"apikey": self.api_key, "url": url}
        if profile in ("js_render", "stealth_js"):
            params["js_render"] = "true"
        if profile == "stealth_js":
            params["premium_proxy"] = "true"
        return params

    async def _fetch(self, url: str, profile: str) -> RawFetchResult:
        resp = await self.client.get(ENDPOINT, params=self.build_params(url, profile))
        credits = to_float(resp.headers.get("X-Request-Credits"))
        if credits is None:
            usd_cost = to_float(resp.headers.get("X-Request-Cost"))
            credits = usd_cost * USD_COST_TO_CREDITS if usd_cost is not None else None
        return RawFetchResult(
            vendor=self.vendor,
            profile=profile,
            api_http_status=resp.status_code,
            # ZenRows mirrors the target's status on its own response.
            target_http_status=resp.status_code,
            raw_body=resp.text,
            billed_credits=credits,
            cost_source="header" if credits is not None else None,
            raw_billing_headers={
                h: resp.headers[h] for h in BILLING_HEADERS if h in resp.headers
            },
        )
