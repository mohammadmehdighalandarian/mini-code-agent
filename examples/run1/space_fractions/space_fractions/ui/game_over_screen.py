"""End scene shown after the game reaches ``GameOver``."""

from __future__ import annotations

import tkinter as tk

from .base_screen import BaseScreen


class GameOverScreen(BaseScreen):
    """Displays final score and short feedback."""

    def __init__(self, master, app):
        super().__init__(master, app)

        game = self.app.current_game
        score = game.view_score() if game else 0
        total = len(game.questions) if game else 0

        tk.Label(
            self,
            text="Game Over",
            font=("TkDefaultFont", 24, "bold"),
        ).pack(pady=(40, 10))

        tk.Label(
            self,
            text=f"Final score: {score} out of {total}",
            font=("TkDefaultFont", 15),
        ).pack(pady=10)

        if total and score == total:
            feedback = "Perfect! You solved every fraction correctly."
        elif total and score >= total / 2:
            feedback = "Good job! Keep practicing to reach a perfect score."
        elif total:
            feedback = "Keep trying! Review equivalent fractions and try again."
        else:
            feedback = "No questions were available this time."

        tk.Label(self, text=feedback, wraplength=520, justify="center").pack(pady=12)

        buttons = tk.Frame(self)
        buttons.pack(pady=24)

        tk.Button(buttons, text="Play Again", width=18, command=self._play_again).pack(pady=4)
        tk.Button(buttons, text="View Score", width=18, command=self._view_score).pack(pady=4)
        tk.Button(buttons, text="Main Menu", width=18, command=self._main_menu).pack(pady=4)

    def _play_again(self) -> None:
        self.app.start_new_game()
        self.app.show_screen("play")

    def _view_score(self) -> None:
        self.app.show_screen("score")

    def _main_menu(self) -> None:
        self.app.current_game = None
        self.app.show_screen("menu")
