"""Score history screen."""

from __future__ import annotations

import tkinter as tk

from .base_screen import BaseScreen


class ScoreScreen(BaseScreen):
    """Lists previously recorded local game scores."""

    def __init__(self, master, app):
        super().__init__(master, app)

        tk.Label(
            self,
            text="Score History",
            font=("TkDefaultFont", 20, "bold"),
        ).pack(pady=(30, 10))

        if not self.app.score_history:
            tk.Label(self, text="No completed games yet.").pack(pady=16)
        else:
            list_frame = tk.Frame(self)
            list_frame.pack(fill="both", expand=True, padx=40, pady=10)

            scrollbar = tk.Scrollbar(list_frame)
            scrollbar.pack(side="right", fill="y")

            listbox = tk.Listbox(list_frame, yscrollcommand=scrollbar.set)
            listbox.pack(side="left", fill="both", expand=True)
            scrollbar.config(command=listbox.yview)

            for entry in self.app.score_history:
                username = entry.get("username", "Player")
                score = entry.get("score", 0)
                total = entry.get("total_questions", "?")
                listbox.insert("end", f"{username}: {score}/{total}")

        tk.Button(self, text="Back to Main Menu", width=20, command=self._back).pack(pady=20)

    def _back(self) -> None:
        self.app.show_screen("menu")
