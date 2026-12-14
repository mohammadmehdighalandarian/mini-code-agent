"""Tests for agent/tools.py: sandbox, each tool, allowlist."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from agent.runner import TestResult
from agent.tools import TOOL_SCHEMAS, ToolBox


class FakeRunner:
    def __init__(self, exit_code: int = 0, output: str = "1 passed") -> None:
        self.exit_code = exit_code
        self.output = output
        self.targets: list[str] = []

    def run(self, target: str = "") -> TestResult:
        self.targets.append(target)
        return TestResult(self.exit_code, self.output, "fake")


@pytest.fixture
def box(tmp_path: Path) -> ToolBox:
    return ToolBox(tmp_path / "project", runner=FakeRunner(), result_limit=200,
                   max_file_bytes=1000)


def call(box: ToolBox, name: str, **args) -> str:
    return box.run(name, json.dumps(args))


# --- sandbox ----------------------------------------------------------------

@pytest.mark.parametrize("path", ["../../x", "../outside.txt", "a/../../x", "/etc/passwd",
                                  "C:\\Windows\\x.txt", "\\server\\share"])
def test_paths_outside_are_blocked(box: ToolBox, path: str) -> None:
    result = call(box, "write_file", path=path, content="bad")
    assert result.startswith("ERROR")
    assert not (box.root.parent / "outside.txt").exists()


def test_path_inside_with_dots_is_fine(box: ToolBox) -> None:
    assert call(box, "write_file", path="a/../b.txt", content="ok").startswith("Wrote b.txt")


@pytest.mark.skipif(os.name == "nt", reason="symlinks need admin rights on Windows")
def test_symlink_pointing_outside_is_blocked(box: ToolBox, tmp_path: Path) -> None:
    outside = tmp_path / "secret"
    outside.mkdir()
    (box.root / "link").symlink_to(outside, target_is_directory=True)
    assert call(box, "write_file", path="link/x.txt", content="bad").startswith("ERROR")
    assert not (outside / "x.txt").exists()


# --- file tools -------------------------------------------------------------

def test_write_read_and_list(box: ToolBox) -> None:
    assert call(box, "write_file", path="game/models.py", content="x = 1\n").startswith("Wrote")
    assert call(box, "read_file", path="game/models.py") == "x = 1\n"
    listing = call(box, "list_dir")
    assert "game/models.py (6 bytes)" in listing
    assert box.files_written == {"game/models.py"}


def test_list_dir_hides_venv_and_cache(box: ToolBox) -> None:
    (box.root / ".venv").mkdir()
    (box.root / ".venv" / "x.py").write_text("x")
    (box.root / "main.py").write_text("x")
    listing = call(box, "list_dir")
    assert "main.py" in listing and ".venv" not in listing


def test_read_missing_file(box: ToolBox) -> None:
    assert call(box, "read_file", path="nope.py") == "ERROR: file not found: nope.py"


def test_write_too_big(box: ToolBox) -> None:
    assert "too big" in call(box, "write_file", path="big.txt", content="x" * 2000)


def test_edit_file_rules(box: ToolBox) -> None:
    call(box, "write_file", path="a.py", content="a = 1\nb = 1\n")
    assert call(box, "edit_file", path="a.py", old_text="a = 1", new_text="a = 2") == "Edited a.py"
    assert call(box, "read_file", path="a.py") == "a = 2\nb = 1\n"
    assert "not found" in call(box, "edit_file", path="a.py", old_text="zzz", new_text="y")
    assert "2 times" in call(box, "edit_file", path="a.py", old_text=" = ", new_text="=")


def test_long_results_are_cut(box: ToolBox) -> None:
    (box.root / "long.txt").write_text("a" * 150 + "b" * 150)
    result = call(box, "read_file", path="long.txt")
    assert "characters cut" in result
    assert result.startswith("a") and result.endswith("b")


# --- commands ---------------------------------------------------------------

def test_py_compile_ok_and_error(box: ToolBox) -> None:
    call(box, "write_file", path="ok.py", content="x = 1\n")
    call(box, "write_file", path="bad.py", content="def f(:\n")
    assert call(box, "run_command", command="py_compile", target="ok.py") == "OK: ok.py compiles"
    assert call(box, "run_command", command="py_compile", target="bad.py").startswith("SYNTAX ERROR")
    # No .pyc is left behind: an old .pyc could hide a later edit from pytest.
    assert not (box.root / "__pycache__").exists()


def test_pytest_goes_to_the_runner(box: ToolBox) -> None:
    result = call(box, "run_command", command="pytest", target="tests")
    assert result.startswith("pytest PASSED")
    assert box.runner.targets == ["tests"]


def test_pytest_failure_is_reported(tmp_path: Path) -> None:
    box = ToolBox(tmp_path, runner=FakeRunner(exit_code=1, output="1 failed"))
    assert call(box, "run_command", command="pytest").startswith("pytest FAILED (exit code 1)")


@pytest.mark.parametrize("command", ["rm", "python", "pip", "bash", "pytest; rm -rf /"])
def test_other_commands_are_not_allowed(box: ToolBox, command: str) -> None:
    assert "not allowed" in call(box, "run_command", command=command)


def test_pytest_target_cannot_be_an_option_or_outside(box: ToolBox) -> None:
    assert call(box, "run_command", command="pytest", target="-k x").startswith("ERROR")
    assert call(box, "run_command", command="pytest", target="../x").startswith("ERROR")
    assert box.runner.targets == []


# --- todo and errors --------------------------------------------------------

def test_todo_write(box: ToolBox) -> None:
    result = call(box, "todo_write", todos=[{"task": "models", "status": "done"},
                                           {"task": "ui", "status": "in_progress"}])
    assert "[x] models" in result and "[~] ui" in result
    assert box.todos[1] == {"task": "ui", "status": "in_progress"}
    assert "bad status" in call(box, "todo_write", todos=[{"task": "x", "status": "later"}])


def test_bad_calls_return_errors_not_exceptions(box: ToolBox) -> None:
    assert box.run("read_file", "{not json").startswith("ERROR: arguments are not valid JSON")
    assert box.run("delete_everything", "{}") == "ERROR: unknown tool: delete_everything"
    assert box.run("read_file", '{"wrong": 1}').startswith("ERROR: wrong arguments")
    assert box.run("read_file", "[1, 2]").startswith("ERROR: arguments must be a JSON object")


def test_schemas_match_the_tools(box: ToolBox) -> None:
    names = {schema["function"]["name"] for schema in TOOL_SCHEMAS}
    assert names == set(box._tools)
