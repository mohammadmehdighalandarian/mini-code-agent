# mini-code-agent

A small code agent written in Python. It reads an architecture document and
a set of PlantUML views, and it builds a full desktop project from them: the
"Space Fractions" game, a fraction quiz for 6th grade students. It uses the
`deepseek-v4-pro` model.

I made it as Task 1 of my PhD evaluation. The agent comes as a Windows `.exe`
with a small GUI, and one full run costs less than 1 USD (the example run
below cost **0.14 USD**).

- Demo video: https://youtu.be/nuRng9Odq2c
- Download: `MiniCodeAgent.exe` from the [Releases](../../releases) page
- Example output: [`examples/run1/`](examples/run1) (the generated game, its report and the full step log)

## What it does

```
Architecture_Documentation.md ─┐
                               ├─► agent ─► space_fractions/  (Tkinter game: code, tests,
Architecture_View.md ──────────┘                               README, requirements.txt)
                                         ─► REPORT.md         (tests, tokens, cost)
                                         ─► run_log.jsonl     (every step)
```

## How it works

The agent runs five phases. Only two of them call the model.

```
1. preprocess   no LLM    inputs -> spec.json (classes, states, use cases, sequences ...)
2. plan         LLM       writes PLAN.md and a todo list
3. build        LLM       writes the project, file by file
4. test / fix   pytest    the agent runs the tests itself; only if they fail,
                + LLM     the model gets the error and fixes the code (max 2 rounds)
5. report       no LLM    writes REPORT.md
```

Inside phases 2 to 4 there is one simple loop:

```
messages = [system prompt, spec, task of this phase]
repeat:
    check the budget (stop if the next call could pass it)
    answer = model(messages, tools)
    if the answer has no tool call: the phase is done
    run each tool call, add the results to messages
```

The model has six tools: `read_file`, `write_file`, `edit_file`, `list_dir`,
`run_command` and `todo_write`. All paths must stay inside the output folder.
`run_command` takes only `pytest` or `py_compile`, so the model cannot run
anything else on the computer.

A phase also stops after a max number of steps, after the same tool error 3
times in a row, or when the user presses Stop. The full design is in
[docs/DESIGN.md](docs/DESIGN.md).

### What I took from the reference projects

Before writing code I read the open-source projects named in the task. My
notes are in [docs/RESEARCH.md](docs/RESEARCH.md). The main ideas I used:
the simple loop around the model, a small set of file tools, tool errors sent
back to the model as normal results, a path sandbox, an allowlist for
commands, a todo list, a plan before the code, and cost tracking after every
call. Most of the real code I read was in
[ultraworkers/claw-code](https://github.com/ultraworkers/claw-code).

I left out sub-agents, plugins, web tools, a full shell and the big context
compaction system. One run is short (about 20 model calls), so they are not
needed, and each of them would add cost or risk.

## Run the exe (Windows)

1. Download `MiniCodeAgent.exe` from Releases and double-click it. No Python
   is needed.
2. Type your DeepSeek API key. It is kept only in memory and never saved.
3. Choose the two input files (they are in [`inputs/`](inputs)) and an
   output folder.
4. Press **Run**. The log shows every step, and the label above it shows the
   tokens and the cost so far. **Stop** ends the run after the current step.
5. When it is done, **Open output folder** shows the result. Each run gets its
   own folder (`run-YYYYMMDD-HHMMSS`).

To play the generated game, run `python main.py` in its folder (the game's
README explains it).

## Run from source

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

set DEEPSEEK_API_KEY=...            (PowerShell: $env:DEEPSEEK_API_KEY = "...")
python main.py                      the GUI
python cli.py run --doc inputs/Architecture_Documentation.md --views inputs/Architecture_View.md --out output/run1
python cli.py preprocess --doc inputs/Architecture_Documentation.md --views inputs/Architecture_View.md
python cli.py check-api             2 tiny calls to check tool calling
```

Build the exe yourself with `pip install pyinstaller` and
`python build_exe.py`. GitHub Actions also builds it on every push
([build-exe.yml](.github/workflows/build-exe.yml)).

## Cost

Cost of the example run in [examples/run1/REPORT.md](examples/run1/REPORT.md):

| Phase | Calls | Cache hit | Cache miss | Output | Cost (USD) |
|---|---|---|---|---|---|
| plan | 3 | 23,296 | 14,056 | 10,961 | 0.0315 |
| build | 17 | 558,336 | 51,156 | 33,257 | 0.1119 |
| **total** | 20 | 581,632 | 65,212 | 44,218 | **0.1434** |

The tests passed after the build, so the fix phase did not need the model.

How the cost stays low:

- The model never sees the raw inputs. It gets `spec.json` (about 4,000
  tokens), with no Kubernetes YAML or SQL.
- Every call starts with the same system prompt and spec, so about 90% of the
  input tokens are cache hits, which are about 30 times cheaper.
- Before every call the agent checks the worst case (all input not cached,
  max output). If that could pass the budget (default 0.90 USD), it stops.
- Preprocess, the first test run and the report cost nothing.

Costs use the official DeepSeek prices and count peak hours (01:00-04:00 and
06:00-10:00 UTC on weekdays) at double price.

### A note on the API provider

I live in Iran and I cannot pay DeepSeek directly. So for my runs I used an
Iranian provider (GapGPT) that gives access to the same model,
`deepseek-v4-pro`, through an OpenAI-compatible API. The default in the code
is the official DeepSeek API (`https://api.deepseek.com`); the API address is
only a setting (the GUI field, or `DEEPSEEK_BASE_URL`). All costs in the
reports use the official DeepSeek prices, not the provider's prices.

## Web system in the document, desktop app in the output

The architecture document describes a web system with microservices
(Node.js, PostgreSQL, Redis, Kubernetes). The task asks for a desktop app
with a UI. So the agent keeps the domain model and the behavior from the
diagrams (the classes Game, Question, User and Admin, the states Playing,
Paused and GameOver, the play and admin flows), and builds a local Tkinter
app. The question database becomes a JSON file and the services become
normal classes. The generated README explains this too.

## Tests

```
python -m pytest -q
```

The agent has 117 tests. They need no network: a fake model gives prepared
answers. They cover the preprocessor, the tools and the sandbox, the cost and
the budget stop, every stop rule of the loop, a full pipeline run, the GUI
controller, and the test runner.

The tests of the generated game are never skipped. If Python is installed,
the agent makes a venv in the output folder and runs pytest there. If not
(for example the exe on a clean PC), it starts the exe again with
`--run-pytest`, which runs a copy of pytest packed inside the exe.

## Project layout

```
agent/        preprocess, config, llm (client + cost), tools, runner, loop, pipeline, prompts
app/          the GUI (Tkinter) and its controller
main.py       entry point of the exe
cli.py        the same pipeline from the command line
build_exe.py  PyInstaller build
tests/        tests of the agent
inputs/       the two input files of the task
examples/     one full example run
docs/         RESEARCH.md and DESIGN.md
```

## Limitations

- One run takes about 15 minutes, mostly waiting for the model.
- The model does not give the same game twice. Some runs are better than
  others, so I kept the best one as the example.
- I only tested it with this one input (Space Fractions).
- To play the generated game you need Python. The agent and the tests do not.
- The budget check uses a rough token estimate (1 token per 3 characters),
  so it is careful, not exact.
