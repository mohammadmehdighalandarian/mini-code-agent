"""Turn the architecture document and the PlantUML views into spec.json.

This step uses no LLM, so it is free. The model later gets this small JSON
file instead of the two long markdown files.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Part 1: the architecture document (markdown)
# ---------------------------------------------------------------------------

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET_RE = re.compile(r"^\s*(?:[*\-]|\d+\.)\s+(.*)$")
FENCE_RE = re.compile(r"^```(\w*)")


def _split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_separator_row(line: str) -> bool:
    return bool(re.fullmatch(r"\|?[\s:\-|]+\|?", line.strip())) and "-" in line


def parse_sections(text: str) -> list[dict[str, Any]]:
    """Split markdown into sections. Keep text, bullets and tables.

    Code blocks (yaml, sql, proto ...) are not kept. We only count them,
    because the model does not need them to build a desktop game.
    """
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] = _new_section("Introduction", 0)
    in_code = False
    code_lang = ""
    table_lines: list[str] = []

    def flush_table() -> None:
        if table_lines:
            current["tables"].append(_parse_table(table_lines))
            table_lines.clear()

    for line in text.splitlines():
        fence = FENCE_RE.match(line.strip())
        if fence:
            if not in_code:
                flush_table()
                in_code = True
                code_lang = fence.group(1) or "text"
            else:
                in_code = False
                current["omitted_code_blocks"].append(code_lang)
            continue
        if in_code:
            continue

        if line.strip().startswith("|"):
            table_lines.append(line)
            continue
        flush_table()

        heading = HEADING_RE.match(line)
        if heading:
            if _has_content(current):
                sections.append(current)
            current = _new_section(heading.group(2).strip(), len(heading.group(1)))
            continue

        bullet = BULLET_RE.match(line)
        if bullet:
            current["bullets"].append(bullet.group(1).strip())
        elif line.strip():
            current["text"] = (current["text"] + " " + line.strip()).strip()

    flush_table()
    if _has_content(current):
        sections.append(current)
    return sections


def _drop_empty(section: dict[str, Any]) -> dict[str, Any]:
    """Remove empty fields, so the JSON we send to the model is shorter."""
    return {key: value for key, value in section.items() if value or key == "title"}


def _new_section(title: str, level: int) -> dict[str, Any]:
    return {"title": title, "level": level, "text": "", "bullets": [],
            "tables": [], "omitted_code_blocks": []}


def _has_content(section: dict[str, Any]) -> bool:
    return bool(section["text"] or section["bullets"] or section["tables"]
                or section["omitted_code_blocks"] or section["level"] > 0)


def _parse_table(lines: list[str]) -> dict[str, list[Any]]:
    """A table as column names + rows. Shorter than one dict per row."""
    rows = [line for line in lines if not _is_separator_row(line)]
    if not rows:
        return {"columns": [], "rows": []}
    return {"columns": _split_row(rows[0]), "rows": [_split_row(row) for row in rows[1:]]}


def table_records(table: dict[str, list[Any]]) -> list[dict[str, str]]:
    """Turn a table back into one dict per row (easier to read in code)."""
    return [dict(zip(table["columns"], row)) for row in table["rows"]]


def _find_section(sections: list[dict[str, Any]], words: str) -> dict[str, Any] | None:
    for section in sections:
        if words.lower() in section["title"].lower():
            return section
    return None


def parse_document(text: str) -> dict[str, Any]:
    """Parse the architecture document into a short, structured dict."""
    sections = parse_sections(text)

    summary = ""
    executive = _find_section(sections, "Executive Summary")
    if executive:
        summary = executive["text"]

    requirements: list[dict[str, Any]] = []
    for section in sections:
        for table in section["tables"]:
            for row in table_records(table):
                if "Requirement ID" in row:
                    requirements.append({
                        "id": row["Requirement ID"],
                        "text": row.get("Short Text", ""),
                        "diagrams": _split_list(row.get("Diagram(s)", "")),
                        "components": _split_list(row.get("Component(s)", "")),
                        "rationale": row.get("Rationale", ""),
                    })

    components: list[dict[str, str]] = []
    overview = _find_section(sections, "Architecture Overview")
    if overview:
        for bullet in overview["bullets"]:
            name, _, description = bullet.partition(":")
            components.append({"name": name.strip(), "description": description.strip()})

    stack_section = _find_section(sections, "Recommended default stack")
    original_stack = stack_section["bullets"] if stack_section else []

    return {
        "summary": summary,
        "requirements": requirements,
        "components": components,
        "original_stack": original_stack,
        "sections": [_drop_empty(section) for section in sections],
    }


def _split_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Part 2: the PlantUML views
# ---------------------------------------------------------------------------

PLANTUML_BLOCK_RE = re.compile(r"```plantuml\s*\n(.*?)```", re.DOTALL)
START_RE = re.compile(r"@startuml\s*(\S*)")
VIEW_RE = re.compile(r"^##\s+(\w+)", re.MULTILINE)
TITLE_RE = re.compile(r"^\d+\.\s+(.*)$", re.MULTILINE)

# Name part -> diagram type. The order matters: "collaboration" before others.
DIAGRAM_TYPES = ["usecase", "class", "object", "state", "activity", "sequence",
                 "collaboration", "package", "component", "deployment", "container"]

# A link between two names, like "A -- B", "A --> B", "A --* B", "A <|-- B".
LINK_RE = re.compile(r"^\s*(\(?[\w\[\]*]+\)?)\s+([<|*o.\-]+[>|*o]?)\s+(\(?[\w\[\]*]+\)?)\s*(?::\s*(.*))?$")
MESSAGE_RE = re.compile(r"^\s*(\w+)\s*-{1,2}>{1,2}\s*(\w+)\s*:\s*(.*)$")


def diagram_type(name: str, body: str) -> str:
    """Find the diagram type from its name (for example "SequenceDiagram1")."""
    lowered = name.lower()
    for kind in DIAGRAM_TYPES:
        if lowered.startswith(kind):
            return kind
    # Fallback: guess from the content.
    if "usecase" in body:
        return "usecase"
    if re.search(r"^\s*class\s+\w+\s*\{", body, re.MULTILINE):
        return "class"
    if "->>" in body:
        return "sequence"
    return "other"


def extract_diagrams(text: str) -> list[dict[str, str]]:
    """Find every PlantUML block with its view name and title."""
    diagrams = []
    for match in PLANTUML_BLOCK_RE.finditer(text):
        body = match.group(1)
        before = text[: match.start()]
        views = VIEW_RE.findall(before)
        titles = TITLE_RE.findall(before)
        start = START_RE.search(body)
        name = start.group(1) if start and start.group(1) else f"Diagram{len(diagrams) + 1}"
        diagrams.append({
            "name": name,
            "type": diagram_type(name, body),
            "view": views[-1] if views else "",
            "title": titles[-1].strip() if titles else "",
            "body": body,
        })
    return diagrams


def _lines(body: str) -> list[str]:
    skip = ("@startuml", "@enduml", "left to right", "top to bottom", "'")
    return [line.strip() for line in body.splitlines()
            if line.strip() and not line.strip().startswith(skip)]


def _relation_kind(arrow: str) -> str:
    if "|" in arrow:
        return "inheritance"
    if "*" in arrow:
        return "composition"
    if "o" in arrow:
        return "aggregation"
    if "." in arrow:
        return "dependency"
    return "association"


def _links(body: str) -> list[dict[str, str]]:
    links = []
    for line in _lines(body):
        match = LINK_RE.match(line)
        if match:
            link = {"from": match.group(1).strip("()"), "to": match.group(3).strip("()"),
                    "arrow": match.group(2)}
            if match.group(4):
                link["label"] = match.group(4).strip()
            links.append(link)
    return links


def parse_use_cases(body: str) -> dict[str, Any]:
    actors: dict[str, str] = {}   # alias -> label
    cases: dict[str, str] = {}    # alias -> label
    for line in _lines(body):
        actor = re.match(r'actor\s+(?:"([^"]+)"\s+as\s+(\w+)|(\w+)\s+as\s+"([^"]+)"|(\w+))', line)
        if actor:
            if actor.group(1):
                actors[actor.group(2)] = actor.group(1)
            elif actor.group(3):
                actors[actor.group(3)] = actor.group(4)
            else:
                actors[actor.group(5)] = actor.group(5)
            continue
        case = re.match(r'usecase\s+"([^"]+)"(?:\s+as\s+\(?(\w+)\)?)?', line)
        if case:
            cases[case.group(2) or case.group(1)] = case.group(1)

    result = [{"name": label, "actors": []} for label in cases.values()]
    by_alias = dict(zip(cases.keys(), result))
    for link in _links(body):
        actor_alias, case_alias = link["from"], link["to"]
        if actor_alias in cases:
            actor_alias, case_alias = case_alias, actor_alias
        if case_alias in by_alias and actor_alias in actors:
            by_alias[case_alias]["actors"].append(actors[actor_alias])
    return {"actors": list(actors.values()), "cases": result}


MEMBER_RE = re.compile(r"^([+\-#~])?\s*(\w+)\s*(\((.*)\))?\s*:\s*(.+)$")


def parse_classes(body: str) -> dict[str, Any]:
    classes: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in _lines(body):
        start = re.match(r"(?:abstract\s+)?class\s+(\w+)\s*(\{)?", line)
        if start and current is None:
            current = {"name": start.group(1), "fields": [], "methods": []}
            classes.append(current)
            if not start.group(2):
                current = None
            continue
        if current is not None:
            if line.startswith("}"):
                current = None
                continue
            member = MEMBER_RE.match(line)
            if not member:
                continue
            visibility, name, has_params, params, type_ = member.groups()
            if has_params is not None:
                current["methods"].append({
                    "name": name,
                    "params": _parse_params(params or ""),
                    "returns": type_.strip(),
                    "visibility": visibility or "+",
                })
            else:
                current["fields"].append({"name": name, "type": type_.strip(),
                                          "visibility": visibility or "-"})
    relations = [{"from": link["from"], "to": link["to"], "arrow": link["arrow"],
                  "kind": _relation_kind(link["arrow"])} for link in _links(body)]
    return {"classes": classes, "relations": relations}


def _parse_params(text: str) -> list[dict[str, str]]:
    params = []
    for part in text.split(","):
        if not part.strip():
            continue
        name, _, type_ = part.partition(":")
        params.append({"name": name.strip(), "type": type_.strip()})
    return params


def parse_objects(body: str) -> dict[str, Any]:
    objects = [m.group(1) for line in _lines(body)
               if (m := re.match(r"(?:participant|object)\s+(\w+)", line))]
    links = [{"from": link["from"], "to": link["to"]} for link in _links(body)]
    return {"objects": objects, "links": links}


def parse_states(body: str) -> dict[str, Any]:
    states: list[str] = []
    initial = ""
    final: list[str] = []
    transitions = []
    for line in _lines(body):
        declared = re.match(r"state\s+(\w+)", line)
        if declared:
            states.append(declared.group(1))
    for link in _links(body):
        source, target = link["from"], link["to"]
        if source == "[*]":
            initial = target
        elif target == "[*]":
            final.append(source)
        else:
            transitions.append({"from": source, "to": target,
                                "event": link.get("label", "")})
        for state in (source, target):
            if state != "[*]" and state not in states:
                states.append(state)
    return {"states": states, "initial": initial, "final": final,
            "transitions": transitions}


def parse_activity(body: str) -> list[dict[str, str]]:
    steps = []
    for line in _lines(body):
        if line in ("start", "stop", "end", "endif", "end if"):
            steps.append({"kind": line.replace(" ", "")})
        elif m := re.match(r":(.*);$", line):
            steps.append({"kind": "action", "text": m.group(1).strip()})
        elif m := re.match(r"if\s*\((.*)\)\s*then\s*(?:\((.*)\))?", line):
            steps.append({"kind": "if", "text": m.group(1).strip(), "branch": m.group(2) or ""})
        elif m := re.match(r"else\s*(?:\((.*)\))?", line):
            steps.append({"kind": "else", "branch": m.group(1) or ""})
    return steps


def parse_sequence(body: str) -> dict[str, Any]:
    participants = [m.group(1) for line in _lines(body)
                    if (m := re.match(r"(?:participant|actor)\s+(\w+)", line))]
    steps = [{"from": m.group(1), "to": m.group(2), "message": m.group(3).strip()}
             for line in _lines(body) if (m := MESSAGE_RE.match(line))]
    notes = [m.group(1).strip() for line in _lines(body)
             if (m := re.match(r"note\s+\w+\s+of\s+\w+\s*:\s*(.*)", line))]
    scenario = ""
    for note in notes:
        if note.lower().startswith("scenario:"):
            scenario = note.split(":", 1)[1].strip()
    return {"participants": participants, "steps": steps, "scenario": scenario}


def parse_packages(body: str) -> dict[str, Any]:
    packages: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in _lines(body):
        start = re.match(r"package\s+\"?(\w+)\"?\s*\{", line)
        if start:
            current = {"name": start.group(1), "classes": []}
            packages.append(current)
        elif line.startswith("}"):
            current = None
        elif current is not None and (m := re.match(r"class\s+(\w+)", line)):
            current["classes"].append(m.group(1))
    links = [{"from": link["from"], "to": link["to"]} for link in _links(body)]
    return {"packages": packages, "links": links}


def parse_elements(body: str) -> dict[str, Any]:
    """Component, deployment and container diagrams: elements and links."""
    elements = [{"kind": m.group(1), "name": m.group(2)} for line in _lines(body)
                if (m := re.match(r"(artifact|node|component|database|cloud|container)\s+(\w+)", line))]
    links = [{"from": link["from"], "to": link["to"]} for link in _links(body)]
    return {"elements": elements, "links": links}


def parse_views(text: str) -> dict[str, Any]:
    """Parse all PlantUML diagrams into one dict."""
    diagrams = extract_diagrams(text)
    views: dict[str, Any] = {
        "diagrams": [{k: d[k] for k in ("name", "type", "view")} for d in diagrams],
        "use_cases": {"actors": [], "cases": []},
        "classes": [], "relations": [],
        "objects": {"objects": [], "links": []},
        "state_machine": {"states": [], "initial": "", "final": [], "transitions": []},
        "activity": [], "sequences": [], "collaborations": [],
        "packages": {"packages": [], "links": []},
        "components": {"elements": [], "links": []},
        "deployment": {"elements": [], "links": []},
        "containers": {"elements": [], "links": []},
    }
    for d in diagrams:
        kind, body = d["type"], d["body"]
        if kind == "usecase":
            views["use_cases"] = parse_use_cases(body)
        elif kind == "class":
            parsed = parse_classes(body)
            views["classes"] = parsed["classes"]
            views["relations"] = parsed["relations"]
        elif kind == "object":
            views["objects"] = parse_objects(body)
        elif kind == "state":
            views["state_machine"] = parse_states(body)
        elif kind == "activity":
            views["activity"] = parse_activity(body)
        elif kind == "sequence":
            views["sequences"].append({"name": d["name"], **parse_sequence(body)})
        elif kind == "collaboration":
            views["collaborations"].append({"name": d["name"], **parse_sequence(body)})
        elif kind == "package":
            views["packages"] = parse_packages(body)
        elif kind in ("component", "deployment", "container"):
            key = {"component": "components", "deployment": "deployment",
                   "container": "containers"}[kind]
            views[key] = parse_elements(body)

    # Collaboration diagrams often repeat a sequence diagram. Do not send the
    # same steps twice: keep a pointer to the sequence instead.
    for collab in views["collaborations"]:
        for seq in views["sequences"]:
            if collab["steps"] == seq["steps"]:
                collab["same_steps_as"] = seq["name"]
                collab.pop("steps")
                collab.pop("participants")
                break
    return views


# ---------------------------------------------------------------------------
# Part 3: build spec.json
# ---------------------------------------------------------------------------

DEFAULT_TARGET = {
    "platform": "desktop",
    "language": "Python 3.11+",
    "ui": "tkinter",
    "note": "The professor asked for a desktop app with a UI, not a web app.",
}


def build_spec(doc_text: str, views_text: str, project: str = "Space Fractions",
               target: dict[str, str] | None = None) -> dict[str, Any]:
    document = parse_document(doc_text)
    return {
        "project": project,
        "summary": document.pop("summary"),
        "document": document,
        "views": parse_views(views_text),
        "target": target or DEFAULT_TARGET,
    }


def preprocess(doc_path: Path, views_path: Path, out_path: Path) -> dict[str, Any]:
    """Read the two input files, write spec.json, return the spec."""
    spec = build_spec(doc_path.read_text(encoding="utf-8"),
                      views_path.read_text(encoding="utf-8"))
    spec["source_files"] = [doc_path.name, views_path.name]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
    return spec


def compact_json(spec: dict[str, Any]) -> str:
    """The form we send to the model: no spaces, so fewer tokens."""
    return json.dumps(spec, separators=(",", ":"), ensure_ascii=False)


def estimate_tokens(text: str) -> int:
    """Rough estimate: about 4 characters per token for English text."""
    return len(text) // 4
