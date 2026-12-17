"""Apify adapter (v2 API; auth via `Authorization: Bearer <APIFY_TOKEN>`, which Apify supports
alongside `?token=`; the header form keeps the token out of URLs and logs): start an Actor run, poll it, read real `usageTotalUsd` from the Run object."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from src.adapters.base import BaseAdapter, to_float, to_int
from src.models import RawFetchResult

API = "https://api.apify.com/v2"
ACTOR = "apify~website-content-crawler"
TERMINAL = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}


class ApifyAdapter(BaseAdapter):
    vendor = "apify"

    def __init__(
        self,
        api_key: str,
        *,
        poll_interval: float = 2.0,
        run_timeout: float = 300.0,
        **kwargs: Any,
    ) -> None:
        super().__init__(api_key, **kwargs)
        self.poll_interval = poll_interval
        self.run_timeout = run_timeout

    @property
    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    def _http_failure(self, resp: httpx.Response, profile: str, stage: str) -> RawFetchResult:
        """API-level error; keep the first 200 chars of the body (e.g. 401 reason) for debugging."""
        return RawFetchResult(
            vendor=self.vendor,
            profile=profile,
            api_http_status=resp.status_code,
            error=f"apify {stage} failed: HTTP {resp.status_code}: {resp.text[:200]}",
        )

    def build_input(self, url: str, profile: str) -> dict[str, Any]:
        crawler = "cheerio" if profile == "basic" else "playwright:firefox"
        inp: dict[str, Any] = {
            "startUrls": [{"url": url}],
            "maxCrawlPages": 1,
            "maxCrawlDepth": 0,
            "crawlerType": crawler,
        }
        if profile == "stealth_js":
            inp["proxyConfiguration"] = {
                "useApifyProxy": True,
                "apifyProxyGroups": ["RESIDENTIAL"],
            }
        return inp

    async def _fetch(self, url: str, profile: str) -> RawFetchResult:
        start_resp = await self.client.post(
            f"{API}/acts/{ACTOR}/runs", headers=self._auth, json=self.build_input(url, profile)
        )
        if start_resp.status_code >= 400:
            return self._http_failure(start_resp, profile, "run start")
        run = start_resp.json()["data"]
        run_id = run["id"]

        deadline = time.monotonic() + self.run_timeout
        poll_status = start_resp.status_code
        while run.get("status") not in TERMINAL:
            if time.monotonic() > deadline:
                return RawFetchResult(
                    vendor=self.vendor, profile=profile, api_http_status=poll_status,
                    error=f"TimeoutError: run {run_id} still {run.get('status')} after {self.run_timeout}s",
                )
            await asyncio.sleep(self.poll_interval)
            poll = await self.client.get(f"{API}/actor-runs/{run_id}", headers=self._auth)
            poll_status = poll.status_code
            if poll.status_code >= 400:
                return self._http_failure(poll, profile, "run poll")
            run = poll.json()["data"]

        usd = to_float(run.get("usageTotalUsd"))
        compute_units = (run.get("stats") or {}).get("computeUnits")
        billing = {
            "run_id": str(run_id),
            "status": str(run.get("status")),
            "usageTotalUsd": str(run.get("usageTotalUsd")),
            "computeUnits": str(compute_units),
        }
        base = dict(
            vendor=self.vendor,
            profile=profile,
            api_http_status=poll_status,
            billed_usd_direct=usd,
            cost_source="body_meta" if usd is not None else None,
            raw_billing_headers=billing,
        )
        if run.get("status") != "SUCCEEDED":
            return RawFetchResult(**base, error=f"actor run {run.get('status')}")  # type: ignore[arg-type]

        items_resp = await self.client.get(
            f"{API}/datasets/{run['defaultDatasetId']}/items",
            headers=self._auth,
            params={"limit": 1, "format": "json"},
        )
        if items_resp.status_code >= 400:
            failure = self._http_failure(items_resp, profile, "dataset fetch")
            return RawFetchResult(**{**base, **failure.model_dump(exclude_none=True, include={"error", "api_http_status"})})  # type: ignore[arg-type]
        items = items_resp.json()
        if not items:
            return RawFetchResult(**base, error="run succeeded but dataset is empty")  # type: ignore[arg-type]
        item = items[0]
        return RawFetchResult(
            **base,  # type: ignore[arg-type]
            target_http_status=to_int((item.get("crawl") or {}).get("httpStatusCode")) or 200,
            raw_body=item.get("markdown") or item.get("text") or item.get("html") or "",
        )
