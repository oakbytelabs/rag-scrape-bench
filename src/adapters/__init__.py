"""Vendor adapters and factory."""

from __future__ import annotations

from typing import Any

from src.adapters.apify import ApifyAdapter
from src.adapters.base import BaseAdapter
from src.adapters.firecrawl import FirecrawlAdapter
from src.adapters.scraperapi import ScraperAPIAdapter
from src.adapters.zenrows import ZenRowsAdapter

ADAPTER_CLASSES: dict[str, type[BaseAdapter]] = {
    "scraperapi": ScraperAPIAdapter,
    "zenrows": ZenRowsAdapter,
    "firecrawl": FirecrawlAdapter,
    "apify": ApifyAdapter,
}

ENV_KEYS: dict[str, str] = {
    "scraperapi": "SCRAPERAPI_KEY",
    "zenrows": "ZENROWS_API_KEY",
    "firecrawl": "FIRECRAWL_API_KEY",
    "apify": "APIFY_TOKEN",
}


def build_adapter(vendor: str, api_key: str, **kwargs: Any) -> BaseAdapter:
    try:
        cls = ADAPTER_CLASSES[vendor]
    except KeyError:
        raise ValueError(f"unknown vendor {vendor!r}; choose from {sorted(ADAPTER_CLASSES)}") from None
    return cls(api_key, **kwargs)


__all__ = ["ADAPTER_CLASSES", "ENV_KEYS", "BaseAdapter", "build_adapter"]
