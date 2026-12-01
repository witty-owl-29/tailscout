"""Throttled, cached HTTP client (stdlib only).

Every fetch returns a FetchResult carrying the payload plus provenance
(source URL, fetch timestamp, cache status) so downstream memos can cite
exactly where each number came from.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

USER_AGENT = "TailScout/1.0 (+https://github.com/witty-owl-29/tailscout)"


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class FetchResult:
    ok: bool
    data: Any = None
    url: str = ""
    fetched_at: str = ""
    from_cache: bool = False
    status: int = 0
    error: str = ""


class RateLimiter:
    """Simple token-bucket limiter shared across threads."""

    def __init__(self, per_minute: int) -> None:
        self._interval = 60.0 / max(1, per_minute)
        self._lock = threading.Lock()
        self._next_at = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_at)
            self._next_at = start + self._interval
            delay = start - now
        if delay > 0:
            time.sleep(delay)


class HttpClient:
    def __init__(
        self,
        cache_path: str,
        rpm: int = 12,
        timeout: float = 20.0,
        default_headers: Optional[dict] = None,
    ) -> None:
        self._limiter = RateLimiter(rpm)
        self._timeout = timeout
        self._headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if default_headers:
            self._headers.update(default_headers)
        self._db_lock = threading.Lock()
        self._db = sqlite3.connect(cache_path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS http_cache ("
            " url TEXT PRIMARY KEY, fetched_at REAL, status INTEGER, body TEXT)"
        )
        self._db.commit()

    # -- cache ------------------------------------------------------------
    def _cache_get(self, url: str, ttl: float) -> Optional[FetchResult]:
        with self._db_lock:
            row = self._db.execute(
                "SELECT fetched_at, status, body FROM http_cache WHERE url = ?",
                (url,),
            ).fetchone()
        if not row:
            return None
        fetched_at, status, body = row
        if time.time() - fetched_at > ttl:
            return None
        try:
            data = json.loads(body)
        except (ValueError, TypeError):
            return None
        return FetchResult(
            ok=True,
            data=data,
            url=url,
            fetched_at=datetime.fromtimestamp(fetched_at, timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            from_cache=True,
            status=status,
        )

    def _cache_put(self, url: str, status: int, body: str) -> None:
        with self._db_lock:
            self._db.execute(
                "INSERT OR REPLACE INTO http_cache (url, fetched_at, status, body)"
                " VALUES (?, ?, ?, ?)",
                (url, time.time(), status, body),
            )
            self._db.commit()

    # -- fetching ---------------------------------------------------------
    def get_json(
        self,
        url: str,
        ttl: float = 60.0,
        headers: Optional[dict] = None,
        retries: int = 3,
    ) -> FetchResult:
        cached = self._cache_get(url, ttl)
        if cached is not None:
            return cached
        return self._request("GET", url, None, headers, retries, cache=True)

    def post_json(
        self,
        url: str,
        payload: Any,
        headers: Optional[dict] = None,
        retries: int = 3,
    ) -> FetchResult:
        return self._request("POST", url, payload, headers, retries, cache=False)

    def _request(
        self,
        method: str,
        url: str,
        payload: Any,
        headers: Optional[dict],
        retries: int,
        cache: bool,
    ) -> FetchResult:
        hdrs = dict(self._headers)
        if headers:
            hdrs.update(headers)
        body_bytes = None
        if payload is not None:
            body_bytes = json.dumps(payload).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        last_error = ""
        for attempt in range(retries):
            self._limiter.wait()
            req = urllib.request.Request(url, data=body_bytes, headers=hdrs, method=method)
            try:
                with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    status = resp.status
                try:
                    data = json.loads(raw)
                except ValueError:
                    return FetchResult(
                        ok=False, url=url, fetched_at=utcnow_iso(), status=status,
                        error="response was not JSON",
                    )
                if cache and status == 200:
                    self._cache_put(url, status, raw)
                return FetchResult(
                    ok=True, data=data, url=url, fetched_at=utcnow_iso(), status=status
                )
            except urllib.error.HTTPError as exc:
                last_error = f"HTTP {exc.code}"
                if exc.code == 429:
                    wait = min(30.0, 4.0 * (2 ** attempt))
                    time.sleep(wait)
                    continue
                if exc.code in (401, 403):
                    return FetchResult(
                        ok=False, url=url, fetched_at=utcnow_iso(), status=exc.code,
                        error=f"HTTP {exc.code} (check API key / plan)",
                    )
                if exc.code == 404:
                    return FetchResult(
                        ok=False, url=url, fetched_at=utcnow_iso(), status=404,
                        error="HTTP 404 (not found)",
                    )
                time.sleep(min(10.0, 2.0 * (attempt + 1)))
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = f"network error: {exc}"
                time.sleep(min(10.0, 2.0 * (attempt + 1)))
        return FetchResult(
            ok=False, url=url, fetched_at=utcnow_iso(), error=last_error or "request failed"
        )
