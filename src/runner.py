"""Benchmark orchestration: target selection, concurrent execution, JSONL persistence."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from typing import Callable, Optional

from src.adapters import ENV_KEYS, build_adapter
from src.adapters.base import BaseAdapter
from src.models import Pricing, RawFetchResult, RunRecord, Target, ValidationResult
from src.validator import validate


def select_targets(targets: list[Target], tier: str = "all", limit: Optional[int] = None) -> list[Target]:
    """Filter by tier; `limit` takes targets round-robin across tiers so a small
    limit still covers every tier."""
    if tier != "all":
        targets = [t for t in targets if t.tier == tier]
        if not targets:
            raise ValueError(f"no targets for tier {tier!r}")
    by_tier: dict[str, list[Target]] = {}
    for t in targets:
        by_tier.setdefault(t.tier, []).append(t)
    interleaved = [t for row in zip_longest(*by_tier.values()) for t in row if t is not None]
    return interleaved[:limit] if limit else interleaved


def choose_profile(target: Target, requested: str = "auto") -> str:
    if requested != "auto":
        return requested
    if target.requires_antibot:
        return "stealth_js"
    return "js_render" if target.requires_js else "basic"


def build_record(target: Target, result: RawFetchResult, v: ValidationResult, mock: bool) -> RunRecord:
    return RunRecord(
        run_id=uuid.uuid4().hex,
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        is_mock=mock,
        target_id=target.id,
        tier=target.tier,
        url=target.url,
        vendor=result.vendor,
        profile=result.profile,
        api_http_status=result.api_http_status,
        target_http_status=result.target_http_status,
        latency_ms=result.latency_ms,
        billed_credits=result.billed_credits,
        billed_usd_direct=result.billed_usd_direct,
        cost_source=result.cost_source,
        raw_billing_headers=result.raw_billing_headers,
        error=result.error,
        body_bytes=len(result.raw_body.encode("utf-8")),
        body_excerpt=result.raw_body[:500],
        validation_status=v.validation_status,
        is_billable_failure=v.is_billable_failure,
        clean_text_chars=v.clean_text_chars,
        html_to_text_ratio=v.html_to_text_ratio,
        validation_reason=v.reason,
    )


def load_records(path: Path) -> list[RunRecord]:
    if not path.exists():
        return []
    return [
        RunRecord.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def select_source(records: list[RunRecord], source: str = "auto") -> tuple[list[RunRecord], str]:
    """real | mock | all | auto (real if any real records exist, else mock)."""
    real = [r for r in records if not r.is_mock]
    mock = [r for r in records if r.is_mock]
    if source == "auto":
        source = "real" if real else "mock"
    chosen = {"real": real, "mock": mock, "all": records}[source]
    return chosen, source


def resolve_api_keys(vendors: list[str], mock: bool) -> dict[str, str]:
    if mock:
        return {v: "mock-key" for v in vendors}
    keys = {v: os.environ.get(ENV_KEYS[v], "") for v in vendors}
    missing = [ENV_KEYS[v] for v, k in keys.items() if not k]
    if missing:
        raise RuntimeError(f"missing API credentials in environment/.env: {', '.join(missing)}")
    return keys


async def run_benchmark(
    *,
    targets: list[Target],
    vendors: list[str],
    pricing: Pricing,
    out_path: Path,
    profile: str = "auto",
    concurrency: int = 3,
    mock: bool = False,
    resume: bool = False,
    on_record: Callable[[RunRecord], None] | None = None,
    apify_poll_interval: float | None = None,
) -> list[RunRecord]:
    from src.mock import build_mock_transport  # local import: only needed for --mock

    keys = resolve_api_keys(vendors, mock)
    done: set[tuple[str, str, str]] = set()
    if resume:
        done = {(r.vendor, r.target_id, r.profile) for r in load_records(out_path) if r.is_mock == mock}

    adapters: dict[str, BaseAdapter] = {}
    for v in vendors:
        kwargs: dict = {}
        if mock:
            kwargs["transport"] = build_mock_transport(v, targets)
        if v == "apify" and (mock or apify_poll_interval is not None):
            kwargs["poll_interval"] = 0.0 if mock else apify_poll_interval
        adapters[v] = build_adapter(v, keys[v], **kwargs)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(max(1, concurrency))
    write_lock = asyncio.Lock()
    records: list[RunRecord] = []

    async def one(vendor: str, target: Target) -> None:
        prof = choose_profile(target, profile)
        if (vendor, target.id, prof) in done:
            return
        async with sem:
            result = await adapters[vendor].fetch(target.url, prof)
        v = validate(result, target, pricing.vendors[vendor].bills_on_status)
        rec = build_record(target, result, v, mock)
        async with write_lock:
            with out_path.open("a", encoding="utf-8") as fh:
                fh.write(rec.model_dump_json() + "\n")
            records.append(rec)
        if on_record:
            on_record(rec)

    try:
        await asyncio.gather(*(one(v, t) for t in targets for v in vendors))
    finally:
        await asyncio.gather(*(a.aclose() for a in adapters.values()))
    return records
