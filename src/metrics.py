"""Aggregation: valid-success rates, latency percentiles and effective cost per 1,000 valid pages."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from typing import Iterable, Optional

from src.models import GroupMetrics, Pricing, RunRecord

FAKE_200_STATUSES = {"BLOCKED_SOFT", "EMPTY_SPA_SHELL"}


def record_billed_usd(rec: RunRecord, pricing: Pricing) -> float:
    """Real USD spent on one request. Direct USD wins; else credits * usd_per_credit."""
    if rec.billed_usd_direct is not None:
        return rec.billed_usd_direct
    if rec.billed_credits is not None:
        return rec.billed_credits * pricing.vendors[rec.vendor].usd_per_credit
    return 0.0


def percentile(values: list[float], q: float) -> Optional[float]:
    """Linear-interpolation percentile (same as numpy default), q in [0, 100]."""
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] if lo == hi else s[lo] + (s[hi] - s[lo]) * (k - lo)


def _mean(values: list[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def compute_group(vendor: str, tier: str, profile: str, recs: list[RunRecord], pricing: Pricing) -> GroupMetrics:
    n = len(recs)
    valid = [r for r in recs if r.validation_status == "VALID"]
    usd = [record_billed_usd(r, pricing) for r in recs]
    total_usd = sum(usd)
    credits = [r.billed_credits for r in recs if r.billed_credits is not None]
    latencies = [r.latency_ms for r in recs]

    return GroupMetrics(
        vendor=vendor,
        tier=tier,
        profile=profile,
        total_attempts=n,
        valid_count=len(valid),
        http_200_rate=sum(r.target_http_status == 200 for r in recs) / n,
        valid_success_rate=len(valid) / n,
        fake_200_rate=sum(
            r.target_http_status == 200 and r.validation_status in FAKE_200_STATUSES for r in recs
        )
        / n,
        billable_failure_rate=sum(
            r.validation_status != "VALID" and u > 0 for r, u in zip(recs, usd)
        )
        / n,
        avg_credits_per_attempt=_mean(credits),
        total_billed_usd=total_usd,
        effective_cost_per_1k_valid_usd=(total_usd / len(valid) * 1000) if valid else None,
        p50_latency_ms=percentile(latencies, 50),
        p95_latency_ms=percentile(latencies, 95),
        avg_clean_text_chars=_mean([float(r.clean_text_chars) for r in valid]),
        avg_html_to_text_ratio=_mean([r.html_to_text_ratio for r in valid]),
    )


def aggregate(records: Iterable[RunRecord], pricing: Pricing) -> list[GroupMetrics]:
    """Group by (vendor, tier, profile)."""
    groups: dict[tuple[str, str, str], list[RunRecord]] = defaultdict(list)
    for r in records:
        groups[(r.vendor, r.tier, r.profile)].append(r)
    return [
        compute_group(v, t, p, recs, pricing) for (v, t, p), recs in sorted(groups.items())
    ]


def build_benchmarks_payload(
    records: list[RunRecord], pricing: Pricing, source: str = "real"
) -> dict:
    """Structure consumed by the Astro calculator site: vendors -> tiers -> profiles."""
    groups = aggregate(records, pricing)
    vendors: dict[str, dict] = {}
    for g in groups:
        vp = pricing.vendors[g.vendor]
        v = vendors.setdefault(
            g.vendor,
            {
                "reference_plan": vp.reference_plan,
                "usd_per_credit": vp.usd_per_credit,
                "billing_unit": vp.billing_unit,
                "tiers": {},
            },
        )
        v["tiers"].setdefault(g.tier, {})[g.profile] = g.model_dump(
            exclude={"vendor", "tier", "profile"}
        )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pricing_snapshot_date": pricing.pricing_snapshot_date,
        "source": source,
        "contains_mock_data": any(r.is_mock for r in records),
        "total_records": len(records),
        "vendors": vendors,
        "groups": [g.model_dump() for g in groups],
    }


def _fmt(v: Optional[float], spec: str, none: str = "n/a") -> str:
    return none if v is None else format(v, spec)


def render_markdown_table(groups: list[GroupMetrics]) -> str:
    head = (
        "| Vendor | Tier | Profile | N | HTTP 200 | Valid | Fake 200 | Billed fail | "
        "Avg credits | Total USD | $ / 1k valid | P50 ms | P95 ms |\n"
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n"
    )
    rows = [
        f"| {g.vendor} | {g.tier} | {g.profile} | {g.total_attempts} | "
        f"{g.http_200_rate:.0%} | {g.valid_success_rate:.0%} | {g.fake_200_rate:.0%} | "
        f"{g.billable_failure_rate:.0%} | {_fmt(g.avg_credits_per_attempt, '.2f')} | "
        f"{g.total_billed_usd:.6f} | {_fmt(g.effective_cost_per_1k_valid_usd, '.4f')} | "
        f"{_fmt(g.p50_latency_ms, '.0f')} | {_fmt(g.p95_latency_ms, '.0f')} |"
        for g in groups
    ]
    return head + "\n".join(rows)
