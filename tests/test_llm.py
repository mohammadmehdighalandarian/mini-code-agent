"""Tests for agent/llm.py: usage parsing, cost math, budget guard, client. No network."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from agent.config import AgentConfig, price_for
from agent.llm import (
    BudgetExceeded,
    CostTracker,
    DeepSeekClient,
    Usage,
    call_cost,
    estimate_tokens,
    parse_response,
    parse_usage,
)
from tests.fakes import FakeSDK, fake_raw_response, tool_call

OFF_PEAK = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)  # Saturday
PEAK = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)       # Monday 07:00


# --- usage ------------------------------------------------------------------

def test_parse_usage_deepseek_format() -> None:
    usage = parse_usage({"prompt_tokens": 1000, "completion_tokens": 300,
                         "prompt_cache_hit_tokens": 800, "prompt_cache_miss_tokens": 200,
                         "completion_tokens_details": {"reasoning_tokens": 120}})
    assert usage == Usage(cache_hit=800, cache_miss=200, output=300, reasoning=120)
    assert usage.input == 1000


def test_parse_usage_openai_format() -> None:
    # Some gateways only send prompt_tokens_details.cached_tokens.
    usage = parse_usage({"prompt_tokens": 1000, "completion_tokens": 300,
                         "prompt_tokens_details": {"cached_tokens": 600}})
    assert usage == Usage(cache_hit=600, cache_miss=400, output=300)


def test_parse_usage_missing() -> None:
    assert parse_usage(None) == Usage()


# --- cost -------------------------------------------------------------------

def test_call_cost_off_peak_and_peak() -> None:
    price = price_for("deepseek-v4-pro")
    usage = Usage(cache_hit=1_000_000, cache_miss=1_000_000, output=1_000_000)
    assert call_cost(usage, price, peak=False) == pytest.approx(0.022 + 0.66 + 1.98)
    assert call_cost(usage, price, peak=True) == pytest.approx(2 * (0.022 + 0.66 + 1.98))


def test_cache_hits_are_much_cheaper() -> None:
    price = price_for("deepseek-v4-pro")
    hit = call_cost(Usage(cache_hit=100_000), price, peak=False)
    miss = call_cost(Usage(cache_miss=100_000), price, peak=False)
    assert miss / hit == pytest.approx(30, rel=0.01)


def test_tracker_totals_and_phases() -> None:
    tracker = CostTracker("deepseek-v4-pro", budget_usd=0.90)
    tracker.record("plan", Usage(cache_miss=10_000, output=2_000), OFF_PEAK)
    tracker.record("build", Usage(cache_hit=50_000, cache_miss=5_000, output=8_000), PEAK)
    plan_cost = (10_000 * 0.66 + 2_000 * 1.98) / 1e6
    build_cost = 2 * (50_000 * 0.022 + 5_000 * 0.66 + 8_000 * 1.98) / 1e6
    assert tracker.cost_by_phase() == {"plan": pytest.approx(plan_cost),
                                       "build": pytest.approx(build_cost)}
    assert tracker.total_cost == pytest.approx(plan_cost + build_cost)
    assert tracker.totals() == Usage(cache_hit=50_000, cache_miss=15_000, output=10_000)
    assert [r.peak for r in tracker.records] == [False, True]


# --- budget guard -----------------------------------------------------------

def test_budget_allows_a_small_call() -> None:
    tracker = CostTracker("deepseek-v4-pro", budget_usd=0.90)
    tracker.check_budget(input_tokens=10_000, max_tokens=16_000, when=OFF_PEAK)  # no error


def test_budget_stops_before_passing_the_limit() -> None:
    tracker = CostTracker("deepseek-v4-pro", budget_usd=0.90)
    tracker.record("build", Usage(cache_miss=1_000_000, output=100_000), OFF_PEAK)  # 0.858 USD
    with pytest.raises(BudgetExceeded):
        tracker.check_budget(input_tokens=50_000, max_tokens=16_000, when=OFF_PEAK)


def test_budget_is_stricter_at_peak_time() -> None:
    tracker = CostTracker("deepseek-v4-pro", budget_usd=0.10)
    # Worst case off-peak: 20k*0.66 + 16k*1.98 = 0.045 USD -> fits.
    tracker.check_budget(20_000, 16_000, when=OFF_PEAK)
    # At peak it is 0.090 USD; with 0.02 already spent it does not fit.
    tracker.record("plan", Usage(cache_miss=30_000), OFF_PEAK)  # 0.0198 USD
    with pytest.raises(BudgetExceeded):
        tracker.check_budget(20_000, 16_000, when=PEAK)


def test_estimate_tokens_grows_with_messages() -> None:
    small = estimate_tokens([{"role": "user", "content": "hi"}])
    big = estimate_tokens([{"role": "user", "content": "x" * 3000}])
    assert big > small and big >= 1000


# --- response parsing -------------------------------------------------------

def test_parse_response_keeps_reasoning_and_tool_calls() -> None:
    raw = fake_raw_response(tool_calls=[tool_call("c1", "read_file", '{"path": "a.py"}')],
                            reasoning="I should read a.py")
    response = parse_response(raw)
    assert response.reasoning_content == "I should read a.py"
    assert response.tool_calls[0].name == "read_file"
    message = response.to_message()
    # DeepSeek needs reasoning_content back in the history when tools are used.
    assert message["reasoning_content"] == "I should read a.py"
    assert message["tool_calls"][0]["function"]["arguments"] == '{"path": "a.py"}'


def test_to_message_without_tool_calls() -> None:
    message = parse_response(fake_raw_response(content="Done.")).to_message()
    assert message["content"] == "Done."
    assert "tool_calls" not in message


# --- client -----------------------------------------------------------------

def make_client(responses: list, budget: float = 0.90, thinking: bool = True):
    config = AgentConfig(budget_usd=budget, thinking=thinking, max_tokens=1000)
    tracker = CostTracker(config.model, config.budget_usd)
    sdk = FakeSDK(responses)
    return DeepSeekClient("fake-key", config, tracker, sdk_client=sdk), sdk, tracker


def test_client_sends_thinking_and_tools_and_records_cost() -> None:
    client, sdk, tracker = make_client([fake_raw_response(content="ok", miss=1000, output=100)])
    tools = [{"type": "function", "function": {"name": "x", "parameters": {}}}]
    response = client.complete([{"role": "user", "content": "hi"}], tools, phase="plan")

    request = sdk.requests[0]
    assert request["model"] == "deepseek-v4-pro"
    assert request["tools"] == tools
    assert request["max_tokens"] == 1000
    assert request["extra_body"] == {"thinking": {"type": "enabled"}}
    assert request["reasoning_effort"] == "high"
    assert "temperature" not in request  # ignored in thinking mode anyway
    assert response.content == "ok"
    assert len(tracker.records) == 1 and tracker.records[0].phase == "plan"
    assert tracker.total_cost > 0


def test_client_can_turn_thinking_off() -> None:
    client, sdk, _ = make_client([fake_raw_response(content="ok")], thinking=False)
    client.complete([{"role": "user", "content": "hi"}], None, phase="plan")
    assert sdk.requests[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "reasoning_effort" not in sdk.requests[0]
    assert "tools" not in sdk.requests[0]


def test_client_does_not_call_when_over_budget() -> None:
    client, sdk, _ = make_client([fake_raw_response(content="ok")], budget=0.0001)
    with pytest.raises(BudgetExceeded):
        client.complete([{"role": "user", "content": "hi"}], None, phase="plan")
    assert sdk.requests == []  # the API was never called


def test_cli_check_api_round_trip() -> None:
    from cli import check_api

    client, sdk, _ = make_client([
        fake_raw_response(tool_calls=[tool_call("c1", "get_secret_number", "{}")],
                          reasoning="I need the tool"),
        fake_raw_response(content="42"),
    ])
    lines = check_api(client)
    assert lines[-1] == "OK: tool calls work."
    second_request = sdk.requests[1]["messages"]
    # The reasoning of call 1 is sent back in call 2.
    assert second_request[1]["reasoning_content"] == "I need the tool"
    assert second_request[2] == {"role": "tool", "tool_call_id": "c1", "content": "42"}
