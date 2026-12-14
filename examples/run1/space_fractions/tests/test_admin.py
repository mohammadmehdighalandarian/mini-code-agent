"""Unit tests for the local Admin model."""

from __future__ import annotations

import pytest

from space_fractions.models.admin import Admin
from space_fractions.models.question import Question
from space_fractions.repository.question_repository import QuestionRepository


def make_questions() -> list[Question]:
    return [
        Question(id="q1", prompt="First?", options=["a", "b"], answer="a"),
        Question(id="q2", prompt="Second?", options=["c", "d"], answer="c"),
    ]


def test_update_questions_persists_through_repository(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    admin = Admin(repository=repo)
    questions = make_questions()

    admin.update_questions(questions)

    loaded = repo.load_all()
    assert [question.id for question in loaded] == ["q1", "q2"]
    assert loaded[0].get_prompt() == "First?"


def test_update_questions_rejects_empty_list(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    admin = Admin(repository=repo)

    with pytest.raises(ValueError):
        admin.update_questions([])


def test_update_questions_rejects_invalid_question(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    admin = Admin(repository=repo)
    questions = make_questions()

    with pytest.raises(ValueError):
        admin.update_questions([questions[0], "not-a-question"])
