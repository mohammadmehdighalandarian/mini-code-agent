"""Space Fractions desktop application entry point.

Run this module from the project root:

    python main.py
"""

from __future__ import annotations

from space_fractions.ui.app import SpaceFractionsApp


def main() -> None:
    app = SpaceFractionsApp()
    app.mainloop()


if __name__ == "__main__":
    main()
