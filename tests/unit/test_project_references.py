"""Unit tests for reference projects (pack_references I.2).

A conversion project names other conversion projects whose converted
assets already sit in the same O3DE project. What a reference converted
takes the place of this project's duplicate:

  - a listed path resolves against the project file's folder;
  - a reference that cannot be used says why: missing, the project itself,
    another source engine, another O3DE project; one that converted nothing
    yet is usable, with a note;
  - a prefab guid two references provide is the first listed one's;
  - a reference converted again moves the referencing stages' input hash,
    and a project without references keeps its hash;
  - the asset stage skips a marked prefab a reference provides;
  - the list survives the project file, and a copy written elsewhere gets
    absolute paths;
  - pre-flight shows each reference.
"""

import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from project_manager import Project, SourceEngine, _default_stages, _default_status
from project_references import (
    absolute_reference_paths, listed_path_for, load_references, meta_guid, provided_prefabs,
)

HEADER = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
CHAIR_GUID = "a0000000000000000000000000000001"
DESK_GUID = "a0000000000000000000000000000002"
STOOL_GUID = "b0000000000000000000000000000001"


# =============================================================================
# FIXTURES
# =============================================================================

def _project(path: Path, name: str, asset_output: Path, engine=SourceEngine.UNITY) -> Project:
    """A conversion project whose asset stage writes into ``asset_output``."""
    project = Project(path=path, name=name, source_engine=engine, notes="",
                      created="", modified="", stages=_default_stages(),
                      pipeline_status=_default_status(), active_platform="unity")
    project.stages["asset_processor"]["output_path"] = str(asset_output)
    return project


def _pack(folder: Path, name: str, asset_output: Path, prefabs: dict,
          last_run: str = "2026-12-03T20:00:00Z", engine=SourceEngine.UNITY) -> Path:
    """Write a converted pack's project file: ``prefabs`` is {guid: output
    path}. Returns the file."""
    path = folder / f"{name}.u2oproj.json"
    folder.mkdir(parents=True, exist_ok=True)
    pack = _project(path, name, asset_output, engine)
    pack.outputs["asset_processor"] = {
        "prefabs": {guid: {"source_guid": guid, "output_path": output}
                    for guid, output in prefabs.items()},
        "materials": ({"c0000000000000000000000000000001": f"assets/{name.lower()}/m.azmaterial"}
                      if prefabs else {}),
        "last_run": last_run,
        "last_input_hash": last_run[-6:],
    }
    path.write_text(json.dumps(pack.to_json()), encoding="utf-8")
    return path


def _game(root: Path) -> Path:
    """An O3DE project folder."""
    game = root / "Game"
    game.mkdir(parents=True, exist_ok=True)
    (game / "project.json").write_text("{}", encoding="utf-8")
    return game


def _write_prefab(path: Path, guid: str) -> None:
    """A Unity prefab of one empty object, with its ``.meta``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER + f"""--- !u!1 &100000
GameObject:
  m_Component:
  - component: {{fileID: 400000}}
  m_Name: {path.stem}
--- !u!4 &400000
Transform:
  m_GameObject: {{fileID: 100000}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children: []
  m_Father: {{fileID: 0}}
""", encoding="utf-8")
    Path(str(path) + ".meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")


# =============================================================================
# LOADING
# =============================================================================

def test_listed_paths_resolve_against_the_project_folder():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        game = _game(root)
        office = _pack(root / "Convert", "Office", game / "Assets/Office", {CHAIR_GUID: "Props/Chair.prefab"})
        project = _project(root / "Convert/Game.u2oproj.json", "Game", game / "Assets/Game")
        project.reference_projects = ["Office.u2oproj.json", str(office)]
        first, second = load_references(project)
        assert first.usable and second.usable, (first.problem, second.problem)
        assert first.name == "Office" and len(first.prefabs) == 1
        assert first.converted_prefab(CHAIR_GUID) == game / "Assets/Office/Props/Chair.prefab"


def test_a_reference_that_cannot_be_used_says_why():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        game = _game(root)
        other_game = root / "Other"
        other_game.mkdir()
        (other_game / "project.json").write_text("{}", encoding="utf-8")
        convert = root / "Convert"
        _pack(convert, "Foreign", other_game / "Assets/Pack", {CHAIR_GUID: "Chair.prefab"})
        _pack(convert, "Unreal", game / "Assets/Unreal", {CHAIR_GUID: "Chair.prefab"},
              engine=SourceEngine.UNREAL)
        _pack(convert, "Empty", game / "Assets/Empty", {})
        project = _project(convert / "Game.u2oproj.json", "Game", game / "Assets/Game")
        project.path.write_text(json.dumps(project.to_json()), encoding="utf-8")
        project.reference_projects = ["Missing.u2oproj.json", "Game.u2oproj.json",
                                      "Foreign.u2oproj.json", "Unreal.u2oproj.json",
                                      "Empty.u2oproj.json"]
        missing, itself, foreign, unreal, empty = load_references(project)
        assert "not found" in missing.problem and missing.name == "Missing"
        assert "itself" in itself.problem
        assert "another O3DE project" in foreign.problem
        assert "Unreal" in unreal.problem
        assert empty.usable and empty.note == "converted nothing yet"


def test_a_relative_path_of_an_unsaved_project_cannot_be_resolved():
    with tempfile.TemporaryDirectory() as td:
        project = _project(None, "Game", Path(td) / "Assets/Game")
        project.reference_projects = ["Office.u2oproj.json"]
        reference, = load_references(project)
        assert "not saved" in reference.problem


# =============================================================================
# WHAT THEY PROVIDE
# =============================================================================

def test_a_guid_two_references_provide_is_the_first_listed_ones():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        game = _game(root)
        convert = root / "Convert"
        _pack(convert, "Office", game / "Assets/Office", {CHAIR_GUID: "Chair.prefab", DESK_GUID: "Desk.prefab"})
        _pack(convert, "Club", game / "Assets/Club", {CHAIR_GUID: "Seat.prefab", STOOL_GUID: "Stool.prefab"})
        project = _project(convert / "Game.u2oproj.json", "Game", game / "Assets/Game")
        project.reference_projects = ["Office.u2oproj.json", "Club.u2oproj.json", "Missing.u2oproj.json"]
        provided = provided_prefabs(load_references(project))
        assert set(provided) == {CHAIR_GUID, DESK_GUID, STOOL_GUID}
        assert provided[CHAIR_GUID][0].name == "Office"
        assert provided[STOOL_GUID][1]["output_path"] == "Stool.prefab"


def test_meta_guid_reads_the_sidecar():
    with tempfile.TemporaryDirectory() as td:
        prefab = Path(td) / "Chair.prefab"
        _write_prefab(prefab, CHAIR_GUID)
        assert meta_guid(prefab) == CHAIR_GUID
        assert meta_guid(Path(td) / "None.prefab") is None


# =============================================================================
# SYNC AND THE ASSET STAGE
# =============================================================================

def test_a_reference_converted_again_moves_the_input_hash():
    from stage_runner import input_hash_for
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        game = _game(root)
        convert = root / "Convert"
        project = _project(convert / "Game.u2oproj.json", "Game", game / "Assets/Game")
        without = input_hash_for("asset_processor", project)
        _pack(convert, "Office", game / "Assets/Office", {CHAIR_GUID: "Chair.prefab"})
        project.reference_projects = ["Office.u2oproj.json"]
        before = {key: input_hash_for(key, project) for key in ("asset_processor", "scene_converter")}
        assert before["asset_processor"] != without
        _pack(convert, "Office", game / "Assets/Office", {CHAIR_GUID: "Chair.prefab"},
              last_run="2026-12-04T09:00:00Z")
        after = {key: input_hash_for(key, project) for key in ("asset_processor", "scene_converter")}
        assert before["asset_processor"] != after["asset_processor"]
        assert before["scene_converter"] != after["scene_converter"]
        project.reference_projects = []
        assert input_hash_for("asset_processor", project) == without


def test_the_asset_stage_skips_a_marked_prefab_a_reference_provides():
    from stage_runner import run_asset_processor
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        game = _game(root)
        unity = root / "Unity/Assets"
        _write_prefab(unity / "Office/Chair.prefab", CHAIR_GUID)
        _write_prefab(unity / "Game/Lobby.prefab", DESK_GUID)
        convert = root / "Convert"
        _pack(convert, "Office", game / "Assets/Office", {CHAIR_GUID: "Chair.prefab"})
        project = _project(convert / "Game.u2oproj.json", "Game", game / "Assets/Game")
        project.reference_projects = ["Office.u2oproj.json"]
        lines = []
        run = run_asset_processor(
            str(unity), str(game / "Assets/Game"),
            [unity / "Office/Chair.prefab", unity / "Game/Lobby.prefab"],
            material_settings=None, mesh_settings=None, collision_settings=None,
            strip_lods=True, convert_smoothness_to_roughness=False,
            log=lines.append, options={"mirror_source_folders": True},
            references=load_references(project))
        assert run.status["prefabs_total"] == 1 and run.status["prefabs_provided"] == 1
        assert set(run.outputs["prefabs"]) == {DESK_GUID}
        assert not (game / "Assets/Game/Office/Chair.prefab").exists()
        assert (game / "Assets/Game/Game/Lobby.prefab").is_file()
        assert any("provided by 'Office'" in line for line in lines)


def test_a_smaller_run_keeps_what_earlier_runs_converted():
    """D.7: a record of an earlier run stays, marked kept, while its file is
    on disk; one whose file is gone is dropped; the run's own records win."""
    from stage_runner import StageRun, store_run
    with tempfile.TemporaryDirectory() as td:
        output = Path(td) / "Assets/Office"
        (output / "Props").mkdir(parents=True)
        (output / "Props/Chair.prefab").write_text("{}", encoding="utf-8")
        (output / "Props/Desk.prefab").write_text("{}", encoding="utf-8")
        project = _project(Path(td) / "Office.u2oproj.json", "Office", output)
        project.outputs["asset_processor"] = {"prefabs": {
            CHAIR_GUID: {"source_guid": CHAIR_GUID, "output_path": "Props/Chair.prefab"},
            DESK_GUID: {"source_guid": DESK_GUID, "output_path": "Props/Desk.prefab", "old": True},
            STOOL_GUID: {"source_guid": STOOL_GUID, "output_path": "Props/Stool.prefab"}}}
        run = StageRun(stage_key="asset_processor", summary="", errors=0, outputs={"prefabs": {
            DESK_GUID: {"source_guid": DESK_GUID, "output_path": "Props/Desk.prefab"}}})
        store_run(project, project, run, "hash")
        prefabs = project.outputs["asset_processor"]["prefabs"]
        assert set(prefabs) == {CHAIR_GUID, DESK_GUID}
        assert prefabs[CHAIR_GUID]["kept"] is True
        assert "kept" not in prefabs[DESK_GUID] and "old" not in prefabs[DESK_GUID]
        assert project.outputs["asset_processor"]["kept_prefabs"] == 1


# =============================================================================
# THE PROJECT FILE AND PRE-FLIGHT
# =============================================================================

def test_the_list_survives_the_project_file_and_a_copy_gets_absolute_paths():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = _project(root / "Convert/Game.u2oproj.json", "Game", root / "Game/Assets/Game")
        listed = listed_path_for(project, root / "Convert/Packs/Office.u2oproj.json")
        assert listed == "Packs/Office.u2oproj.json"
        project.set_reference_projects([listed])
        again = Project.from_json(json.loads(json.dumps(project.to_json())), project.path)
        assert again.reference_projects == ["Packs/Office.u2oproj.json"]
        assert absolute_reference_paths(again) == [str(root / "Convert/Packs/Office.u2oproj.json")]
        unsaved = _project(None, "Game", root / "Game/Assets/Game")
        assert listed_path_for(unsaved, root / "Office.u2oproj.json") == str(root / "Office.u2oproj.json")


def test_preflight_shows_each_reference():
    from preflight import check_references
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        game = _game(root)
        convert = root / "Convert"
        _pack(convert, "Office", game / "Assets/Office", {CHAIR_GUID: "Chair.prefab"})
        _pack(convert, "Empty", game / "Assets/Empty", {})
        project = _project(convert / "Game.u2oproj.json", "Game", game / "Assets/Game")
        assert check_references(project) == []
        project.reference_projects = ["Office.u2oproj.json", "Empty.u2oproj.json", "Missing.u2oproj.json"]
        severities = [item.severity for item in check_references(project)]
        assert severities == ["green", "yellow", "red"]


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
