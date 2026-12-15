"""Tests for agent/loop.py: the agent loop, its stop rules and the run log. No network."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from agent.config import AgentConfig
from agent.llm import CostTracker, DeepSeekClient
from agent.loop import AgentLoop, RunLogger, format_event, short_args
from agent.prompts import SYSTEM_PROMPT
from agent.tools import TOOL_SCHEMAS, ToolBox
from tests.fakes import FakeSDK, fake_raw_response, tool_call

SECRET = "sk-test-secret-123"


def make_loop(tmp_path: Path, responses: list, budget: float = 0.90, max_tokens: int = 1000,
              events: list | None = None, stop: threading.Event | None = None):
    config = AgentConfig(budget_usd=budget, max_tokens=max_tokens)
    tracker = CostTracker(config.model, config.budget_usd)
    sdk = FakeSDK(responses)
    client = DeepSeekClient(SECRET, config, tracker, sdk_client=sdk)
    logger = RunLogger(tmp_path / "run_log.jsonl", events.append if events is not None else None,
                       secret=SECRET)
    toolbox = ToolBox(tmp_path / "project")
    return AgentLoop(client, toolbox, tracker, logger, stop), sdk, toolbox, tracker


def start() -> list[dict]:
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "build it"}]


def write_call(call_id: str, path: str, content: str = "x = 1\n"):
    return tool_call(call_id, "write_file", json.dumps({"path": path, "content": content}))


def test_runs_tools_until_the_model_is_done(tmp_path: Path) -> None:
    events: list = []
    loop, sdk, toolbox, _ = make_loop(tmp_path, [
        fake_raw_response(tool_calls=[write_call("c1", "a.py"), write_call("c2", "b.py")]),
        fake_raw_response(content="All files written."),
    ], events=events)
    result = loop.run("build", start(), TOOL_SCHEMAS, max_steps=10)
    assert result.status == "done"
    assert result.steps == 2
    assert result.final_text == "All files written."
    assert (toolbox.root / "a.py").is_file() and (toolbox.root / "b.py").is_file()
    assert [e["event"] for e in events] == ["step", "step"]
    assert [t["tool"] for t in events[0]["tools"]] == ["write_file", "write_file"]


def test_history_keeps_reasoning_and_tool_pairs(tmp_path: Path) -> None:
    loop, sdk, _, _ = make_loop(tmp_path, [
        fake_raw_response(tool_calls=[write_call("c1", "a.py")], reasoning="plan: write a.py"),
        fake_raw_response(content="done"),
    ])
    loop.run("build", start(), TOOL_SCHEMAS, max_steps=10)
    second_request = sdk.requests[1]["messages"]
    assistant = second_request[2]
    # DeepSeek thinking mode with tools: earlier reasoning_content must be sent back.
    assert assistant["role"] == "assistant"
    assert assistant["reasoning_content"] == "plan: write a.py"
    assert assistant["tool_calls"][0]["id"] == "c1"
    # Every tool message follows its assistant message and has the same id.
    assert second_request[3] == {"role": "tool", "tool_call_id": "c1",
                                 "content": "Wrote a.py (6 bytes)"}


def test_stops_at_max_steps(tmp_path: Path) -> None:
    responses = [fake_raw_response(tool_calls=[tool_call(f"c{i}", "list_dir", "{}")])
                 for i in range(5)]
    loop, sdk, _, _ = make_loop(tmp_path, responses)
    result = loop.run("build", start(), TOOL_SCHEMAS, max_steps=3)
    assert result.status == "max_steps"
    assert result.steps == 3
    assert len(sdk.requests) == 3


def test_stops_before_a_call_that_could_pass_the_budget(tmp_path: Path) -> None:
    # The first call reports 1M output tokens (about 2 USD), so the guard
    # must stop before the second call, at peak and off-peak time.
    loop, sdk, _, tracker = make_loop(tmp_path, [
        fake_raw_response(tool_calls=[tool_call("c1", "list_dir", "{}")], output=1_000_000),
        fake_raw_response(content="never sent"),
    ])
    result = loop.run("build", start(), TOOL_SCHEMAS, max_steps=10)
    assert result.status == "budget"
    assert result.steps == 1
    assert len(sdk.requests) == 1
    assert "budget" in result.message


def test_zero_budget_makes_no_call(tmp_path: Path) -> None:
    loop, sdk, _, _ = make_loop(tmp_path, [fake_raw_response(content="x")], budget=0.0)
    result = loop.run("plan", start(), TOOL_SCHEMAS, max_steps=5)
    assert result.status == "budget"
    assert sdk.requests == []


def test_stop_button(tmp_path: Path) -> None:
    stop = threading.Event()
    stop.set()
    loop, sdk, _, _ = make_loop(tmp_path, [fake_raw_response(content="x")], stop=stop)
    result = loop.run("build", start(), TOOL_SCHEMAS, max_steps=5)
    assert result.status == "stopped"
    assert sdk.requests == []


def test_same_error_three_times_stops(tmp_path: Path) -> None:
    bad = '{"path": "missing.py"}'
    responses = [fake_raw_response(tool_calls=[tool_call(f"c{i}", "read_file", bad)])
                 for i in range(5)]
    loop, sdk, _, _ = make_loop(tmp_path, responses)
    result = loop.run("build", start(), TOOL_SCHEMAS, max_steps=10)
    assert result.status == "repeated_error"
    assert result.steps == 3
    assert "file not found" in result.message


def test_different_errors_do_not_stop(tmp_path: Path) -> None:
    responses = [fake_raw_response(tool_calls=[tool_call(f"c{i}", "read_file",
                                                         json.dumps({"path": f"m{i}.py"}))])
                 for i in range(4)] + [fake_raw_response(content="giving up")]
    loop, _, _, _ = make_loop(tmp_path, responses)
    assert loop.run("build", start(), TOOL_SCHEMAS, max_steps=10).status == "done"


def test_tool_not_allowed_in_phase(tmp_path: Path) -> None:
    loop, sdk, toolbox, _ = make_loop(tmp_path, [
        fake_raw_response(tool_calls=[tool_call("c1", "run_command", '{"command": "pytest"}')]),
        fake_raw_response(content="ok"),
    ])
    plan_tools = [t for t in TOOL_SCHEMAS if t["function"]["name"] == "write_file"]
    loop.run("plan", start(), plan_tools, max_steps=5)
    tool_message = sdk.requests[1]["messages"][-1]
    assert tool_message["content"].startswith("ERROR: tool run_command is not available")
    # Only the allowed tool schemas were sent.
    assert [t["function"]["name"] for t in sdk.requests[0]["tools"]] == ["write_file"]


def test_api_error_ends_the_phase(tmp_path: Path) -> None:
    loop, _, _, _ = make_loop(tmp_path, [])  # FakeSDK raises: no more responses
    result = loop.run("build", start(), TOOL_SCHEMAS, max_steps=5)
    assert result.status == "error"


def test_log_is_json_lines_without_secret_or_file_content(tmp_path: Path) -> None:
    content = f"KEY = '{SECRET}'\n" + "y = 2\n" * 200
    loop, _, _, _ = make_loop(tmp_path, [
        fake_raw_response(tool_calls=[write_call("c1", "conf.py", content)], content=SECRET),
        fake_raw_response(content="done"),
    ])
    loop.run("build", start(), TOOL_SCHEMAS, max_steps=5)
    text = (tmp_path / "run_log.jsonl").read_text(encoding="utf-8")
    records = [json.loads(line) for line in text.splitlines()]
    assert len(records) == 2
    assert SECRET not in text
    assert "y = 2" not in text  # file content is not logged
    first = records[0]
    assert first["tools"][0]["args"] == f"conf.py ({len(content)} chars)"
    assert {"phase", "step", "tokens_in", "tokens_out", "cost_so_far"} <= set(first)
    assert first["cost_so_far"] > 0


def test_short_args_and_format_event() -> None:
    assert short_args("run_command", '{"command": "py_compile", "target": "a.py"}') == "py_compile a.py"
    assert short_args("todo_write", '{"todos": [{"task": "a", "status": "done"}]}') == "1 tasks"
    assert short_args("read_file", "not json") == "not json"
    line = format_event({"event": "step", "phase": "build", "step": 2,
                         "tools": [{"tool": "write_file", "args": "a.py (5 chars)"}],
                         "tokens_in": 100, "tokens_out": 20, "cost_so_far": 0.0123})
    assert line == "[build 2] write_file(a.py (5 chars)) | in 100 out 20 tok | 0.0123 USD"


def cut_response() -> dict:
    # All output tokens went to reasoning: no content, no tool call.
    raw = fake_raw_response(content="", reasoning="long thinking ...", output=1000)
    raw["choices"][0]["finish_reason"] = "length"
    return raw


def test_cut_answer_is_not_done(tmp_path: Path) -> None:
    # Found in a real run: the build phase ended after 1 step because the
    # answer was cut by max_tokens, and the loop took it as "done".
    loop, sdk, toolbox, _ = make_loop(tmp_path, [
        cut_response(),
        fake_raw_response(tool_calls=[write_call("c1", "a.py")]),
        fake_raw_response(content="done"),
    ])
    result = loop.run("build", start(), TOOL_SCHEMAS, max_steps=10)
    assert result.status == "done"
    assert result.steps == 3
    assert (toolbox.root / "a.py").is_file()
    second = sdk.requests[1]["messages"]
    assert second[2]["role"] == "assistant"
    assert second[2]["reasoning_content"] == "long thinking ..."  # still sent back
    assert second[3]["role"] == "user" and "output limit" in second[3]["content"]


def test_three_cut_answers_stop_the_phase(tmp_path: Path) -> None:
    loop, sdk, _, _ = make_loop(tmp_path, [cut_response() for _ in range(5)])
    result = loop.run("build", start(), TOOL_SCHEMAS, max_steps=10)
    assert result.status == "output_limit"
    assert len(sdk.requests) == 3


def test_format_run_start_and_end() -> None:
    start_line = format_event({"event": "run_start", "model": "deepseek-v4-pro",
                               "base_url": "https://api.deepseek.com", "budget_usd": 0.9})
    assert start_line == "Start: model deepseek-v4-pro, API https://api.deepseek.com, budget 0.90 USD"
    end_line = format_event({"event": "run_end", "status": "ok", "total_cost": 0.1234})
    assert end_line == "Run ended: ok, total cost 0.1234 USD"
