# Research Notes: How a Claude-Code-Style Agent Works

These notes come from reading three public repositories before writing any
code. The goal is to understand the main parts of a coding agent and to
decide which parts our mini agent needs.

## The three reference repositories

| Repo | What it is | How useful it is for us |
|---|---|---|
| [ultraworkers/claw-code](https://github.com/ultraworkers/claw-code) | An open-source agent harness in Rust, with a small Python port in `src/`. | Most useful. It has real, readable code for the loop, tools, permissions, compaction and cost. It also has an OpenAI-compatible client that already handles DeepSeek V4. |
| [Windy3f3f3f3f/how-claude-code-works](https://github.com/Windy3f3f3f3f/how-claude-code-works) | A long tutorial (Chinese and English) that explains the design of Claude Code chapter by chapter. | Very useful for the "why". The English chapters are in `en/docs/`. |
| [anthropics/claude-code](https://github.com/anthropics/claude-code) | The official public repo. It has no agent source code. It has the CHANGELOG, plugin docs, example hooks and example settings files. | Useful only for permissions and hooks (the `examples/` folder). |

File paths below are relative to the root of each repo.

---

## 1. The agent loop

The core idea is very simple. The agent is a `while` loop around the model:

```
messages = [system prompt, user task]
loop:
    response = model(messages, tool list)
    add response to messages
    if response has no tool calls: stop (the model is done)
    for each tool call:
        check permission
        run the tool
        add the tool result to messages
```

The model never runs anything itself. It only asks for tools. The program
runs them and sends the results back. The loop goes on until the model
answers with plain text and no tool calls.

Where it is shown:
- **claw-code** `rust/crates/runtime/src/conversation.rs`, function
  `run_turn` (around line 573). The `loop { ... }` block sends the request,
  collects `ToolUse` blocks into `pending_tool_uses`, breaks if the list is
  empty, and otherwise runs each tool and pushes a `tool_result` message.
- **how-claude-code-works** `en/docs/02-agent-loop.md`, section 2.4 "query():
  Implementation of the Core Loop" and the flow chart "Single Loop Iteration
  Flow". It explains that the real tool uses an async generator (`query()`)
  and a `QueryEngine` class around it.
- **how-claude-code-works** `en/docs/13-minimal-components.md`,
  "Component 3: Agent Loop". It shows the same loop in a few dozen lines and
  says that a working minimal agent is about 500 lines.

## 2. The tool set

Each tool has three things: a name, a description for the model, and a JSON
schema for its input. The list of tools is sent to the model with every
request.

Core tools in claw-code (`rust/crates/tools/src/lib.rs`, function
`mvp_tool_specs`, around line 484):
- `bash`: run a shell command in the workspace
- `read_file`: read a file (with optional line range)
- `write_file`: create or overwrite a file
- `edit_file`: replace an exact string in a file
- `glob_search`, `grep_search`: find files and text
- `TodoWrite`: keep a task list
- many more (web, sub-agents, MCP, cron, LSP...). We do not need them.

Useful design rules from **how-claude-code-works**:
- `en/docs/04-tool-system.md`, section 4.3 lists the built-in tools, and
  section 4.5 explains that read-only tools can run in parallel, but tools
  that write must run one at a time.
- `en/docs/05-code-editing-strategy.md`: editing works by exact
  search-and-replace. The `old_string` must appear exactly once in the file,
  or the edit fails and the model must give more context (section 10.2.5).
  A file must be read before it can be edited (section 10.4). This is
  cheaper and safer than rewriting the whole file.
- claw-code implements the same `edit_file` with a `replace_all` flag in
  `rust/crates/runtime/src/file_ops.rs` (around line 665).

## 3. How tool calls go to the model and how results come back

DeepSeek uses the OpenAI chat format, so this part matters a lot for us.

1. We send `messages` and `tools` (a list of
   `{"type": "function", "function": {name, description, parameters}}`).
2. The model answers with an `assistant` message. If it wants tools, the
   message has `tool_calls`: each one has an `id`, a function `name` and
   `arguments` as a JSON string. `finish_reason` is `"tool_calls"`.
3. We run each tool and add one message per call:
   `{"role": "tool", "tool_call_id": <id>, "content": <result text>}`.
4. We send the whole list again. The model sees the results and goes on.

Where it is shown:
- **claw-code** `rust/crates/api/src/providers/openai_compat.rs`, function
  `translate_message` (around line 1302). It turns internal `ToolUse` blocks
  into `tool_calls`, and `ToolResult` blocks into `role: "tool"` messages.
- Same file, around line 1190: before sending, it removes any `tool` message
  that has no matching `tool_calls` entry before it, because OpenAI-style
  APIs return error 400 for such "orphan" tool messages.
- **Important for DeepSeek V4**, same file, function
  `model_requires_reasoning_content_in_history` (around line 1011) and
  around line 1262: for `deepseek-v4-*` models in thinking mode, every past
  assistant message must send its `reasoning_content` back in the history,
  and the request sets `thinking: {"type": "enabled"}`. If we forget this,
  multi-step tool calling with deepseek-v4-pro can fail. We must test this
  in Step 5 and check it again against the DeepSeek docs.
- Errors are sent back as tool results too (`is_error = true` in
  `conversation.rs`), so the model can read the error and fix its call. The
  loop does not crash on a tool error.

## 4. Context management (what is kept, what is cut)

Every request sends the full history, so the input grows each step. Cost
grows with it.

What the real tool does (**how-claude-code-works**
`en/docs/03-context-engineering.md`, section 3.4 "Five-Level Compression
Pipeline"):
1. Very large tool results (over 50,000 characters) are saved to disk. The
   model only sees a 2 KB preview and a path. It can read the full file if
   it needs it.
2. Old tool results are cleaned out (microcompact).
3. As a last step, a sub-agent writes a summary of the old conversation,
   and the summary replaces the old messages (autocompact).

The same chapter, section 3.6 "Prefix Caching Strategy", explains why the
system prompt and the tool list must stay exactly the same between requests:
the API can then reuse the cached prefix, and cached input tokens are much
cheaper. For DeepSeek, a cache hit costs about 30 times less than a miss.
This is the most important cost trick for us.

What claw-code does (`rust/crates/runtime/src/compact.rs` and
`maybe_auto_compact` in `conversation.rs`, around line 922):
- When total input tokens pass a threshold (default 100,000,
  `DEFAULT_AUTO_COMPACTION_INPUT_TOKENS_THRESHOLD`), it keeps the last 4
  messages (`preserve_recent_messages: 4`) and replaces the older ones with
  one summary message.
- The summary is built locally in `summarize_messages` (counts of messages,
  tool names used), so it costs no API call.

## 5. Planning with todo lists

The model keeps its own task list with a `TodoWrite` tool. Each item has
text and a status: `pending`, `in_progress` or `completed`. The model
rewrites the whole list each time. This keeps long tasks on track, and the
user can see progress.

Where it is shown:
- **claw-code** `rust/crates/tools/src/lib.rs`, `execute_todo_write`
  (around line 3915). It saves the list to a file, returns old and new
  lists, and clears the file when all items are done.
- The same function has a "verification nudge": if all tasks are done,
  there are 3 or more, and none of them mentions "verify", it tells the model
  to add a verification step. We will copy this idea as a fixed "test" phase.
- **how-claude-code-works** `en/docs/15-task-system.md`, section 11.4: the
  task list is not put in the system prompt (that would break the cache).
  Instead, a short reminder is added as a message if the model has not
  updated tasks for 10 turns. Section 11.6 explains the verification nudge.
- **how-claude-code-works** `en/docs/10-plan-mode.md`: in plan mode the
  agent can only read and must write a plan first. The user approves the
  plan before any file is changed.

## 6. Permissions and safety

Every tool call passes a permission check before it runs. If it is denied,
the model gets an error message as the tool result, not a crash.

Where it is shown:
- **claw-code** `rust/crates/runtime/src/permissions.rs`:
  - `PermissionMode` (line 12): `ReadOnly`, `WorkspaceWrite`,
    `DangerFullAccess`, `Prompt`, `Allow`.
  - `authorize_with_context` (around line 236): first checks the
    `denied_tools` list, then deny rules, then ask and allow rules, then the
    mode. Deny always wins.
- **claw-code** `rust/crates/runtime/src/file_ops.rs`,
  `validate_workspace_boundary` (around line 44): every path is resolved
  (including `..` and symlinks) and refused if it is outside the workspace.
  The Python port has the same idea in `src/path_scope.py` and
  `src/permissions.py`.
- **claw-code** `rust/crates/runtime/src/bash_validation.rs`:
  `check_destructive`, `validate_paths` and `validate_command` look at a
  shell command before it runs. `rust/crates/runtime/src/bash.rs` stops a
  command after a `timeout`.
- **anthropics/claude-code** `examples/settings/settings-strict.json`: a
  real settings file with `ask` and `deny` lists (for example, deny
  `WebFetch`, always ask before `Bash`).
- **anthropics/claude-code** `examples/hooks/bash_command_validator_example.py`:
  a `PreToolUse` hook. It reads the tool call as JSON and can block it
  before it runs.
- **how-claude-code-works** `en/docs/11-permission-security.md`: explains the
  modes (12.2), the rule system (12.3), the full decision flow (12.4) and the
  many checks on shell commands (12.6).

## 7. Stop conditions

The loop must always end. From **how-claude-code-works**
`en/docs/02-agent-loop.md`, section 2.10 "Stop Conditions", the loop stops
when:
1. The model answers with no tool calls (normal end).
2. The maximum number of turns is reached (`maxTurns`).
3. The cost in USD passes the budget (`maxBudgetUsd`).
4. The user stops it.
5. An error cannot be recovered.

In **claw-code** `rust/crates/runtime/src/conversation.rs` (`run_turn`):
no tool calls ends the loop; `max_iterations` returns an error;
`turn_is_interrupted()` handles the user stop. Token usage is counted by the
`usage_tracker` after every response. Prices per million tokens and the cost
math are in `rust/crates/runtime/src/usage.rs`.

Section 2.9 of the same chapter shows that usage must also count cache-read
and cache-write tokens separately, so the cost is correct and we can see if
the cache works.

---

## What our mini agent will copy

1. **The simple loop**: model, tool calls, results, repeat. Stop when there
   are no tool calls. (`conversation.rs` `run_turn`)
2. **A small tool set**: `read_file`, `write_file`, `edit_file` (exact
   string, must be unique), `list_dir`, `run_command`, `todo_write`.
3. **OpenAI-format tool calling**, with `tool_call_id` pairing and the
   DeepSeek V4 `reasoning_content` rule. (`openai_compat.rs`)
4. **Tool errors go back to the model** as tool results, so it can fix
   itself.
5. **Workspace sandbox**: every path must resolve inside the output folder.
   (`file_ops.rs` `validate_workspace_boundary`)
6. **Deny by default for commands**: `run_command` only allows a short list
   (`python -m pytest`, `python -m py_compile`) with a timeout.
   (`bash_validation.rs`, `bash.rs`)
7. **Todo list** for the build phase, plus a fixed test/fix phase at the end
   (the "verification nudge" idea).
8. **A plan first**: the agent writes `PLAN.md` before writing code (the
   plan-mode idea, but automatic, with no user approval step).
9. **Stop rules**: task done, max steps, budget limit (0.90 USD), user Stop
   button.
10. **Cost tracking after every call**, with cache-hit and cache-miss tokens
    counted apart, and a budget check before each call. (`usage.rs`)
11. **Cache-friendly prompts**: the system prompt and the tool list never
    change during a run.
12. **Simple compaction**: cut long tool results and keep only the recent
    messages if the history gets too big.

## What we leave out, and why

| Left out | Why |
|---|---|
| Sub-agents, agent teams, workers | One agent is enough for one project. More agents mean more tokens and more cost. |
| MCP servers, plugins, skills, hooks | We have a fixed task and a fixed tool list. No need for extensions. |
| Web search and web fetch | All input is in the two given files. Network tools are also a safety risk. |
| A full shell tool | Too risky and hard to make safe on Windows. A short allowlist covers what we need (run tests, check syntax). |
| Interactive permission prompts | The agent runs from a GUI with one Run button. The sandbox and the allowlist make the decisions, so there is no need to ask. |
| The five-level compression pipeline and LLM summaries | Our runs are short (tens of steps, not hundreds). We keep the input small from the start (preprocessed `spec.json`), so a simple cut is enough. An LLM summary would cost extra money. |
| Streaming and parallel tool execution | Nice for a terminal UI, but not needed. Running tools one by one is simpler and easier to test. |
| Sessions, resume, memory files | Each run starts fresh and ends with a report. |
| Plan approval by the user | The task asks for a one-click run. The plan is saved as `PLAN.md` so it can still be checked after the run. |
