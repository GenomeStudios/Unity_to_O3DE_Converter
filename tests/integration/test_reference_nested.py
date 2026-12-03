"""Integration test for the asset stage through reference projects
(pack_references I.4, I.5).

A game's prefab is built from a pack converted by its own project: it nests
the pack's Ramp (moved, given the pack's red material, its collider taken
away), shows the pack's red material on its own cube, and nests a prefab
that is converted nowhere.

  - The nested Ramp is an instance of the pack's converted prefab, its
    overrides patched through the pack's entity map, and the game's entity
    map keeps the pack prefab's structure for what nests the game's prefab.
  - The pack's material is named by the pack's hint; no material is written
    into the game's output.
  - The prefab converted nowhere is an empty entity with a note, named in
    the coverage - not an instance of a file that does not exist.
  - A scene placing the game's prefab reaches the pack prefab inside it.
"""

import json
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from tests.integration.test_reference_scene import (
    HEADER, RAMP, RED, _bed, _write,
)
from integrated_asset_processor import MIRROR_OPTION
from platforms.unity.builtin_meshes import BUILTIN_MESH_GUID
from project_references import load_references
from stage_runner import run_asset_processor, run_scene_converter

LOBBY = "e0000000000000000000000000000001"
NOWHERE = "e000000000000000000000000000ffff"


# =============================================================================
# FIXTURES
# =============================================================================

def _lobby_prefab() -> str:
    """The game's prefab: a cube in the pack's red, the pack's Ramp nested
    with overrides, and a prefab of no project nested beside it."""
    return HEADER + f"""--- !u!1 &100
GameObject:
  m_Component:
  - component: {{fileID: 400}}
  - component: {{fileID: 3300}}
  - component: {{fileID: 2300}}
  m_Name: Lobby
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
  - {{fileID: 2100000, guid: {RED}, type: 2}}
--- !u!1001 &7000
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 400}}
    m_Modifications:
    - target: {{fileID: 100, guid: {RAMP}, type: 3}}
      propertyPath: m_Name
      value: Ramp
      objectReference: {{fileID: 0}}
    - target: {{fileID: 400, guid: {RAMP}, type: 3}}
      propertyPath: m_LocalPosition.x
      value: 2
      objectReference: {{fileID: 0}}
    - target: {{fileID: 2300, guid: {RAMP}, type: 3}}
      propertyPath: m_Materials.Array.data[0]
      value:
      objectReference: {{fileID: 2100000, guid: {RED}, type: 2}}
    m_RemovedComponents:
    - {{fileID: 6501, guid: {RAMP}, type: 3}}
  m_SourcePrefab: {{fileID: 100100000, guid: {RAMP}, type: 3}}
--- !u!1001 &7100
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 400}}
    m_Modifications:
    - target: {{fileID: 100, guid: {NOWHERE}, type: 3}}
      propertyPath: m_Name
      value: Gadget
      objectReference: {{fileID: 0}}
    m_RemovedComponents: []
  m_SourcePrefab: {{fileID: 100100000, guid: {NOWHERE}, type: 3}}
"""


def _convert_lobby(tmp: Path, with_references: bool = True):
    """The pack's bed, plus the game's Lobby prefab converted by the game's
    project. Returns (run, emitted Lobby prefab, pack outputs, game project,
    O3DE folder)."""
    game, _, o3de, pack_outputs = _bed(tmp)
    lobby = game.scope_root / "Game" / "Prefabs" / "Lobby.prefab"
    _write(lobby, _lobby_prefab(), LOBBY)
    random.seed(7)
    run = run_asset_processor(
        str(game.scope_root), str(o3de / "Assets" / "Game"), [lobby],
        material_settings=None, mesh_settings=None, collision_settings=None,
        strip_lods=True, convert_smoothness_to_roughness=False,
        log=lambda line: None, options={MIRROR_OPTION: True},
        references=load_references(game) if with_references else None)
    emitted = json.loads((o3de / "Assets" / "Game" / "Game" / "Prefabs" / "Lobby.prefab")
                         .read_text(encoding="utf-8"))
    return run, emitted, pack_outputs, game, o3de


def _entities_by_name(emitted: dict) -> dict:
    return {entity["Name"]: entity for entity in emitted["Entities"].values()}


# =============================================================================
# I.4 - NESTED PREFABS
# =============================================================================

def test_a_nested_reference_prefab_is_an_instance_of_the_packs_file():
    with tempfile.TemporaryDirectory() as folder:
        run, emitted, pack_outputs, _, _ = _convert_lobby(Path(folder))
        instances = list(emitted["Instances"].values())
        assert [instance["Source"] for instance in instances] == ["Assets/Office/Prefabs/Ramp.prefab"]
        patches = instances[0]["Patches"]
        moved = [patch for patch in patches if patch["path"].endswith("Transform Data/Translate/0")]
        assert moved and abs(moved[0]["value"] - 2.0) < 1e-6
        assert pack_outputs["materials"][RED] in json.dumps(patches)
        assert any(patch["op"] == "remove" and "EditorBoxShapeComponent" in patch["path"] for patch in patches)


def test_the_games_entity_map_keeps_the_pack_prefabs_structure():
    with tempfile.TemporaryDirectory() as folder:
        run, _, pack_outputs, _, _ = _convert_lobby(Path(folder))
        nested = run.outputs["prefabs"][LOBBY]["nested"]
        ramp = next(record for record in nested.values() if record["source_guid"] == RAMP)
        assert ramp["prefab"]["entity_aliases"] == pack_outputs["prefabs"][RAMP]["entity_aliases"]
        assert ramp["ids"], "the ids a scene names the Ramp's objects by"


def test_a_nested_prefab_converted_nowhere_is_a_noted_empty_entity():
    with tempfile.TemporaryDirectory() as folder:
        run, emitted, _, _, _ = _convert_lobby(Path(folder))
        gadget = _entities_by_name(emitted)["Gadget"]
        note = json.dumps(gadget["Components"])
        assert "which is not converted" in note
        coverage = run.outputs["coverage"]
        assert NOWHERE in coverage["missing_assets"]["prefabs"]
        assert any("Gadget" in warning and "empty entity" in warning for warning in coverage["warnings"])


def test_without_references_the_pack_prefab_is_converted_nowhere():
    with tempfile.TemporaryDirectory() as folder:
        run, emitted, _, _, _ = _convert_lobby(Path(folder), with_references=False)
        assert not emitted.get("Instances")
        assert {RAMP, NOWHERE} <= set(run.outputs["coverage"]["missing_assets"]["prefabs"])


# =============================================================================
# I.5 - THE PACK'S MATERIALS
# =============================================================================

def test_the_packs_material_is_named_by_the_packs_hint_and_not_written_again():
    with tempfile.TemporaryDirectory() as folder:
        run, emitted, pack_outputs, _, o3de = _convert_lobby(Path(folder))
        own = json.dumps(_entities_by_name(emitted)["Lobby"]["Components"])
        assert pack_outputs["materials"][RED] in own
        written = [path.name for path in (o3de / "Assets" / "Game").rglob("*.azmaterial")]
        assert written == [], written
        assert run.status["materials_written"] == 0


# =============================================================================
# A SCENE PLACING THE GAME'S PREFAB
# =============================================================================

def test_a_scene_reaches_the_pack_prefab_inside_the_games_prefab():
    """The scene switches the Ramp inside the placed Lobby off: the scene
    stage finds it through the game's entity map and the pack's."""
    with tempfile.TemporaryDirectory() as folder:
        run, _, _, game, o3de = _convert_lobby(Path(folder))
        game.outputs["asset_processor"] = run.outputs
        scene = game.scope_root / "Game" / "Scenes" / "Hall.unity"
        from platforms.unity.model_import import instance_object_id
        ramp_in_lobby = instance_object_id("7000", "100")
        scene.write_text(HEADER + f"""--- !u!1001 &9100
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 0}}
    m_Modifications:
    - target: {{fileID: 100, guid: {LOBBY}, type: 3}}
      propertyPath: m_Name
      value: Lobby
      objectReference: {{fileID: 0}}
    - target: {{fileID: {ramp_in_lobby}, guid: {LOBBY}, type: 3}}
      propertyPath: m_IsActive
      value: 0
      objectReference: {{fileID: 0}}
    m_RemovedComponents: []
  m_SourcePrefab: {{fileID: 100100000, guid: {LOBBY}, type: 3}}
""", encoding="utf-8")
        asset_stage = {"source_path": str(game.scope_root), "output_path": str(o3de / "Assets" / "Game"),
                       "options": {MIRROR_OPTION: True}}
        scene_run = run_scene_converter([scene], str(o3de / "Levels"), [str(o3de / "Assets" / "Game")],
                                        run.outputs, lambda line: None, asset_stage=asset_stage,
                                        references=load_references(game))
        level = json.loads((o3de / "Levels" / "Game" / "Scenes" / "Hall" / "Hall.prefab").read_text(encoding="utf-8"))
        instance, = level["Instances"].values()
        assert instance["Source"] == "Assets/Game/Game/Prefabs/Lobby.prefab"
        switched = [patch for patch in instance["Patches"] if "Instances/" in patch["path"]]
        assert switched, "a patch reaching into the Ramp nested in the Lobby"
        assert scene_run.outputs["scenes"]["Game/Scenes/Hall.unity"]["missing_prefabs"] == []


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
