"""The pipeline: preprocess -> plan -> build -> test/fix -> report.

Folder layout of one run (the --out folder):
    <out>/spec.json        made by the preprocessor (no LLM)
    <out>/run_log.jsonl    one line per step
    <out>/REPORT.md        made at the end (no LLM)
    <out>/space_fractions/ the generated project. The model can only write here.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent import prompts
from agent.config import AgentConfig
from agent.llm import ChatClient, CostTracker, Usage
from agent.loop import AgentLoop, EventCallback, LoopResult, RunLogger
from agent.preprocess import compact_json, preprocess
from agent.runner import TestResult, TestRunner
from agent.tools import HIDDEN_DIRS, TOOL_SCHEMAS, ToolBox

GAME_FOLDER = "space_fractions"
PLAN_TOOLS = ("write_file", "todo_write", "list_dir")
TEST_OUTPUT_FOR_MODEL = 4_000  # characters of failing pytest output sent to the model
# The loop stops on these; after them no more LLM phases run.
HARD_STOPS = ("budget", "stopped", "error")


@dataclass
class PhaseResult:
    name: str
    status: str
    steps: int = 0
    message: str = ""


@dataclass
class RunResult:
    status: str                     # ok, tests_failed, budget, stopped, error, repeated_error, ...
    out_dir: Path
    game_dir: Path
    report_path: Path
    total_cost: float
    tests_passed: bool
    phases: list[PhaseResult] = field(default_factory=list)
    test_result: TestResult | None = None


def tools_for(names: tuple[str, ...] | None) -> list[dict[str, Any]]:
    if names is None:
        return TOOL_SCHEMAS
    return [t for t in TOOL_SCHEMAS if t["function"]["name"] in names]


def pytest_summary(result: TestResult) -> str:
    """The last non-empty line of the pytest output, e.g. '12 passed in 0.3s'."""
    lines = [line.strip() for line in result.output.splitlines() if line.strip()]
    summary = lines[-1] if lines else f"exit code {result.exit_code}"
    if result.exit_code == 5:
        summary += " (no tests were found)"
    return summary


class Pipeline:
    def __init__(self, doc: Path, views: Path, out_dir: Path, client: ChatClient,
                 tracker: CostTracker, config: AgentConfig | None = None,
                 on_event: EventCallback | None = None, stop_event: threading.Event | None = None,
                 runner: TestRunner | None = None, secret: str | None = None) -> None:
        self.doc = doc
        self.views = views
        self.out_dir = out_dir
        self.game_dir = out_dir / GAME_FOLDER
        self.client = client
        self.tracker = tracker
        self.config = config or AgentConfig()
        self.stop_event = stop_event or threading.Event()
        self.runner = runner or TestRunner(self.game_dir, timeout_s=self.config.command_timeout_s,
                                           install_timeout_s=self.config.install_timeout_s)
        self.on_event = on_event
        self.secret = secret
        self.phases: list[PhaseResult] = []
        self.test_result: TestResult | None = None
        self.started = datetime.now(timezone.utc)

    # -- helpers -------------------------------------------------------------

    def _check_out_dir(self) -> None:
        if self.game_dir.exists() and any(self.game_dir.iterdir()):
            raise FileExistsError(
                f"{self.game_dir} is not empty. Choose a new output folder for a new run.")

    def _llm_phase(self, name: str, task: dict[str, Any], tool_names: tuple[str, ...] | None,
                   max_steps: int) -> LoopResult:
        self.logger.log("phase_start", phase=name)
        messages = prompts.phase_messages(self.spec_json, task)  # fresh history per phase
        result = self.loop.run(name, messages, tools_for(tool_names), max_steps)
        self.phases.append(PhaseResult(name, result.status, result.steps,
                                       result.message or result.final_text[:300]))
        self.logger.log("phase_end", phase=name, status=result.status, steps=result.steps,
                        message=result.message, cost_so_far=round(self.tracker.total_cost, 6))
        return result

    def _run_tests(self, label: str) -> TestResult:
        result = self.runner.run()
        self.test_result = result
        self.logger.log("tests", label=label, passed=result.passed, exit_code=result.exit_code,
                        strategy=result.strategy, note=result.note, summary=pytest_summary(result))
        return result

    def _read_plan(self) -> str:
        path = self.game_dir / "PLAN.md"
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")
        return "(PLAN.md was not written. Make a short plan yourself first.)"

    # -- the run -------------------------------------------------------------

    def run(self) -> RunResult:
        self._check_out_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.logger = RunLogger(self.out_dir / "run_log.jsonl", self.on_event, self.secret)
        self.toolbox = ToolBox(self.game_dir, runner=self.runner,
                               result_limit=self.config.tool_result_limit,
                               max_file_bytes=self.config.max_file_bytes)
        self.loop = AgentLoop(self.client, self.toolbox, self.tracker, self.logger, self.stop_event)
        self.logger.log("run_start", model=self.config.model, base_url=self.config.base_url,
                        budget_usd=self.config.budget_usd, thinking=self.config.thinking,
                        doc=self.doc.name, views=self.views.name, out=str(self.out_dir))

        status = self._run_phases()

        passed = bool(self.test_result and self.test_result.passed)
        if status == "ok" and not passed:
            status = "tests_failed"
        report = self.out_dir / "REPORT.md"
        report.write_text(self.report_text(status), encoding="utf-8")
        self.phases.append(PhaseResult("report", "done"))
        self.logger.log("run_end", status=status, tests_passed=passed,
                        total_cost=round(self.tracker.total_cost, 6), report=str(report))
        return RunResult(status, self.out_dir, self.game_dir, report, self.tracker.total_cost,
                         passed, self.phases, self.test_result)

    def _run_phases(self) -> str:
        # 1. Preprocess (no LLM)
        self.logger.log("phase_start", phase="preprocess")
        spec = preprocess(self.doc, self.views, self.out_dir / "spec.json")
        self.spec_json = compact_json(spec)
        self.phases.append(PhaseResult("preprocess", "done"))
        self.logger.log("phase_end", phase="preprocess", status="done", steps=0, message="",
                        cost_so_far=0.0)

        # 2. Plan
        steps = self.config.max_steps
        plan = self._llm_phase("plan", prompts.plan_task(), PLAN_TOOLS, steps["plan"])
        if plan.status in HARD_STOPS:
            return self._stop(plan.status)

        # 3. Build
        build = self._llm_phase("build", prompts.build_task(
            self._read_plan(), self.toolbox.todos, self.toolbox.list_dir()), None, steps["build"])
        if build.status in HARD_STOPS:
            return self._stop(build.status)

        # 4. Test / fix. The tests always run; the model is only called if they fail.
        self.logger.log("phase_start", phase="test")
        result = self._run_tests("after build")
        status = "ok"
        for round_number in range(1, self.config.max_fix_rounds + 1):
            if result.passed:
                break
            fix = self._llm_phase(f"fix-{round_number}", prompts.fix_task(
                round_number, result.output[-TEST_OUTPUT_FOR_MODEL:], self.toolbox.list_dir()),
                None, steps["fix"])
            result = self._run_tests(f"after fix round {round_number}")
            if fix.status in HARD_STOPS:
                status = fix.status
                break
        state = "passed" if result.passed else "failed"
        self.phases.append(PhaseResult("test", state, message=pytest_summary(result)))
        self.logger.log("phase_end", phase="test", status=state, steps=0,
                        message=pytest_summary(result), cost_so_far=round(self.tracker.total_cost, 6))
        return status

    def _stop(self, status: str) -> str:
        """After a hard stop we call the model no more, but we still run the
        tests (free) so the report shows the state of the project."""
        self._run_tests(f"after {status} stop")
        return status

    # -- report (no LLM) -----------------------------------------------------

    def _files(self) -> list[tuple[str, int]]:
        if not self.game_dir.is_dir():
            return []
        files = []
        for path in sorted(self.game_dir.rglob("*")):
            parts = path.relative_to(self.game_dir).parts
            if path.is_file() and not any(p in HIDDEN_DIRS for p in parts):
                files.append((path.relative_to(self.game_dir).as_posix(), path.stat().st_size))
        return files

    def _usage_by_phase(self) -> dict[str, tuple[Usage, float, int]]:
        table: dict[str, tuple[Usage, float, int]] = {}
        for rec in self.tracker.records:
            usage, cost, calls = table.get(rec.phase, (Usage(), 0.0, 0))
            usage = Usage(usage.cache_hit + rec.usage.cache_hit, usage.cache_miss + rec.usage.cache_miss,
                          usage.output + rec.usage.output, usage.reasoning + rec.usage.reasoning)
            table[rec.phase] = (usage, cost + rec.cost, calls + 1)
        return table

    def report_text(self, status: str) -> str:
        cfg = self.config
        price = self.tracker.price
        total = self.tracker.totals()
        files = self._files()
        peak_calls = sum(1 for r in self.tracker.records if r.peak)
        lines = [
            "# Run report",
            "",
            f"- Status: **{status}**",
            f"- Date (UTC): {self.started:%Y-%m-%d %H:%M} to {datetime.now(timezone.utc):%H:%M}",
            f"- Model: `{cfg.model}`, thinking: {'on' if cfg.thinking else 'off'}, "
            f"API: `{cfg.base_url}`",
            f"- Inputs: `{self.doc.name}`, `{self.views.name}`",
            f"- Total cost: **{self.tracker.total_cost:.4f} USD** "
            f"(budget {cfg.budget_usd:.2f} USD, limit 1 USD)",
            "",
            "## Phases",
            "",
            "| Phase | Status | Steps | Note |",
            "|---|---|---|---|",
        ]
        for phase in self.phases:
            note = " ".join(phase.message.split()).replace("|", "/")[:150]
            lines.append(f"| {phase.name} | {phase.status} | {phase.steps} | {note} |")
        lines.append("| report | done | 0 | this file |")

        lines += ["", "## Tests of the generated project", ""]
        if self.test_result is None:
            lines.append("The tests did not run.")
        else:
            t = self.test_result
            lines += [f"- Result: **{'PASSED' if t.passed else 'FAILED'}** ({pytest_summary(t)})",
                      f"- Runner: `{t.strategy}`" + (f". {t.note}" if t.note else ""),
                      "", "```", t.output[-2000:].strip(), "```"]

        lines += ["", "## Tokens and cost", "",
                  "| Phase | Calls | Cache hit | Cache miss | Output (reasoning) | Cost USD |",
                  "|---|---|---|---|---|---|"]
        for name, (usage, cost, calls) in self._usage_by_phase().items():
            lines.append(f"| {name} | {calls} | {usage.cache_hit:,} | {usage.cache_miss:,} | "
                         f"{usage.output:,} ({usage.reasoning:,}) | {cost:.4f} |")
        lines.append(f"| **total** | {len(self.tracker.records)} | {total.cache_hit:,} | "
                     f"{total.cache_miss:,} | {total.output:,} ({total.reasoning:,}) | "
                     f"**{self.tracker.total_cost:.4f}** |")
        lines += ["", f"Calls at peak time: {peak_calls} of {len(self.tracker.records)}.", "",
                  f"Prices used (official DeepSeek prices for `{cfg.model}`, USD per 1M tokens, "
                  "off-peak; peak time is 2x): "
                  f"cache hit {price.cache_hit}, cache miss {price.cache_miss}, "
                  f"output {price.output}.",
                  "", f"## Files made ({len(files)})", ""]
        lines += [f"- `{GAME_FOLDER}/{name}` ({size:,} bytes)" for name, size in files]
        if self.toolbox.todos:
            lines += ["", "## Final todo list", ""]
            marks = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]"}
            lines += [f"- {marks[t['status']]} {t['task']}" for t in self.toolbox.todos]
        lines += ["", "Full step log: `run_log.jsonl`.", ""]
        return "\n".join(lines)


def run_pipeline(doc: Path, views: Path, out_dir: Path, client: ChatClient, tracker: CostTracker,
                 config: AgentConfig | None = None, on_event: EventCallback | None = None,
                 stop_event: threading.Event | None = None, runner: TestRunner | None = None,
                 secret: str | None = None) -> RunResult:
    return Pipeline(doc, views, out_dir, client, tracker, config, on_event, stop_event,
                    runner, secret).run()
