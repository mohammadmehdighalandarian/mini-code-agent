"""A full pipeline run with a fake LLM: real inputs, real tools, real pytest. No network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent.config import AgentConfig
from agent.llm import CostTracker, DeepSeekClient
from agent.pipeline import GAME_FOLDER, Pipeline, run_pipeline
from agent.runner import TestRunner
from tests.fakes import FakeSDK, fake_raw_response, tool_call

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "inputs" / "Architecture_Documentation.md"
VIEWS = ROOT / "inputs" / "Architecture_View.md"

MODELS_OK = '''\
class Question:
    def __init__(self, text, options, answer):
        self.text = text
        self.options = options
        self.answer = answer

    def check_answer(self, choice):
        return choice == self.answer
'''
MODELS_BUG = MODELS_OK.replace("choice == self.answer", "choice != self.answer")
TEST_MODELS = '''\
from game.models import Question


def test_check_answer():
    q = Question("1/2 + 1/4 = ?", ["3/4", "2/6"], "3/4")
    assert q.check_answer("3/4")
    assert not q.check_answer("2/6")
'''
GAME_FILES = {
    "pytest.ini": "[pytest]\ntestpaths = tests\npythonpath = .\n",
    "game/__init__.py": "",
    "tests/test_models.py": TEST_MODELS,
    "main.py": "import tkinter\n",
    "README.md": "# Space Fractions\n",
    "requirements.txt": "",
}


def call(call_id: str, name: str, **args) -> dict:
    return tool_call(call_id, name, json.dumps(args))


def plan_responses() -> list[dict]:
    return [
        fake_raw_response(tool_calls=[
            call("p1", "write_file", path="PLAN.md", content="# Plan\n- game/models.py\n"),
            call("p2", "todo_write", todos=[{"task": "write game/models.py", "status": "pending"}]),
        ]),
        fake_raw_response(content="Plan written."),
    ]


def build_responses(models: str) -> list[dict]:
    files = dict(GAME_FILES, **{"game/models.py": models})
    calls = [call(f"b{i}", "write_file", path=path, content=content)
             for i, (path, content) in enumerate(files.items())]
    calls.append(call("bc", "run_command", command="py_compile", target="game/models.py"))
    calls.append(call("bt", "todo_write", todos=[{"task": "write game/models.py",
                                                  "status": "done"}]))
    return [fake_raw_response(tool_calls=calls, hit=3000, miss=500, output=4000),
            fake_raw_response(content="Build finished.")]


def make_pipeline(tmp_path: Path, responses: list[dict], budget: float = 0.90,
                  events: list | None = None):
    config = AgentConfig(budget_usd=budget, max_tokens=2000)
    tracker = CostTracker(config.model, config.budget_usd)
    sdk = FakeSDK(responses)
    client = DeepSeekClient("fake-key", config, tracker, sdk_client=sdk)
    out = tmp_path / "run1"
    runner = TestRunner(out / GAME_FOLDER, strategy="current")
    pipeline = Pipeline(DOC, VIEWS, out, client, tracker, config,
                        on_event=events.append if events is not None else None, runner=runner)
    return pipeline, sdk


def test_full_run_with_passing_tests(tmp_path: Path) -> None:
    events: list = []
    pipeline, sdk = make_pipeline(tmp_path, plan_responses() + build_responses(MODELS_OK),
                                  events=events)
    result = pipeline.run()

    assert result.status == "ok", (result.report_path.read_text(encoding="utf-8"))
    assert result.tests_passed
    assert len(sdk.requests) == 4  # tests passed, so no fix call
    out = tmp_path / "run1"
    assert (out / "spec.json").is_file()
    assert (out / GAME_FOLDER / "PLAN.md").is_file()
    assert (out / GAME_FOLDER / "game" / "models.py").is_file()
    assert [p.name for p in result.phases] == ["preprocess", "plan", "build", "test", "report"]

    report = result.report_path.read_text(encoding="utf-8")
    assert "Status: **ok**" in report
    assert "PASSED" in report and "1 passed" in report
    assert f"`{GAME_FOLDER}/game/models.py`" in report
    assert f"{result.total_cost:.4f} USD" in report
    assert "| build | 2 |" in report  # 2 calls in the build phase

    log = [json.loads(line) for line in
           (out / "run_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert log[0]["event"] == "run_start" and log[-1]["event"] == "run_end"
    assert len(log) == len(events)
    assert any(e["event"] == "tests" and e["passed"] for e in log)


def test_each_phase_starts_fresh_with_the_same_prefix(tmp_path: Path) -> None:
    pipeline, sdk = make_pipeline(tmp_path, plan_responses() + build_responses(MODELS_OK))
    pipeline.run()
    plan_first, build_first = sdk.requests[0]["messages"], sdk.requests[2]["messages"]
    assert len(build_first) == 3  # system, spec, task: nothing from the plan phase
    assert build_first[:2] == plan_first[:2]  # same prefix, so the cache can be used
    assert '"Game"' in plan_first[1]["content"]  # the spec is in the prompt
    assert "PHASE: BUILD" in build_first[2]["content"]
    assert "# Plan" in build_first[2]["content"]  # PLAN.md is given to the build phase
    # The plan phase only gets its 3 tools.
    assert {t["function"]["name"] for t in sdk.requests[0]["tools"]} == {
        "write_file", "todo_write", "list_dir"}


def test_failing_tests_are_fixed_by_the_model(tmp_path: Path) -> None:
    fix = [
        fake_raw_response(tool_calls=[call("f1", "edit_file", path="game/models.py",
                                           old_text="choice != self.answer",
                                           new_text="choice == self.answer")]),
        fake_raw_response(content="Fixed the comparison."),
    ]
    pipeline, sdk = make_pipeline(tmp_path, plan_responses() + build_responses(MODELS_BUG) + fix)
    result = pipeline.run()
    assert result.status == "ok"
    assert result.tests_passed
    fix_task = sdk.requests[4]["messages"][2]["content"]
    assert "PHASE: FIX (round 1)" in fix_task
    assert "1 failed" in fix_task  # the model sees the pytest output
    assert [p.name for p in result.phases] == ["preprocess", "plan", "build", "fix-1", "test",
                                               "report"]


def test_at_most_two_fix_rounds(tmp_path: Path) -> None:
    no_fix = [fake_raw_response(content="I cannot fix it.")] * 2
    pipeline, sdk = make_pipeline(tmp_path, plan_responses() + build_responses(MODELS_BUG) + no_fix)
    result = pipeline.run()
    assert result.status == "tests_failed"
    assert not result.tests_passed
    assert len(sdk.requests) == 6
    report = result.report_path.read_text(encoding="utf-8")
    assert "FAILED" in report and "1 failed" in report


def test_budget_stop_still_runs_tests_and_writes_report(tmp_path: Path) -> None:
    pipeline, sdk = make_pipeline(tmp_path, [], budget=0.0)
    result = pipeline.run()
    assert result.status == "budget"
    assert sdk.requests == []
    report = result.report_path.read_text(encoding="utf-8")
    assert "Status: **budget**" in report
    assert "no tests were found" in report  # tests ran, even with an empty project


def test_refuses_a_used_output_folder(tmp_path: Path) -> None:
    game = tmp_path / "run1" / GAME_FOLDER
    game.mkdir(parents=True)
    (game / "old.py").write_text("x = 1\n", encoding="utf-8")
    pipeline, _ = make_pipeline(tmp_path, [])
    with pytest.raises(FileExistsError):
        pipeline.run()


def test_run_pipeline_function(tmp_path: Path) -> None:
    config = AgentConfig(max_tokens=2000)
    tracker = CostTracker(config.model, config.budget_usd)
    client = DeepSeekClient("fake-key", config, tracker,
                            sdk_client=FakeSDK(plan_responses() + build_responses(MODELS_OK)))
    out = tmp_path / "run2"
    result = run_pipeline(DOC, VIEWS, out, client, tracker, config,
                          runner=TestRunner(out / GAME_FOLDER, strategy="current"))
    assert result.status == "ok"
