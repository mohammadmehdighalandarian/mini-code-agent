"""Unit tests for the exact Game state machine."""

from __future__ import annotations

import pytest

from space_fractions.models.game import Game, GameState, InvalidStateTransitionError
from space_fractions.models.question import Question


def make_game() -> Game:
    return Game(
        questions=[
            Question(id="q1", prompt="First?", options=["a", "b"], answer="a"),
            Question(id="q2", prompt="Second?", options=["c", "d"], answer="c"),
        ]
    )


def test_initial_state_is_playing() -> None:
    game = make_game()
    assert game.state is GameState.PLAYING
    assert game.state == GameState.PLAYING


def test_pause_transitions_playing_to_paused() -> None:
    game = make_game()
    game.pause()
    assert game.state is GameState.PAUSED


def test_resume_transitions_paused_to_playing() -> None:
    game = make_game()
    game.pause()
    game.resume()
    assert game.state is GameState.PLAYING


def test_game_over_transitions_playing_to_game_over() -> None:
    game = make_game()
    game.game_over()
    assert game.state is GameState.GAME_OVER


def test_resume_from_playing_is_invalid() -> None:
    game = make_game()
    with pytest.raises(InvalidStateTransitionError):
        game.resume()


def test_pause_from_game_over_is_invalid() -> None:
    game = make_game()
    game.game_over()
    with pytest.raises(InvalidStateTransitionError):
        game.pause()


def test_game_over_from_paused_is_invalid() -> None:
    game = make_game()
    game.pause()
    with pytest.raises(InvalidStateTransitionError):
        game.game_over()


def test_pause_twice_is_invalid() -> None:
    game = make_game()
    game.pause()
    with pytest.raises(InvalidStateTransitionError):
        game.pause()
