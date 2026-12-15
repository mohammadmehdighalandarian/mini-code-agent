"""Tests for app/controller.py: the form check and a full run in a background thread.

No window is opened, so these tests run anywhere.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import pytest

from agent.llm import DeepSeekClient
from app.controller import RunController, RunForm, new_run_folder, validate
from tests.fakes import FakeSDK, fake_raw_response
from tests.test_pipeline import DOC, MODELS_OK, VIEWS, build_responses, plan_responses

SECRET = "sk-gui-secret-999"


def form(tmp_path: Path, **changes) -> RunForm:
    values = dict(api_key=SECRET, doc=str(DOC), views=str(VIEWS), out_parent=str(tmp_path),
                  budget="0.90", base_url="https://example.test/v1")
    values.update(changes)
    return RunForm(**values)


def fake_factory(responses: list[dict]):
    seen = {}

    def factory(api_key, config, tracker):
        seen["key"], seen["config"] = api_key, config
        return DeepSeekClient(api_key, config, tracker, sdk_client=FakeSDK(responses))

    return factory, seen


def wait_until_finished(controller: RunController, timeout: float = 30) -> list[dict]:
    events: list[dict] = []
    end = time.time() + timeout
    while time.time() < end:
        events += controller.drain()
        if events and events[-1]["event"] == "finished":
            return events
        time.sleep(0.05)
    raise AssertionError("the run did not finish")


def test_validate_good_form(tmp_path: Path) -> None:
    assert validate(form(tmp_path)) == []


def test_validate_finds_problems(tmp_path: Path) -> None:
    problems = validate(form(tmp_path, api_key=" ", doc="missing.md", views="", out_parent="",
                             budget="abc"))
    text = "\n".join(problems)
    assert "API key" in text
    assert "does not exist" in text
    assert "views" in text
    assert "output folder" in text
    assert "number" in text
    assert validate(form(tmp_path, budget="0")) == ["The budget must be more than 0 USD."]


def test_every_run_gets_a_new_folder(tmp_path: Path) -> None:
    now = datetime(2026, 12, 15, 9, 30, 0)
    first = new_run_folder(tmp_path, now)
    assert first.name == "run-20261215-093000"
    first.mkdir()
    assert new_run_folder(tmp_path, now).name == "run-20261215-093000-2"


def test_full_run_in_background_thread(tmp_path: Path) -> None:
    factory, seen = fake_factory(plan_responses() + build_responses(MODELS_OK))
    controller = RunController(factory, runner_strategy="current")
    run_dir = controller.start(form(tmp_path, budget="0.5"))
    assert run_dir.parent == tmp_path
    events = wait_until_finished(controller)

    finished = events[-1]
    assert finished["status"] == "ok"
    assert finished["tests_passed"] is True
    assert finished["total_cost"] > 0
    assert (run_dir / "REPORT.md").is_file()
    assert any(e["event"] == "step" for e in events)  # live log events reached the GUI side
    # The form values reached the agent.
    assert seen["key"] == SECRET
    assert seen["config"].budget_usd == 0.5
    assert seen["config"].base_url == "https://example.test/v1"
    assert seen["config"].model == "deepseek-v4-pro"
    # The key is not written to disk.
    for path in run_dir.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8", errors="replace")


def test_stop_button(tmp_path: Path) -> None:
    factory, _ = fake_factory([])  # no response: a call would end in "error"
    controller = RunController(runner_strategy="current")

    def stopping_factory(api_key, config, tracker):
        controller.stop()  # Stop pressed before the first model call
        return factory(api_key, config, tracker)

    controller.client_factory = stopping_factory
    controller.stop_event.set()
    controller.start(form(tmp_path))  # start() gives a fresh flag ...
    finished = wait_until_finished(controller)[-1]
    assert finished["status"] == "stopped"  # ... and Stop still works


def test_wrong_form_does_not_start(tmp_path: Path) -> None:
    controller = RunController()
    with pytest.raises(ValueError, match="API key"):
        controller.start(form(tmp_path, api_key=""))
    assert not controller.running


def test_errors_are_reported_without_the_key(tmp_path: Path) -> None:
    def broken_factory(api_key, config, tracker):
        raise RuntimeError(f"bad key {api_key}")

    controller = RunController(broken_factory, runner_strategy="current")
    controller.start(form(tmp_path))
    finished = wait_until_finished(controller)[-1]
    assert finished["status"] == "error"
    assert SECRET not in finished["message"]
    assert "***" in finished["message"]
