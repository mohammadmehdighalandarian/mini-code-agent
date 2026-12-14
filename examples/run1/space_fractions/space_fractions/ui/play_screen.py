"""Game play screen."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox

from ..models.game import GameState, InvalidStateTransitionError
from .base_screen import BaseScreen

NO_CHOICE = "__none__"


class PlayScreen(BaseScreen):
    """Shows the current question, accepts an answer, and controls the game."""

    def __init__(self, master, app):
        super().__init__(master, app)
        self.choice_var = tk.StringVar(value=NO_CHOICE)
        self._score_recorded = False

        top_bar = tk.Frame(self)
        top_bar.pack(fill="x", padx=16, pady=(16, 8))

        self.progress_label = tk.Label(top_bar, text="", font=("TkDefaultFont", 11))
        self.progress_label.pack(side="left")

        self.score_label = tk.Label(top_bar, text="Score: 0", font=("TkDefaultFont", 11, "bold"))
        self.score_label.pack(side="right")

        self.question_label = tk.Label(
            self,
            text="",
            wraplength=600,
            justify="left",
            font=("TkDefaultFont", 16, "bold"),
        )
        self.question_label.pack(anchor="w", padx=24, pady=14)

        self.radio_frame = tk.Frame(self)
        self.radio_frame.pack(fill="x", padx=32, pady=4)

        self.feedback_label = tk.Label(self, text="", wraplength=600, justify="left")
        self.feedback_label.pack(anchor="w", padx=24, pady=8)

        action_bar = tk.Frame(self)
        action_bar.pack(fill="x", padx=16, pady=12)

        self.submit_button = tk.Button(action_bar, text="Submit", width=12, command=self._submit)
        self.submit_button.pack(side="left", padx=6)

        self.next_button = tk.Button(
            action_bar, text="Next", width=12, state="disabled", command=self._next
        )
        self.next_button.pack(side="left", padx=6)

        self.pause_button = tk.Button(action_bar, text="Pause", width=12, command=self._pause)
        self.pause_button.pack(side="left", padx=6)

        self.end_button = tk.Button(action_bar, text="End Game", width=12, command=self._end_game)
        self.end_button.pack(side="left", padx=6)

        self._render_question()

    def _render_question(self) -> None:
        game = self.app.current_game
        if game is None:
            self.app.show_screen("menu")
            return

        for child in self.radio_frame.winfo_children():
            child.destroy()

        # The sentinel prevents Windows from showing every Radiobutton as
        # selected when no real answer has been chosen yet.
        self.choice_var.set(NO_CHOICE)

        question = game.play()
        self.progress_label.config(
            text=f"Question {game.current_question_index + 1} of {len(game.questions)}"
        )
        self.score_label.config(text=f"Score: {game.view_score()}")
        self.question_label.config(text=question.get_prompt())

        for option in question.get_options():
            tk.Radiobutton(
                self.radio_frame,
                text=option,
                variable=self.choice_var,
                value=option,
                font=("TkDefaultFont", 12),
                anchor="w",
            ).pack(fill="x", pady=2)

        if game.last_answer_correct is not None:
            current = game.current_question()
            if game.last_answer_correct:
                feedback_text = "Correct! Well done."
                feedback_color = "green"
            else:
                feedback_text = (
                    f"Incorrect. The correct answer was "
                    f"{current.answer if current else '?'}."
                )
                feedback_color = "red"
            self.feedback_label.config(text=feedback_text, fg=feedback_color)
            self.submit_button.config(state="disabled")
            self.next_button.config(state="normal")
        else:
            self.feedback_label.config(text="Choose an answer and click Submit.", fg="black")
            self.submit_button.config(state="normal")
            self.next_button.config(state="disabled")

    def _submit(self) -> None:
        game = self.app.current_game
        if game is None:
            return

        if game.last_answer_correct is not None:
            self.feedback_label.config(
                text="This question has already been answered. Click Next.",
                fg="blue",
            )
            return

        selected = self.choice_var.get()
        if selected == NO_CHOICE:
            self.feedback_label.config(text="Please choose an answer first.", fg="red")
            return

        correct = game.submit_answer(selected)
        if correct:
            self.feedback_label.config(
                text="Correct! Well done.", fg="green"
            )
        else:
            current = game.current_question()
            self.feedback_label.config(
                text=f"Incorrect. The correct answer was {current.answer if current else '?'}.",
                fg="red",
            )

        self.score_label.config(text=f"Score: {game.view_score()}")
        self.submit_button.config(state="disabled")
        self.next_button.config(state="normal")

    def _next(self) -> None:
        game = self.app.current_game
        if game is None:
            return

        next_question = game.next_question()
        if next_question is None:
            self._finish_game()
        else:
            self._render_question()

    def _pause(self) -> None:
        game = self.app.current_game
        if game is None:
            return

        try:
            game.pause()
        except InvalidStateTransitionError as exc:
            messagebox.showerror("Cannot pause", str(exc))
            return
        self.app.show_screen("pause")

    def _end_game(self) -> None:
        game = self.app.current_game
        if game is None:
            return

        if game.state != GameState.PLAYING:
            messagebox.showinfo("End game", "The game is not currently playing.")
            return

        game.game_over()
        self._finish_game()

    def _finish_game(self) -> None:
        if not self._score_recorded:
            self.app.record_score()
            self._score_recorded = True
        self.app.show_screen("game_over")
