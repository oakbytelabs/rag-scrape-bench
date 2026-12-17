"""Zero-cost mock transports that imitate each vendor's wire format and billing signals.

The *real* adapters run unchanged on top of these `httpx.MockTransport`s, so
`--mock` exercises parsing, validation, metrics and export end-to-end.
Outcomes are deterministic per (vendor, url, profile). Numbers are synthetic and
must never be published as benchmark results.
"""

from __future__ import annotations

import hashlib
import json
from typing import Callable

import httpx

from src.models import Target

CF_BODY = (
    "<html><head><title>Just a moment...</title></head><body>"
    '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>'
    "<h1>Checking your browser before accessing the site.</h1></body></html>"
)
AKAMAI_BODY = "<html><body><h1>Access Denied</h1><p>Reference #18.4f2b1c02.1700000000.1a2b3c</p></body></html>"
SPA_BODY = (
    '<html><head><script src="/static/app.js"></script></head><body>'
    '<div id="root"></div><noscript>You need to enable JavaScript to run this app.</noscript>'
    "</body></html>"
)

# credits (or USD for apify) charged per request, by profile
COSTS: dict[str, dict[str, float]] = {
    "scraperapi": {"basic": 1, "js_render": 10, "stealth_js": 25},
    "zenrows": {"basic": 1, "js_render": 5, "stealth_js": 25},
    "firecrawl": {"basic": 1, "js_render": 1, "stealth_js": 1},
    "apify": {"basic": 0.0004, "js_render": 0.002, "stealth_js": 0.006},
}


def _roll(vendor: str, url: str, profile: str) -> float:
    digest = hashlib.sha256(f"{vendor}|{url}|{profile}".encode()).digest()
    return int.from_bytes(digest[:4], "big") / 2**32


def _valid_body(target: Target | None) -> str:
    keyword = target.must_contain_any[0] if target and target.must_contain_any else "Example"
    need = (target.min_text_chars if target else 200) * 2 + 400
    para = f"<p>{keyword}. This paragraph is deterministic mock content for the benchmark.</p>"
    return "<html><body><main><h1>Mock page</h1>" + para * (need // len(para) + 1) + "</main></body></html>"


def scenario(vendor: str, target: Target | None, url: str, profile: str) -> tuple[int, str]:
    """Return (target_status, body) for this vendor/target/profile."""
    tier = target.tier if target else "tier_1_static"
    u = _roll(vendor, url, profile)
    ok = (200, _valid_body(target))
    if tier == "tier_2_js_spa":
        return (200, SPA_BODY) if profile == "basic" else ok
    if tier == "tier_3_cloudflare":
        if profile == "basic":
            return (403, CF_BODY)
        if profile == "js_render":
            return ok if u < 0.35 else (200, CF_BODY)
        return ok if u < 0.8 else (200, CF_BODY)
    if tier == "tier_4_ecommerce":
        threshold = {"basic": 0.3, "js_render": 0.6, "stealth_js": 0.9}[profile]
        if u < threshold:
            return ok
        return (200, AKAMAI_BODY) if u < threshold + 0.07 else (404, "<html><body>Not Found</body></html>")
    return ok


def _cost(vendor: str, profile: str, url: str) -> float:
    base = COSTS[vendor][profile]
    if vendor == "apify":  # small deterministic jitter to look like real metering
        return round(base * (0.9 + 0.2 * _roll("apify-jitter", url, profile)), 6)
    return base


def build_mock_transport(vendor: str, targets: list[Target]) -> httpx.MockTransport:
    by_url = {t.url: t for t in targets}

    def scraperapi(req: httpx.Request) -> httpx.Response:
        p = req.url.params
        url = p["url"]
        profile = "stealth_js" if p.get("premium") == "true" else "js_render" if p.get("render") == "true" else "basic"
        status, body = scenario(vendor, by_url.get(url), url, profile)
        return httpx.Response(
            status,
            text=body,
            headers={"sa-credit-cost": str(_cost(vendor, profile, url)), "sa-statuscode": str(status)},
        )

    def zenrows(req: httpx.Request) -> httpx.Response:
        p = req.url.params
        url = p["url"]
        profile = "stealth_js" if p.get("premium_proxy") == "true" else "js_render" if p.get("js_render") == "true" else "basic"
        status, body = scenario(vendor, by_url.get(url), url, profile)
        return httpx.Response(
            status,
            text=body,
            headers={
                # real ZenRows reports USD here (0.001 USD == 1 credit)
                "X-Request-Cost": str(_cost(vendor, profile, url) / 1000),
                "X-Request-Id": "mock-" + hashlib.md5(url.encode()).hexdigest()[:8],
                "Zr-Final-Url": url,
            },
        )

    def firecrawl(req: httpx.Request) -> httpx.Response:
        url = json.loads(req.content)["url"]
        status, body = scenario(vendor, by_url.get(url), url, "basic")
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "markdown": body,
                    "html": body,
                    "metadata": {"statusCode": status, "creditsUsed": _cost(vendor, "basic", url)},
                },
            },
        )

    runs: dict[str, dict] = {}

    def apify(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if req.method == "POST" and path.endswith("/runs"):
            inp = json.loads(req.content)
            url = inp["startUrls"][0]["url"]
            if inp["crawlerType"] == "cheerio":
                profile = "basic"
            else:
                profile = "stealth_js" if inp.get("proxyConfiguration") else "js_render"
            rid = f"run{len(runs):04d}"
            runs[rid] = {"url": url, "profile": profile, "polls": 0}
            return httpx.Response(201, json={"data": {"id": rid, "status": "READY", "defaultDatasetId": f"ds_{rid}"}})
        if "/actor-runs/" in path:
            rid = path.rsplit("/", 1)[1]
            st = runs[rid]
            st["polls"] += 1  # first poll still RUNNING to exercise the polling loop
            if st["polls"] < 2:
                return httpx.Response(200, json={"data": {"id": rid, "status": "RUNNING", "defaultDatasetId": f"ds_{rid}"}})
            usd = _cost(vendor, st["profile"], st["url"])
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": rid,
                        "status": "SUCCEEDED",
                        "defaultDatasetId": f"ds_{rid}",
                        "usageTotalUsd": usd,
                        "stats": {"computeUnits": round(usd / 0.30, 6)},
                    }
                },
            )
        if "/datasets/" in path:
            rid = path.split("/datasets/ds_")[1].split("/")[0]
            st = runs[rid]
            status, body = scenario(vendor, by_url.get(st["url"]), st["url"], st["profile"])
            return httpx.Response(
                200,
                json=[{"url": st["url"], "markdown": body, "text": body, "crawl": {"httpStatusCode": status}}],
            )
        return httpx.Response(404, json={"error": "mock: unknown route"})

    handlers: dict[str, Callable[[httpx.Request], httpx.Response]] = {
        "scraperapi": scraperapi,
        "zenrows": zenrows,
        "firecrawl": firecrawl,
        "apify": apify,
    }
    return httpx.MockTransport(handlers[vendor])
