"""The tools the model can call. Every path must stay inside the output folder."""

from __future__ import annotations

import json
from pathlib import Path, PureWindowsPath
from typing import Any, Callable

from agent.runner import TestRunner

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read a text file from the project.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Path relative to the project folder."}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Create or overwrite a text file. Parent folders are created.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "edit_file",
        "description": "Replace one exact text in a file. old_text must appear exactly once.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "old_text": {"type": "string"},
            "new_text": {"type": "string"}},
            "required": ["path", "old_text", "new_text"]}}},
    {"type": "function", "function": {
        "name": "list_dir",
        "description": "List the files in a folder of the project (recursive).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Folder, default is the project root."}}}}},
    {"type": "function", "function": {
        "name": "run_command",
        "description": ("Run an allowed command in the project folder. 'pytest' runs the tests "
                        "(target: optional test file or folder). 'py_compile' checks the syntax "
                        "of one Python file (target: the file)."),
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string", "enum": ["pytest", "py_compile"]},
            "target": {"type": "string"}},
            "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "todo_write",
        "description": "Replace the todo list. Use it to plan and track the work.",
        "parameters": {"type": "object", "properties": {
            "todos": {"type": "array", "items": {"type": "object", "properties": {
                "task": {"type": "string"},
                "status": {"type": "string", "enum": ["pending", "in_progress", "done"]}},
                "required": ["task", "status"]}}},
            "required": ["todos"]}}},
]

HIDDEN_DIRS = {".venv", "__pycache__", ".pytest_cache", ".git"}
MAX_LIST_ENTRIES = 300


class ToolError(Exception):
    """A tool problem. The message goes back to the model so it can fix it."""


class ToolBox:
    """Runs tool calls inside one project folder (the sandbox)."""

    def __init__(self, root: Path, runner: TestRunner | None = None,
                 result_limit: int = 8_000, max_file_bytes: int = 200_000) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.runner = runner or TestRunner(self.root)
        self.result_limit = result_limit
        self.max_file_bytes = max_file_bytes
        self.todos: list[dict[str, str]] = []
        self.files_written: set[str] = set()
        self._tools: dict[str, Callable[..., str]] = {
            "read_file": self.read_file,
            "write_file": self.write_file,
            "edit_file": self.edit_file,
            "list_dir": self.list_dir,
            "run_command": self.run_command,
            "todo_write": self.todo_write,
        }

    # -- sandbox -------------------------------------------------------------

    def safe_path(self, path: str) -> Path:
        """Resolve a path and make sure it stays inside the project folder."""
        if not path or not isinstance(path, str):
            raise ToolError("path is empty")
        given = Path(path)
        windows = PureWindowsPath(path)  # also catch "C:\\x" when we run on Linux
        if (given.is_absolute() or windows.drive or windows.is_absolute()
                or path.startswith(("/", "\\"))):
            raise ToolError(f"absolute paths are not allowed: {path}")
        full = (self.root / given).resolve()  # also follows symlinks
        if full != self.root and not full.is_relative_to(self.root):
            raise ToolError(f"path is outside the project folder: {path}")
        return full

    def relative(self, full: Path) -> str:
        return full.relative_to(self.root).as_posix() or "."

    # -- dispatch ------------------------------------------------------------

    def run(self, name: str, arguments: str | dict[str, Any]) -> str:
        """Run one tool call. Always returns text, never raises."""
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments)
            if not isinstance(args, dict):
                raise ToolError("arguments must be a JSON object")
            tool = self._tools.get(name)
            if tool is None:
                raise ToolError(f"unknown tool: {name}")
            result = tool(**args)
        except json.JSONDecodeError as error:
            result = f"ERROR: arguments are not valid JSON ({error})"
        except TypeError as error:
            result = f"ERROR: wrong arguments for {name} ({error})"
        except ToolError as error:
            result = f"ERROR: {error}"
        except OSError as error:
            result = f"ERROR: {error.__class__.__name__}: {error}"
        return self.cut(result)

    def cut(self, text: str) -> str:
        if len(text) <= self.result_limit:
            return text
        half = self.result_limit // 2
        removed = len(text) - 2 * half
        return f"{text[:half]}\n... [{removed} characters cut] ...\n{text[-half:]}"

    # -- tools ---------------------------------------------------------------

    def read_file(self, path: str) -> str:
        full = self.safe_path(path)
        if not full.is_file():
            raise ToolError(f"file not found: {path}")
        return full.read_text(encoding="utf-8", errors="replace")

    def write_file(self, path: str, content: str) -> str:
        full = self.safe_path(path)
        data = content.encode("utf-8")
        if len(data) > self.max_file_bytes:
            raise ToolError(f"file is too big ({len(data)} bytes, limit {self.max_file_bytes})")
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
        self.files_written.add(self.relative(full))
        return f"Wrote {self.relative(full)} ({len(data)} bytes)"

    def edit_file(self, path: str, old_text: str, new_text: str) -> str:
        full = self.safe_path(path)
        if not full.is_file():
            raise ToolError(f"file not found: {path}")
        text = full.read_text(encoding="utf-8")
        count = text.count(old_text) if old_text else 0
        if count == 0:
            raise ToolError("old_text not found in the file")
        if count > 1:
            raise ToolError(f"old_text appears {count} times; add more context so it is unique")
        new = text.replace(old_text, new_text, 1)
        if len(new.encode("utf-8")) > self.max_file_bytes:
            raise ToolError("file would be too big after the edit")
        full.write_text(new, encoding="utf-8")
        self.files_written.add(self.relative(full))
        return f"Edited {self.relative(full)}"

    def list_dir(self, path: str = ".") -> str:
        full = self.safe_path(path)
        if not full.is_dir():
            raise ToolError(f"folder not found: {path}")
        lines: list[str] = []
        for item in sorted(full.rglob("*")):
            parts = item.relative_to(self.root).parts
            if any(part in HIDDEN_DIRS for part in parts):
                continue
            if item.is_file():
                lines.append(f"{self.relative(item)} ({item.stat().st_size} bytes)")
            if len(lines) >= MAX_LIST_ENTRIES:
                lines.append("... (list cut)")
                break
        return "\n".join(lines) or "(empty)"

    def run_command(self, command: str, target: str = "") -> str:
        if command == "py_compile":
            full = self.safe_path(target)
            if not full.is_file():
                raise ToolError(f"file not found: {target}")
            # Same check as py_compile, but no .pyc file is written. An old .pyc
            # could hide a later edit from pytest (same size, same second).
            source = full.read_bytes()
            try:
                compile(source, str(full), "exec", dont_inherit=True)
            except (SyntaxError, ValueError) as error:
                where = f" (line {error.lineno})" if getattr(error, "lineno", None) else ""
                return f"SYNTAX ERROR in {target}{where}:\n{error.__class__.__name__}: {error}"
            return f"OK: {target} compiles"
        if command == "pytest":
            if target:
                if target.startswith("-"):
                    raise ToolError("target must be a file or folder, not an option")
                self.safe_path(target)  # only check it; pytest gets the relative path
            result = self.runner.run(target)
            status = "PASSED" if result.passed else f"FAILED (exit code {result.exit_code})"
            return f"pytest {status}\n{result.output[-self.result_limit:]}"
        raise ToolError(f"command not allowed: {command}. Allowed: pytest, py_compile")

    def todo_write(self, todos: list[dict[str, str]]) -> str:
        clean = []
        for item in todos:
            status = item.get("status", "pending")
            if status not in ("pending", "in_progress", "done"):
                raise ToolError(f"bad status: {status}")
            clean.append({"task": str(item.get("task", "")), "status": status})
        self.todos = clean
        marks = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]"}
        return "Todo list:\n" + "\n".join(f"{marks[t['status']]} {t['task']}" for t in clean)
