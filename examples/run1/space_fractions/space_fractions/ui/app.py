"""Tkinter application root and screen navigation."""

from __future__ import annotations

import tkinter as tk

from ..models import Admin, Game, GameState, Question, User
from ..repository import QuestionRepository


class SpaceFractionsApp(tk.Tk):
    """The desktop application window.

    This class owns the shared runtime state that the web architecture kept in
    microservices and databases: the question repository, the current player,
    the current game, the local admin, and the score history.
    """

    def __init__(self):
        super().__init__()
        self.title("Space Fractions")
        self.geometry("760x540")
        self.minsize(640, 480)

        self.repository = QuestionRepository()
        self.admin = Admin(repository=self.repository)
        self.current_user: User | None = None
        self.current_game: Game | None = None
        self.score_history: list[dict[str, object]] = []

        self.container = tk.Frame(self)
        self.container.pack(fill="both", expand=True)

        self.show_screen("menu")

    def show_screen(self, name: str) -> None:
        """Destroy the current screen and build the requested one."""
        for child in self.container.winfo_children():
            child.destroy()

        if name == "menu":
            from .main_menu_screen import MainMenuScreen

            screen = MainMenuScreen(self.container, self)
        elif name == "play":
            if self.current_game is None:
                self.start_new_game()
            from .play_screen import PlayScreen

            screen = PlayScreen(self.container, self)
        elif name == "pause":
            from .pause_screen import PauseScreen

            screen = PauseScreen(self.container, self)
        elif name == "game_over":
            from .game_over_screen import GameOverScreen

            screen = GameOverScreen(self.container, self)
        elif name == "score":
            from .score_screen import ScoreScreen

            screen = ScoreScreen(self.container, self)
        elif name == "help":
            from .help_screen import HelpScreen

            screen = HelpScreen(self.container, self)
        elif name == "admin":
            from .admin_editor_screen import AdminEditorScreen

            screen = AdminEditorScreen(self.container, self)
        else:
            raise ValueError(f"Unknown screen name: {name!r}")

        screen.pack(fill="both", expand=True)

    def start_new_game(self) -> None:
        """Create a new :class:`Game` in the initial ``Playing`` state."""
        questions = self.repository.load_all()
        self.current_game = Game(questions=questions)

    def record_score(self, game: Game | None = None) -> None:
        """Append a finished game to the local score history."""
        game = game or self.current_game
        if game is None:
            return

        username = self.current_user.username if self.current_user else "Player"
        self.score_history.append(
            {
                "username": username,
                "score": game.view_score(),
                "total_questions": len(game.questions),
            }
        )
