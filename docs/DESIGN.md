# Design: mini-code-agent

This document describes how the agent works before we write the code.
It is based on the notes in [RESEARCH.md](RESEARCH.md) and on the two input
files in `inputs/`.

The agent takes an architecture document and PlantUML views, and generates
a full desktop project for the "Space Fractions" game. It uses the
`deepseek-v4-pro` model. One full run must cost less than 1 USD.

## 0. Overview

```
inputs/*.md ──► preprocess (no LLM) ──► spec.json
                                          │
                     ┌────────────────────┘
                     ▼
          plan ──► build ──► test/fix (max 2 rounds) ──► report
          (LLM)    (LLM)     (pytest + LLM)               (no LLM)
                     │
                     └──► agent loop: model ─► tool calls ─► results ─► model
```

Code layout:

| File | Job |
|---|---|
| `agent/preprocess.py` | Markdown + PlantUML to `spec.json`. Pure Python, no LLM. |
| `agent/config.py` | Model name, base URL, prices, budget, limits. |
| `agent/llm.py` | DeepSeek client (OpenAI SDK), tool calls, token usage, cost. |
| `agent/tools.py` | The 6 tools and the sandbox checks. |
| `agent/runner.py` | Runs the generated project's tests (venv, bundled pytest, or current Python). |
| `agent/loop.py` | The agent loop and its stop rules. |
| `agent/pipeline.py` | The phases: preprocess, plan, build, test/fix, report. |
| `agent/prompts.py` | System prompts for each phase. |
| `app/gui.py`, `main.py` | Tkinter GUI (entry point of the .exe). |
| `cli.py` | Same pipeline from the command line, for testing. |
| `tests/` | Tests for the agent, with a fake LLM (no network). |

## 1. spec.json (output of the preprocessor)

The architecture document is full of things the model does not need for
a desktop game (Kubernetes YAML, SQL, proto files), and the PlantUML views
are text the model would have to parse itself. So we turn both files into
one structured JSON file first. The professor's task also suggests this
step. It costs nothing, and our tests check that every class, state and
message was captured.

Note on size: for these two inputs the compact spec is about 4,000 tokens,
close to the raw files (about 3,500). The gain is structure and clean
content, not size. Because the spec is the same in every call, it is
almost always a cache hit, so it costs very little.

`preprocess.py` keeps the headings, text, tables and bullet lists of the
document (code blocks are dropped and only counted), and parses every
PlantUML block with simple regex rules. A short part of the real output:

```json
{
  "project": "Space Fractions",
  "summary": "The Space Fractions system is a web-based, interactive learning tool ...",
  "document": {
    "requirements": [
      {"id": "FR-1", "text": "Play game", "diagrams": ["UseCaseDiagram"],
       "components": ["GameComponent"], "rationale": "Allows users to play the game"}
    ],
    "components": [{"name": "GameComponent",
                    "description": "responsible for game logic and user interaction"}],
    "original_stack": ["Node.js 18", "Express.js 4", "PostgreSQL 14", "..."],
    "sections": [{"title": "Kubernetes-ready plan", "level": 2,
                  "omitted_code_blocks": ["yml"]}]
  },
  "views": {
    "diagrams": [{"name": "UseCaseDiagram", "type": "usecase", "view": "ScenarioView"}],
    "use_cases": {"actors": ["End User", "Admin"],
                  "cases": [{"name": "Play Game", "actors": ["End User"]}]},
    "classes": [{"name": "User",
                 "fields": [{"name": "id", "type": "string", "visibility": "-"}],
                 "methods": [{"name": "playGame", "params": [{"name": "game", "type": "Game"}],
                              "returns": "void", "visibility": "+"}]}],
    "relations": [{"from": "Game", "to": "Question", "arrow": "--*", "kind": "composition"}],
    "objects": {"objects": ["game1", "question1"], "links": [{"from": "game1", "to": "question1"}]},
    "state_machine": {"states": ["Playing", "Paused", "GameOver"], "initial": "Playing",
                      "final": [], "transitions": [
                        {"from": "Playing", "to": "Paused", "event": "pause()"}]},
    "activity": [{"kind": "start"}, {"kind": "action", "text": "play game"},
                 {"kind": "if", "text": "game over?", "branch": "yes"}],
    "sequences": [{"name": "SequenceDiagram1", "participants": ["User", "Game", "Question"],
                   "steps": [{"from": "User", "to": "Game", "message": "play()"}],
                   "scenario": ""}],
    "collaborations": [{"name": "CollaborationDiagram1", "scenario": "Play Game",
                        "same_steps_as": "SequenceDiagram1"}],
    "packages": {"packages": [{"name": "Game", "classes": ["Game", "Question"]}],
                 "links": [{"from": "Game", "to": "User"}]},
    "components": {"elements": [{"kind": "artifact", "name": "GameComponent"}],
                   "links": [{"from": "GameComponent", "to": "QuestionComponent"}]},
    "deployment": {"elements": ["..."], "links": ["..."]},
    "containers": {"elements": ["..."], "links": ["..."]}
  },
  "target": {"platform": "desktop", "language": "Python 3.11+", "ui": "tkinter"}
}
```

Expected content from the real inputs: 4 classes (Game, Question, User,
Admin) with fields and methods, 3 states and 3 transitions, 4 use cases,
2 sequence diagrams. The collaboration diagrams repeat the sequence
diagrams, so we keep their scenario name and a pointer (`same_steps_as`)
to the sequence diagram.

## 2. Tools

The model can call 6 tools. They use the OpenAI tool format, which the
DeepSeek API accepts. All paths are relative to the output folder.

```json
[
  {"type": "function", "function": {
    "name": "read_file",
    "description": "Read a text file from the project.",
    "parameters": {"type": "object", "properties": {
      "path": {"type": "string"}}, "required": ["path"]}}},

  {"type": "function", "function": {
    "name": "write_file",
    "description": "Create or overwrite a text file. Parent folders are created.",
    "parameters": {"type": "object", "properties": {
      "path": {"type": "string"},
      "content": {"type": "string"}}, "required": ["path", "content"]}}},

  {"type": "function", "function": {
    "name": "edit_file",
    "description": "Replace one exact text in a file. old_text must appear exactly once.",
    "parameters": {"type": "object", "properties": {
      "path": {"type": "string"},
      "old_text": {"type": "string"},
      "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}}},

  {"type": "function", "function": {
    "name": "list_dir",
    "description": "List files in a folder of the project (recursive).",
    "parameters": {"type": "object", "properties": {
      "path": {"type": "string", "default": "."}}}}},

  {"type": "function", "function": {
    "name": "run_command",
    "description": "Run an allowed command in the project folder. Allowed: 'pytest' and 'py_compile <file>'.",
    "parameters": {"type": "object", "properties": {
      "command": {"type": "string", "enum": ["pytest", "py_compile"]},
      "target": {"type": "string", "description": "File or test path, optional."}},
      "required": ["command"]}}},

  {"type": "function", "function": {
    "name": "todo_write",
    "description": "Replace the todo list. Use it to plan and track the work.",
    "parameters": {"type": "object", "properties": {
      "todos": {"type": "array", "items": {"type": "object", "properties": {
        "task": {"type": "string"},
        "status": {"type": "string", "enum": ["pending", "in_progress", "done"]}},
        "required": ["task", "status"]}}}, "required": ["todos"]}}}
]
```

Every tool returns a short text result. Errors are returned as text too
(for example `ERROR: old_text not found`), so the model can fix its own
mistake. Long results are cut to 8,000 characters with a note.

`run_command` takes a command name, not a shell string. The agent builds
the real command itself, so the model can never run anything else.

## 3. The agent loop

```
messages = [system prompt, phase task]
for step in range(max_steps):
    check budget (stop before the call if it can pass the limit)
    response = model(messages, tools)
    messages.append(full assistant message, with reasoning_content)
    if no tool_calls: phase is done, stop
    for each tool call:
        result = run tool (inside the sandbox)
        messages.append({"role": "tool", "tool_call_id": id, "content": result})
    log the step
```

Stop rules:

1. **Done:** the model answers with no tool call.
2. **Max steps:** each phase has its own limit (see section 4).
3. **Budget:** the cost so far plus the worst case of the next call would
   pass the budget (default 0.90 USD).
4. **Stop button:** the GUI sets a flag. The loop checks it before each step.
5. **Repeated error:** the same tool error 3 times in a row stops the phase.
6. **Output limit:** an answer cut by `max_tokens` with no tool call is not
   "done". The loop tells the model to go on in smaller pieces; 3 cut
   answers in a row stop the phase. We found this in a real run: the
   model spent all 16,000 output tokens on reasoning in the first build
   step, and the old loop took the empty answer as "done".

Every step is logged to `run_log.jsonl` and sent to a callback for the GUI:
step number, tool name, short arguments, tokens, cost so far. File content
is not logged in full. The API key is never logged.

### Thinking mode and tool calls

`deepseek-v4-pro` uses thinking mode by default. The DeepSeek docs say: when
`tools` are used, the `reasoning_content` of every earlier assistant
message must be sent back in later requests, or the API returns HTTP 400.
So the loop appends the whole assistant message (content, reasoning_content
and tool_calls) to the history. When we cut the history, we never leave a
`tool` message without its assistant message, because that also gives a 400.

Settings: `extra_body={"thinking": {"type": "enabled"}}`,
`reasoning_effort="high"`. `temperature` is ignored in thinking mode, so we
do not set it. If a gateway does not support thinking with tools, a config
flag can turn thinking off.

### Context management

Each phase starts with a fresh, short history: system prompt, `spec.json`,
`PLAN.md` and the current file list. Old phases are not sent again. Inside
one phase the history only grows (we do not rewrite old messages), so the
prefix stays the same and DeepSeek's cache can reuse it. Tool results are
cut to 8,000 characters, so one big file cannot fill the context.

## 4. Pipeline phases

| Phase | LLM | Tools | Max steps | Output |
|---|---|---|---|---|
| 1. Preprocess | no | none | - | `spec.json` |
| 2. Plan | yes | write_file, todo_write, list_dir | 6 | `PLAN.md`, todo list |
| 3. Build | yes | all | 40 | the game source code, tests, README |
| 4. Test/fix | pytest, then LLM if it fails | all | 15 per round, 2 rounds | passing tests (we hope) |
| 5. Report | no | none | - | `REPORT.md` |

Folder of one run (`--out`, for example `output/run1`):

```
output/run1/
  spec.json          made by the preprocessor
  run_log.jsonl      one JSON line per event (step, phase, tests)
  REPORT.md          made at the end, without the LLM
  space_fractions/   the generated project, with PLAN.md
```

The tools can only write inside `space_fractions/`, so the model cannot
change the log, the spec or the report. A run needs a new (or empty)
output folder.

- **Plan:** the model reads the spec and writes `PLAN.md`: folder layout,
  one line per file, how each class and state maps to code, and the test
  list. It also writes the todo list.
- **Build:** the model follows the plan and the todo list. It writes files
  one by one and checks them with `py_compile`.
- **Test/fix:** the agent itself runs `pytest` (from its own bundled copy
  when it runs as the .exe, see section 8). If all tests pass, the
  phase ends with no LLM call. If not, the failing output (cut to the last
  4,000 characters) goes to the model, which fixes the code. At most 2
  rounds. The model may not delete or weaken tests to make them pass.
- **Report:** plain Python writes `REPORT.md`: files made, test results,
  steps, tokens (cache hit, cache miss, output), cost per phase and total
  cost, and the price table used.

## 5. Cost control

Prices for `deepseek-v4-pro` per 1M tokens (from the DeepSeek pricing page,
checked 11 Dec 2026):

| | Off-peak | Peak |
|---|---|---|
| Input, cache hit | 0.022 USD | 0.044 USD |
| Input, cache miss | 0.66 USD | 1.32 USD |
| Output (includes reasoning tokens) | 1.98 USD | 3.96 USD |

Peak hours: 01:00-04:00 and 06:00-10:00 UTC, Monday to Friday.

How we stay under 1 USD:

1. **Small, clean input:** the model sees `spec.json` (about 4,000 tokens),
   with no YAML, SQL or raw PlantUML.
2. **Stable prefix:** the system prompt and the spec are the same in every
   call of a phase, so most input tokens are cache hits (about 30 times
   cheaper).
3. **max_tokens:** 16,000 per call. Long files are written in parts.
4. **Budget guard:** before each call:
   `cost_so_far + input_tokens * miss_price + max_tokens * output_price > budget`
   means stop. The default budget is 0.90 USD, so there is a safety margin.
5. **Step limits:** about 70 steps in total, at most.
6. **Phases without LLM:** preprocess, the first test run and the report
   cost nothing.

Cost is read from the `usage` field of every response:
`prompt_cache_hit_tokens`, `prompt_cache_miss_tokens` and
`completion_tokens`. The peak or off-peak price is chosen by the UTC time of
each call.

Rough estimate for one run: about 1.5M input tokens (around 85% cache hits)
and 60k output tokens. Off-peak this is about 0.30 USD, at peak about
0.60 USD. The real number will be in `examples/run1/REPORT.md`.

**Base URL:** the default is the official API, `https://api.deepseek.com`.
The base URL can be changed in the config (or with the env variable
`DEEPSEEK_BASE_URL`), for example to test with a gateway. The cost tracker
always uses the official DeepSeek prices, whatever the base URL is.

## 6. From a web system to a desktop game

The architecture document describes a web system with microservices
(Node.js, Express, PostgreSQL, Redis, Kubernetes). The professor asked for
a **desktop app with a UI**. So the agent keeps the domain model and the
behavior from the diagrams, and changes the technology:

| In the document | In the generated game |
|---|---|
| GameComponent (service) | `game/` package: `Game` class and the state machine |
| QuestionComponent + PostgreSQL | `Question` class + `data/questions.json` |
| UserComponent + OAuth2 | `User` class, local player name, no login |
| AdminComponent | `Admin` class + admin editor screen |
| REST API / gRPC | direct method calls |
| Web UI | Tkinter windows |
| Redis, RabbitMQ, Kubernetes, Prometheus | not needed for one local player |
| Intro movie, ending scene | intro screen and a feedback screen |

Generated project:

```
space_fractions/
  main.py                 starts the Tkinter app
  game/models.py          Game, Question, User, Admin, GameState
  game/question_bank.py   load and save questions.json
  ui/app.py               main window and screen switching
  ui/screens.py           menu, play, pause, game over, score, help, admin editor
  data/questions.json     fraction questions with options and answer
  tests/                  pytest tests (models, states, question bank)
  requirements.txt        game dependencies (tkinter comes with Python)
  README.md               how to run, how it maps to the diagrams
  Dockerfile              optional, runs the tests
```

Rules for the model:

- Classes, fields and methods follow the class diagram. One addition:
  `Question` needs a correct `answer` field and a `check_answer()` method,
  because the sequence diagram has a "check answer" step.
- `GameState` has exactly Playing, Paused and GameOver, with the 3
  transitions from the state diagram. Wrong transitions raise an error.
- The play flow follows SequenceDiagram1, and the admin update follows
  SequenceDiagram2.
- Good design (a guideline, not a hard rule): keep game logic apart from the
  Tkinter screens, so the logic is easy to test.
- The README has a short section that explains this web-to-desktop choice.

## 7. Safety

- **Path sandbox:** every path is resolved with `Path.resolve()` and must
  stay inside the output folder. Absolute paths, `..`, and symlinks that
  point outside are blocked.
- **Command allowlist:** only `pytest` and `py_compile <file>`. The agent
  builds the real command itself (see section 8). No `shell=True`.
  Timeout 60 seconds. The output is cut.
- **Limits:** max file size 200 KB, text files only.
- **API key:** typed in the GUI or read from the env variable
  `DEEPSEEK_API_KEY`. It is kept in memory only. It is never written to
  disk, to logs, to the report or to the repo.

## 8. Running the tests of the generated game

Tests are a core part of this project, so the test phase always runs. It
never gets skipped, also on a clean Windows PC with no Python.

The agent picks the test runner at the start of the test phase:

1. **Python is installed** (`python` or `py` on PATH, not the Windows
   Store stub): the agent makes a virtual env inside the output folder,
   installs the game's `requirements.txt` into it, and runs
   `python -m pytest` there. The game can use any package it lists in its
   `requirements.txt`.
   If the install fails (for example no internet), the agent uses case 2
   and writes the reason in `REPORT.md`.
2. **No Python on the machine:** the agent uses the pytest that is
   bundled inside the .exe. This idea comes from the pytest docs
   ("Freezing pytest"): the frozen program carries pytest, and runs it when
   it is started with a special flag.

How the bundled mode works:

- **pytest goes into the .exe.** PyInstaller already has a hook for
  pytest. To be safe, the build also uses `--collect-all pytest`.
- **The .exe has a second mode.** At start, `main.py` checks the
  arguments:

  ```python
  if len(sys.argv) > 1 and sys.argv[1] == "--run-pytest":
      import pytest
      sys.exit(pytest.main(sys.argv[2:]))
  ```

  With no flag, it opens the GUI as normal.
- **The agent starts itself as a child process** to run the game's tests:

  ```python
  if system_python:                    # case 1
      cmd = [venv_python, "-m", "pytest", "-q", "tests"]
  elif getattr(sys, "frozen", False):  # case 2, running as the .exe
      cmd = [sys.executable, "--run-pytest", "-q", "tests"]
  else:                                # running from source
      cmd = [sys.executable, "-m", "pytest", "-q", "tests"]
  subprocess.run(cmd, cwd=output_dir, timeout=60, capture_output=True)
  ```

  A child process is better than calling `pytest.main()` inside the GUI
  process: the game's modules do not stay loaded in the agent, a crash or
  an endless loop in the game cannot freeze the GUI, and the timeout
  works.
- **py_compile needs no Python at all.** The agent checks the syntax with
  Python's built-in `compile()` in its own process. It does not write a
  `.pyc` file, and pytest runs with `PYTHONDONTWRITEBYTECODE=1`. We found
  this in the pipeline test: when the model edits a file twice in the same
  second and the size stays the same, Python can use the old `.pyc` and
  the tests run the old code.
- **No console in the .exe.** The .exe is built with `--windowed`, so in
  `--run-pytest` mode `sys.stdout` may be missing. The agent gives the
  child a file name in the env variable `MINI_AGENT_PYTEST_OUTPUT`; the
  child writes the pytest output there and the agent reads it back. Child
  processes start with `CREATE_NO_WINDOW`, so no black window flashes.
- **Build:** `python build_exe.py` (PyInstaller, one file). The list of
  pytest modules comes from `pytest.freeze_includes()`. The GitHub
  workflow `.github/workflows/build-exe.yml` runs the tests, builds the
  .exe, checks that the pytest inside it works, and attaches it to a
  Release when a tag like `v1.0` is pushed.
- **The game has a `pytest.ini`** with `pythonpath = .`, so its tests can
  import the game from the project root in all three runner modes.

Technical facts to know (these are not extra rules, only how it works):

- In case 2, the bundled Python has the standard library (with tkinter)
  and pytest, but no other packages. If the game imports another package,
  `REPORT.md` shows the import error and the reason. The Tkinter game we
  expect needs nothing else, so this should not happen.
- pytest plugins are not found automatically in a frozen program. We do
  not use any plugin.
- To play the game outside the agent, the player runs it with Python, as
  the game README explains. The agent itself and the tests do not need
  Python.

This is tested in step 9 on a Windows machine with no Python: the .exe
must build a game and show the test results in `REPORT.md`.

## 9. Tests for the agent

All agent tests run with no network, using a fake LLM that returns
prepared responses:

- preprocess: the real input files give the expected classes, states,
  use cases and sequences,
- tools: path sandbox, allowlist, `edit_file` rules, result cutting,
- cost: token math, peak and off-peak prices, budget stop,
- loop: stops on done, on max steps, on budget, on repeated errors,
- test runner: picks system Python, bundled pytest, or source mode,
- pipeline: a full run with the fake LLM makes the expected files.

## 10. The GUI

`main.py` opens a small Tkinter window (`app/gui.py`): API key (masked),
API base URL, the two input files, the output folder, the budget, and the
buttons Run, Stop and Open output folder. A live log shows every step, and
a label shows tokens and cost so far.

- The pipeline runs in a background thread (`app/controller.py`), so the
  window does not freeze. Tkinter is not thread-safe, so the thread never
  touches the window: it puts the log events in a queue, and the window
  reads the queue every 150 ms.
- Stop sets a `threading.Event`. The loop checks it before every model
  call, so the run stops after the current step, and the report is still
  written.
- Every run gets a new folder inside the chosen output folder
  (`run-YYYYMMDD-HHMMSS`), so a run never overwrites an older one.
- The key is only kept in the text field and in the client object, in
  memory. It is never written to disk.
- `main.py` first checks for `--run-pytest` (section 8). Only without
  that flag does it load Tkinter and open the window.

