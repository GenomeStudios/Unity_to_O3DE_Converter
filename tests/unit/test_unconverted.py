"""Unit tests for the notes on what the converter makes nothing of
(production_port I.4, found on the Layer0 scenes of the Del Lago Layover
project).

Those scenes are a game's levels: some 600 scripts, timelines, effects and
sprites sit on their objects, and the scenes add 110 more scripts onto
objects of the prefabs they place. None has a counterpart. But the object
each one sat on is converted, and says what it carried:

  - a note on its entity names every Unity component that was not
    converted: a script by its class name, a camera with its lens;
  - a script the scene adds onto an object of a placed prefab is noted on
    that object's entity inside the placement;
  - the object's Unity tag becomes the entity's tag;
  - the objects of a user interface (rect transforms) keep their hierarchy.
"""

import json
import random
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from integrated_asset_processor import IntegratedAssetProcessor
from platforms.unity.scene_converter import PrefabDatabase, UnitySceneConverter, stripped_objects
from platforms.unity.unconverted import (
    ADDED_NOTE, NOTE_HEADING, PREFAB_NOTE_HEADING, SCENE_NOTE_HEADING, ScriptNames, component_of, describe,
    placement_note_patches, tag_of,
)

DOOR_GUID = "d00d00d00d00d00d00d00d00d00d00d0"
PREFAB_GUID = "b8b9543d5a3438845ae145555ee5afef"
HEADER = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"


# =============================================================================
# ONE LINE PER COMPONENT
# =============================================================================

def test_a_script_goes_by_its_class_name():
    script = {"m_Enabled": 1, "m_Script": {"fileID": 11500000, "guid": DOOR_GUID, "type": 3}}
    assert describe("MonoBehaviour", script, {DOOR_GUID: "DoorInteractable"}.get) == "DoorInteractable (script)"


def test_a_script_nobody_knows_goes_by_the_start_of_its_guid():
    script = {"m_Script": {"fileID": 11500000, "guid": DOOR_GUID, "type": 3}}
    assert describe("MonoBehaviour", script, lambda guid: "") == "script d00d00d0 (script)"
    assert describe("MonoBehaviour", script) == "script d00d00d0 (script)"


def test_a_component_that_is_switched_off_says_so():
    assert describe("Animator", {"m_Enabled": 0}) == "Animator, switched off"
    assert describe("Animator", {"m_Enabled": 1}) == "Animator"


def test_a_component_that_only_goes_with_another_gets_no_line():
    """Nor does the data a render pipeline keeps beside every light: a
    script like any other in the file, known by its class name."""
    assert describe("CanvasRenderer", {}) is None
    assert describe("ParticleSystemRenderer", {}) is None
    beside_a_light = {"m_Script": {"guid": DOOR_GUID}}
    assert describe("MonoBehaviour", beside_a_light, lambda guid: "UniversalAdditionalLightData") is None


def test_a_camera_is_noted_with_its_lens():
    camera = {"m_Enabled": 1, "orthographic": 0, "field of view": 40, "near clip plane": 0.3, "far clip plane": 500}
    assert describe("Camera", camera) == "Camera: field of view 40, near 0.3, far 500"
    flat = dict(camera, orthographic=1, **{"orthographic size": 5})
    assert describe("Camera", flat) == "Camera: orthographic, size 5, near 0.3, far 500"


def test_a_virtual_camera_is_noted_with_its_priority_its_lens_and_what_it_follows():
    """A Cinemachine virtual camera is a script like any other in the
    file; it is known by its lens."""
    virtual_camera = {
        "m_Script": {"guid": DOOR_GUID}, "m_Priority": 12, "m_Follow": {"fileID": 400}, "m_LookAt": {"fileID": 0},
        "m_Lens": {"FieldOfView": 35, "NearClipPlane": 0.1, "FarClipPlane": 5000, "Orthographic": 0},
    }
    line = describe("MonoBehaviour", virtual_camera, lambda guid: "CinemachineVirtualCamera", {"400": "Player"}.get)
    assert line == ("CinemachineVirtualCamera (script): priority 12, field of view 35, near 0.1, far 5000, "
                    "follows 'Player'")


def test_a_documents_component_is_told_from_a_scenes_settings():
    assert component_of({"Animator": {"m_GameObject": {"fileID": 100}}}) == {
        "type": "Animator", "data": {"m_GameObject": {"fileID": 100}}}
    assert component_of({"RenderSettings": {"m_Fog": 0}}) is None


def test_untagged_is_no_tag():
    assert tag_of({"m_TagString": "Untagged"}) == ""
    assert tag_of({"m_TagString": "Player"}) == "Player"
    assert tag_of({}) == ""


# =============================================================================
# SCRIPT NAMES
# =============================================================================

def test_a_script_is_named_after_its_file_in_the_project_a_library_or_a_package():
    with tempfile.TemporaryDirectory() as folder:
        project = Path(folder)
        package = project / "Library" / "PackageCache" / "com.unity.cinemachine@2.8.9" / "Runtime"
        package.mkdir(parents=True)
        (package / "CinemachineBrain.cs.meta").write_text(
            "fileFormatVersion: 2\nguid: 72ece51f2901e7445ab60da3685d6b5f\n", encoding="utf-8")
        files = {"aa": project / "Assets" / "_Scripts" / "DoorInteractable.cs",
                 "bb": project / "Assets" / "Plugins" / "Dialogue.dll"}
        names = ScriptNames(files.get, project / "Assets")
        assert names("aa") == "DoorInteractable"
        assert names("bb") == "a script of Dialogue.dll"
        assert names("72ece51f2901e7445ab60da3685d6b5f") == "CinemachineBrain"
        assert names("ffffffffffffffffffffffffffffffff") == ""


# =============================================================================
# IN A PREFAB
# =============================================================================

PREFAB = HEADER + f"""--- !u!1 &100
GameObject:
  m_Component:
  - component: {{fileID: 400}}
  - component: {{fileID: 9500}}
  - component: {{fileID: 11400}}
  - component: {{fileID: 10800}}
  m_Name: Door
  m_TagString: Interactable
--- !u!4 &400
Transform:
  m_GameObject: {{fileID: 100}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children:
  - {{fileID: 22400}}
  m_Father: {{fileID: 0}}
--- !u!114 &11400
MonoBehaviour:
  m_GameObject: {{fileID: 100}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {DOOR_GUID}, type: 3}}
--- !u!95 &9500
Animator:
  m_GameObject: {{fileID: 100}}
  m_Enabled: 0
--- !u!108 &10800
Light:
  m_GameObject: {{fileID: 100}}
  m_Enabled: 0
  m_Type: 2
  m_Range: 10
--- !u!1 &200
GameObject:
  m_Component:
  - component: {{fileID: 22400}}
  - component: {{fileID: 22300}}
  m_Name: Prompt
  m_TagString: Untagged
--- !u!224 &22400
RectTransform:
  m_GameObject: {{fileID: 200}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 0, y: 0, z: 0}}
  m_Children: []
  m_Father: {{fileID: 400}}
  m_AnchoredPosition: {{x: 12, y: 30}}
--- !u!223 &22300
Canvas:
  m_GameObject: {{fileID: 200}}
  m_Enabled: 1
"""


def _convert_prefab(tmp: Path) -> dict:
    unity_root = tmp / "unity"
    unity_root.mkdir(parents=True)
    (unity_root / "Door.prefab").write_text(PREFAB, encoding="utf-8")
    (unity_root / "Door.prefab.meta").write_text(f"fileFormatVersion: 2\nguid: {PREFAB_GUID}\n", encoding="utf-8")
    (unity_root / "DoorInteractable.cs").write_text("class DoorInteractable {}\n", encoding="utf-8")
    (unity_root / "DoorInteractable.cs.meta").write_text(f"fileFormatVersion: 2\nguid: {DOOR_GUID}\n",
                                                         encoding="utf-8")
    random.seed(7)
    processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
    assert processor.process_prefab(unity_root / "Door.prefab")
    return json.loads((tmp / "out" / "Prefabs" / "Door.prefab").read_text(encoding="utf-8"))


def _named(prefab: dict, name: str) -> dict:
    return next(entity for entity in prefab["Entities"].values() if entity["Name"] == name)


def test_an_objects_entity_says_what_it_carried_in_unitys_order():
    """The animator comes before the script in the object's list, though
    the file has them the other way round. The light is one the converter
    knows, but it is switched off and so not written: the note says that
    too."""
    with tempfile.TemporaryDirectory() as folder:
        door = _named(_convert_prefab(Path(folder)), "Door")["Components"]
    assert door["EditorCommentComponent"]["$type"] == "EditorCommentComponent"
    assert door["EditorCommentComponent"]["Configuration"].split("\n") == [
        NOTE_HEADING,
        "- Light, switched off: not written",
        "- Animator, switched off",
        "- DoorInteractable (script)",
    ]


def test_an_objects_unity_tag_is_its_entitys_tag():
    with tempfile.TemporaryDirectory() as folder:
        prefab = _convert_prefab(Path(folder))
    assert _named(prefab, "Door")["Components"]["EditorTagComponent"]["Tags"] == ["Interactable"]
    assert "EditorTagComponent" not in _named(prefab, "Prompt")["Components"]


def test_an_object_of_a_user_interface_keeps_its_parent_and_gets_a_scale_of_one():
    """Unity saves no scale for an object its canvas drives; the file has
    zero. Before, a rect transform was not read as a transform at all, and
    the object stood at the top of its prefab."""
    with tempfile.TemporaryDirectory() as folder:
        prefab = _convert_prefab(Path(folder))
    door = next(alias for alias, entity in prefab["Entities"].items() if entity["Name"] == "Door")
    prompt = _named(prefab, "Prompt")["Components"]
    assert prompt["TransformComponent"]["Parent Entity"] == door
    assert prompt["TransformComponent"].get("Transform Data", {}).get("UniformScale", 1.0) == 1.0
    assert prompt["EditorCommentComponent"]["Configuration"].split("\n") == [NOTE_HEADING, "- Canvas"]


def test_an_object_that_carried_nothing_else_gets_no_note():
    with tempfile.TemporaryDirectory() as folder:
        unity_root = Path(folder) / "unity"
        unity_root.mkdir()
        plain = PREFAB.split("--- !u!114")[0].replace("  - component: {fileID: 9500}\n", "") \
            .replace("  - component: {fileID: 11400}\n", "").replace("  - component: {fileID: 10800}\n", "") \
            .replace("  m_Children:\n  - {fileID: 22400}\n", "  m_Children: []\n")
        (unity_root / "Door.prefab").write_text(plain, encoding="utf-8")
        (unity_root / "Door.prefab.meta").write_text(f"fileFormatVersion: 2\nguid: {PREFAB_GUID}\n",
                                                     encoding="utf-8")
        processor = IntegratedAssetProcessor(unity_root, Path(folder) / "out", log_callback=lambda line: None)
        assert processor.process_prefab(unity_root / "Door.prefab")
        prefab = json.loads((Path(folder) / "out" / "Prefabs" / "Door.prefab").read_text(encoding="utf-8"))
    assert "EditorCommentComponent" not in _named(prefab, "Door")["Components"]


# =============================================================================
# IN A SCENE
# =============================================================================

# The placed prefab's entity map: a root (object 100) and one object below.
SIDECAR = {"root_entity": "Entity_[1]", "entity_aliases": {"100": "Entity_[1]", "101": "Entity_[2]"},
           "transform_owners": {"400": "100", "401": "101"}}

SCENE = HEADER + f"""--- !u!1001 &7000
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 0}}
    m_Modifications:
    - target: {{fileID: 100, guid: {PREFAB_GUID}, type: 3}}
      propertyPath: m_Name
      value: Door
      objectReference: {{fileID: 0}}
  m_SourcePrefab: {{fileID: 100100000, guid: {PREFAB_GUID}, type: 3}}
--- !u!1 &7101 stripped
GameObject:
  m_CorrespondingSourceObject: {{fileID: 101, guid: {PREFAB_GUID}, type: 3}}
  m_PrefabInstance: {{fileID: 7000}}
  m_PrefabAsset: {{fileID: 0}}
--- !u!1 &7102 stripped
GameObject:
  m_CorrespondingSourceObject: {{fileID: 999, guid: {PREFAB_GUID}, type: 3}}
  m_PrefabInstance: {{fileID: 7000}}
  m_PrefabAsset: {{fileID: 0}}
--- !u!114 &7500
MonoBehaviour:
  m_GameObject: {{fileID: 7101}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {DOOR_GUID}, type: 3}}
--- !u!95 &7600
Animator:
  m_GameObject: {{fileID: 7102}}
  m_Enabled: 1
--- !u!1 &8000
GameObject:
  m_Component:
  - component: {{fileID: 8400}}
  - component: {{fileID: 8500}}
  m_Name: Manager
  m_TagString: GameController
--- !u!4 &8400
Transform:
  m_GameObject: {{fileID: 8000}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 1, y: 2, z: 3}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children: []
  m_Father: {{fileID: 0}}
--- !u!114 &8500
MonoBehaviour:
  m_GameObject: {{fileID: 8000}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {DOOR_GUID}, type: 3}}
"""


class _Worker:
    """What the scene converter asks of the Stage 1 worker while it reads a
    scene: a script's name, and whether a placement is of a model file."""
    script_names = staticmethod({DOOR_GUID: "DoorInteractable"}.get)

    @staticmethod
    def model_objects_for(guid: str):
        return None


def _level() -> dict:
    converter = UnitySceneConverter(PrefabDatabase(), log_callback=lambda *_: None)
    with tempfile.TemporaryDirectory() as folder:
        scene = Path(folder) / "Scene.unity"
        scene.write_text(SCENE, encoding="utf-8")
        converter.asset_processor = _Worker()
        converter.parse_unity_scene(str(scene))
        converter.asset_processor = None
        prefab = Path(folder) / "Door.prefab"
        for go in converter.game_objects.values():
            if go.is_prefab_instance:
                converter.prefab_references[go.file_id] = prefab
        converter._entity_maps_by_stem["Door"] = SIDECAR
        level = Path(folder) / "Level.prefab"
        converter.create_o3de_level(str(level), Path(folder))
        return json.loads(level.read_text(encoding="utf-8"))


def _added_note(patches: list, entity: str) -> dict:
    """The note a placement's patches add onto one entity."""
    return next(patch["value"] for patch in patches if patch["path"].startswith(f"{entity}/Components/{ADDED_NOTE}"))


def test_a_stripped_object_names_its_placement_and_its_source():
    assert stripped_objects(SCENE) == {"7101": ("7000", "101"), "7102": ("7000", "999")}


def test_a_scenes_own_object_says_what_it_carried_and_has_its_tag():
    manager = _named(_level(), "Manager")["Components"]
    assert manager["EditorCommentComponent"]["Configuration"].split("\n") == [
        NOTE_HEADING, "- DoorInteractable (script)"]
    assert manager["EditorTagComponent"]["Tags"] == ["GameController"]


def test_a_script_the_scene_adds_onto_a_placed_prefab_is_noted_on_that_objects_entity():
    placement = next(iter(_level()["Instances"].values()))
    on_the_object = _added_note(placement["Patches"], "/Entities/Entity_[2]")
    assert on_the_object["$type"] == "EditorCommentComponent"
    assert on_the_object["Configuration"].split("\n") == [SCENE_NOTE_HEADING, "- DoorInteractable (script)"]


def test_what_is_added_onto_an_object_the_prefab_has_no_entity_for_is_noted_on_the_placement():
    placement = next(iter(_level()["Instances"].values()))
    assert _added_note(placement["Patches"], "/ContainerEntity")["Configuration"].split("\n") == [
        SCENE_NOTE_HEADING, "- Animator"]


def test_what_is_added_onto_an_object_of_a_nested_prefab_is_noted_on_its_entity_there():
    """The placed prefab nests another (placement 500, ``Instance_[7]``),
    and names that one's object 2 by an id of its own, 777."""
    nesting = dict(SIDECAR, nested={"500": {
        "alias": "Instance_[7]", "ids": {"777": "2"},
        "prefab": {"entity_aliases": {"1": "Entity_[11]", "2": "Entity_[12]"}}}})
    ids = iter(range(1, 9))
    patches = placement_note_patches({"777": ["Animator"]}, nesting, lambda: next(ids))
    assert [patch["path"] for patch in patches] == [
        f"/Instances/Instance_[7]/Entities/Entity_[12]/Components/{ADDED_NOTE}1"]


def test_a_placement_the_scene_adds_nothing_onto_gets_no_note():
    ids = iter(range(1, 9))
    assert placement_note_patches({}, SIDECAR, lambda: next(ids)) == []
    assert placement_note_patches({"101": ["Animator"]}, SIDECAR, lambda: next(ids)) == [{
        "op": "add", "path": f"/Entities/Entity_[2]/Components/{ADDED_NOTE}1",
        "value": {"$type": "EditorCommentComponent", "Id": 1,
                  "Configuration": f"{SCENE_NOTE_HEADING}\n- Animator"}}]


# =============================================================================
# IN A PREFAB THAT IS A VARIANT OF ANOTHER
# The project's characters are variants of one unit prefab: each adds its
# scripts onto the unit's root, which in the variant's file is an object of
# a placed prefab.
# =============================================================================

VARIANT_GUID = "b8b9543d5a3438845ae145555ee5a000"

VARIANT = HEADER + f"""--- !u!1001 &7000
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 0}}
    m_Modifications:
    - target: {{fileID: 100, guid: {PREFAB_GUID}, type: 3}}
      propertyPath: m_Name
      value: Vault Door
      objectReference: {{fileID: 0}}
  m_SourcePrefab: {{fileID: 100100000, guid: {PREFAB_GUID}, type: 3}}
--- !u!1 &7100 stripped
GameObject:
  m_CorrespondingSourceObject: {{fileID: 100, guid: {PREFAB_GUID}, type: 3}}
  m_PrefabInstance: {{fileID: 7000}}
  m_PrefabAsset: {{fileID: 0}}
--- !u!95 &7600
Animator:
  m_GameObject: {{fileID: 7100}}
  m_Enabled: 1
"""


def test_what_a_variant_adds_onto_its_base_is_noted_on_the_bases_entity():
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        _convert_prefab(tmp)                                   # the base, Door.prefab, with its script named
        unity_root = tmp / "unity"
        (unity_root / "Vault Door.prefab").write_text(VARIANT, encoding="utf-8")
        (unity_root / "Vault Door.prefab.meta").write_text(f"fileFormatVersion: 2\nguid: {VARIANT_GUID}\n",
                                                           encoding="utf-8")
        processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
        assert processor.process_prefab(unity_root / "Door.prefab")
        assert processor.process_prefab(unity_root / "Vault Door.prefab")
        variant = json.loads((tmp / "out" / "Prefabs" / "Vault Door.prefab").read_text(encoding="utf-8"))
        door = processor.to_outputs()["prefabs"][PREFAB_GUID]["entity_aliases"]["100"]
    placed = next(iter(variant["Instances"].values()))
    assert _added_note(placed["Patches"], f"/Entities/{door}")["Configuration"].split("\n") == [
        PREFAB_NOTE_HEADING, "- Animator"]


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
