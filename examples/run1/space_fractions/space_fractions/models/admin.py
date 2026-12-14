"""Local admin model.

Replaces the web ``AdminComponent`` with a plain class that updates questions
through a :class:`QuestionRepository`.
"""

from __future__ import annotations

from ..repository.question_repository import QuestionRepository
from .question import Question


class Admin:
    """An administrator who can update the question bank."""

    def __init__(
        self,
        repository: QuestionRepository | None = None,
        id: str = "local-admin",
        username: str = "Admin",
    ):
        self.id = id
        self.username = username
        self.repository = repository or QuestionRepository()

    def update_questions(self, questions: list[Question]) -> None:
        """Validate and persist the full question list.

        Maps to the ``Admin -> Question: update()`` step in the admin sequence
        diagram.  The desktop implementation writes directly to JSON storage.
        """
        if not isinstance(questions, list) or not questions:
            raise ValueError("At least one question is required.")

        for question in questions:
            if not isinstance(question, Question):
                raise ValueError("Every item in the question list must be a Question.")
            question.validate()

        self.repository.save_all(questions)

    def __repr__(self) -> str:
        return f"Admin(id={self.id!r}, username={self.username!r})"
