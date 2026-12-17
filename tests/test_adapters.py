import httpx
import pytest
import respx

from src.adapters.apify import ApifyAdapter
from src.adapters.firecrawl import FirecrawlAdapter
from src.adapters.scraperapi import ScraperAPIAdapter
from src.adapters.zenrows import ZenRowsAdapter

URL = "https://example.com/page"


@respx.mock
async def test_scraperapi_reads_sa_credit_cost_and_target_status():
    route = respx.get("https://api.scraperapi.com/").mock(
        return_value=httpx.Response(
            200, text="<html>ok</html>", headers={"sa-credit-cost": "25", "sa-statuscode": "403"}
        )
    )
    async with ScraperAPIAdapter("k") as a:
        r = await a.fetch(URL, "stealth_js")
    q = route.calls.last.request.url.params
    assert q["render"] == "true" and q["premium"] == "true" and q["api_key"] == "k"
    assert r.billed_credits == 25.0 and r.cost_source == "header"
    assert r.api_http_status == 200 and r.target_http_status == 403
    assert r.raw_billing_headers["sa-credit-cost"] == "25"


@respx.mock
async def test_scraperapi_basic_params_and_status_fallback():
    route = respx.get("https://api.scraperapi.com/").mock(return_value=httpx.Response(200, text="x"))
    async with ScraperAPIAdapter("k") as a:
        r = await a.fetch(URL, "basic")
    assert "render" not in route.calls.last.request.url.params
    assert r.billed_credits is None and r.cost_source is None
    assert r.target_http_status == 200


@respx.mock
async def test_zenrows_converts_usd_x_request_cost_to_credits():
    route = respx.get("https://api.zenrows.com/v1/").mock(
        return_value=httpx.Response(
            200, text="ok",
            headers={"X-Request-Cost": "0.025", "X-Request-Id": "abc", "Zr-Final-Url": URL},
        )
    )
    async with ZenRowsAdapter("k") as a:
        r = await a.fetch(URL, "stealth_js")
    q = route.calls.last.request.url.params
    assert q["js_render"] == "true" and q["premium_proxy"] == "true" and q["apikey"] == "k"
    assert r.billed_credits == pytest.approx(25.0) and r.cost_source == "header"
    assert r.raw_billing_headers == {"X-Request-Cost": "0.025", "X-Request-Id": "abc", "Zr-Final-Url": URL}


@respx.mock
async def test_zenrows_prefers_x_request_credits_header():
    respx.get("https://api.zenrows.com/v1/").mock(
        return_value=httpx.Response(200, text="ok", headers={"X-Request-Credits": "10", "X-Request-Cost": "0.025"})
    )
    async with ZenRowsAdapter("k") as a:
        r = await a.fetch(URL, "basic")
    assert r.billed_credits == 10.0
    assert r.raw_billing_headers["X-Request-Cost"] == "0.025"


@respx.mock
async def test_firecrawl_separates_outer_200_from_inner_403_and_records_cost():
    respx.post("https://api.firecrawl.dev/v2/scrape").mock(
        return_value=httpx.Response(
            200,
            json={"success": True, "data": {"markdown": "blocked", "metadata": {"statusCode": 403, "creditsUsed": 5}}},
        )
    )
    async with FirecrawlAdapter("k") as a:
        r = await a.fetch(URL, "basic")
    assert r.api_http_status == 200 and r.target_http_status == 403
    assert r.billed_credits == 5.0 and r.cost_source == "body_meta"


@respx.mock
async def test_firecrawl_fallback_credit_when_missing():
    respx.post("https://api.firecrawl.dev/v2/scrape").mock(
        return_value=httpx.Response(
            200, json={"success": True, "data": {"markdown": "hi", "metadata": {"statusCode": 200}}}
        )
    )
    async with FirecrawlAdapter("k") as a:
        r = await a.fetch(URL, "basic")
    assert r.billed_credits == 1.0 and r.cost_source == "estimated_fallback"


@respx.mock
async def test_apify_reads_usage_total_usd_and_compute_units():
    respx.post("https://api.apify.com/v2/acts/apify~website-content-crawler/runs").mock(
        return_value=httpx.Response(201, json={"data": {"id": "r1", "status": "READY", "defaultDatasetId": "d1"}})
    )
    respx.get("https://api.apify.com/v2/actor-runs/r1").mock(
        side_effect=[
            httpx.Response(200, json={"data": {"id": "r1", "status": "RUNNING", "defaultDatasetId": "d1"}}),
            httpx.Response(200, json={"data": {
                "id": "r1", "status": "SUCCEEDED", "defaultDatasetId": "d1",
                "usageTotalUsd": 0.0123, "stats": {"computeUnits": 0.041},
            }}),
        ]
    )
    respx.get("https://api.apify.com/v2/datasets/d1/items").mock(
        return_value=httpx.Response(200, json=[{"markdown": "# hi", "crawl": {"httpStatusCode": 200}}])
    )
    async with ApifyAdapter("tok", poll_interval=0) as a:
        r = await a.fetch(URL, "js_render")
    assert r.billed_usd_direct == pytest.approx(0.0123)
    assert r.cost_source == "body_meta"
    assert r.raw_billing_headers["computeUnits"] == "0.041"
    assert r.target_http_status == 200 and r.raw_body == "# hi"


@respx.mock
async def test_network_error_is_captured_not_raised():
    respx.get("https://api.zenrows.com/v1/").mock(side_effect=httpx.ConnectTimeout("boom"))
    async with ZenRowsAdapter("k") as a:
        r = await a.fetch(URL, "basic")
    assert r.error and "ConnectTimeout" in r.error
    assert r.latency_ms >= 0


@respx.mock
async def test_apify_401_puts_body_prefix_in_error():
    respx.post("https://api.apify.com/v2/acts/apify~website-content-crawler/runs").mock(
        return_value=httpx.Response(401, text='{"error":{"type":"token-not-provided"}}' + "x" * 300)
    )
    async with ApifyAdapter("bad", poll_interval=0) as a:
        r = await a.fetch(URL, "basic")
    assert r.api_http_status == 401 and r.target_http_status is None
    assert "token-not-provided" in r.error and len(r.error) < 300


@respx.mock
async def test_apify_sends_bearer_token():
    route = respx.post("https://api.apify.com/v2/acts/apify~website-content-crawler/runs").mock(
        return_value=httpx.Response(401, text="no")
    )
    async with ApifyAdapter("tok123", poll_interval=0) as a:
        await a.fetch(URL, "basic")
    assert route.calls.last.request.headers["Authorization"] == "Bearer tok123"
