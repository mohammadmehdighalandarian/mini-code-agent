"""Command line entry point. Same pipeline as the GUI, used for testing.

The API key is read from the DEEPSEEK_API_KEY environment variable only.

Examples:
    python cli.py check-api
    python cli.py preprocess --doc inputs/Architecture_Documentation.md \
        --views inputs/Architecture_View.md --out output/spec.json
    python cli.py run --doc inputs/Architecture_Documentation.md \
        --views inputs/Architecture_View.md --out output/run1
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agent.config import AgentConfig, get_api_key, is_peak
from agent.llm import CostTracker, DeepSeekClient
from agent.loop import format_event
from agent.pipeline import run_pipeline
from agent.preprocess import compact_json, estimate_tokens, preprocess


def cmd_preprocess(args: argparse.Namespace) -> int:
    spec = preprocess(Path(args.doc), Path(args.views), Path(args.out))
    views = spec["views"]
    state_machine = views["state_machine"]
    print(f"Wrote {args.out}")
    print(f"  classes:     {', '.join(c['name'] for c in views['classes'])}")
    print(f"  states:      {', '.join(state_machine['states'])} "
          f"({len(state_machine['transitions'])} transitions)")
    print(f"  use cases:   {len(views['use_cases']['cases'])}")
    print(f"  sequences:   {len(views['sequences'])}")
    print(f"  diagrams:    {len(views['diagrams'])}")
    print(f"  size:        about {estimate_tokens(compact_json(spec))} tokens (compact)")
    return 0


CHECK_TOOL = [{"type": "function", "function": {
    "name": "get_secret_number",
    "description": "Returns the secret number.",
    "parameters": {"type": "object", "properties": {}}}}]


def check_api(client: DeepSeekClient) -> list[str]:
    """Two tiny calls that test tool calling and the reasoning_content round trip."""
    messages: list[dict] = [{"role": "user", "content":
                             "Call get_secret_number, then answer with the number only."}]
    first = client.complete(messages, CHECK_TOOL, phase="check")
    lines = [f"call 1: tool_calls={[c.name for c in first.tool_calls]}, "
             f"reasoning={'yes' if first.reasoning_content else 'no'}"]
    if not first.tool_calls:
        lines.append("FAIL: the model did not call the tool.")
        return lines
    messages.append(first.to_message())
    for call in first.tool_calls:
        messages.append({"role": "tool", "tool_call_id": call.id, "content": "42"})
    second = client.complete(messages, CHECK_TOOL, phase="check")
    ok = "42" in second.content
    lines.append(f"call 2: answer={second.content.strip()!r}")
    lines.append("OK: tool calls work." if ok else "FAIL: unexpected answer.")
    return lines


def cmd_check_api(args: argparse.Namespace) -> int:
    config = AgentConfig(model=args.model, max_tokens=2000, budget_usd=0.05)
    if args.base_url:
        config.base_url = args.base_url
    if args.no_thinking:
        config.thinking = False
    tracker = CostTracker(config.model, config.budget_usd)
    client = DeepSeekClient(get_api_key(None), config, tracker)
    print(f"model={config.model} base_url={config.base_url} thinking={config.thinking}")
    lines = check_api(client)
    print("\n".join(lines))
    totals = tracker.totals()
    print(f"tokens: hit={totals.cache_hit} miss={totals.cache_miss} out={totals.output}; "
          f"cost at official prices: {tracker.total_cost:.5f} USD")
    return 0 if lines[-1].startswith("OK") else 1


def cmd_run(args: argparse.Namespace) -> int:
    config = AgentConfig(model=args.model, budget_usd=args.budget, reasoning_effort=args.effort)
    if args.base_url:
        config.base_url = args.base_url
    if args.no_thinking:
        config.thinking = False
    if config.budget_usd >= 1.0:
        print("Note: the task limit is 1 USD; a budget of 0.90 leaves a safety margin.")
    if is_peak():
        print("WARNING: it is DeepSeek peak time now (01:00-04:00 and 06:00-10:00 UTC, "
              "Mon-Fri). Prices are 2x. Better to run later.")
    api_key = get_api_key(None)
    tracker = CostTracker(config.model, config.budget_usd)
    client = DeepSeekClient(api_key, config, tracker)
    print(f"model={config.model} base_url={config.base_url} budget={config.budget_usd:.2f} USD")
    result = run_pipeline(Path(args.doc), Path(args.views), Path(args.out), client, tracker,
                          config, on_event=lambda record: print(format_event(record), flush=True),
                          secret=api_key)
    print(f"\nStatus: {result.status}. Tests passed: {result.tests_passed}. "
          f"Total cost: {result.total_cost:.4f} USD")
    print(f"Game: {result.game_dir}\nReport: {result.report_path}")
    return 0 if result.status == "ok" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cli.py", description="mini-code-agent")
    sub = parser.add_subparsers(dest="command", required=True)

    pre = sub.add_parser("preprocess", help="inputs -> spec.json (no LLM, free)")
    pre.add_argument("--doc", required=True, help="architecture document (.md)")
    pre.add_argument("--views", required=True, help="architecture views with PlantUML (.md)")
    pre.add_argument("--out", default="output/spec.json", help="where to write spec.json")
    pre.set_defaults(func=cmd_preprocess)

    check = sub.add_parser("check-api", help="2 tiny real calls to test tool calling")
    check.add_argument("--model", default="deepseek-v4-pro")
    check.add_argument("--base-url", default="", help="default: DEEPSEEK_BASE_URL or official")
    check.add_argument("--no-thinking", action="store_true")
    check.set_defaults(func=cmd_check_api)

    run = sub.add_parser("run", help="the full pipeline: spec -> plan -> build -> test/fix -> report")
    run.add_argument("--doc", required=True, help="architecture document (.md)")
    run.add_argument("--views", required=True, help="architecture views with PlantUML (.md)")
    run.add_argument("--out", required=True, help="output folder for this run, e.g. output/run1")
    run.add_argument("--budget", type=float, default=0.90, help="stop before passing this (USD)")
    run.add_argument("--model", default="deepseek-v4-pro")
    run.add_argument("--base-url", default="", help="default: DEEPSEEK_BASE_URL or official")
    run.add_argument("--effort", default="high", choices=["low", "high", "max"],
                     help="reasoning effort in thinking mode")
    run.add_argument("--no-thinking", action="store_true")
    run.set_defaults(func=cmd_run)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileExistsError, FileNotFoundError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
