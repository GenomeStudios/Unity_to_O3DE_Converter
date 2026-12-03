"""Integration test for the scene stage through reference projects
(pack_references I.3).

A pack is converted by its own conversion project into the O3DE project.
A game's project lists it as a reference and converts a scene that places
one of the pack's prefabs, moving it, laying another of the pack's
materials on it and taking its collider away. The level places the pack's
converted prefab, from where the pack wrote it, with every override
patched through the pack's entity map; nothing of the pack is converted
again into the game's output. Without the reference the placement is
missing, as before.
"""

import json
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from integrated_asset_processor import MIRROR_OPTION
from platforms.unity.builtin_meshes import BUILTIN_MESH_GUID
from project_manager import Project, SourceEngine, _default_stages, _default_status
from project_references import load_references
from stage_runner import run_asset_processor, run_scene_converter, store_run

HEADER = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
META = "fileFormatVersion: 2\nguid: {guid}\n"
RAMP = "d0000000000000000000000000000001"
RED_RAMP = "d0000000000000000000000000000002"
GREY = "d0000000000000000000000000000011"
RED = "d0000000000000000000000000000012"


# =============================================================================
# FIXTURES
# =============================================================================

def _write(path: Path, text: str, guid: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    Path(str(path) + ".meta").write_text(META.format(guid=guid), encoding="utf-8")


def _ramp(name: str, material_guid: str) -> str:
    """A prefab of one cube that shows one material and has a box collider."""
    return HEADER + f"""--- !u!1 &100
GameObject:
  m_Component:
  - component: {{fileID: 400}}
  - component: {{fileID: 3300}}
  - component: {{fileID: 2300}}
  - component: {{fileID: 6501}}
  m_Name: {name}
--- !u!4 &400
Transform:
  m_GameObject: {{fileID: 100}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children: []
  m_Father: {{fileID: 0}}
--- !u!33 &3300
MeshFilter:
  m_GameObject: {{fileID: 100}}
  m_Mesh: {{fileID: 10202, guid: {BUILTIN_MESH_GUID}, type: 0}}
--- !u!23 &2300
MeshRenderer:
  m_GameObject: {{fileID: 100}}
  m_Enabled: 1
  m_Materials:
  - {{fileID: 2100000, guid: {material_guid}, type: 2}}
--- !u!65 &6501
BoxCollider:
  m_GameObject: {{fileID: 100}}
  m_IsTrigger: 0
  m_Enabled: 1
  m_Size: {{x: 1, y: 1, z: 1}}
  m_Center: {{x: 0, y: 0, z: 0}}
"""


def _material(name: str) -> str:
    return HEADER + f"""--- !u!21 &2100000
Material:
  m_Name: {name}
  m_Shader: {{fileID: 46, guid: 0000000000000000f000000000000000, type: 0}}
  m_SavedProperties:
    m_TexEnvs: []
    m_Floats: []
    m_Colors:
    - _Color: {{r: 1, g: 1, b: 1, a: 1}}
"""


def _lobby() -> str:
    """A scene placing the pack's Ramp: moved, the pack's red material laid
    on it, its collider taken away."""
    return HEADER + f"""--- !u!1001 &9000
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 0}}
    m_Modifications:
    - target: {{fileID: 100, guid: {RAMP}, type: 3}}
      propertyPath: m_Name
      value: Ramp
      objectReference: {{fileID: 0}}
    - target: {{fileID: 400, guid: {RAMP}, type: 3}}
      propertyPath: m_LocalPosition.x
      value: 3
      objectReference: {{fileID: 0}}
    - target: {{fileID: 2300, guid: {RAMP}, type: 3}}
      propertyPath: m_Materials.Array.data[0]
      value:
      objectReference: {{fileID: 2100000, guid: {RED}, type: 2}}
    m_RemovedComponents:
    - {{fileID: 6501, guid: {RAMP}, type: 3}}
  m_SourcePrefab: {{fileID: 100100000, guid: {RAMP}, type: 3}}
"""


def _project(path: Path, name: str, scope: Path, asset_output: Path) -> Project:
    project = Project(path=path, name=name, source_engine=SourceEngine.UNITY, notes="",
                      created="", modified="", stages=_default_stages(),
                      pipeline_status=_default_status(), scope_root=scope)
    project.stages["asset_processor"]["output_path"] = str(asset_output)
    project.stages["asset_processor"][MIRROR_OPTION] = True
    return project


def _bed(tmp: Path):
    """The pack converted by its own project into ``o3de/Assets/Office``,
    and the game's project, which lists it. Returns (game project, scene,
    O3DE project folder, the pack's run outputs)."""
    o3de = tmp / "o3de"
    o3de.mkdir()
    (o3de / "project.json").write_text("{}", encoding="utf-8")
    unity = tmp / "unity" / "Assets"
    office = unity / "Office"
    _write(office / "Prefabs" / "Ramp.prefab", _ramp("Ramp", GREY), RAMP)
    _write(office / "Prefabs" / "RedRamp.prefab", _ramp("RedRamp", RED), RED_RAMP)
    _write(office / "Materials" / "Grey.mat", _material("Grey"), GREY)
    _write(office / "Materials" / "Red.mat", _material("Red"), RED)
    scene = unity / "Game" / "Scenes" / "Lobby.unity"
    scene.parent.mkdir(parents=True)
    scene.write_text(_lobby(), encoding="utf-8")

    convert = tmp / "convert"
    convert.mkdir()
    pack = _project(convert / "Office.u2oproj.json", "Office Pack", office, o3de / "Assets" / "Office")
    random.seed(7)
    run = run_asset_processor(
        str(office), str(o3de / "Assets" / "Office"),
        [office / "Prefabs" / "Ramp.prefab", office / "Prefabs" / "RedRamp.prefab"],
        material_settings=None, mesh_settings=None, collision_settings=None,
        strip_lods=True, convert_smoothness_to_roughness=False,
        log=lambda line: None, options={MIRROR_OPTION: True})
    assert run.errors == 0, run.summary
    store_run(pack, pack, run, "pack-hash")
    pack.path.write_text(json.dumps(pack.to_json()), encoding="utf-8")

    game = _project(convert / "Game.u2oproj.json", "Game", unity, o3de / "Assets" / "Game")
    game.reference_projects = ["Office.u2oproj.json"]
    return game, scene, o3de, run.outputs


def _convert_scene(game: Project, scene: Path, o3de: Path, references):
    lines = []
    asset_stage = {"source_path": str(game.scope_root), "output_path": str(o3de / "Assets" / "Game"),
                   "options": {MIRROR_OPTION: True}}
    run = run_scene_converter([scene], str(o3de / "Levels"), [str(o3de / "Assets" / "Game")],
                              game.outputs.get("asset_processor", {}), lines.append,
                              asset_stage=asset_stage, references=references)
    level = json.loads((o3de / "Levels" / "Game" / "Scenes" / "Lobby" / "Lobby.prefab")
                       .read_text(encoding="utf-8"))
    return run, level, lines


# =============================================================================
# TESTS
# =============================================================================

def test_a_placement_of_a_reference_prefab_holds_its_overrides():
    with tempfile.TemporaryDirectory() as folder:
        game, scene, o3de, pack_outputs = _bed(Path(folder))
        run, level, lines = _convert_scene(game, scene, o3de, load_references(game))

        instances = list(level["Instances"].values())
        assert [instance["Source"] for instance in instances] == ["Assets/Office/Prefabs/Ramp.prefab"]
        assert run.outputs["scenes"]["Game/Scenes/Lobby.unity"]["missing_prefabs"] == []
        assert any("Prefabs from references: 2" in line for line in lines)

        patches = instances[0]["Patches"]
        moved = [patch for patch in patches if patch["path"].endswith("Transform Data/Translate/0")]
        assert moved and abs(moved[0]["value"] - 3.0) < 1e-6
        red_hint = pack_outputs["materials"][RED]
        assert red_hint in json.dumps(patches), "the pack's red material, by the pack's hint"
        removed = [patch for patch in patches if patch["op"] == "remove"]
        assert any("EditorBoxShapeComponent" in patch["path"] for patch in removed), \
            "the collider the placement takes away"


def test_nothing_of_the_pack_is_converted_again_into_the_games_output():
    with tempfile.TemporaryDirectory() as folder:
        game, scene, o3de, _ = _bed(Path(folder))
        _convert_scene(game, scene, o3de, load_references(game))
        game_output = o3de / "Assets" / "Game"
        written = [path.name for path in game_output.rglob("*") if path.is_file()] if game_output.exists() else []
        assert not any(name.endswith((".prefab", ".azmaterial", ".material")) for name in written), written


def test_without_the_reference_the_placement_is_missing():
    with tempfile.TemporaryDirectory() as folder:
        game, scene, o3de, _ = _bed(Path(folder))
        run, level, _ = _convert_scene(game, scene, o3de, None)
        assert not level.get("Instances")
        assert run.outputs["scenes"]["Game/Scenes/Lobby.unity"]["missing_prefabs"] == ["Ramp"]


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
