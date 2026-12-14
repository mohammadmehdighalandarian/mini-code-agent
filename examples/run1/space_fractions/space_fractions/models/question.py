"""Question model and JSON (de)serialization helpers.

The class diagram lists ``id``, ``prompt``, and ``options``.  The play-flow
sequence diagram also contains a "check answer" step, so this class adds an
``answer`` field and a ``check_answer()`` method.
"""

from __future__ import annotations

from typing import Any


class Question:
    """A multiple-choice fraction question."""

    def __init__(self, id: str, prompt: str, options: list[str], answer: str):
        self.id = id
        self.prompt = prompt
        self.options = list(options)
        self.answer = answer
        self.validate()

    def get_prompt(self) -> str:
        """Return the question prompt text."""
        return self.prompt

    def get_options(self) -> list[str]:
        """Return a copy of the multiple-choice options."""
        return list(self.options)

    def check_answer(self, answer: str) -> bool:
        """Return ``True`` when ``answer`` matches the correct answer.

        The comparison ignores case and surrounding whitespace.
        """
        if answer is None:
            return False
        return answer.strip().casefold() == self.answer.strip().casefold()

    def to_dict(self) -> dict[str, Any]:
        """Serialize this question to a JSON-compatible dictionary."""
        return {
            "id": self.id,
            "prompt": self.prompt,
            "options": list(self.options),
            "answer": self.answer,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Question":
        """Build a validated :class:`Question` from a JSON dictionary."""
        return cls(
            id=str(data["id"]),
            prompt=str(data["prompt"]),
            options=[str(option) for option in data["options"]],
            answer=str(data["answer"]),
        )

    def validate(self) -> None:
        """Raise :class:`ValueError` if the question data is invalid."""
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("Question id must be a non-empty string.")
        if not isinstance(self.prompt, str) or not self.prompt.strip():
            raise ValueError("Question prompt must be a non-empty string.")
        if not isinstance(self.options, list) or len(self.options) < 2:
            raise ValueError("Question must have at least two options.")

        cleaned_options: list[str] = []
        for option in self.options:
            if not isinstance(option, str) or not option.strip():
                raise ValueError("Each option must be a non-empty string.")
            cleaned_options.append(option.strip())
        self.options = cleaned_options

        if not isinstance(self.answer, str) or not self.answer.strip():
            raise ValueError("Question answer must be a non-empty string.")
        self.answer = self.answer.strip()

        if self.answer not in self.options:
            raise ValueError("Question answer must be one of the options.")

    def __repr__(self) -> str:
        return f"Question(id={self.id!r}, prompt={self.prompt!r})"
