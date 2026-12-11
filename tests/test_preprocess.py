"""Tests for agent/preprocess.py, using the real input files in inputs/."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent.preprocess import (
    build_spec,
    compact_json,
    estimate_tokens,
    parse_classes,
    parse_sections,
    parse_states,
    preprocess,
)
from cli import main

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "inputs" / "Architecture_Documentation.md"
VIEWS = ROOT / "inputs" / "Architecture_View.md"


@pytest.fixture(scope="module")
def spec() -> dict:
    return build_spec(DOC.read_text(encoding="utf-8"), VIEWS.read_text(encoding="utf-8"))


# --- views ------------------------------------------------------------------

def test_all_eleven_diagram_kinds_are_found(spec: dict) -> None:
    kinds = {d["type"] for d in spec["views"]["diagrams"]}
    assert kinds == {"usecase", "class", "object", "state", "activity", "sequence",
                     "collaboration", "package", "component", "deployment", "container"}
    # 11 diagram kinds, but sequence and collaboration have 2 blocks each.
    assert len(spec["views"]["diagrams"]) == 13


def test_four_classes_with_fields_and_methods(spec: dict) -> None:
    classes = {c["name"]: c for c in spec["views"]["classes"]}
    assert set(classes) == {"Game", "Question", "User", "Admin"}

    game = classes["Game"]
    assert [f["name"] for f in game["fields"]] == ["id", "score"]
    assert [m["name"] for m in game["methods"]] == ["play", "viewScore"]
    assert game["methods"][1]["returns"] == "int"

    question = classes["Question"]
    assert {"name": "options", "type": "List<string>", "visibility": "-"} in question["fields"]

    play_game = classes["User"]["methods"][0]
    assert play_game["params"] == [{"name": "game", "type": "Game"}]

    admin_update = classes["Admin"]["methods"][0]
    assert admin_update["params"] == [{"name": "questions", "type": "List<Question>"}]


def test_class_relations(spec: dict) -> None:
    relations = spec["views"]["relations"]
    assert len(relations) == 3
    assert all(r["kind"] == "composition" for r in relations)
    assert {"from": "Game", "to": "Question", "arrow": "--*", "kind": "composition"} in relations


def test_three_states_and_three_transitions(spec: dict) -> None:
    machine = spec["views"]["state_machine"]
    assert machine["states"] == ["Playing", "Paused", "GameOver"]
    assert machine["initial"] == "Playing"
    assert machine["transitions"] == [
        {"from": "Playing", "to": "Paused", "event": "pause()"},
        {"from": "Paused", "to": "Playing", "event": "resume()"},
        {"from": "Playing", "to": "GameOver", "event": "gameOver()"},
    ]


def test_four_use_cases_with_actors(spec: dict) -> None:
    use_cases = spec["views"]["use_cases"]
    assert use_cases["actors"] == ["End User", "Admin"]
    cases = {c["name"]: c["actors"] for c in use_cases["cases"]}
    assert cases == {
        "Play Game": ["End User"],
        "View Score": ["End User"],
        "Update Questions": ["Admin"],
        "View Help": ["End User"],
    }


def test_both_sequence_diagrams(spec: dict) -> None:
    sequences = {s["name"]: s for s in spec["views"]["sequences"]}
    assert set(sequences) == {"SequenceDiagram1", "SequenceDiagram2"}

    play = sequences["SequenceDiagram1"]
    assert play["participants"] == ["User", "Game", "Question"]
    assert len(play["steps"]) == 8
    assert play["steps"][0] == {"from": "User", "to": "Game", "message": "play()"}
    assert {"from": "Game", "to": "Question", "message": "check answer"} in play["steps"]

    update = sequences["SequenceDiagram2"]
    assert update["steps"][0] == {"from": "Admin", "to": "Question", "message": "update()"}


def test_collaborations_point_to_sequences(spec: dict) -> None:
    collabs = {c["name"]: c for c in spec["views"]["collaborations"]}
    assert collabs["CollaborationDiagram1"]["same_steps_as"] == "SequenceDiagram1"
    assert collabs["CollaborationDiagram1"]["scenario"] == "Play Game"
    assert collabs["CollaborationDiagram2"]["same_steps_as"] == "SequenceDiagram2"
    assert "steps" not in collabs["CollaborationDiagram1"]


def test_activity_flow(spec: dict) -> None:
    activity = spec["views"]["activity"]
    assert activity[0] == {"kind": "start"}
    assert {"kind": "if", "text": "game over?", "branch": "yes"} in activity
    actions = [s["text"] for s in activity if s["kind"] == "action"]
    assert actions == ["play game", "game over", "continue playing",
                       "calculate score", "display score"]


def test_packages_components_deployment(spec: dict) -> None:
    views = spec["views"]
    packages = {p["name"]: p["classes"] for p in views["packages"]["packages"]}
    assert packages == {"Game": ["Game", "Question"], "User": ["User"], "Admin": ["Admin"]}
    assert [e["name"] for e in views["components"]["elements"]] == [
        "GameComponent", "QuestionComponent", "UserComponent", "AdminComponent"]
    assert len(views["deployment"]["links"]) == 3
    assert len(views["containers"]["elements"]) == 4
    assert views["objects"]["objects"] == ["game1", "question1", "user1", "admin1"]


# --- document ---------------------------------------------------------------

def test_document_summary_requirements_components(spec: dict) -> None:
    assert spec["summary"].startswith("The Space Fractions system is a web-based")
    document = spec["document"]
    assert [r["id"] for r in document["requirements"]] == ["FR-1", "NFR-1", "ASR-1"]
    assert [c["name"] for c in document["components"]] == [
        "GameComponent", "QuestionComponent", "UserComponent"]
    assert "PostgreSQL 14" in document["original_stack"]


def test_code_blocks_are_not_kept(spec: dict) -> None:
    text = json.dumps(spec["document"])
    assert "apiVersion" not in text       # Kubernetes YAML
    assert "CREATE TABLE" not in text     # SQL
    omitted = [lang for s in spec["document"]["sections"] for lang in s.get("omitted_code_blocks", [])]
    assert "sql" in omitted and "yml" in omitted


def test_target_is_desktop(spec: dict) -> None:
    assert spec["target"]["platform"] == "desktop"
    assert spec["target"]["ui"] == "tkinter"


def test_spec_stays_small(spec: dict) -> None:
    # The spec goes into every model call, so it must stay small.
    # (About the same size as the raw files, but structured and with no
    # code blocks. The model does not have to parse PlantUML itself.)
    assert estimate_tokens(compact_json(spec)) < 6000


# --- small unit tests -------------------------------------------------------

def test_parse_sections_tables_and_bullets() -> None:
    text = "# Title\nSome text.\n* one\n* two\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
    sections = parse_sections(text)
    assert sections[-1]["title"] == "Title"
    assert sections[-1]["text"] == "Some text."
    assert sections[-1]["bullets"] == ["one", "two"]
    assert sections[-1]["tables"] == [{"columns": ["A", "B"], "rows": [["1", "2"]]}]


def test_parse_classes_other_relations() -> None:
    body = "@startuml\nclass A {\n  + run(x: int, y: int): bool\n}\nclass B\nA <|-- B\nA o-- B\nA ..> B\n@enduml"
    parsed = parse_classes(body)
    assert [c["name"] for c in parsed["classes"]] == ["A", "B"]
    assert parsed["classes"][0]["methods"][0]["params"] == [
        {"name": "x", "type": "int"}, {"name": "y", "type": "int"}]
    assert [r["kind"] for r in parsed["relations"]] == ["inheritance", "aggregation", "dependency"]


def test_parse_states_final_state() -> None:
    machine = parse_states("[*] --> A\nA --> B : go()\nB --> [*]")
    assert machine["initial"] == "A"
    assert machine["final"] == ["B"]
    assert machine["states"] == ["A", "B"]


# --- files and command line -------------------------------------------------

def test_preprocess_writes_json(tmp_path: Path) -> None:
    out = tmp_path / "sub" / "spec.json"
    preprocess(DOC, VIEWS, out)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["source_files"] == [DOC.name, VIEWS.name]
    assert len(data["views"]["classes"]) == 4


def test_cli_preprocess(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "spec.json"
    code = main(["preprocess", "--doc", str(DOC), "--views", str(VIEWS), "--out", str(out)])
    assert code == 0
    assert out.exists()
    printed = capsys.readouterr().out
    assert "Game, Question, User, Admin" in printed
    assert "3 transitions" in printed
