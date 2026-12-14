"""Game model and the Space Fractions state machine.

The state machine has exactly three states from the state diagram:
``Playing``, ``Paused``, and ``GameOver``.  A transition that is not in the
diagram raises :class:`InvalidStateTransitionError`.
"""

from __future__ import annotations

from enum import Enum
from uuid import uuid4

from .question import Question


class GameState(str, Enum):
    """The three states in the Space Fractions game state diagram."""

    PLAYING = "Playing"
    PAUSED = "Paused"
    GAME_OVER = "GameOver"


class InvalidStateTransitionError(RuntimeError):
    """Raised when a game state transition is not in the state diagram."""


class Game:
    """Owns game state and coordinates the current question flow."""

    def __init__(self, questions: list[Question], id: str | None = None):
        self.id = id or f"game-{uuid4().hex[:12]}"
        self.questions = list(questions)
        self.score = 0
        self.state = GameState.PLAYING
        self.current_question_index = 0
        self.last_answer_correct: bool | None = None

        if not self.questions:
            raise ValueError("A game requires at least one question.")

    def play(self) -> Question:
        """Return the current question.

        This maps to ``Game -> Question: getPrompt()`` from the play-flow
        sequence diagram: the returned question is used to display the prompt.
        """
        self._require_state(GameState.PLAYING)
        question = self.current_question()
        if question is None:
            raise ValueError("No current question is available.")
        return question

    def view_score(self) -> int:
        """Return the current score."""
        return self.score

    def submit_answer(self, answer: str) -> bool:
        """Check the supplied answer and update the score when correct.

        Returns ``True`` for a correct answer and ``False`` otherwise.
        """
        self._require_state(GameState.PLAYING)
        if self.last_answer_correct is not None:
            raise ValueError("The current question has already been answered.")

        question = self.current_question()
        if question is None:
            raise ValueError("No current question is available.")

        self.last_answer_correct = question.check_answer(answer)
        if self.last_answer_correct:
            self.score += 1
        return self.last_answer_correct

    def next_question(self) -> Question | None:
        """Advance to the next question.

        Returns the next :class:`Question`, or ``None`` after the last question
        has been answered.  In that case the game transitions to ``GameOver``.
        """
        self._require_state(GameState.PLAYING)
        self.last_answer_correct = None
        self.current_question_index += 1

        if self.current_question_index < len(self.questions):
            return self.current_question()

        self.game_over()
        return None

    def pause(self) -> None:
        """Transition ``Playing -> Paused`` via the ``pause()`` event."""
        self._transition(GameState.PLAYING, GameState.PAUSED)
        self.state = GameState.PAUSED

    def resume(self) -> None:
        """Transition ``Paused -> Playing`` via the ``resume()`` event."""
        self._transition(GameState.PAUSED, GameState.PLAYING)
        self.state = GameState.PLAYING

    def game_over(self) -> None:
        """Transition ``Playing -> GameOver`` via the ``gameOver()`` event."""
        self._transition(GameState.PLAYING, GameState.GAME_OVER)
        self.state = GameState.GAME_OVER

    def current_question(self) -> Question | None:
        """Return the question at the current index without mutating state."""
        if 0 <= self.current_question_index < len(self.questions):
            return self.questions[self.current_question_index]
        return None

    def _require_state(self, expected_state: GameState) -> None:
        if self.state != expected_state:
            raise InvalidStateTransitionError(
                f"Operation requires state {expected_state.value}, "
                f"but the game is in {self.state.value}."
            )

    def _transition(self, source: GameState, target: GameState) -> None:
        if self.state != source:
            raise InvalidStateTransitionError(
                f"Invalid transition from {self.state.value} to "
                f"{target.value}; expected to be in {source.value}."
            )

    def __repr__(self) -> str:
        return (
            f"Game(id={self.id!r}, state={self.state.value!r}, "
            f"score={self.score}, "
            f"question={self.current_question_index + 1}/{len(self.questions)})"
        )
