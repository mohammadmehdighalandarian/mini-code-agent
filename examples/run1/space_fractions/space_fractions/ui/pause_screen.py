"""Paused game screen."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox

from ..models.game import GameState, InvalidStateTransitionError
from .base_screen import BaseScreen


class PauseScreen(BaseScreen):
    """Shown after the ``Playing -> Paused`` transition."""

    def __init__(self, master, app):
        super().__init__(master, app)

        tk.Label(
            self,
            text="Game Paused",
            font=("TkDefaultFont", 22, "bold"),
        ).pack(pady=(40, 10))

        tk.Label(self, text="Take a breath. Your progress is saved for this game.").pack(pady=10)

        buttons = tk.Frame(self)
        buttons.pack(pady=24)

        tk.Button(buttons, text="Resume", width=16, command=self._resume).pack(pady=4)
        tk.Button(buttons, text="Quit to Main Menu", width=16, command=self._quit).pack(pady=4)

    def _resume(self) -> None:
        game = self.app.current_game
        if game is None:
            self.app.show_screen("menu")
            return

        if game.state != GameState.PAUSED:
            messagebox.showinfo("Resume", "The game is not paused.")
            return

        try:
            game.resume()
        except InvalidStateTransitionError as exc:
            messagebox.showerror("Cannot resume", str(exc))
            return

        self.app.show_screen("play")

    def _quit(self) -> None:
        # Abandoning a paused game is intentionally not a state-machine
        # transition; we simply discard the Game object.
        self.app.current_game = None
        self.app.show_screen("menu")
