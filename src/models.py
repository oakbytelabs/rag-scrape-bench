"""Pydantic data models shared across adapters, validator, metrics and exporter."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

Profile = Literal["basic", "js_render", "stealth_js"]
CostSource = Literal["header", "body_meta", "estimated_fallback"]
ValidationStatus = Literal[
    "VALID", "BLOCKED_SOFT", "EMPTY_SPA_SHELL", "HTTP_ERROR", "NETWORK_ERROR"
]

PROFILES: tuple[str, ...] = ("basic", "js_render", "stealth_js")


# --------------------------------------------------------------------------- config
class Target(BaseModel):
    id: str
    url: str
    tier: str
    requires_js: bool = False
    requires_antibot: bool = False
    min_text_chars: int = 200
    must_contain_any: list[str] = Field(default_factory=list)
    must_not_contain: list[str] = Field(default_factory=list)


class VendorPricing(BaseModel):
    reference_plan: str
    usd_per_credit: float
    billing_unit: Literal["credit", "usd"] = "credit"
    bills_on_status: list[int] = Field(default_factory=list)


class Pricing(BaseModel):
    pricing_snapshot_date: str
    vendors: dict[str, VendorPricing]

    @field_validator("pricing_snapshot_date", mode="before")
    @classmethod
    def _to_str(cls, v: object) -> str:  # YAML parses bare dates into datetime.date
        return str(v)


# --------------------------------------------------------------------------- fetch
class RawFetchResult(BaseModel):
    vendor: str
    profile: str
    api_http_status: Optional[int] = None
    target_http_status: Optional[int] = None
    latency_ms: float = 0.0
    raw_body: str = ""
    billed_credits: Optional[float] = None
    billed_usd_direct: Optional[float] = None
    cost_source: Optional[CostSource] = None
    raw_billing_headers: dict[str, str] = Field(default_factory=dict)
    error: Optional[str] = None


class ValidationResult(BaseModel):
    validation_status: ValidationStatus
    is_billable_failure: bool = False
    clean_text_chars: int = 0
    html_to_text_ratio: float = 0.0
    reason: str = ""


# --------------------------------------------------------------------------- run log
class RunRecord(BaseModel):
    """One line of data/raw_runs.jsonl."""

    run_id: str = ""
    timestamp_utc: str = ""
    is_mock: bool = False
    target_id: str = ""
    tier: str = ""
    url: str = ""
    vendor: str
    profile: str
    api_http_status: Optional[int] = None
    target_http_status: Optional[int] = None
    latency_ms: float = 0.0
    billed_credits: Optional[float] = None
    billed_usd_direct: Optional[float] = None
    cost_source: Optional[CostSource] = None
    raw_billing_headers: dict[str, str] = Field(default_factory=dict)
    error: Optional[str] = None
    body_bytes: int = 0
    body_excerpt: str = ""
    validation_status: ValidationStatus
    is_billable_failure: bool = False
    clean_text_chars: int = 0
    html_to_text_ratio: float = 0.0
    validation_reason: str = ""


# --------------------------------------------------------------------------- metrics
class GroupMetrics(BaseModel):
    vendor: str
    tier: str
    profile: str
    total_attempts: int
    valid_count: int
    http_200_rate: float
    valid_success_rate: float
    fake_200_rate: float
    billable_failure_rate: float
    avg_credits_per_attempt: Optional[float]
    total_billed_usd: float
    effective_cost_per_1k_valid_usd: Optional[float]
    p50_latency_ms: Optional[float]
    p95_latency_ms: Optional[float]
    avg_clean_text_chars: Optional[float] = None
    avg_html_to_text_ratio: Optional[float] = None
