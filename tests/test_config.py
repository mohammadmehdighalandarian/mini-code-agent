"""Tests for agent/config.py: peak hours, prices, API key."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from agent.config import (
    OFFICIAL_BASE_URL,
    AgentConfig,
    get_api_key,
    is_peak,
    price_for,
    redact,
)


def utc(day: int, hour: int, minute: int = 0) -> datetime:
    # December 2026: the 14th is a Monday, the 12th is a Saturday.
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


@pytest.mark.parametrize("when, expected", [
    (utc(14, 0, 59), False),   # Monday, just before 01:00
    (utc(14, 1, 0), True),     # Monday 01:00, peak starts
    (utc(14, 3, 59), True),
    (utc(14, 4, 0), False),    # peak ends at 04:00
    (utc(14, 6, 0), True),
    (utc(14, 9, 59), True),
    (utc(14, 10, 0), False),
    (utc(14, 20, 0), False),
    (utc(12, 7, 0), False),    # Saturday is always off-peak
    (utc(13, 2, 0), False),    # Sunday too
])
def test_is_peak(when: datetime, expected: bool) -> None:
    assert is_peak(when) is expected


def test_is_peak_converts_other_time_zones() -> None:
    from datetime import timedelta

    italy = timezone(timedelta(hours=1))
    # 08:00 in Italy on a Monday is 07:00 UTC: peak.
    assert is_peak(datetime(2026, 12, 14, 8, 0, tzinfo=italy)) is True


def test_prices() -> None:
    pro = price_for("deepseek-v4-pro")
    assert (pro.cache_hit, pro.cache_miss, pro.output) == (0.022, 0.66, 1.98)
    assert price_for("deepseek-v4.1-flash") == price_for("deepseek-flash")
    # An unknown model uses the Pro price, which is the safe (higher) one.
    assert price_for("something-new") == pro


def test_default_config_uses_official_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPSEEK_BASE_URL", raising=False)
    config = AgentConfig()
    assert config.base_url == OFFICIAL_BASE_URL
    assert config.model == "deepseek-v4-pro"
    assert config.budget_usd == 0.90


def test_base_url_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://gateway.example/v1")
    assert AgentConfig().base_url == "https://gateway.example/v1"


def test_api_key_from_argument_or_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ValueError):
        get_api_key(None)
    assert get_api_key(" typed-key ") == "typed-key"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-key")
    assert get_api_key(None) == "env-key"


def test_redact() -> None:
    assert redact("key is abc12345 here", "abc12345") == "key is *** here"
    assert redact("nothing", None) == "nothing"
