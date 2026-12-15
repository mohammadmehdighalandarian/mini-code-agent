"""Build the Windows .exe with PyInstaller.

    pip install pyinstaller
    python build_exe.py

The result is dist/MiniCodeAgent.exe: one file, no console window.
pytest is packed inside, so the agent can test the generated project on a
PC with no Python (main.py --run-pytest, see docs/DESIGN.md section 8).
"""

from __future__ import annotations

import sys

import PyInstaller.__main__
import pytest

NAME = "MiniCodeAgent"


def build_args() -> list[str]:
    args = [
        "main.py",
        "--name", NAME,
        "--onefile",
        "--windowed",          # GUI app: no console window
        "--clean",
        "--noconfirm",
        "--paths", ".",
        # pytest is imported in a dynamic way, so PyInstaller cannot find all of
        # it alone. The pytest docs ("Freezing pytest") give this list.
        *[f"--hidden-import={name}" for name in pytest.freeze_includes()],
        "--collect-all", "pytest",
        "--collect-all", "_pytest",
        # The generated game is a Tkinter app; its tests may import tkinter.
        "--hidden-import", "tkinter",
    ]
    return args


if __name__ == "__main__":
    PyInstaller.__main__.run(build_args() + sys.argv[1:])
