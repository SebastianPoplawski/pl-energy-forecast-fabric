"""
PSE API client for pl-energy-forecast-fabric.

Wraps the two endpoints we ingest in W1:
- /api/rce-pln  — day-ahead clearing prices, 15-min, PLN/MWh
- /api/kse-load — realized + forecast system demand, 15-min, MW

See docs/PSE-API-NOTES.md for the full API characterization.

Runtime: Python 3.11 on Azure Functions v4 (Flex Consumption).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterator
from urllib.parse import urlencode

import httpx
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

logger = logging.getLogger(__name__)

# --- Constants ---------------------------------------------------------------

DEFAULT_BASE_URL = "https://api.raporty.pse.pl/api"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_USER_AGENT = "pl-energy-forecast-fabric/0.1 (+https://github.com/)"

# Endpoints we ingest in W1. Paths are relative to base_url.
ENDPOINT_RCE_PLN = "/rce-pln"
ENDPOINT_KSE_LOAD = "/kse-load"


# --- Exceptions --------------------------------------------------------------


class PSEAPIError(Exception):
    """Base class for PSE client errors."""


class PSEClientError(PSEAPIError):
    """4xx response from PSE. Not retried — indicates a bug in our request."""

    def __init__(self, status_code: int, body: str, url: str) -> None:
        self.status_code = status_code
        self.body = body
        self.url = url
        super().__init__(
            f"PSE API returned {status_code} for {url}: {body[:300]}"
        )


class PSEServerError(PSEAPIError):
    """5xx response from PSE. Retried by tenacity."""

    def __init__(self, status_code: int, url: str) -> None:
        self.status_code = status_code
        self.url = url
        super().__init__(f"PSE API returned {status_code} for {url}")


# --- Data envelope -----------------------------------------------------------


@dataclass(frozen=True)
class PSEPage:
    """One page of an OData-flavoured response from PSE."""

    records: list[dict[str, Any]]
    next_link: str | None


# --- Client ------------------------------------------------------------------


class PSEClient:
    """
    Synchronous HTTP client for the PSE public API.

    Stateless apart from the underlying httpx client. No authentication —
    PSE's API is public read-only (see docs/PSE-API-NOTES.md §1).

    Usage:
        with PSEClient() as client:
            records = client.fetch_by_business_date(
                ENDPOINT_RCE_PLN, "2026-05-27"
            )
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = httpx.Client(
            timeout=timeout_seconds,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
        )

    def __enter__(self) -> PSEClient:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # --- Public API ----------------------------------------------------------

    def fetch_by_business_date(
        self, endpoint: str, business_date: str
    ) -> list[dict[str, Any]]:
        """
        Fetch all records for a single business_date from `endpoint`.

        Returns a list of record dicts (the concatenation of all pages).
        Empty list means PSE has not yet published data for that date —
        this is a normal case, not an error (see PSE-API-NOTES.md §7,
        "future dates" behaviour).

        Args:
            endpoint: e.g. "/rce-pln" or "/kse-load". Leading slash required.
            business_date: ISO date string, "YYYY-MM-DD" in Warsaw local time.

        Raises:
            PSEClientError: on 4xx (bug in request, not retried).
            PSEServerError: on 5xx after retries exhausted.
            httpx.HTTPError: on connection failures after retries exhausted.
        """
        filter_expr = f"business_date eq '{business_date}'"
        records: list[dict[str, Any]] = []
        for page in self._paginate(endpoint, {"$filter": filter_expr}):
            records.extend(page.records)
        logger.info(
            "pse.fetch_by_business_date.complete",
            extra={
                "endpoint": endpoint,
                "business_date": business_date,
                "record_count": len(records),
            },
        )
        return records

    # --- Internals -----------------------------------------------------------

    def _paginate(
        self, endpoint: str, params: dict[str, str]
    ) -> Iterator[PSEPage]:
        """
        Yield successive pages from `endpoint` with `params`, following
        `nextLink` until exhausted.

        First request goes to `{base_url}{endpoint}?{params}`. Subsequent
        requests use the absolute `nextLink` URL verbatim — PSE encodes
        the `$after` cursor into it and we don't reconstruct.
        """
        first_url = f"{self._base_url}{endpoint}?{urlencode(params)}"
        url: str | None = first_url
        page_index = 0
        while url is not None:
            page = self._fetch_one_page(url)
            logger.debug(
                "pse.paginate.page",
                extra={
                    "endpoint": endpoint,
                    "page_index": page_index,
                    "page_record_count": len(page.records),
                    "has_next": page.next_link is not None,
                },
            )
            yield page
            url = page.next_link
            page_index += 1

    @retry(
        retry=retry_if_exception_type(
            (PSEServerError, httpx.TransportError, httpx.TimeoutException)
        ),
        stop=stop_after_attempt(3),
        wait=wait_exponential_jitter(initial=1.0, max=4.0, jitter=0.5),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def _fetch_one_page(self, url: str) -> PSEPage:
        """
        Fetch a single page. Wrapped in tenacity for retry on 5xx and
        transport errors. 4xx errors are NOT retried — they indicate a
        bug in our request (e.g. malformed $filter).
        """
        response = self._client.get(url)

        if 500 <= response.status_code < 600:
            raise PSEServerError(response.status_code, url)
        if 400 <= response.status_code < 500:
            raise PSEClientError(response.status_code, response.text, url)
        response.raise_for_status()  # any other non-2xx

        payload = response.json()
        return PSEPage(
            records=payload.get("value", []),
            next_link=payload.get("nextLink"),
        )
