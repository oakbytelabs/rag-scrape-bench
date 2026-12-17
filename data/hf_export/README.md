---
license: mit
language:
- en
pretty_name: RAG Scrape Bench
task_categories:
- tabular-classification
tags:
- web-scraping
- rag
- benchmark
- api-pricing
- cloudflare
size_categories:
- n<1K
configs:
- config_name: default
  data_files: benchmarks.parquet
---

# RAG Scrape Bench

Measured (not documented) cost and reliability of web-scraping / RAG-extraction APIs.
Every row in `benchmarks.parquet` is one real API call whose cost was read from the
vendor's own billing signal (response header, run metadata or response body), and whose
content was validated deterministically. `summary.csv` holds the aggregated metrics.

- Pricing snapshot date: **2026-12-17**
- Records: **48** (source: `real`)
- [Interactive Monthly Bill Calculator](https://scrape-bench-site.oakbytelabs.workers.dev)

## Headline results

`$ / 1k valid` = total billed USD (including failed, blocked and billed-404 requests) divided by
the number of VALID pages, times 1000.

| Vendor | Tier | Profile | N | HTTP 200 | Valid | Fake 200 | Billed fail | Avg credits | Total USD | $ / 1k valid | P50 ms | P95 ms |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| apify | tier_1_static | basic | 3 | 100% | 100% | 0% | 0% | n/a | 0.006444 | 2.1481 | 7515 | 10840 |
| apify | tier_2_js_spa | js_render | 3 | 100% | 67% | 33% | 33% | n/a | 0.017851 | 8.9254 | 17688 | 19177 |
| apify | tier_3_cloudflare | stealth_js | 3 | 0% | 0% | 0% | 100% | n/a | 0.091225 | n/a | 89174 | 101964 |
| apify | tier_4_ecommerce | stealth_js | 3 | 100% | 33% | 67% | 67% | n/a | 0.025092 | 25.0917 | 37740 | 52832 |
| firecrawl | tier_1_static | basic | 3 | 100% | 100% | 0% | 0% | 1.00 | 0.002970 | 0.9900 | 10626 | 22149 |
| firecrawl | tier_2_js_spa | js_render | 3 | 100% | 100% | 0% | 0% | 1.00 | 0.002970 | 0.9900 | 3190 | 5998 |
| firecrawl | tier_3_cloudflare | stealth_js | 3 | 67% | 67% | 0% | 33% | 1.00 | 0.002970 | 1.4850 | 8544 | 19124 |
| firecrawl | tier_4_ecommerce | stealth_js | 3 | 100% | 67% | 33% | 33% | 1.00 | 0.002970 | 1.4850 | 5380 | 16074 |
| scraperapi | tier_1_static | basic | 3 | 100% | 100% | 0% | 0% | 4.00 | 0.001196 | 0.3987 | 2839 | 4577 |
| scraperapi | tier_2_js_spa | js_render | 3 | 100% | 100% | 0% | 0% | 10.00 | 0.002990 | 0.9967 | 16455 | 39035 |
| scraperapi | tier_3_cloudflare | stealth_js | 3 | 67% | 67% | 0% | 33% | 30.00 | 0.008970 | 4.4851 | 44964 | 55285 |
| scraperapi | tier_4_ecommerce | stealth_js | 3 | 67% | 67% | 0% | 0% | 22.50 | 0.004485 | 2.2426 | 51373 | 55829 |
| zenrows | tier_1_static | basic | 3 | 100% | 100% | 0% | 0% | 1.00 | 0.000419 | 0.1395 | 4584 | 6842 |
| zenrows | tier_2_js_spa | js_render | 3 | 100% | 100% | 0% | 0% | 5.00 | 0.002092 | 0.6975 | 5289 | 5293 |
| zenrows | tier_3_cloudflare | stealth_js | 3 | 33% | 33% | 0% | 33% | 25.00 | 0.006975 | 6.9750 | 14902 | 56697 |
| zenrows | tier_4_ecommerce | stealth_js | 3 | 100% | 100% | 0% | 0% | 25.00 | 0.010462 | 3.4875 | 12569 | 27067 |

## Key findings (first real run, 2026-12-17, 48 requests)

12 targets x 4 vendors, one request per cell, so each (vendor, tier) cell has N=3. Treat these as a
first snapshot, not a statistical ranking. Cost is read from each vendor's own billing signal.

- **ScraperAPI** - Cloudflare tier averaged **30.00 credits** per request read from the `sa-credit-cost`
  header (G2 `30`, Capterra `40`, Indeed `20`), giving **$4.49 per 1k valid pages**. G2 returned a 404 that
  was still billed 30 credits.
- **ZenRows** - E-commerce tier was the only 100%-valid cell in that tier across vendors, with a P50 latency
  of 12.6 s. The Cloudflare tier was only **33%** valid and cost **$6.98 per 1k valid pages**. One Capterra
  request ended in a client `ReadTimeout`, so no billing header was returned and its true cost is unknown
  (recorded as unbilled). G2 returned a 404 billed 25 credits.
- **Firecrawl** - All four tiers report `creditsUsed: 1.0` from response `body_meta`. Tier 3 and Tier 4 were
  **67%** valid; **$1.49 per 1k valid pages** in both.
- **Apify** - Cloudflare tier: **0%** valid and **100%** billed failures (each run "succeeded" with an empty
  dataset; P50 latency 89 s, mean 93 s; **$0.0912** for 3 runs). E-commerce tier: 100% HTTP 200 but **67%**
  were fake 200s (empty shells), **$25.09 per 1k valid pages**.

Headline: the cost of *not* getting a valid page is large. Blocked pages, billed 404s and empty runs are
folded into the effective price, which is why vendor price pages alone mislead.

## Methodology

1. **Real billing.** ScraperAPI `sa-credit-cost` header; ZenRows `X-Request-Cost` header;
   Firecrawl `creditsUsed` in response metadata (falls back to 1.0 credit, flagged
   `estimated_fallback`); Apify Run `usageTotalUsd` (plus `stats.computeUnits`).
2. **Validation.** HTTP 2xx is not enough. Bodies are checked for Cloudflare / DataDome /
   PerimeterX / Akamai block pages, empty SPA shells (visible text below `min_text_chars`)
   and per-target keyword hits. Statuses: `VALID`, `BLOCKED_SOFT`, `EMPTY_SPA_SHELL`,
   `HTTP_ERROR`, `NETWORK_ERROR`.
3. **Effective cost.** `total_billed_usd / valid_count * 1000`; undefined (null) when no valid page.
4. **Credit to USD** uses the reference plans below; Apify bills in USD directly.

| Vendor | Reference plan | Rate |
|---|---|---|
| scraperapi | Business ($299 / 3,000,000 credits) | 9.967e-05 per credit |
| zenrows | Growth ($279 / 2,000,000 credits) | 0.0001395 per credit |
| firecrawl | Standard ($99 / 100,000 credits) | 0.00099 per credit |
| apify | Starter ($19+ Pay-as-you-go / $0.30 per CU) | 1.0 per usd |

## Columns (`benchmarks.parquet`)

One row per request: `run_id`, `timestamp_utc`, `is_mock`, `target_id`, `tier`, `url`, `vendor`,
`profile`, `api_http_status`, `target_http_status`, `latency_ms`, `billed_credits`,
`billed_usd_direct`, `billed_usd`, `cost_source`, `raw_billing_headers` (JSON string),
`validation_status`, `is_billable_failure`, `clean_text_chars`, `html_to_text_ratio`, and more.
No page content is included (no body excerpts).

## Limitations

Small samples per cell, a point-in-time snapshot, and target sites that change. Treat results as
measurements of this run, not guarantees.
