"""Deterministic content validation: catches fake 200s, soft blocks and empty SPA shells."""

from __future__ import annotations

from typing import Iterable

from bs4 import BeautifulSoup

from src.models import RawFetchResult, Target, ValidationResult

# Matched case-insensitively against the raw body.
SOFT_BLOCK_SIGNATURES: tuple[str, ...] = (
    # Cloudflare
    "just a moment...",
    "cf-browser-verification",
    "attention required! | cloudflare",
    "challenges.cloudflare.com/turnstile",
    # DataDome / PerimeterX / Akamai
    "geo.captcha-delivery.com",
    "px-captcha",
)
# Both parts must be present (Akamai-style error page).
SOFT_BLOCK_PAIRS: tuple[tuple[str, str], ...] = (("access denied", "reference #"),)
# Only counted for short bodies (a long article may legitimately quote them).
GENERIC_BLOCK_PHRASES: tuple[str, ...] = (
    "enable javascript and cookies to continue",
    "verify you are human",
    "pardon our interruption",
)
GENERIC_BLOCK_MAX_CHARS = 2000
SPA_SHELL_PHRASE = "you need to enable javascript to run this app"


def extract_clean_text(body: str) -> str:
    """Strip script/style/noscript and return whitespace-normalised visible text."""
    soup = BeautifulSoup(body, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(separator=" ").split())


def _first_hit(text: str, needles: Iterable[str]) -> str | None:
    return next((n for n in needles if n.lower() in text), None)


def validate(
    result: RawFetchResult,
    target: Target,
    bills_on_status: Iterable[int] = (),
) -> ValidationResult:
    body = result.raw_body or ""

    # 1. network / hard errors
    if result.error:
        return ValidationResult(validation_status="NETWORK_ERROR", reason=result.error)

    status = result.target_http_status if result.target_http_status is not None else result.api_http_status
    if status is None or not (200 <= status <= 299):
        billed = (result.billed_credits or 0) > 0 or (result.billed_usd_direct or 0) > 0
        # API-level errors (401/410 ...) never reached the target and cost nothing.
        api_level_unbilled = result.target_http_status is None and not billed
        return ValidationResult(
            validation_status="HTTP_ERROR",
            is_billable_failure=(not api_level_unbilled) and status in set(bills_on_status),
            reason=f"status={status}",
        )

    clean_text = extract_clean_text(body)
    clean_chars = len(clean_text)
    body_bytes = len(body.encode("utf-8"))
    ratio = clean_chars / body_bytes if body_bytes else 0.0

    def out(status_: str, reason: str = "") -> ValidationResult:
        return ValidationResult(
            validation_status=status_,  # type: ignore[arg-type]
            clean_text_chars=clean_chars,
            html_to_text_ratio=ratio,
            reason=reason,
        )

    # 2. anti-bot soft blocks (the "fake 200" killer)
    lowered = body.lower()
    if hit := _first_hit(lowered, SOFT_BLOCK_SIGNATURES):
        return out("BLOCKED_SOFT", f"signature: {hit}")
    for a, b in SOFT_BLOCK_PAIRS:
        if a in lowered and b in lowered:
            return out("BLOCKED_SOFT", f"signature: {a} + {b}")
    if len(body) < GENERIC_BLOCK_MAX_CHARS and (hit := _first_hit(lowered, GENERIC_BLOCK_PHRASES)):
        return out("BLOCKED_SOFT", f"generic block page: {hit}")
    if hit := _first_hit(lowered, target.must_not_contain):
        return out("BLOCKED_SOFT", f"must_not_contain: {hit}")

    # 3. empty SPA shell
    if SPA_SHELL_PHRASE in lowered:
        return out("EMPTY_SPA_SHELL", "noscript JS-required notice")
    if clean_chars < target.min_text_chars:
        return out("EMPTY_SPA_SHELL", f"clean_text_chars {clean_chars} < {target.min_text_chars}")

    # 4. target keyword hit
    if target.must_contain_any and not _first_hit(clean_text.lower(), target.must_contain_any):
        return out("EMPTY_SPA_SHELL", "none of must_contain_any found")

    return out("VALID")
