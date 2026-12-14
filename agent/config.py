"""Settings for the agent: model, API address, prices, budget and limits.

The API key is NOT a setting. It is never stored here or on disk.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

OFFICIAL_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-v4-pro"


@dataclass(frozen=True)
class Price:
    """USD per 1 million tokens, at off-peak time. Peak time is 2x."""

    cache_hit: float
    cache_miss: float
    output: float


# From https://api-docs.deepseek.com/quick_start/pricing (checked 11 Dec 2026).
# The cost tracker always uses these official prices, also when the requests
# go through another base URL.
PRICES: dict[str, Price] = {
    "deepseek-v4-pro": Price(cache_hit=0.022, cache_miss=0.66, output=1.98),
    "deepseek-flash": Price(cache_hit=0.003, cache_miss=0.15, output=0.6),
}
# Other names for the same models.
MODEL_ALIASES: dict[str, str] = {
    "deepseek-v4.1-flash": "deepseek-flash",
    "deepseek-v4-flash": "deepseek-flash",
}

PEAK_MULTIPLIER = 2.0
# Peak hours in UTC, Monday to Friday: 01:00-04:00 and 06:00-10:00.
PEAK_HOURS_UTC: tuple[tuple[int, int], ...] = ((1, 4), (6, 10))


def price_for(model: str) -> Price:
    """Price table for a model. Unknown models use the Pro price (the higher one)."""
    name = MODEL_ALIASES.get(model, model)
    return PRICES.get(name, PRICES["deepseek-v4-pro"])


def is_peak(when: datetime | None = None) -> bool:
    """True if `when` (default: now) is in DeepSeek's peak hours.

    Chinese public holidays are off-peak, but we do not track them. On those
    days we count the peak price, so the real cost can only be lower.
    """
    when = when or datetime.now(timezone.utc)
    when = when.astimezone(timezone.utc)
    if when.weekday() >= 5:  # Saturday, Sunday
        return False
    return any(start <= when.hour < end for start, end in PEAK_HOURS_UTC)


@dataclass
class AgentConfig:
    """All settings of one run. The GUI and the CLI fill this in."""

    model: str = DEFAULT_MODEL
    base_url: str = field(default_factory=lambda: os.environ.get("DEEPSEEK_BASE_URL", OFFICIAL_BASE_URL))
    budget_usd: float = 0.90
    max_tokens: int = 16_000            # per model call
    thinking: bool = True               # DeepSeek thinking mode
    reasoning_effort: str = "high"      # low, high or max
    request_timeout_s: float = 300.0
    max_retries: int = 2                # done by the openai SDK
    max_steps: dict[str, int] = field(default_factory=lambda: {
        "plan": 6, "build": 40, "fix": 15})
    max_fix_rounds: int = 2
    tool_result_limit: int = 8_000      # characters
    max_file_bytes: int = 200_000
    command_timeout_s: int = 60
    install_timeout_s: int = 300


def get_api_key(explicit: str | None = None) -> str:
    """The key comes from the GUI field or from the DEEPSEEK_API_KEY env variable."""
    key = (explicit or os.environ.get("DEEPSEEK_API_KEY", "")).strip()
    if not key:
        raise ValueError("No API key. Type it in the GUI or set DEEPSEEK_API_KEY.")
    return key


def redact(text: str, secret: str | None) -> str:
    """Hide a secret in text before it goes to a log."""
    if secret and len(secret) >= 4:
        return text.replace(secret, "***")
    return text
