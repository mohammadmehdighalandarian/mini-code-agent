# Space Fractions - Desktop Implementation Plan

## 1. Goal

Build a local Python 3.11+ desktop application with a Tkinter GUI. The app keeps
the domain model and behavior from the architecture document, but replaces the
web/microservice stack (Node.js, REST, PostgreSQL, Redis, RabbitMQ, Kubernetes)
with direct Python classes and JSON file persistence.

- `GameComponent` -> `Game` class with the state machine.
- `QuestionComponent` + database -> `Question` class + `data/questions.json`.
- `UserComponent` + login -> `User` class with a local player name; no login.
- `AdminComponent` -> `Admin` class + an admin editor screen.
- REST/gRPC calls -> direct method calls.
- Redis, queues, monitoring -> not used.

The game logic is kept separate from the Tkinter screens so it can be tested
without opening windows or starting a Tkinter main loop.

## 2. Folder Layout

```
project-root/
├── main.py                                   # Application entry point: starts Tkinter app.
├── requirements.txt                          # No third-party packages; Tkinter is stdlib.
├── README.md                                 # Install, run, test, diagram mapping, desktop rationale.
├── pytest.ini                                # pytest config: testpaths=tests, pythonpath=.
├── PLAN.md                                   # This plan.
├── data/
│   └── questions.json                        # Persisted fraction questions used by the app.
├── space_fractions/
│   ├── __init__.py                           # Package marker and public package exports.
│   ├── models/
│   │   ├── __init__.py                       # Exports Game, Question, User, Admin, GameState.
│   │   ├── question.py                       # Question class with prompt, options, answer, check_answer().
│   │   ├── game.py                           # Game class, GameState enum, transition logic and errors.
│   │   ├── user.py                           # User class with local player name and play/view methods.
│   │   └── admin.py                          # Admin class with update_questions().
│   ├── repository/
│   │   ├── __init__.py                       # Exports QuestionRepository.
│   │   └── question_repository.py            # Load/save/add/update/delete Question JSON persistence.
│   └── ui/
│       ├── __init__.py                       # UI package marker.
│       ├── base_screen.py                    # BaseScreen Tkinter frame with shared app reference.
│       ├── main_menu_screen.py               # Main menu: play, score, help, admin editor, quit.
│       ├── play_screen.py                    # Game play screen: prompt, options, answer, score, pause/end.
│       ├── pause_screen.py                   # Paused screen: resume or quit to menu.
│       ├── game_over_screen.py               # End scene: final score, play again, menu.
│       ├── score_screen.py                   # View score history screen.
│       ├── help_screen.py                    # Help/instructions screen.
│       ├── admin_editor_screen.py            # Admin question add/edit/delete/persist screen.
│       └── app.py                            # SpaceFractionsApp Tk root, screen navigation, shared state.
└── tests/
    ├── test_question.py                      # Question fields, check_answer(), JSON serialization.
    ├── test_game_state.py                    # Exact state machine states and allowed transitions.
    ├── test_game_flow.py                     # Full play flow: prompt -> answer -> score -> game over.
    ├── test_user.py                          # User play_game() and view_score() delegation.
    ├── test_admin.py                         # Admin update_questions() persistence behavior.
    └── test_question_repository.py           # Repository CRUD and JSON round-trip with tmp_path.
```

## 3. Class Mapping

### 3.1 `Game` (`space_fractions/models/game.py`)

The `Game` class owns the game state data and enforces the state diagram.

Fields:

| Spec field | Python field | Notes |
|---|---|---|
| `id: string` | `id: str` | Unique game id. |
| `score: int` | `score: int` | Starts at 0, increments for correct answers. |

Additional fields needed for a playable desktop game:

| Python field | Purpose |
|---|---|
| `questions: list[Question]` | Questions for the current game. |
| `state: GameState` | Current state; initial value is `GameState.PLAYING`. |
| `current_question_index: int` | Index of the question being played. |
| `last_answer_correct: bool | None` | Result of the last submitted answer. |

Methods:

| Spec method | Python method | Behavior |
|---|---|---|
| `play()` | `play() -> Question` | Returns the current `Question`; must be called in `PLAYING`. |
| `viewScore()` | `view_score() -> int` | Returns the current score. |
| (from sequence) | `submit_answer(answer: str) -> bool` | Calls `Question.check_answer()`, increments score when correct, stores feedback. |
| (from sequence) | `next_question() -> Question | None` | Moves to the next question; if none remain, transitions to `GAME_OVER`. |
| (from state diagram) | `pause()` | Transition `PLAYING -> PAUSED`. |
| (from state diagram) | `resume()` | Transition `PAUSED -> PLAYING`. |
| (from state diagram) | `game_over()` | Transition `PLAYING -> GAME_OVER`. |
| (helper) | `current_question() -> Question | None` | Returns question at current index without mutating state. |

### 3.2 `Question` (`space_fractions/models/question.py`)

The class diagram lists `id`, `prompt`, and `options`. Because the sequence
diagram has a "check answer" step, `Question` also gets an `answer` field and a
`check_answer()` method.

Fields:

| Spec field | Python field | Notes |
|---|---|---|
| `id: string` | `id: str` | Stable question id. |
| `prompt: string` | `prompt: str` | The fraction question text. |
| `options: List<string>` | `options: list[str]` | Multiple-choice options. |
| `answer` (added) | `answer: str` | Correct answer; must be one of `options`. |

Methods:

| Spec method | Python method | Behavior |
|---|---|---|
| `getPrompt()` | `get_prompt() -> str` | Returns prompt. |
| `getOptions()` | `get_options() -> list[str]` | Returns options. |
| (added) | `check_answer(answer: str) -> bool` | Case-insensitive, whitespace-trimmed comparison with `self.answer`. |
| (added) | `to_dict() -> dict` | Serialize for JSON persistence. |
| (added) | `from_dict(data: dict) -> Question` | Deserialize and validate a JSON object. |
| (added) | `validate() -> None` | Raise `ValueError` if prompt is empty, options are insufficient, or answer is not an option. |

### 3.3 `User` (`space_fractions/models/user.py`)

No login. The UI asks for a local player name and creates a `User`.

Fields:

| Spec field | Python field | Notes |
|---|---|---|
| `id: string` | `id: str` | Local user id, e.g. `"local-user"`. |
| `username: string` | `username: str` | Player name entered on the main menu. |

Methods:

| Spec method | Python method | Behavior |
|---|---|---|
| `playGame(game: Game)` | `play_game(game: Game) -> None` | Delegates to `game.play()`. |
| `viewScore(game: Game)` | `view_score(game: Game) -> int` | Delegates to `game.view_score()`. |

### 3.4 `Admin` (`space_fractions/models/admin.py`)

Fields:

| Spec field | Python field | Notes |
|---|---|---|
| `id: string` | `id: str` | Local admin id, e.g. `"local-admin"`. |
| `username: string` | `username: str` | Admin name, e.g. `"Admin"`. |

Additional field:

| Python field | Purpose |
|---|---|
| `repository: QuestionRepository` | Persistence target used by `update_questions()`. |

Methods:

| Spec method | Python method | Behavior |
|---|---|---|
| `updateQuestions(questions: List<Question>)` | `update_questions(questions: list[Question]) -> None` | Validates and saves the full question list through `QuestionRepository.save_all()`. |

### 3.5 `QuestionRepository` (`space_fractions/repository/question_repository.py`)

Replaces the PostgreSQL `QuestionComponent` database with JSON persistence.

Methods:

| Python method | Behavior |
|---|---|
| `__init__(path: str = "data/questions.json")` | Store the JSON file path. |
| `load_all() -> list[Question]` | Load all questions from JSON. If the file is missing/empty, return built-in default questions. |
| `save_all(questions: list[Question]) -> None` | Write all questions to JSON with indentation. |
| `add(question: Question) -> None` | Append a new question and persist. |
| `update(question: Question) -> None` | Replace the question with the same id and persist. |
| `delete(question_id: str) -> None` | Remove the question with the given id and persist. |
| `get(question_id: str) -> Question | None` | Find one question by id. |

## 4. State Machine Mapping

States are exactly:

| Spec state | Python enum value |
|---|---|
| `Playing` | `GameState.PLAYING = "Playing"` |
| `Paused` | `GameState.PAUSED = "Paused"` |
| `GameOver` | `GameState.GAME_OVER = "GameOver"` |

Initial state:

| Spec | Python |
|---|---|
| `initial = Playing` | `Game.__init__()` sets `self.state = GameState.PLAYING` |

Transitions:

| Spec transition | Python method | Allowed only from | Raises otherwise |
|---|---|---|---|
| `Playing -> Paused` via `pause()` | `Game.pause()` | `PLAYING` | `InvalidStateTransitionError` |
| `Paused -> Playing` via `resume()` | `Game.resume()` | `PAUSED` | `InvalidStateTransitionError` |
| `Playing -> GameOver` via `gameOver()` | `Game.game_over()` | `PLAYING` | `InvalidStateTransitionError` |

Any transition not in the diagram raises `InvalidStateTransitionError`. For
example, `game_over()` from `PAUSED` and `resume()` from `PLAYING` are invalid.

`Game.next_question()` calls `self.game_over()` internally only when the last
question has been answered and the current state is still `PLAYING`.

## 5. Sequence Diagram Mapping

### 5.1 SequenceDiagram1 - Play Game

| Spec step | Desktop implementation |
|---|---|
| `User -> Game: play()` | Main menu Play button creates `User` and `Game`, then calls/show the play screen, which calls `game.play()`. |
| `Game -> Question: getPrompt()` | `PlayScreen` calls `game.play()` and `question.get_prompt()`. |
| `Question -> Game: return prompt` | Direct Python return value. |
| `Game -> User: display prompt` | `PlayScreen` displays prompt label. |
| `User -> Game: submit answer` | Play screen Submit button calls `game.submit_answer(selected_option)`. |
| `Game -> Question: check answer` | `game.submit_answer()` calls `question.check_answer(answer)`. |
| `Question -> Game: return result` | `check_answer()` returns `True` or `False`. |
| `Game -> User: display result` | Play screen shows correct/incorrect feedback and updated score. |

After the result is displayed, the user clicks Next. The app calls
`game.next_question()`. When all questions are exhausted, `Game.game_over()`
runs and the app opens the Game Over screen.

### 5.2 SequenceDiagram2 - Update Questions

| Spec step | Desktop implementation |
|---|---|
| `Admin -> Question: update()` | Admin editor screen collects question data from form fields. |
| `Question -> Admin: return success` | Admin editor calls `admin.update_questions(questions)`, which calls `QuestionRepository.save_all()`. |

The admin screen supports add, edit, and delete. Each change builds an updated
`list[Question]` and persists it through `Admin.update_questions()`.

## 6. UI Screens and Navigation

The Tkinter app uses a `SpaceFractionsApp(tk.Tk)` root and a content
`tk.Frame`. `show_screen(name)` destroys the current screen frame and builds the
requested screen in the container. Shared runtime state is stored on the app:
`repository`, `current_user`, `current_game`, `admin`, and `score_history`.

| Screen | File | Purpose | Navigation from it |
|---|---|---|---|
| Main Menu | `main_menu_screen.py` | Player name entry, Play, View Score, Help, Admin Editor, Quit | Play, Score, Help, Admin Editor, Quit |
| Play | `play_screen.py` | Shows prompt, options, score, question number, feedback; Submit, Next, Pause, End Game | Pause, Game Over |
| Pause | `pause_screen.py` | Shows "Paused"; Resume and Quit to Main Menu | Play (resume), Main Menu (quit/discard game) |
| Game Over | `game_over_screen.py` | Shows final score and short feedback; Play Again and Main Menu | Play (new game), Main Menu, Score |
| Score | `score_screen.py` | Shows past player/score entries from `score_history` | Main Menu |
| Help | `help_screen.py` | Explains fractions gameplay and controls | Main Menu |
| Admin Editor | `admin_editor_screen.py` | List, add, edit, delete, and persist questions | Main Menu |

### Navigation details

- Main Menu -> Play: creates `User` from the entered player name and a new
  `Game` with all questions from the repository. The `Game` initial state is
  `Playing`.
- Play -> Pause: calls `game.pause()` (valid `Playing -> Paused`).
- Pause -> Play: calls `game.resume()` (valid `Paused -> Playing`).
- Pause -> Main Menu: discards the current game. No invalid state transition is
  attempted because quitting the game from the pause screen simply abandons the
  `Game` object.
- Play -> Game Over:
  - after the last question, `game.next_question()` calls `game.game_over()`; or
  - the End Game button calls `game.game_over()` while `Playing`.
- Game Over -> Play: creates a brand-new `Game` in `Playing` state.
- The app records each finished game into `score_history` before showing Game
  Over.

## 7. Data File

`data/questions.json` is a JSON array:

```json
[
  {
    "id": "q1",
    "prompt": "What is 1/2 + 1/4?",
    "options": ["3/4", "1/6", "2/6", "1/8"],
    "answer": "3/4"
  }
]
```

The repository is the only module that reads and writes this file. If the file
is missing, the app starts with built-in default questions so the game is still
playable.

## 8. Tests

All tests target the non-UI logic modules only. No test opens a Tkinter window
or starts `mainloop()`.

| Test file | Coverage |
|---|---|
| `tests/test_question.py` | `get_prompt()`, `get_options()`, `check_answer()` true/false and whitespace/case handling, `to_dict()`/`from_dict()`, validation errors. |
| `tests/test_game_state.py` | Initial state is `PLAYING`; `pause()` -> `PAUSED`; `resume()` -> `PLAYING`; `game_over()` -> `GAME_OVER`; invalid transitions raise. |
| `tests/test_game_flow.py` | `play()` returns current question; correct answer increments score; incorrect answer does not; `next_question()` advances; final question leads to `GAME_OVER`; `view_score()` reports final score. |
| `tests/test_user.py` | `User.play_game(game)` calls `game.play()`; `User.view_score(game)` returns game score. |
| `tests/test_admin.py` | `Admin.update_questions()` saves the provided list using a repository pointed at `tmp_path`. |
| `tests/test_question_repository.py` | `load_all()`, `save_all()`, `add()`, `update()`, `delete()`, `get()`, JSON round-trip, missing-file default behavior. |

Run tests with:

```bash
pytest
```

## 9. Build Order

1. Write the package skeleton and `pytest.ini`.
2. Implement `Question`, `Game`/state machine, `User`, and `Admin`.
3. Implement `QuestionRepository` and `data/questions.json`.
4. Implement UI base/app and screens.
5. Write `main.py`, `requirements.txt`, and `README.md`.
6. Write tests and run `py_compile` plus `pytest`.
