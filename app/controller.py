"""The GUI's helper: checks the form and runs the pipeline in a background thread.

No Tkinter here, so this part can be tested without a window. The thread
never touches Tkinter: it puts events in a queue, and the GUI reads the
queue every few milliseconds (Tkinter is not thread-safe).
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from agent.config import AgentConfig, redact
from agent.llm import ChatClient, CostTracker, DeepSeekClient
from agent.pipeline import GAME_FOLDER, RunResult, run_pipeline
from agent.runner import TestRunner

ClientFactory = Callable[[str, AgentConfig, CostTracker], ChatClient]


@dataclass
class RunForm:
    """What the user typed in the window."""

    api_key: str
    doc: str
    views: str
    out_parent: str
    budget: str = "0.90"
    base_url: str = ""


def validate(form: RunForm) -> list[str]:
    """Return a list of problems. Empty list = the run can start."""
    problems = []
    if not form.api_key.strip():
        problems.append("Type your DeepSeek API key.")
    for label, value in (("architecture document", form.doc), ("architecture views", form.views)):
        if not value.strip():
            problems.append(f"Choose the {label} file.")
        elif not Path(value).is_file():
            problems.append(f"The {label} file does not exist: {value}")
    if not form.out_parent.strip():
        problems.append("Choose an output folder.")
    try:
        if float(form.budget) <= 0:
            problems.append("The budget must be more than 0 USD.")
    except ValueError:
        problems.append("The budget must be a number, for example 0.90.")
    return problems


def new_run_folder(parent: Path, now: datetime | None = None) -> Path:
    """Every run gets its own new folder inside the chosen output folder."""
    stamp = (now or datetime.now()).strftime("run-%Y%m%d-%H%M%S")
    folder = parent / stamp
    number = 2
    while folder.exists():
        folder = parent / f"{stamp}-{number}"
        number += 1
    return folder


def default_client(api_key: str, config: AgentConfig, tracker: CostTracker) -> ChatClient:
    return DeepSeekClient(api_key, config, tracker)


class RunController:
    def __init__(self, client_factory: ClientFactory = default_client,
                 runner_strategy: str | None = None) -> None:
        self.client_factory = client_factory
        self.runner_strategy = runner_strategy  # None = choose automatically (tests can force one)
        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.tracker: CostTracker | None = None
        self.result: RunResult | None = None
        self.run_dir: Path | None = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, form: RunForm) -> Path:
        """Start a run in a background thread. Raises ValueError if the form is wrong."""
        if self.running:
            raise ValueError("A run is already going.")
        problems = validate(form)
        if problems:
            raise ValueError("\n".join(problems))
        config = AgentConfig(budget_usd=float(form.budget))
        if form.base_url.strip():
            config.base_url = form.base_url.strip()
        self.tracker = CostTracker(config.model, config.budget_usd)
        self.stop_event = threading.Event()
        self.result = None
        self.run_dir = new_run_folder(Path(form.out_parent))
        key = form.api_key.strip()  # kept only in memory, passed to the client
        self.thread = threading.Thread(target=self._work, args=(form, config, key), daemon=True)
        self.thread.start()
        return self.run_dir

    def stop(self) -> None:
        """The loop checks this flag before every model call."""
        self.stop_event.set()

    def drain(self) -> list[dict[str, Any]]:
        """All events that arrived since the last call (the GUI calls this often)."""
        items = []
        while True:
            try:
                items.append(self.events.get_nowait())
            except queue.Empty:
                return items

    def _work(self, form: RunForm, config: AgentConfig, key: str) -> None:
        assert self.tracker is not None and self.run_dir is not None
        try:
            client = self.client_factory(key, config, self.tracker)
            runner = TestRunner(self.run_dir / GAME_FOLDER, timeout_s=config.command_timeout_s,
                                install_timeout_s=config.install_timeout_s,
                                strategy=self.runner_strategy)
            self.result = run_pipeline(Path(form.doc), Path(form.views), self.run_dir, client,
                                       self.tracker, config, on_event=self.events.put,
                                       stop_event=self.stop_event, runner=runner, secret=key)
            self.events.put({"event": "finished", "status": self.result.status,
                             "tests_passed": self.result.tests_passed,
                             "total_cost": self.result.total_cost,
                             "report": str(self.result.report_path)})
        except Exception as error:  # show any problem in the window, never crash the GUI
            message = redact(f"{error.__class__.__name__}: {error}", key)
            self.events.put({"event": "finished", "status": "error", "message": message,
                             "tests_passed": False,
                             "total_cost": self.tracker.total_cost, "report": ""})
