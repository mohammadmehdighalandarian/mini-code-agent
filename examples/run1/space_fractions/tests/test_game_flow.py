"""Unit tests for the play flow described by SequenceDiagram1."""

from __future__ import annotations

import pytest

from space_fractions.models.game import Game, GameState, InvalidStateTransitionError
from space_fractions.models.question import Question


def make_game() -> Game:
    return Game(
        questions=[
            Question(id="q1", prompt="What is 1/2 + 1/4?", options=["3/4", "1/6"], answer="3/4"),
            Question(id="q2", prompt="What is 1/3 + 1/6?", options=["1/2", "1/9"], answer="1/2"),
            Question(id="q3", prompt="What is 3/4 - 1/4?", options=["1/2", "1/4"], answer="1/2"),
        ]
    )


def test_play_returns_current_question_prompt() -> None:
    game = make_game()
    question = game.play()
    assert question.get_prompt() == "What is 1/2 + 1/4?"
    assert question.get_options() == ["3/4", "1/6"]


def test_correct_answer_increments_score() -> None:
    game = make_game()
    assert game.submit_answer("3/4") is True
    assert game.view_score() == 1
    assert game.last_answer_correct is True


def test_incorrect_answer_does_not_increment_score() -> None:
    game = make_game()
    assert game.submit_answer("1/6") is False
    assert game.view_score() == 0
    assert game.last_answer_correct is False


def test_next_question_advances_to_next_prompt() -> None:
    game = make_game()
    question = game.next_question()
    assert question is not None
    assert question.id == "q2"
    assert game.current_question_index == 1


def test_final_question_transitions_to_game_over() -> None:
    game = make_game()
    assert game.next_question() is not None  # q2
    assert game.next_question() is not None  # q3
    assert game.next_question() is None
    assert game.state is GameState.GAME_OVER


def test_full_flow_score_and_final_state() -> None:
    game = make_game()

    assert game.submit_answer("3/4") is True
    assert game.next_question().id == "q2"
    assert game.submit_answer("1/9") is False
    assert game.next_question().id == "q3"
    assert game.submit_answer("1/2") is True

    assert game.next_question() is None
    assert game.state is GameState.GAME_OVER
    assert game.view_score() == 2


def test_submit_answer_twice_for_same_question_is_rejected() -> None:
    game = make_game()
    assert game.submit_answer("3/4") is True
    with pytest.raises(ValueError):
        game.submit_answer("1/6")


def test_submit_answer_after_game_over_is_invalid() -> None:
    game = make_game()
    game.game_over()
    with pytest.raises(InvalidStateTransitionError):
        game.submit_answer("3/4")


def test_play_after_game_over_is_invalid() -> None:
    game = make_game()
    game.game_over()
    with pytest.raises(InvalidStateTransitionError):
        game.play()
