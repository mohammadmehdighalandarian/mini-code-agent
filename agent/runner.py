"""Run the tests of the generated project.

Three ways, chosen in this order (see docs/DESIGN.md, section 8):
1. "venv":    a Python is installed. Make a venv in the output folder,
              install the project's requirements.txt and pytest, run pytest.
2. "bundled": we run as the .exe and there is no usable Python. Start the
              .exe again with --run-pytest; it runs its own bundled pytest.
3. "current": we run from source. Use the Python that runs the agent.
If the venv cannot be made (for example no internet), we fall back to 2 or 3.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

RUN_PYTEST_FLAG = "--run-pytest"
# The .exe has no console (windowed), so in --run-pytest mode sys.stdout can
# be None. The parent tells the child a file for the pytest output instead.
OUTPUT_ENV = "MINI_AGENT_PYTEST_OUTPUT"


def no_window() -> dict[str, int]:
    """On Windows, do not open a console window for each child process."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def is_frozen() -> bool:
    """True when we run as the PyInstaller .exe."""
    return bool(getattr(sys, "frozen", False))


def find_system_python() -> str | None:
    """Find a real Python on PATH. Skip the Windows Store stub (WindowsApps)."""
    for name in ("python", "python3", "py"):
        path = shutil.which(name)
        if path and "windowsapps" not in path.lower():
            return path
    return None


def venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def handle_run_pytest_flag(argv: list[str]) -> int | None:
    """Called at the very start of main.py.

    If the program was started with --run-pytest, run pytest with the rest of
    the arguments and return its exit code. Otherwise return None (open GUI).
    """
    if len(argv) > 1 and argv[1] == RUN_PYTEST_FLAG:
        import pytest

        sys.dont_write_bytecode = True  # see _env() in TestRunner
        output_path = os.environ.get(OUTPUT_ENV)
        if not output_path:
            return int(pytest.main(argv[2:]))
        with open(output_path, "w", encoding="utf-8") as output:
            old_out, old_err = sys.stdout, sys.stderr
            sys.stdout = sys.stderr = output
            try:
                return int(pytest.main(argv[2:]))
            finally:
                sys.stdout, sys.stderr = old_out, old_err
    return None


@dataclass
class TestResult:
    __test__ = False  # tell pytest this is not a test class

    exit_code: int
    output: str
    strategy: str
    note: str = ""

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


class TestRunner:
    """Runs pytest inside the output folder, as a child process."""

    __test__ = False

    def __init__(self, project_dir: Path, timeout_s: int = 60, install_timeout_s: int = 300,
                 strategy: str | None = None) -> None:
        # Absolute path: the commands run with cwd=project_dir, so a relative
        # path to the venv would point to the wrong place.
        self.project_dir = Path(project_dir).resolve()
        self.timeout_s = timeout_s
        self.install_timeout_s = install_timeout_s
        self.strategy = strategy      # None = choose automatically
        self.note = ""
        self._installed_for: float | None = None  # mtime of requirements.txt

    # -- choosing the command ------------------------------------------------

    def _fallback(self) -> str:
        return "bundled" if is_frozen() else "current"

    def _base_python(self) -> str | None:
        # From source, the Python that runs the agent is a real Python.
        return find_system_python() if is_frozen() else sys.executable

    def prepare(self) -> str:
        """Choose the strategy and, for "venv", make the venv and install packages."""
        if self.strategy in ("bundled", "current"):
            return self.strategy
        base = self._base_python()
        if base is None:
            self.strategy = self._fallback()
            self.note = "No Python found on this machine; used the pytest inside the agent."
            return self.strategy
        try:
            self._ensure_venv(base)
            self.strategy = "venv"
        except (OSError, subprocess.SubprocessError) as error:
            self.strategy = self._fallback()
            self.note = f"Could not set up the venv ({error}); used the fallback runner."
        return self.strategy

    def _ensure_venv(self, base_python: str) -> None:
        venv_dir = self.project_dir / ".venv"
        requirements = self.project_dir / "requirements.txt"
        req_mtime = requirements.stat().st_mtime if requirements.exists() else 0.0
        if venv_python(venv_dir).exists() and self._installed_for == req_mtime:
            return
        if not venv_python(venv_dir).exists():
            self._run_checked([base_python, "-m", "venv", str(venv_dir)])
        install = [str(venv_python(venv_dir)), "-m", "pip", "install", "-q", "pytest"]
        if requirements.exists():
            install += ["-r", str(requirements)]
        self._run_checked(install)
        self._installed_for = req_mtime

    def _run_checked(self, cmd: list[str]) -> None:
        done = subprocess.run(cmd, cwd=self.project_dir, capture_output=True, text=True,
                              timeout=self.install_timeout_s, **no_window())
        if done.returncode != 0:
            raise subprocess.SubprocessError((done.stderr or done.stdout)[-500:])

    def command(self, pytest_args: list[str]) -> list[str]:
        if self.strategy == "venv":
            return [str(venv_python(self.project_dir / ".venv")), "-m", "pytest", *pytest_args]
        if self.strategy == "bundled":
            return [sys.executable, RUN_PYTEST_FLAG, *pytest_args]
        return [sys.executable, "-m", "pytest", *pytest_args]

    # -- running -------------------------------------------------------------

    @staticmethod
    def _env() -> dict[str, str]:
        """Do not write .pyc files. The model can edit a file twice in the same
        second with the same size; Python would then use the old .pyc and the
        tests would run the old code."""
        return {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

    def run(self, target: str = "") -> TestResult:
        strategy = self.prepare()
        args = ["-q", "-p", "no:cacheprovider"]
        if target:
            args.append(target)
        env = self._env()
        output_file = None
        if strategy == "bundled":
            handle, output_file = tempfile.mkstemp(prefix="pytest-", suffix=".txt")
            os.close(handle)
            env[OUTPUT_ENV] = output_file
        try:
            done = subprocess.run(self.command(args), cwd=self.project_dir, capture_output=True,
                                  text=True, timeout=self.timeout_s, env=env, **no_window())
            output = (done.stdout or "") + (done.stderr or "")
            if output_file:
                output = Path(output_file).read_text(encoding="utf-8", errors="replace") + output
            return TestResult(done.returncode, output, strategy, self.note)
        except subprocess.TimeoutExpired:
            return TestResult(124, f"pytest stopped after {self.timeout_s} seconds (timeout).",
                              strategy, self.note)
        finally:
            if output_file:
                Path(output_file).unlink(missing_ok=True)
