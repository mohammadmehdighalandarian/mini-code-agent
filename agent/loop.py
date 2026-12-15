"""The agent loop: model -> tool calls -> results -> model, until a stop rule.

Stop rules (docs/DESIGN.md, section 3):
1. done:           the model answers with no tool call
2. max_steps:      the phase used all its steps
3. budget:         the next call could pass the budget (checked before the call)
4. stopped:        the user pressed Stop (a threading.Event)
5. repeated_error: the same tool error 3 times in a row
6. output_limit:   3 answers in a row cut by max_tokens with no tool call
                   (one cut answer is not "done": the model is asked to go on)
Any other error (for example the API is down) ends the phase with "error".
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agent.config import redact
from agent.llm import BudgetExceeded, ChatClient, CostTracker
from agent.tools import ToolBox

EventCallback = Callable[[dict[str, Any]], None]

REPEATED_ERROR_LIMIT = 3
CUT_LIMIT = 3  # answers cut by max_tokens in a row
CUT_MESSAGE = ("Your last answer hit the output limit before it finished, so nothing was done. "
               "Think less and act sooner: write one or two files per answer with tool calls. "
               "Continue the task.")
SHORT_TEXT = 200  # characters of arguments and results kept in the log


# ---------------------------------------------------------------------------
# Logging: one JSON object per line in run_log.jsonl, and the same dict to a
# callback (the GUI shows it, the CLI prints it).
# ---------------------------------------------------------------------------

class RunLogger:
    def __init__(self, path: Path | None, callback: EventCallback | None = None,
                 secret: str | None = None) -> None:
        self.path = path
        self.callback = callback
        self.secret = secret
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")  # a new log for every run

    def log(self, event: str, **data: Any) -> dict[str, Any]:
        record = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "event": event, **data}
        line = redact(json.dumps(record, ensure_ascii=False), self.secret)
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        record = json.loads(line)  # the callback also gets the redacted version
        if self.callback is not None:
            self.callback(record)
        return record


def short(text: str, limit: int = SHORT_TEXT) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + "..."


def short_args(name: str, arguments: str) -> str:
    """Arguments for the log. File content is never logged in full."""
    try:
        args = json.loads(arguments)
    except json.JSONDecodeError:
        return short(arguments)
    if not isinstance(args, dict):
        return short(arguments)
    if name == "write_file":
        return f"{args.get('path')} ({len(str(args.get('content', '')))} chars)"
    if name == "edit_file":
        return f"{args.get('path')}"
    if name == "todo_write":
        return f"{len(args.get('todos') or [])} tasks"
    if name == "run_command":
        return f"{args.get('command')} {args.get('target', '')}".strip()
    return short(json.dumps(args, ensure_ascii=False))


def format_event(record: dict[str, Any]) -> str:
    """One readable line for a log record (used by the CLI and the GUI)."""
    event = record.get("event")
    if event == "step":
        tools = ", ".join(f"{t['tool']}({t['args']})" for t in record.get("tools", [])) or "no tool"
        return (f"[{record['phase']} {record['step']}] {tools} | in {record['tokens_in']} "
                f"out {record['tokens_out']} tok | {record['cost_so_far']:.4f} USD")
    if event == "phase_start":
        return f"=== {record['phase']} ==="
    if event == "phase_end":
        return (f"=== {record['phase']} ended: {record['status']} after {record['steps']} steps, "
                f"{record['cost_so_far']:.4f} USD so far ===")
    if event == "tests":
        state = "PASSED" if record["passed"] else "FAILED"
        return f"tests ({record['strategy']}): {state} - {record['summary']}"
    if event == "run_start":
        return (f"Start: model {record['model']}, API {record['base_url']}, "
                f"budget {record['budget_usd']:.2f} USD")
    if event == "run_end":
        return f"Run ended: {record['status']}, total cost {record['total_cost']:.4f} USD"
    if event == "error":
        return f"ERROR: {record.get('message')}"
    rest = {k: v for k, v in record.items() if k not in ("time", "event")}
    return f"{event}: {json.dumps(rest, ensure_ascii=False)}"


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------

@dataclass
class LoopResult:
    status: str  # done, max_steps, budget, stopped, repeated_error, output_limit, error
    steps: int
    final_text: str = ""
    message: str = ""
    messages: list[dict[str, Any]] = field(default_factory=list)


class AgentLoop:
    def __init__(self, client: ChatClient, toolbox: ToolBox, tracker: CostTracker,
                 logger: RunLogger, stop_event: threading.Event | None = None) -> None:
        self.client = client
        self.toolbox = toolbox
        self.tracker = tracker
        self.logger = logger
        self.stop_event = stop_event or threading.Event()

    def run(self, phase: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
            max_steps: int) -> LoopResult:
        allowed = {t["function"]["name"] for t in tools}
        last_error = ""
        error_count = 0
        cut_count = 0
        step = 0

        while step < max_steps:
            if self.stop_event.is_set():
                return LoopResult("stopped", step, message="Stopped by the user.", messages=messages)
            try:
                response = self.client.complete(messages, tools, phase=phase)
            except BudgetExceeded as error:
                return LoopResult("budget", step, message=str(error), messages=messages)
            except Exception as error:  # API down, bad key, network ...
                return LoopResult("error", step, message=f"{error.__class__.__name__}: {error}",
                                  messages=messages)
            step += 1

            # Keep the whole assistant message, with reasoning_content and
            # tool_calls: DeepSeek needs it back in the next request.
            messages.append(response.to_message())

            tool_logs: list[dict[str, str]] = []
            for call in response.tool_calls:
                if call.name not in allowed:
                    result = f"ERROR: tool {call.name} is not available in the {phase} phase"
                else:
                    result = self.toolbox.run(call.name, call.arguments)
                # Every tool call gets exactly one tool message with its id.
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
                tool_logs.append({"tool": call.name, "args": short_args(call.name, call.arguments),
                                  "result": short(result, 120)})
                if result.startswith("ERROR"):
                    error_count = error_count + 1 if result == last_error else 1
                    last_error = result
                else:
                    error_count, last_error = 0, ""

            usage = response.usage
            self.logger.log("step", phase=phase, step=step, tools=tool_logs,
                            text=short(response.content), finish_reason=response.finish_reason,
                            tokens_in=usage.input, cache_hit=usage.cache_hit,
                            tokens_out=usage.output, cost_so_far=round(self.tracker.total_cost, 6))

            if not response.tool_calls:
                if response.finish_reason != "length":
                    return LoopResult("done", step, final_text=response.content, messages=messages)
                # The answer was cut by max_tokens (for example all of it was
                # reasoning). That is not "done": ask the model to go on.
                cut_count += 1
                if cut_count >= CUT_LIMIT:
                    return LoopResult("output_limit", step, messages=messages, message=(
                        f"{cut_count} answers in a row were cut by the output limit."))
                messages.append({"role": "user", "content": CUT_MESSAGE})
                continue
            cut_count = 0
            if error_count >= REPEATED_ERROR_LIMIT:
                return LoopResult("repeated_error", step,
                                  message=f"The same tool error {error_count} times: {short(last_error)}",
                                  messages=messages)

        return LoopResult("max_steps", step, message=f"Used all {max_steps} steps.", messages=messages)
