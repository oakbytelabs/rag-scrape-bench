import pytest

from src.metrics import aggregate, build_benchmarks_payload, percentile, record_billed_usd
from src.models import Pricing, RunRecord, VendorPricing

RATE = 0.00009967
PRICING = Pricing(
    pricing_snapshot_date="2026-12-17",
    vendors={
        "scraperapi": VendorPricing(reference_plan="p", usd_per_credit=RATE, bills_on_status=[404]),
        "apify": VendorPricing(reference_plan="p", usd_per_credit=1, billing_unit="usd"),
    },
)


def rec(status, credits, http=200, vendor="scraperapi", latency=100.0, usd=None):
    return RunRecord(
        vendor=vendor, profile="stealth_js", tier="tier_3_cloudflare",
        target_http_status=http, billed_credits=credits, billed_usd_direct=usd,
        validation_status=status, latency_ms=latency,
    )


def ten_requests():
    return (
        [rec("VALID", 25) for _ in range(6)]
        + [rec("BLOCKED_SOFT", 25) for _ in range(2)]
        + [rec("HTTP_ERROR", 10, http=404) for _ in range(2)]
    )


def test_effective_cost_per_1k_valid_math():
    (g,) = aggregate(ten_requests(), PRICING)
    total_credits = 6 * 25 + 2 * 25 + 2 * 10  # 220
    expected_total = total_credits * RATE
    assert g.total_attempts == 10 and g.valid_count == 6
    assert g.total_billed_usd == pytest.approx(expected_total, rel=1e-12)
    assert g.effective_cost_per_1k_valid_usd == pytest.approx(expected_total / 6 * 1000, rel=1e-12)
    assert g.avg_credits_per_attempt == pytest.approx(22.0)
    assert g.valid_success_rate == pytest.approx(0.6)
    assert g.http_200_rate == pytest.approx(0.8)
    assert g.fake_200_rate == pytest.approx(0.2)
    assert g.billable_failure_rate == pytest.approx(0.4)


def test_no_valid_pages_gives_null_effective_cost():
    (g,) = aggregate([rec("BLOCKED_SOFT", 25), rec("HTTP_ERROR", 10, http=404)], PRICING)
    assert g.effective_cost_per_1k_valid_usd is None
    assert g.total_billed_usd == pytest.approx(35 * RATE)


def test_direct_usd_takes_priority_over_credits():
    r = rec("VALID", 999, vendor="apify", usd=0.02)
    assert record_billed_usd(r, PRICING) == 0.02
    assert record_billed_usd(rec("VALID", None), PRICING) == 0.0


def test_percentiles():
    vals = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert percentile(vals, 50) == 30.0
    assert percentile(vals, 95) == pytest.approx(48.0)
    assert percentile([], 50) is None


def test_payload_structure():
    p = build_benchmarks_payload(ten_requests(), PRICING)
    assert p["pricing_snapshot_date"] == "2026-12-17"
    cell = p["vendors"]["scraperapi"]["tiers"]["tier_3_cloudflare"]["stealth_js"]
    assert cell["valid_count"] == 6
    assert p["vendors"]["scraperapi"]["reference_plan"] == "p"
    assert "generated_at" in p and len(p["groups"]) == 1
