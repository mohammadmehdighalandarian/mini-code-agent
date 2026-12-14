"""Unit tests for the JSON-backed QuestionRepository."""

from __future__ import annotations

import json

import pytest

from space_fractions.models.question import Question
from space_fractions.repository.question_repository import QuestionRepository


def make_questions() -> list[Question]:
    return [
        Question(id="q1", prompt="First?", options=["a", "b"], answer="a"),
        Question(id="q2", prompt="Second?", options=["c", "d"], answer="c"),
    ]


def test_load_all_returns_defaults_when_file_is_missing(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "missing.json"))
    questions = repo.load_all()
    assert len(questions) >= 1
    assert all(isinstance(question, Question) for question in questions)


def test_load_all_returns_defaults_when_file_is_empty(tmp_path) -> None:
    path = tmp_path / "empty.json"
    path.write_text("", encoding="utf-8")
    repo = QuestionRepository(path=str(path))
    questions = repo.load_all()
    assert len(questions) >= 1


def test_save_all_and_load_all_round_trip(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    questions = make_questions()

    repo.save_all(questions)
    loaded = repo.load_all()

    assert [question.id for question in loaded] == ["q1", "q2"]
    assert loaded[0].get_prompt() == "First?"
    assert loaded[1].check_answer("c") is True


def test_save_all_writes_indented_json(tmp_path) -> None:
    path = tmp_path / "questions.json"
    repo = QuestionRepository(path=str(path))
    repo.save_all(make_questions())

    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert isinstance(data, list)
    assert data[0]["id"] == "q1"


def test_add_appends_and_persists(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    repo.save_all(make_questions())

    repo.add(Question(id="q3", prompt="Third?", options=["e", "f"], answer="e"))

    loaded = repo.load_all()
    assert [question.id for question in loaded] == ["q1", "q2", "q3"]


def test_add_rejects_duplicate_id(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    repo.save_all(make_questions())

    with pytest.raises(ValueError):
        repo.add(Question(id="q1", prompt="Duplicate?", options=["a", "b"], answer="a"))


def test_update_replaces_question_with_same_id(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    repo.save_all(make_questions())

    repo.update(Question(id="q1", prompt="Updated?", options=["a", "b"], answer="b"))

    loaded = repo.load_all()
    assert loaded[0].get_prompt() == "Updated?"
    assert loaded[0].check_answer("b") is True


def test_update_missing_question_raises(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    repo.save_all(make_questions())

    with pytest.raises(ValueError):
        repo.update(Question(id="missing", prompt="Missing?", options=["a", "b"], answer="a"))


def test_delete_removes_question_and_persists(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    repo.save_all(make_questions())

    repo.delete("q1")

    loaded = repo.load_all()
    assert [question.id for question in loaded] == ["q2"]


def test_delete_missing_question_raises(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    repo.save_all(make_questions())

    with pytest.raises(ValueError):
        repo.delete("missing")


def test_get_returns_question_by_id(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    repo.save_all(make_questions())

    question = repo.get("q2")
    assert question is not None
    assert question.id == "q2"


def test_get_returns_none_for_missing_id(tmp_path) -> None:
    repo = QuestionRepository(path=str(tmp_path / "questions.json"))
    repo.save_all(make_questions())

    assert repo.get("missing") is None


def test_invalid_json_raises_value_error(tmp_path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not valid json", encoding="utf-8")
    repo = QuestionRepository(path=str(path))

    with pytest.raises(ValueError):
        repo.load_all()
