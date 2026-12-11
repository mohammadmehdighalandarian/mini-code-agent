"""Command line entry point. Same pipeline as the GUI, used for testing.

Example:
    python cli.py preprocess --doc inputs/Architecture_Documentation.md \
        --views inputs/Architecture_View.md --out output/spec.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cli.py", description="mini-code-agent")
    sub = parser.add_subparsers(dest="command", required=True)

    pre = sub.add_parser("preprocess", help="inputs -> spec.json (no LLM, free)")
    pre.add_argument("--doc", required=True, help="architecture document (.md)")
    pre.add_argument("--views", required=True, help="architecture views with PlantUML (.md)")
    pre.add_argument("--out", default="output/spec.json", help="where to write spec.json")
    pre.set_defaults(func=cmd_preprocess)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
