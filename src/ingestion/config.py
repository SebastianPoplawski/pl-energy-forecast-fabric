"""
Configuration loader for the ingestion function.

Reads all runtime configuration from environment variables and exposes
it as a frozen dataclass. Fails fast on cold start if anything is
missing — better than a KeyError mid-invocation.

In production: env vars are populated by Bicep app settings, with
sensitive values sourced from Key Vault references.

In local dev (func start): env vars come from local.settings.json,
which is gitignored.

Runtime: Python 3.11 on Azure Functions v4 (Flex Consumption).
"""

from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True, slots=True)
class AppConfig:
    """
    All runtime configuration for the ingestion function.

    Construct via `AppConfig.from_env()`. Treat as immutable after that.
    """

    # PSE API
    pse_base_url: str

    # OneLake / Fabric Lakehouse target
    fabric_workspace_name: str
    fabric_lakehouse_name: str

    # Bronze layout
    bronze_root: str  # e.g. "Files/bronze"

    # Ingestion window — how many days to fetch on each run.
    # See docs/architecture.md: we fetch yesterday + today + tomorrow
    # for idempotent overlap. Configurable in case we want to backfill.
    days_back: int  # how many days before today to include (inclusive)
    days_forward: int  # how many days after today to include (inclusive)

    @classmethod
    def from_env(cls) -> AppConfig:
        return cls(
            pse_base_url=_required_str("PSE_BASE_URL"),
            fabric_workspace_name=_required_str("FABRIC_WORKSPACE_NAME"),
            fabric_lakehouse_name=_required_str("FABRIC_LAKEHOUSE_NAME"),
            bronze_root=_optional_str("BRONZE_ROOT", default="Files/bronze"),
            days_back=_optional_int("INGEST_DAYS_BACK", default=1),
            days_forward=_optional_int("INGEST_DAYS_FORWARD", default=1),
        )


def _required_str(key: str) -> str:
    value = os.environ.get(key)
    if not value or not value.strip():
        raise ConfigError(f"Required env var {key!r} is missing or empty.")
    return value.strip()


def _optional_str(key: str, *, default: str) -> str:
    value = os.environ.get(key)
    return value.strip() if value and value.strip() else default


def _optional_int(key: str, *, default: int) -> int:
    raw = os.environ.get(key)
    if not raw or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ConfigError(
            f"Env var {key!r} must be an integer, got {raw!r}."
        ) from exc
