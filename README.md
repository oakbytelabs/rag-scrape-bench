# rag-scrape-bench

Open, reproducible benchmark for web-scraping / RAG-extraction APIs (ScraperAPI, ZenRows, Firecrawl, Apify).
Instead of copying price pages, it **calls the real APIs**, reads the **real billing signal** from each
response, throws away fake successes, and reports one comparable number:

> **Effective cost per 1,000 valid pages** = `total billed USD (incl. blocked / billed-404 / retries) / valid pages × 1000`

Full design: [SPEC_RAG_SCRAPE_BENCH.md](SPEC_RAG_SCRAPE_BENCH.md).

Live results and the effective-bill calculator: <https://scrape-bench-site.oakbytelabs.workers.dev> (source: [scrape-bench-site](https://github.com/oakbytelabs/scrape-bench-site)).

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest

# zero-cost end-to-end (simulated vendors, synthetic numbers)
python main.py run --mock --limit 4 && python main.py report && python main.py export-hf
```

## Real run

```bash
cp .env.example .env        # fill in SCRAPERAPI_KEY, ZENROWS_API_KEY, FIRECRAWL_API_KEY, APIFY_TOKEN
python main.py run --tier tier_3_cloudflare --limit 3 --vendors scraperapi,zenrows
python main.py report
python main.py export-hf
```

`run` flags: `--vendors`, `--tier`, `--profile auto|basic|js_render|stealth_js`, `--limit`, `--concurrency`, `--mock`, `--resume`.
`auto` picks `stealth_js` for anti-bot targets, `js_render` for JS targets, else `basic`.

`report` / `export-hf` use real records when any exist, otherwise mock ones (`--source real|mock|all` to force).
Mock records are tagged `is_mock` and flagged in `benchmarks.json` and the Dataset Card.

## Outputs

| File | Purpose |
|---|---|
| `data/raw_runs.jsonl` | one line per request (append-only; `--resume` skips finished combos). Git-ignored: it holds page excerpts |
| `data/benchmarks.json` | aggregated metrics for the Astro calculator site |
| `data/hf_export/` | *(optional)* Hugging Face-ready `benchmarks.parquet`, `summary.csv`, Dataset Card `README.md`; useful as plain CSV/Parquet even if you never publish to HF |

Set `RSB_DATA_DIR` to write somewhere else; set `SITE_URL` to override the calculator link in the Dataset Card (default: https://scrape-bench-site.oakbytelabs.workers.dev).

## First real run: 2026-12-17 (48 requests, 4 vendors x 12 targets)

`$ / 1k valid` = total billed USD (including blocked pages, billed 404s and empty runs) / valid pages x 1000.
Cost comes from each vendor's own billing signal (`sa-credit-cost` header, ZenRows credits header or
USD `X-Request-Cost` x 1000, Firecrawl `creditsUsed`, Apify `usageTotalUsd`); content is validated beyond HTTP 200.
Credit-to-USD uses the plans in `config/pricing.yaml` (snapshot 2026-12-17).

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

### Key findings (first real run, 2026-12-17, 48 requests)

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

Reproduce: `pytest`, then `python main.py run --mock --limit 4 && python main.py report && python main.py export-hf`
for the zero-cost pipeline, or a real run as described above. Real runs depend on live sites and will differ.

## Things to verify before publishing real numbers

- `config/pricing.yaml` `bills_on_status` lists are assumptions used only to flag `is_billable_failure`; actual cost always comes from the vendor's billing signal.
- `config/targets.yaml` URLs and `must_contain_any` keywords: re-check them before a run and respect each site's robots.txt / terms.
- Vendor API details (headers, endpoints, Apify actor input) were written from the spec and are exercised only against mocks until you run with real keys.
- CI: set the four vendor keys as repo secrets. Hugging Face publishing is **optional**: the sync step only runs when repo variable `HF_DATASET_REPO` is set (plus secret `HF_TOKEN`). It uses `huggingface/hub-sync@v0.3.0`, which I could not verify; check it before enabling.
