"""Help/instructions screen."""

from __future__ import annotations

import tkinter as tk

from .base_screen import BaseScreen


class HelpScreen(BaseScreen):
    """Explains how to play Space Fractions."""

    HELP_TEXT = (
        "How to play Space Fractions\n\n"
        "1. Enter your player name on the main menu and click Play.\n"
        "2. Read each fraction question and select one answer.\n"
        "3. Click Submit to check your answer.\n"
        "4. Click Next to move to the next question.\n"
        "5. Use Pause to take a break and Resume to continue.\n"
        "6. Use End Game to stop early and see your score.\n\n"
        "After the final question, the game ends automatically and shows\n"
        "your score on the ending scene. You can view all past scores\n"
        "from the main menu.\n\n"
        "Admins can add, edit, or delete questions in the Admin Editor."
    )

    def __init__(self, master, app):
        super().__init__(master, app)

        tk.Label(
            self,
            text="Help",
            font=("TkDefaultFont", 20, "bold"),
        ).pack(pady=(30, 10))

        text = tk.Text(self, wrap="word", width=70, height=20)
        text.pack(fill="both", expand=True, padx=40, pady=10)
        text.insert("1.0", self.HELP_TEXT)
        text.config(state="disabled")

        tk.Button(self, text="Back to Main Menu", width=20, command=self._back).pack(pady=16)

    def _back(self) -> None:
        self.app.show_screen("menu")
