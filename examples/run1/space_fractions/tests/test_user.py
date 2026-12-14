"""Unit tests for the local User model."""

from __future__ import annotations

from space_fractions.models.game import Game
from space_fractions.models.question import Question
from space_fractions.models.user import User


def make_game() -> Game:
    game = Game(
        questions=[
            Question(id="q1", prompt="What is 1/2 + 1/4?", options=["3/4", "1/6"], answer="3/4"),
            Question(id="q2", prompt="What is 1/3 + 1/6?", options=["1/2", "1/9"], answer="1/2"),
        ]
    )
    game.submit_answer("3/4")
    return game


def test_play_game_delegates_to_game_play(monkeypatch) -> None:
    game = make_game()
    calls: list[str] = []
    monkeypatch.setattr(game, "play", lambda: calls.append("play"))
    user = User(username="Player 1")

    user.play_game(game)

    assert calls == ["play"]


def test_view_score_delegates_to_game_view_score() -> None:
    game = make_game()
    user = User(username="Player 1")
    assert user.view_score(game) == 1
