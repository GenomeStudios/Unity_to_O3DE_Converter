"""UI test for reference projects in the window (pack_references I.2): the
prefab picker shows a prefab a reference converted grey, with the
reference's name; "Uncheck Provided by References" unchecks those marks
and only those; the project header lists each reference, a reference that
cannot be used in red."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from tests.fixtures.qt_app import get_qt_app

_app = get_qt_app()

from PySide6.QtCore import Qt

import main_app
from project_manager import Project, SourceEngine, _default_stages, _default_status, project_manager

CHAIR_GUID = "a0000000000000000000000000000001"
LOBBY_GUID = "a0000000000000000000000000000002"


# =============================================================================
# FIXTURES
# =============================================================================

def _scene(root: Path):
    """An O3DE project, a Unity source with a pack prefab and a game prefab,
    and the pack's converted project file. Returns (unity root, game asset
    output, pack project file)."""
    game = root / "Game"
    game.mkdir()
    (game / "project.json").write_text("{}", encoding="utf-8")
    unity = root / "Unity/Assets"
    for rel, guid in (("Office/Chair.prefab", CHAIR_GUID), ("Game/Lobby.prefab", LOBBY_GUID)):
        path = unity / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("%YAML 1.1\n", encoding="utf-8")
        Path(str(path) + ".meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
    pack_file = root / "Convert/Office.u2oproj.json"
    pack_file.parent.mkdir(parents=True)
    pack = Project(path=pack_file, name="Office Pack", source_engine=SourceEngine.UNITY, notes="",
                   created="", modified="", stages=_default_stages(), pipeline_status=_default_status())
    pack.stages["asset_processor"]["output_path"] = str(game / "Assets/Office")
    pack.outputs["asset_processor"] = {
        "prefabs": {CHAIR_GUID: {"source_guid": CHAIR_GUID, "output_path": "Chair.prefab"}},
        "materials": {}, "last_run": "2026-12-03T20:00:00Z"}
    pack_file.write_text(json.dumps(pack.to_json()), encoding="utf-8")
    return unity, game / "Assets/Game", pack_file


def _game_project(unity: Path, output: Path, references: list):
    """The current project: unsaved (nothing is written), marks both
    prefabs, lists ``references`` by absolute path."""
    project = project_manager().new_project("ReferenceUiTest", scope_root=unity)
    project.stages["asset_processor"]["output_path"] = str(output)
    project.stages["asset_processor"]["selected_prefabs"] = ["Game/Lobby.prefab", "Office/Chair.prefab"]
    project.set_reference_projects([str(path) for path in references])
    project_manager().project_changed.emit(project)
    return project


# =============================================================================
# TESTS
# =============================================================================

def test_picker_shows_provided_rows_and_unchecks_them():
    with tempfile.TemporaryDirectory() as td:
        unity, output, pack_file = _scene(Path(td))
        project = _game_project(unity, output, [pack_file])
        tab = main_app.PrefabProcessorTab()
        marks = tab._prefab_marks
        rows = {marks.list.item(i).data(Qt.UserRole): marks.list.item(i) for i in range(marks.list.count())}
        assert "Office Pack" in rows["Office/Chair.prefab"].text()
        assert "Office Pack" not in rows["Game/Lobby.prefab"].text()
        assert tab._uncheck_provided_btn.isEnabled()
        tab._uncheck_provided_btn.click()
        assert project.stage_settings("asset_processor")["selected_prefabs"] == ["Game/Lobby.prefab"]


def test_picker_without_references_has_the_button_off():
    with tempfile.TemporaryDirectory() as td:
        unity, output, _ = _scene(Path(td))
        _game_project(unity, output, [])
        tab = main_app.PrefabProcessorTab()
        assert not tab._uncheck_provided_btn.isEnabled()
        assert all("←" not in tab._prefab_marks.list.item(i).text()
                   for i in range(tab._prefab_marks.list.count()))


def test_header_lists_each_reference():
    with tempfile.TemporaryDirectory() as td:
        unity, output, pack_file = _scene(Path(td))
        project = _game_project(unity, output, [pack_file, Path(td) / "Missing.u2oproj.json"])
        banner = main_app.ProjectHeaderBanner()
        banner._refresh_references_list(project)
        listed = banner._references_list
        assert listed.count() == 2
        assert listed.item(0).text().startswith("Office Pack: 1 prefabs")
        assert "not found" in listed.item(1).text()
        assert listed.item(1).foreground().color().name() == "#f38ba8"


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
