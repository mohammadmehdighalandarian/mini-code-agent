"""Unit tests for the Question model."""

from __future__ import annotations

import pytest

from space_fractions.models.question import Question


def make_question() -> Question:
    return Question(
        id="q1",
        prompt="What is 1/2 + 1/4?",
        options=["3/4", "1/6", "2/6", "1/8"],
        answer="3/4",
    )


def test_get_prompt_returns_prompt() -> None:
    question = make_question()
    assert question.get_prompt() == "What is 1/2 + 1/4?"


def test_get_options_returns_all_options() -> None:
    question = make_question()
    assert question.get_options() == ["3/4", "1/6", "2/6", "1/8"]


def test_check_answer_returns_true_for_correct_answer() -> None:
    assert make_question().check_answer("3/4") is True


def test_check_answer_returns_false_for_incorrect_answer() -> None:
    assert make_question().check_answer("1/6") is False


def test_check_answer_ignores_whitespace_and_case() -> None:
    question = make_question()
    assert question.check_answer("  3/4  ") is True
    assert question.check_answer("3/4".upper()) is True


def test_check_answer_none_is_false() -> None:
    assert make_question().check_answer(None) is False


def test_to_dict_contains_question_data() -> None:
    assert make_question().to_dict() == {
        "id": "q1",
        "prompt": "What is 1/2 + 1/4?",
        "options": ["3/4", "1/6", "2/6", "1/8"],
        "answer": "3/4",
    }


def test_from_dict_builds_question() -> None:
    question = Question.from_dict(
        {
            "id": "q1",
            "prompt": "What is 1/2 + 1/4?",
            "options": ["3/4", "1/6", "2/6", "1/8"],
            "answer": "3/4",
        }
    )
    assert question.id == "q1"
    assert question.get_prompt() == "What is 1/2 + 1/4?"
    assert question.get_options() == ["3/4", "1/6", "2/6", "1/8"]
    assert question.check_answer("3/4") is True


def test_validate_rejects_empty_prompt() -> None:
    with pytest.raises(ValueError):
        Question(id="q1", prompt=" ", options=["a", "b"], answer="a")


def test_validate_rejects_too_few_options() -> None:
    with pytest.raises(ValueError):
        Question(id="q1", prompt="Prompt?", options=["a"], answer="a")


def test_validate_rejects_answer_not_in_options() -> None:
    with pytest.raises(ValueError):
        Question(id="q1", prompt="Prompt?", options=["a", "b"], answer="c")


def test_validate_rejects_empty_option() -> None:
    with pytest.raises(ValueError):
        Question(id="q1", prompt="Prompt?", options=["a", " "], answer="a")
