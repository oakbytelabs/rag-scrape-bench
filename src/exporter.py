"""Exports: benchmarks.json (site), CSV + Parquet + Dataset Card (Hugging Face)."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from src.metrics import (
    aggregate,
    build_benchmarks_payload,
    record_billed_usd,
    render_markdown_table,
)
from src.models import GroupMetrics, Pricing, RunRecord

DEFAULT_SITE_URL = "https://scrape-bench-site.oakbytelabs.workers.dev"
FINDINGS_PATH = Path(__file__).resolve().parent.parent / "config" / "findings.md"


def write_benchmarks_json(records: list[RunRecord], pricing: Pricing, path: Path, source: str = "real") -> dict:
    payload = build_benchmarks_payload(records, pricing, source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def write_summary_csv(groups: list[GroupMetrics], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(GroupMetrics.model_fields)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for g in groups:
            w.writerow({k: ("" if v is None else v) for k, v in g.model_dump().items()})


# Never publish third-party page content (excerpts of scraped HTML/markdown).
EXPORT_EXCLUDED_COLUMNS = ("body_excerpt",)


def records_to_rows(records: list[RunRecord], pricing: Pricing) -> list[dict]:
    rows = []
    for r in records:
        row = r.model_dump(exclude=set(EXPORT_EXCLUDED_COLUMNS))
        row["raw_billing_headers"] = json.dumps(row["raw_billing_headers"], sort_keys=True)
        row["billed_usd"] = record_billed_usd(r, pricing)
        row["pricing_snapshot_date"] = pricing.pricing_snapshot_date
        rows.append(row)
    return rows


def write_parquet(records: list[RunRecord], pricing: Pricing, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = records_to_rows(records, pricing)
    if rows:
        table = pa.Table.from_pylist(rows)
    else:  # keep a readable (empty) file with the right columns
        table = pa.Table.from_pylist([{k: None for k in records_to_rows([_blank()], pricing)[0]}]).slice(0, 0)
    pq.write_table(table, path)


def _blank() -> RunRecord:
    return RunRecord(vendor="", profile="", validation_status="NETWORK_ERROR")


def _size_category(n: int) -> str:
    return "n<1K" if n < 1000 else "1K<n<10K" if n < 10_000 else "10K<n<100K"


def render_dataset_card(
    records: list[RunRecord],
    groups: list[GroupMetrics],
    pricing: Pricing,
    source: str,
    site_url: str = DEFAULT_SITE_URL,
) -> str:
    findings = ""
    if FINDINGS_PATH.exists() and not any(r.is_mock for r in records):
        findings = FINDINGS_PATH.read_text(encoding="utf-8").strip() + "\n"
    mock_warning = ""
    if any(r.is_mock for r in records):
        mock_warning = (
            "\n> **WARNING: this export contains synthetic mock data** produced by "
            "`--mock`. Do not cite these numbers.\n"
        )
    plan_rows = "\n".join(
        f"| {name} | {vp.reference_plan} | {vp.usd_per_credit} per {vp.billing_unit} |"
        for name, vp in pricing.vendors.items()
    )
    return f"""---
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
- {_size_category(len(records))}
configs:
- config_name: default
  data_files: benchmarks.parquet
---

# RAG Scrape Bench

Measured (not documented) cost and reliability of web-scraping / RAG-extraction APIs.
Every row in `benchmarks.parquet` is one real API call whose cost was read from the
vendor's own billing signal (response header, run metadata or response body), and whose
content was validated deterministically. `summary.csv` holds the aggregated metrics.
{mock_warning}
- Pricing snapshot date: **{pricing.pricing_snapshot_date}**
- Records: **{len(records)}** (source: `{source}`)
- [Interactive Monthly Bill Calculator]({site_url})

## Headline results

`$ / 1k valid` = total billed USD (including failed, blocked and billed-404 requests) divided by
the number of VALID pages, times 1000.

{render_markdown_table(groups)}

{findings}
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
{plan_rows}

## Columns (`benchmarks.parquet`)

One row per request: `run_id`, `timestamp_utc`, `is_mock`, `target_id`, `tier`, `url`, `vendor`,
`profile`, `api_http_status`, `target_http_status`, `latency_ms`, `billed_credits`,
`billed_usd_direct`, `billed_usd`, `cost_source`, `raw_billing_headers` (JSON string),
`validation_status`, `is_billable_failure`, `clean_text_chars`, `html_to_text_ratio`, and more.
No page content is included (no body excerpts).

## Limitations

Small samples per cell, a point-in-time snapshot, and target sites that change. Treat results as
measurements of this run, not guarantees.
"""


def export_hf(records: list[RunRecord], pricing: Pricing, out_dir: Path, source: str = "real") -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    groups = aggregate(records, pricing)
    paths = {
        "parquet": out_dir / "benchmarks.parquet",
        "csv": out_dir / "summary.csv",
        "readme": out_dir / "README.md",
    }
    write_parquet(records, pricing, paths["parquet"])
    write_summary_csv(groups, paths["csv"])
    site_url = os.environ.get("SITE_URL") or DEFAULT_SITE_URL
    paths["readme"].write_text(
        render_dataset_card(records, groups, pricing, source, site_url), encoding="utf-8"
    )
    return paths
