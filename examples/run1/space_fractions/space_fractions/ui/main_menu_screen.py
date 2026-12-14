"""Main menu screen."""

from __future__ import annotations

import tkinter as tk

from ..models import User
from .base_screen import BaseScreen


class MainMenuScreen(BaseScreen):
    """Starting screen with player name and primary navigation."""

    def __init__(self, master, app):
        super().__init__(master, app)

        tk.Label(
            self,
            text="Space Fractions",
            font=("TkDefaultFont", 24, "bold"),
        ).pack(pady=(30, 5))

        tk.Label(
            self,
            text="Practice fraction skills with a short interactive quiz.",
        ).pack(pady=(0, 20))

        name_frame = tk.Frame(self)
        name_frame.pack(pady=10)
        tk.Label(name_frame, text="Player name:").pack(side="left", padx=(0, 8))
        self.name_var = tk.StringVar(value="Player 1")
        tk.Entry(name_frame, textvariable=self.name_var, width=24).pack(side="left")

        button_frame = tk.Frame(self)
        button_frame.pack(pady=20)

        tk.Button(button_frame, text="Play", width=18, command=self._play).pack(pady=4)
        tk.Button(button_frame, text="View Score", width=18, command=self._view_score).pack(pady=4)
        tk.Button(button_frame, text="Help", width=18, command=self._help).pack(pady=4)
        tk.Button(button_frame, text="Admin Editor", width=18, command=self._admin).pack(pady=4)
        tk.Button(button_frame, text="Quit", width=18, command=self.app.destroy).pack(pady=4)

    def _play(self) -> None:
        name = self.name_var.get().strip() or "Player 1"
        self.app.current_user = User(username=name)
        self.app.start_new_game()
        self.app.show_screen("play")

    def _view_score(self) -> None:
        self.app.show_screen("score")

    def _help(self) -> None:
        self.app.show_screen("help")

    def _admin(self) -> None:
        self.app.show_screen("admin")
