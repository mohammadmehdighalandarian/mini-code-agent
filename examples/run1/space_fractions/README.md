# Space Fractions

Space Fractions is a local desktop learning game for sixth-grade fraction
practice. It is implemented in Python 3.11+ with the Tkinter standard-library
GUI and JSON file persistence.

## Install

No third-party packages are required. Use a Python 3.11+ interpreter that
includes Tkinter (the standard `python.org` installers and most operating
system packages do).

```bash
python --version
```

## Run

From the project root:

```bash
python main.py
```

The first launch uses the questions in `data/questions.json`. If that file is
missing or empty, the application starts with the built-in default question
bank and remains fully playable.

## Test

```bash
pytest
```

The tests target only the non-UI domain and persistence logic. They never open
a Tkinter window and never start a `mainloop()`.

## Project layout

```text
main.py                                   # Entry point
requirements.txt                          # No third-party packages
pytest.ini                                # pytest configuration
data/questions.json                       # Persisted question bank
space_fractions/
  models/
    question.py                           # Question model + check_answer()
    game.py                               # Game model + state machine
    user.py                               # Local player
    admin.py                              # Local admin
  repository/
    question_repository.py                # JSON persistence
  ui/
    app.py                                # Tkinter root and navigation
    base_screen.py                        # Shared screen base class
    main_menu_screen.py
    play_screen.py
    pause_screen.py
    game_over_screen.py
    score_screen.py
    help_screen.py
    admin_editor_screen.py
tests/
  test_question.py
  test_game_state.py
  test_game_flow.py
  test_user.py
  test_admin.py
  test_question_repository.py
```

## How the code maps to the architecture diagrams

The source architecture document describes a web microservice system. This
project keeps the domain model and behavior, but implements it as a local
desktop application.

### Class diagram

| Architecture class | Desktop implementation |
|---|---|
| `GameComponent` / `Game` | `space_fractions/models/game.py` |
| `QuestionComponent` / `Question` | `space_fractions/models/question.py` + `space_fractions/repository/question_repository.py` |
| `UserComponent` / `User` | `space_fractions/models/user.py` |
| `AdminComponent` / `Admin` | `space_fractions/models/admin.py` |

`Question` keeps the diagram fields (`id`, `prompt`, `options`) and also has
the `answer` field and `check_answer()` method required by the play sequence
diagram.

### State diagram

`GameState` has exactly the three states from the state diagram:

| Diagram state | Python enum value |
|---|---|
| `Playing` | `GameState.PLAYING = "Playing"` |
| `Paused` | `GameState.PAUSED = "Paused"` |
| `GameOver` | `GameState.GAME_OVER = "GameOver"` |

Initial state is `Playing`. The only transitions are:

- `Playing -> Paused` via `pause()`
- `Paused -> Playing` via `resume()`
- `Playing -> GameOver` via `game_over()`

Any other transition raises `InvalidStateTransitionError`.

### SequenceDiagram1: Play Game

The Tkinter `PlayScreen` follows the same flow:

1. Main Menu creates a `User` and a `Game`, then opens the Play screen.
2. `Game.play()` returns the current `Question`.
3. The screen calls `Question.get_prompt()` and displays the prompt.
4. The player selects an option and clicks Submit.
5. `Game.submit_answer()` calls `Question.check_answer()`.
6. The screen displays the result and updated score.
7. The player clicks Next, which calls `Game.next_question()`.
8. After the last question, `Game.next_question()` calls `Game.game_over()`
   and the app opens the Game Over screen.

### SequenceDiagram2: Update Questions

The `AdminEditorScreen` follows the same flow:

1. The admin fills in or edits question fields.
2. The screen builds an updated `list[Question]`.
3. `Admin.update_questions()` validates and saves the list.
4. `QuestionRepository.save_all()` writes `data/questions.json`.
5. The editor refreshes its list and shows the persisted data.

## Why this is a desktop app instead of the web system

The architecture document targeted a cloud deployment with Node.js, REST,
PostgreSQL, Redis, RabbitMQ, Kubernetes, OAuth2, Prometheus, and related
infrastructure. The target platform for this project is a single-user desktop
application, so that distributed infrastructure is unnecessary:

- Direct Python method calls replace REST/gRPC calls.
- A local JSON file replaces PostgreSQL and Redis persistence/caching.
- A local player name replaces OAuth2 login.
- Tkinter replaces the browser UI and removes the need for a web server.

The educational behavior, state machine, question model, and admin question
update flow are preserved.
