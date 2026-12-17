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
