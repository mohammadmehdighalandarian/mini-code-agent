"""Tests for agent/runner.py: choosing how to run the generated project's tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from agent import runner as runner_module
from agent.runner import RUN_PYTEST_FLAG, TestRunner, find_system_python, handle_run_pytest_flag


def make_project(root: Path, test_body: str) -> Path:
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_sample.py").write_text(test_body, encoding="utf-8")
    return root


def test_current_strategy_really_runs_pytest(tmp_path: Path) -> None:
    project = make_project(tmp_path, "def test_ok():\n    assert 1 + 1 == 2\n")
    result = TestRunner(project, strategy="current").run()
    assert result.passed, result.output
    assert "1 passed" in result.output


def test_failing_test_is_reported(tmp_path: Path) -> None:
    project = make_project(tmp_path, "def test_bad():\n    assert 1 == 2\n")
    result = TestRunner(project, strategy="current").run()
    assert not result.passed
    assert "1 failed" in result.output


def test_timeout(tmp_path: Path) -> None:
    project = make_project(tmp_path, "import time\ndef test_slow():\n    time.sleep(10)\n")
    result = TestRunner(project, strategy="current", timeout_s=2).run()
    assert result.exit_code == 124
    assert "timeout" in result.output


def test_commands_for_each_strategy(tmp_path: Path) -> None:
    runner = TestRunner(tmp_path)
    runner.strategy = "bundled"
    assert runner.command(["-q"]) == [sys.executable, RUN_PYTEST_FLAG, "-q"]
    runner.strategy = "current"
    assert runner.command(["-q"]) == [sys.executable, "-m", "pytest", "-q"]
    runner.strategy = "venv"
    cmd = runner.command(["-q"])
    assert ".venv" in cmd[0] and cmd[1:] == ["-m", "pytest", "-q"]


def test_frozen_without_python_uses_bundled_pytest(tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(runner_module, "find_system_python", lambda: None)
    runner = TestRunner(tmp_path)
    assert runner.prepare() == "bundled"
    assert "No Python found" in runner.note


def test_venv_failure_falls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self, base: str) -> None:
        raise OSError("no internet")

    monkeypatch.setattr(TestRunner, "_ensure_venv", broken)
    runner = TestRunner(tmp_path)
    assert runner.prepare() == "current"   # from source the fallback is the current Python
    assert "no internet" in runner.note


def test_venv_strategy_when_setup_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(TestRunner, "_ensure_venv", lambda self, base: calls.append(base))
    runner = TestRunner(tmp_path)
    assert runner.prepare() == "venv"
    assert calls == [sys.executable]


def test_windows_store_stub_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\python.exe"
    monkeypatch.setattr(runner_module.shutil, "which",
                        lambda name: stub if name == "python" else None)
    assert find_system_python() is None


def test_run_pytest_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert handle_run_pytest_flag(["app.exe"]) is None
    make_project(tmp_path, "def test_ok():\n    assert True\n")
    monkeypatch.chdir(tmp_path)
    code = handle_run_pytest_flag(["app.exe", RUN_PYTEST_FLAG, "-q", "-p", "no:cacheprovider",
                                   "tests"])
    assert code == 0


def test_relative_project_dir_is_made_absolute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A real run used --out output/run1: the venv commands run with
    # cwd=project_dir, so a relative venv path pointed to the wrong place.
    monkeypatch.chdir(tmp_path)
    make_project(tmp_path / "run1" / "game", "def test_ok():\n    assert True\n")
    runner = TestRunner(Path("run1") / "game", strategy="current")
    assert runner.project_dir.is_absolute()
    assert runner.project_dir == tmp_path / "run1" / "game"
    assert runner.run().passed


def test_run_pytest_flag_writes_to_output_file(tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    # The windowed .exe may have no stdout, so the output goes to a file.
    # Own file name: pytest runs in this process, and test_sample is already imported.
    (tmp_path / "game" / "tests").mkdir(parents=True)
    (tmp_path / "game" / "tests" / "test_output_file.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "game")
    out_file = tmp_path / "out.txt"
    monkeypatch.setenv(runner_module.OUTPUT_ENV, str(out_file))
    code = handle_run_pytest_flag(["app.exe", RUN_PYTEST_FLAG, "-q", "-p", "no:cacheprovider",
                                   "tests"])
    assert code == 0
    assert "1 passed" in out_file.read_text(encoding="utf-8")


def test_bundled_strategy_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Play the .exe: a child process that only knows the --run-pytest flag.
    root = Path(__file__).resolve().parent.parent
    monkeypatch.setenv("PYTHONPATH", str(root))
    fake_exe = [sys.executable, "-c",
                "import sys; from agent.runner import handle_run_pytest_flag; "
                "sys.exit(handle_run_pytest_flag(['app.exe', *sys.argv[1:]]))"]
    monkeypatch.setattr(TestRunner, "command",
                        lambda self, args: [*fake_exe, RUN_PYTEST_FLAG, *args])
    project = make_project(tmp_path, "def test_a():\n    assert 1\n\ndef test_b():\n    assert 0\n")
    result = TestRunner(project, strategy="bundled").run()
    assert result.strategy == "bundled"
    assert not result.passed
    assert "1 failed, 1 passed" in result.output  # read back from the output file
