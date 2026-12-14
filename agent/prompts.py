"""Prompts for the LLM phases (plan, build, fix).

Every phase starts with a fresh history in the same order:
    1. SYSTEM_PROMPT        (the same text in every phase and every run)
    2. the spec message     (the same text in every phase of a run)
    3. the phase task       (changes per phase)
Messages 1 and 2 are the same in every call, so DeepSeek can serve them from
its cache (cache hits are about 30 times cheaper than cache misses).
"""

from __future__ import annotations

from typing import Any

SYSTEM_PROMPT = """\
You are a careful senior Python developer working as a code agent.
You build a complete desktop project from an architecture specification.
You work only through the tools you are given. All paths are relative to the
project folder. You cannot run anything except the allowed commands.

Target:
- A desktop application with a graphical UI made with Tkinter (Python 3.11+).
  It must NOT be a web app: no web server, no browser, no HTML pages.
- Tkinter and the Python standard library are enough for this project.
  If you still use another package, list it in requirements.txt.

How to turn the specification into code:
- The architecture document describes a web system with microservices
  (Node.js, REST, PostgreSQL, Redis, Kubernetes). Keep its domain model and
  behavior, but build a local desktop app:
  * GameComponent -> a Game class with the state machine
  * QuestionComponent + database -> a Question class + data/questions.json
  * UserComponent + login -> a User class with a local player name, no login
  * AdminComponent -> an Admin class + an admin screen to add and edit questions
  * REST/gRPC calls -> direct method calls
  * Redis, message queues, Kubernetes, monitoring -> not needed
- Classes, fields and methods follow the class diagram: the same names
  (snake_case for Python methods is fine). Question also gets a correct
  `answer` field and a `check_answer()` method, because the sequence diagram
  has a "check answer" step.
- The game state has exactly the states of the state diagram, with its
  transitions. A transition that is not in the diagram raises an error.
- The play flow follows the first sequence diagram; the admin question
  update follows the second one.
- Keep the game logic apart from the Tkinter screens, so the logic is easy
  to test.

Project rules:
- Write every file complete, with real code. No placeholders, no "TODO".
- Add requirements.txt, README.md (how to install, run and test; how the
  code maps to the diagrams; a short section on why this is a desktop app
  and not the web system of the document) and pytest tests in tests/.
- Add pytest.ini at the project root with `testpaths = tests` and
  `pythonpath = .`, so the tests can import the project from the root.
- Tests must not open windows or start a Tkinter main loop. Test the logic.
- Put main.py at the project root, so the game starts with `python main.py`.
- Tkinter: follow the UI rules that come with the build task.
- Big files: split them into several modules. One file must fit in one
  answer of yours.

How to work:
- You may call several tools in one answer. This saves time and money.
- After you write a Python file, check it with run_command py_compile.
- When the work of the current phase is finished, answer with a short
  summary and call no tool. That ends the phase.
"""


def spec_message(spec_json: str) -> dict[str, Any]:
    return {"role": "user", "content": (
        "This is the specification of the system (spec.json). It was made from the "
        "architecture document and the PlantUML views.\n\n```json\n" + spec_json + "\n```")}


def _todo_text(todos: list[dict[str, str]]) -> str:
    if not todos:
        return "(no todo list)"
    marks = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]"}
    return "\n".join(f"{marks.get(t['status'], '[ ]')} {t['task']}" for t in todos)


PLAN_TASK = """\
PHASE: PLAN

Read the specification and write the plan. Do not write any code yet.

1. Write PLAN.md with:
   - the folder layout and one line for every file you will create,
   - how each class (fields, methods) and each state and transition maps to code,
   - the screens of the UI (main menu, play, pause, game over, score, help,
     admin editor) and how the user moves between them,
   - the list of tests.
2. Call todo_write with the work in order, about one task per file.
3. Answer with a one-line summary and no tool call.
"""


def plan_task() -> dict[str, Any]:
    return {"role": "user", "content": PLAN_TASK}


UI_RULES = """\
UI rules (a real bug we saw before, follow them exactly):
- Never use an empty string as the value of a Radiobutton variable. With "",
  Windows shows ALL radio buttons of the group as selected. Use a sentinel:

      NO_CHOICE = "__none__"
      self.choice_var = tk.StringVar(value=NO_CHOICE)
      ...
      self.choice_var.set(NO_CHOICE)   # for every new question
      ...
      if self.choice_var.get() == NO_CHOICE:   # nothing chosen yet

- Before you finish, read your UI files again and check this rule.
"""


def build_task(plan: str, todos: list[dict[str, str]], files: str) -> dict[str, Any]:
    return {"role": "user", "content": f"""\
PHASE: BUILD

Build the whole project now, following the plan and the todo list.
- The plan is already done. Do not plan the whole project again in your
  head: start writing files with tool calls in your first answer.
- Write the files one by one (several per answer is fine).
- Check each Python file with run_command py_compile and fix syntax errors.
- Keep the todo list up to date with todo_write.
- At the end, run run_command pytest once and fix what fails.
- When everything is written, answer with a short summary and no tool call.

{UI_RULES}
PLAN.md:
{plan}

Todo list:
{_todo_text(todos)}

Files now in the project:
{files}
"""}


def fix_task(round_number: int, test_output: str, files: str) -> dict[str, Any]:
    return {"role": "user", "content": f"""\
PHASE: FIX (round {round_number})

The tests of the project fail. Find the cause and fix it.
- Read the files you need before you change them. Prefer edit_file for small changes.
- Fix the code, not the tests. Change a test only if it is really wrong
  about the specification, and then explain why in your summary.
- Never delete, skip or weaken tests to make them pass.
- Run run_command pytest to check your fix.
- When the tests pass, or you cannot do more, answer with a short summary
  and no tool call.

pytest output (last part):
```
{test_output}
```

Files now in the project:
{files}
"""}


def phase_messages(spec_json: str, task: dict[str, Any]) -> list[dict[str, Any]]:
    """The fresh history that starts every LLM phase."""
    return [{"role": "system", "content": SYSTEM_PROMPT}, spec_message(spec_json), task]
