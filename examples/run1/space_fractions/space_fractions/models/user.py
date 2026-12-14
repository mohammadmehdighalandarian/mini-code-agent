"""Local user model.

The web architecture uses OAuth2 and a ``UserComponent`` for authentication.
The desktop version intentionally has no login: it keeps a local player name
and creates a :class:`User` from that name.
"""

from __future__ import annotations

from .game import Game


class User:
    """A local player."""

    def __init__(self, username: str, id: str = "local-user"):
        self.id = id
        self.username = username

    def play_game(self, game: Game) -> None:
        """Start or resume the current game question.

        Maps to the ``User -> Game: play()`` step in the play sequence.
        """
        game.play()

    def view_score(self, game: Game) -> int:
        """Return the score for the supplied game."""
        return game.view_score()

    def __repr__(self) -> str:
        return f"User(id={self.id!r}, username={self.username!r})"
