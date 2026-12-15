"""The desktop window of the agent (Tkinter, part of the Python standard library)."""

from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from agent.config import DEFAULT_MODEL, AgentConfig, is_peak
from agent.loop import format_event
from app.controller import RunController, RunForm

POLL_MS = 150


def open_folder(path: Path) -> None:
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]  # Windows only
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def default_input(name: str) -> str:
    """Pre-fill the file fields when the inputs/ folder is next to us."""
    path = Path.cwd() / "inputs" / name
    return str(path) if path.is_file() else ""


class AgentWindow(ttk.Frame):
    def __init__(self, root: tk.Tk, controller: RunController | None = None) -> None:
        super().__init__(root, padding=12)
        self.root = root
        self.controller = controller or RunController()
        root.title("Mini Code Agent")
        root.minsize(760, 560)
        self.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)

        # The key lives only in this widget (in memory). It is never saved.
        self.api_key = tk.StringVar()
        self.base_url = tk.StringVar(value=AgentConfig().base_url)
        self.doc = tk.StringVar(value=default_input("Architecture_Documentation.md"))
        self.views = tk.StringVar(value=default_input("Architecture_View.md"))
        self.out = tk.StringVar(value=str(Path.cwd() / "output"))
        self.budget = tk.StringVar(value="0.90")
        self.status = tk.StringVar(value="Ready.")
        self.usage = tk.StringVar(value="Tokens: 0 in / 0 out | Cost: 0.0000 USD")
        self._build()

    # -- layout --------------------------------------------------------------

    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        row = 0
        ttk.Label(self, text=f"Model: {DEFAULT_MODEL}", font=("Segoe UI", 10, "bold")).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(0, 8))
        row += 1
        self._field(row, "DeepSeek API key", self.api_key, show="•")
        row += 1
        self._field(row, "API base URL", self.base_url)
        row += 1
        self._field(row, "Architecture document", self.doc, browse=self._pick_doc)
        row += 1
        self._field(row, "Architecture views", self.views, browse=self._pick_views)
        row += 1
        self._field(row, "Output folder", self.out, browse=self._pick_out)
        row += 1
        self._field(row, "Budget (USD)", self.budget, width=10)
        row += 1

        buttons = ttk.Frame(self)
        buttons.grid(row=row, column=0, columnspan=3, sticky="w", pady=8)
        self.run_button = ttk.Button(buttons, text="Run", command=self.on_run)
        self.stop_button = ttk.Button(buttons, text="Stop", command=self.on_stop, state="disabled")
        self.open_button = ttk.Button(buttons, text="Open output folder", command=self.on_open,
                                      state="disabled")
        for button in (self.run_button, self.stop_button, self.open_button):
            button.pack(side="left", padx=(0, 8))
        row += 1

        ttk.Label(self, textvariable=self.usage).grid(row=row, column=0, columnspan=3, sticky="w")
        row += 1
        ttk.Label(self, textvariable=self.status, foreground="#555").grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(0, 4))
        row += 1
        self.log = ScrolledText(self, height=16, state="disabled", font=("Consolas", 9))
        self.log.grid(row=row, column=0, columnspan=3, sticky="nsew")
        self.rowconfigure(row, weight=1)

    def _field(self, row: int, label: str, var: tk.StringVar, browse=None, show: str = "",
               width: int = 60) -> None:
        ttk.Label(self, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)
        entry = ttk.Entry(self, textvariable=var, width=width, show=show)
        entry.grid(row=row, column=1, sticky="ew" if width == 60 else "w", pady=2)
        if browse is not None:
            ttk.Button(self, text="Browse...", command=browse).grid(row=row, column=2, padx=(8, 0))

    def _pick_doc(self) -> None:
        self._pick_file(self.doc, "Choose the architecture document")

    def _pick_views(self) -> None:
        self._pick_file(self.views, "Choose the architecture views (PlantUML)")

    def _pick_file(self, var: tk.StringVar, title: str) -> None:
        path = filedialog.askopenfilename(title=title, filetypes=[("Markdown", "*.md"),
                                                                  ("All files", "*.*")])
        if path:
            var.set(path)

    def _pick_out(self) -> None:
        path = filedialog.askdirectory(title="Choose the output folder")
        if path:
            self.out.set(path)

    # -- actions -------------------------------------------------------------

    def write(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def form(self) -> RunForm:
        return RunForm(api_key=self.api_key.get(), doc=self.doc.get(), views=self.views.get(),
                       out_parent=self.out.get(), budget=self.budget.get(),
                       base_url=self.base_url.get())

    def on_run(self) -> None:
        try:
            run_dir = self.controller.start(self.form())
        except ValueError as error:
            messagebox.showerror("Cannot start", str(error))
            return
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        if is_peak():
            self.write("WARNING: DeepSeek peak time now (01:00-04:00 and 06:00-10:00 UTC, "
                       "Mon-Fri). Prices are 2x.")
        if float(self.budget.get()) >= 1.0:
            self.write("Note: the task limit is 1 USD. A budget of 0.90 leaves a safety margin.")
        self.write(f"Run folder: {run_dir}")
        self.status.set("Running...")
        self.run_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.open_button.configure(state="disabled")
        self.after(POLL_MS, self.poll)

    def on_stop(self) -> None:
        self.controller.stop()
        self.status.set("Stopping after the current step...")
        self.stop_button.configure(state="disabled")

    def on_open(self) -> None:
        if self.controller.run_dir is not None:
            open_folder(self.controller.run_dir)

    def poll(self) -> None:
        """Read the events from the worker thread and update the window."""
        finished = None
        for record in self.controller.drain():
            if record["event"] == "finished":
                finished = record
            else:
                self.write(format_event(record))
        self.update_usage()
        if finished is not None:
            self.on_finished(finished)
        elif self.controller.running:
            self.after(POLL_MS, self.poll)

    def update_usage(self) -> None:
        tracker = self.controller.tracker
        if tracker is None:
            return
        totals = tracker.totals()
        self.usage.set(f"Tokens: {totals.input:,} in ({totals.cache_hit:,} cache hit) / "
                       f"{totals.output:,} out | Cost: {tracker.total_cost:.4f} USD")

    def on_finished(self, record: dict) -> None:
        tests = "passed" if record.get("tests_passed") else "did not pass"
        text = (f"Finished: {record['status']}. Tests {tests}. "
                f"Total cost: {record['total_cost']:.4f} USD.")
        if record.get("message"):
            self.write("ERROR: " + record["message"])
        self.write(text)
        if record.get("report"):
            self.write(f"Report: {record['report']}")
        self.status.set(text)
        self.run_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.open_button.configure(state="normal")


def run_app() -> None:
    root = tk.Tk()
    AgentWindow(root)
    root.mainloop()
