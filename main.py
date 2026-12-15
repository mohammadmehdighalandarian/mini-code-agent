"""Entry point of the Windows .exe.

Two modes:
- no arguments: open the GUI.
- --run-pytest ...: run the bundled pytest. The agent starts the .exe again
  in this mode to test the generated project when no Python is installed
  (see docs/DESIGN.md, section 8).
"""

import sys

from agent.runner import handle_run_pytest_flag


def main() -> None:
    code = handle_run_pytest_flag(sys.argv)
    if code is not None:
        sys.exit(code)
    from app.gui import run_app  # Tkinter is only loaded for the GUI

    run_app()


if __name__ == "__main__":
    main()
