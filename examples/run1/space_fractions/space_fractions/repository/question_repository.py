"""JSON-backed question repository.

This module replaces the PostgreSQL-backed ``QuestionComponent`` database with
a local JSON file.  It is the only module that reads or writes
``data/questions.json``.
"""

from __future__ import annotations

import json
import os
from typing import Any

from ..models.question import Question


class QuestionRepository:
    """Load, save, and manage :class:`Question` objects in a JSON file."""

    def __init__(self, path: str = "data/questions.json"):
        self.path = path

    def load_all(self) -> list[Question]:
        """Load all questions from disk.

        If the file is missing or empty, the built-in default questions are
        returned so the game remains playable on first launch.
        """
        if not os.path.exists(self.path):
            return self._default_questions()

        with open(self.path, "r", encoding="utf-8") as file:
            content = file.read()

        if not content.strip():
            return self._default_questions()

        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Question file {self.path} contains invalid JSON.") from exc

        if not isinstance(data, list):
            raise ValueError("Question file must contain a JSON array.")

        if not data:
            return self._default_questions()

        questions = [Question.from_dict(item) for item in data]
        if not questions:
            return self._default_questions()
        return questions

    def save_all(self, questions: list[Question]) -> None:
        """Write all questions to disk as an indented JSON array."""
        if not isinstance(questions, list):
            raise ValueError("Questions must be provided as a list.")

        self._ensure_parent_directory()
        serialized: list[dict[str, Any]] = [question.to_dict() for question in questions]

        with open(self.path, "w", encoding="utf-8") as file:
            json.dump(serialized, file, indent=2)
            file.write("\n")

    def add(self, question: Question) -> None:
        """Append a new question and persist the updated list."""
        if not isinstance(question, Question):
            raise ValueError("Only Question objects can be added.")
        question.validate()

        questions = self.load_all()
        if any(existing.id == question.id for existing in questions):
            raise ValueError(f"A question with id {question.id!r} already exists.")
        questions.append(question)
        self.save_all(questions)

    def update(self, question: Question) -> None:
        """Replace the question with the same id and persist the list."""
        if not isinstance(question, Question):
            raise ValueError("Only Question objects can be updated.")
        question.validate()

        questions = self.load_all()
        for index, existing in enumerate(questions):
            if existing.id == question.id:
                questions[index] = question
                self.save_all(questions)
                return
        raise ValueError(f"No question with id {question.id!r} was found.")

    def delete(self, question_id: str) -> None:
        """Remove the question with ``question_id`` and persist the list."""
        questions = self.load_all()
        remaining = [question for question in questions if question.id != question_id]

        if len(remaining) == len(questions):
            raise ValueError(f"No question with id {question_id!r} was found.")

        self.save_all(remaining)

    def get(self, question_id: str) -> Question | None:
        """Return one question by id, or ``None`` if it does not exist."""
        for question in self.load_all():
            if question.id == question_id:
                return question
        return None

    def _ensure_parent_directory(self) -> None:
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)

    @staticmethod
    def _default_questions() -> list[Question]:
        """Return a small built-in fraction question bank."""
        return [
            Question(
                id="q1",
                prompt="What is 1/2 + 1/4?",
                options=["3/4", "1/6", "2/6", "1/8"],
                answer="3/4",
            ),
            Question(
                id="q2",
                prompt="What is 1/3 + 1/6?",
                options=["1/2", "1/9", "2/9", "1/3"],
                answer="1/2",
            ),
            Question(
                id="q3",
                prompt="What is 3/4 - 1/4?",
                options=["1/2", "1/4", "2/4", "3/4"],
                answer="1/2",
            ),
            Question(
                id="q4",
                prompt="What is 1/2 of 1/2?",
                options=["1/4", "1/2", "1/8", "2/4"],
                answer="1/4",
            ),
            Question(
                id="q5",
                prompt="Which fraction is equivalent to 2/4?",
                options=["1/2", "1/4", "2/3", "3/4"],
                answer="1/2",
            ),
        ]
