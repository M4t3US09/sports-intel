"""Resilient async HTTP: bounded concurrency, retries with exponential backoff on 429/5xx/timeouts,
and an on-disk cache for immutable responses (finished events) so re-ingestion never re-downloads them."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)


class HttpError(RuntimeError):
    pass


class ResilientClient:
    def __init__(self, base_headers: dict | None = None, concurrency: int | None = None):
        s = get_settings()
        self._sem = asyncio.Semaphore(concurrency or s.http_concurrency)
        self._client = httpx.AsyncClient(timeout=s.http_timeout, headers={"User-Agent": "sports-intel-research/1.0", **(base_headers or {})},
                                         follow_redirects=True)
        self._cache_dir = s.raw_cache_dir
        self.requests_made = 0
        self.cache_hits = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self._client.aclose()

    def _cache_path(self, url: str):
        h = hashlib.sha256(url.encode()).hexdigest()
        return self._cache_dir / h[:2] / f"{h}.json"

    async def get_json(self, url: str, *, immutable: bool = False, params: dict | None = None, retries: int = 4) -> dict:
        full = str(httpx.URL(url, params=params)) if params else url
        path = self._cache_path(full)
        if immutable and path.exists():
            self.cache_hits += 1
            return json.loads(path.read_text(encoding="utf-8"))
        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                async with self._sem:
                    self.requests_made += 1
                    r = await self._client.get(url, params=params)
                if r.status_code == 429 or r.status_code >= 500:
                    raise HttpError(f"HTTP {r.status_code} for {url}")
                if r.status_code >= 400:
                    raise HttpError(f"HTTP {r.status_code} for {url}: {r.text[:200]}")  # not retried below
                data = r.json()
                if immutable:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(data), encoding="utf-8")
                return data
            except (httpx.TimeoutException, httpx.TransportError, HttpError, json.JSONDecodeError) as e:
                last = e
                if isinstance(e, HttpError) and "HTTP 4" in str(e) and "HTTP 429" not in str(e):
                    break
                await asyncio.sleep(min(20, (2 ** attempt) * 0.5 + random.random()))
        raise HttpError(f"GET failed after retries: {url}: {last}")
