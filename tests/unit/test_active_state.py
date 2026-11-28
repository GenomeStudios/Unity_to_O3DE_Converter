"""Unit tests for objects Unity has switched off (second_pack I.6,
production_port I.3).

An inactive object does not show in Unity, and neither does anything below
it. The club level of the Tirgames pack switches 140 objects off by
instance override; converted without this they all stand in the level.

"Anything below it" goes through prefabs. The lobby of the Del Lago Layover
project switches whole floors, rooms and sets of furniture by one parent;
3,233 of its objects sit in a prefab nested in the prefab that is switched,
and stayed on until a switch reached them too.
"""

import json
import random
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from integrated_asset_processor import IntegratedAssetProcessor
from platforms.unity.types import GameObject, Transform
from platforms.unity.model_import import instance_object_id
from targets.o3de.active_state import nested_record, state_patches, states, structure_of
from targets.o3de.prefab_writer import inactive_objects, mark_inactive


# =============================================================================
# WHICH OBJECTS DO NOT SHOW
# =============================================================================

def _objects():
    """Lamp > (Shade [off] > Bulb), Base."""
    lamp = GameObject(file_id="1", name="Lamp", transform=Transform(), children_ids=["2", "4"])
    shade = GameObject(file_id="2", name="Shade", transform=Transform(), parent_id="1", children_ids=["3"],
                       is_active=False)
    bulb = GameObject(file_id="3", name="Bulb", transform=Transform(), parent_id="2")
    base = GameObject(file_id="4", name="Base", transform=Transform(), parent_id="1")
    return {go.file_id: go for go in (lamp, shade, bulb, base)}


def test_an_object_below_a_switched_off_one_does_not_show_either():
    assert inactive_objects(_objects()) == {"2", "3"}


def test_marking_an_entity_makes_it_start_inactive_and_hidden():
    entity = {"Id": "Entity_[1]", "Components": {"EditorVisibilityComponent": {"$type": "EditorVisibilityComponent", "Id": 5}}}
    mark_inactive(entity)
    assert entity["IsRuntimeActive"] is False
    assert entity["Components"]["EditorVisibilityComponent"] == {
        "$type": "EditorVisibilityComponent", "Id": 5, "VisibilityFlag": False}


# =============================================================================
# IN A CONVERTED PREFAB
# =============================================================================

def _object_yaml(game_object_id, transform_id, name, father, children=(), active=1):
    child_lines = "".join(f"\n  - {{fileID: {child}}}" for child in children) or " []"
    return f"""--- !u!1 &{game_object_id}
GameObject:
  m_Component:
  - component: {{fileID: {transform_id}}}
  m_Name: {name}
  m_IsActive: {active}
--- !u!4 &{transform_id}
Transform:
  m_GameObject: {{fileID: {game_object_id}}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children:{child_lines}
  m_Father: {{fileID: {father}}}
"""


def _convert(tmp: Path):
    unity_root = tmp / "unity"
    unity_root.mkdir(parents=True, exist_ok=True)
    prefab = unity_root / "Lamp.prefab"
    prefab.write_text("%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
                      + _object_yaml(1, 401, "Lamp", 0, children=(402, 404))
                      + _object_yaml(2, 402, "Shade", 401, children=(403,), active=0)
                      + _object_yaml(3, 403, "Bulb", 402)
                      + _object_yaml(4, 404, "Base", 401), encoding="utf-8")
    (unity_root / "Lamp.prefab.meta").write_text("fileFormatVersion: 2\nguid: aaaabbbbccccdddd0000111122227777\n",
                                                 encoding="utf-8")
    random.seed(7)
    processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
    assert processor.process_prefab(prefab)
    emitted = json.loads((tmp / "out" / "Prefabs" / "Lamp.prefab").read_text(encoding="utf-8"))
    record = processor._project_prefab_records["aaaabbbbccccdddd0000111122227777"]
    return {entity["Name"]: entity for entity in emitted["Entities"].values()}, record


def test_a_switched_off_object_and_what_is_below_it_are_written_inactive():
    with tempfile.TemporaryDirectory() as tmp:
        entities, _ = _convert(Path(tmp))
        for name in ("Shade", "Bulb"):
            assert entities[name]["IsRuntimeActive"] is False, name
            assert entities[name]["Components"]["EditorVisibilityComponent"]["VisibilityFlag"] is False
        for name in ("Lamp", "Base"):
            assert "IsRuntimeActive" not in entities[name], name


def test_the_entity_map_says_who_is_below_whom_and_who_is_switched_off():
    with tempfile.TemporaryDirectory() as tmp:
        _, record = _convert(Path(tmp))
        assert record["inactive"] == ["2"]
        assert record["parents"] == {"2": "1", "3": "2", "4": "1"}


# =============================================================================
# SWITCHED OFF OR ON BY A PLACEMENT
# =============================================================================

# The lamp's entity map: Lamp > (Shade [off] > Bulb), Base; the base has a
# collider on an entity of its own.
LAMP = {
    "root_entity":    "Entity_[1]",
    "entity_aliases": {"1": "Entity_[1]", "2": "Entity_[2]", "3": "Entity_[3]", "4": "Entity_[4]"},
    "parents":        {"2": "1", "3": "2", "4": "1"},
    "inactive":       ["2"],
    "extra_entities": {"4": ["Entity_[9]"]},
}


def _switched(patches) -> dict:
    return {patch["path"].split("/IsRuntimeActive")[0]: patch["value"]
            for patch in patches if patch["path"].endswith("/IsRuntimeActive")}


def test_a_placement_that_switches_nothing_gets_no_patch():
    assert state_patches(LAMP, {}, True) == ([], set())


def test_switching_the_root_off_switches_the_whole_placement_off():
    """The shade and the bulb are off in the prefab's own file already:
    only what changes is patched."""
    patches, found = state_patches(LAMP, {"1": False}, True)
    assert found == {"1"}
    assert _switched(patches) == {
        "/ContainerEntity": False, "/Entities/Entity_[1]": False, "/Entities/Entity_[4]": False,
        "/Entities/Entity_[9]": False}
    # Each entity is hidden in the Editor as well.
    hidden = [patch for patch in patches if patch["path"].endswith("/EditorVisibilityComponent/VisibilityFlag")]
    assert len(hidden) == 4 and all(patch["value"] is False for patch in hidden)


def test_switching_one_object_off_takes_what_is_below_it_and_nothing_else():
    assert _switched(state_patches(LAMP, {"4": False}, True)[0]) == {
        "/Entities/Entity_[4]": False, "/Entities/Entity_[9]": False}


def test_switching_an_object_on_brings_what_is_below_it():
    """The shade is off in the prefab; a placement switches it on."""
    assert _switched(state_patches(LAMP, {"2": True}, True)[0]) == {
        "/Entities/Entity_[2]": True, "/Entities/Entity_[3]": True}


def test_a_placement_below_a_switched_off_object_is_off_altogether():
    assert _switched(state_patches(LAMP, {}, False)[0]) == {
        "/ContainerEntity": False, "/Entities/Entity_[1]": False, "/Entities/Entity_[4]": False,
        "/Entities/Entity_[9]": False}


def test_what_such_a_placement_switches_on_stays_off_as_in_unity():
    """Switched on itself, and below something that is off: it does not
    show. Before, the override came after the rest and won."""
    assert _switched(state_patches(LAMP, {"2": True}, False)[0]) == {
        "/ContainerEntity": False, "/Entities/Entity_[1]": False, "/Entities/Entity_[4]": False,
        "/Entities/Entity_[9]": False}


def test_an_object_the_entity_map_does_not_hold_is_not_found_and_gets_no_patch():
    assert state_patches(LAMP, {"77": False}, True) == ([], set())


# =============================================================================
# THROUGH THE PREFABS NESTED IN IT
# =============================================================================

# A room: Room > Corner, and the lamp placed in the corner (placement 500).
ROOM = {
    "root_entity":    "Entity_[20]",
    "entity_aliases": {"10": "Entity_[20]", "11": "Entity_[21]"},
    "parents":        {"11": "10"},
    "inactive":       [],
    "extra_entities": {},
    "nested":         {"500": nested_record("500", "11", "Instance_[7]", LAMP, {})},
}
IN_THE_ROOM = "/Instances/Instance_[7]"

# A house: House > Floor, and the room placed on the floor (placement 900).
HOUSE = {
    "root_entity":    "Entity_[30]",
    "entity_aliases": {"30": "Entity_[30]", "31": "Entity_[31]"},
    "parents":        {"31": "30"},
    "inactive":       [],
    "extra_entities": {},
    "nested":         {"900": nested_record("900", "31", "Instance_[8]", ROOM, {})},
}
IN_THE_HOUSE = "/Instances/Instance_[8]"


def test_a_prefabs_states_hold_the_entities_of_the_prefab_nested_in_it():
    assert states(structure_of(ROOM)) == {
        "ContainerEntity": True, "Entities/Entity_[20]": True, "Entities/Entity_[21]": True,
        "Instances/Instance_[7]/ContainerEntity": True, "Instances/Instance_[7]/Entities/Entity_[1]": True,
        "Instances/Instance_[7]/Entities/Entity_[2]": False, "Instances/Instance_[7]/Entities/Entity_[3]": False,
        "Instances/Instance_[7]/Entities/Entity_[4]": True, "Instances/Instance_[7]/Entities/Entity_[9]": True}


def test_switching_an_object_off_takes_the_prefab_placed_below_it():
    """The corner is switched off: the lamp that stands in it goes too."""
    assert _switched(state_patches(ROOM, {"11": False}, True)[0]) == {
        "/Entities/Entity_[21]": False, f"{IN_THE_ROOM}/ContainerEntity": False,
        f"{IN_THE_ROOM}/Entities/Entity_[1]": False, f"{IN_THE_ROOM}/Entities/Entity_[4]": False,
        f"{IN_THE_ROOM}/Entities/Entity_[9]": False}


def test_a_placement_below_a_switched_off_object_takes_its_nested_prefabs_along():
    switched = _switched(state_patches(ROOM, {}, False)[0])
    assert switched[f"{IN_THE_ROOM}/Entities/Entity_[1]"] is False and len(switched) == 7


def test_an_object_of_a_nested_prefab_is_named_by_the_id_the_outer_prefab_has_for_it():
    """Unity makes that id from the placement's and the object's own. A
    scene that places the room switches the lamp's shade on by it."""
    shade_in_the_room = instance_object_id("500", "2")
    patches, found = state_patches(ROOM, {shade_in_the_room: True}, True)
    assert found == {shade_in_the_room}
    assert _switched(patches) == {f"{IN_THE_ROOM}/Entities/Entity_[2]": True,
                                  f"{IN_THE_ROOM}/Entities/Entity_[3]": True}


def test_a_switch_reaches_a_prefab_nested_two_deep():
    """The floor of the house is switched off: the lamp in the room on it
    goes too."""
    switched = _switched(state_patches(HOUSE, {"31": False}, True)[0])
    assert switched[f"{IN_THE_HOUSE}{IN_THE_ROOM}/Entities/Entity_[1]"] is False
    assert switched[f"{IN_THE_HOUSE}/Entities/Entity_[21]"] is False
    assert "/Entities/Entity_[30]" not in switched


def test_an_object_two_prefabs_deep_is_named_by_an_id_made_twice():
    shade_in_the_house = instance_object_id("900", instance_object_id("500", "2"))
    patches, found = state_patches(HOUSE, {shade_in_the_house: True}, True)
    assert found == {shade_in_the_house}
    assert _switched(patches) == {f"{IN_THE_HOUSE}{IN_THE_ROOM}/Entities/Entity_[2]": True,
                                  f"{IN_THE_HOUSE}{IN_THE_ROOM}/Entities/Entity_[3]": True}


def test_what_a_prefab_switches_in_the_one_it_nests_is_what_a_placement_of_it_starts_from():
    """A room that places the lamp with its shade switched on: a scene that
    places that room has nothing to patch, and one that switches the room's
    corner off takes the shade along."""
    room = dict(ROOM, nested={"500": nested_record("500", "11", "Instance_[7]", LAMP, {"2": True})})
    assert states(structure_of(room))["Instances/Instance_[7]/Entities/Entity_[2]"] is True
    assert state_patches(room, {}, True) == ([], set())
    assert _switched(state_patches(room, {"11": False}, True)[0])[f"{IN_THE_ROOM}/Entities/Entity_[3]"] is False


# =============================================================================
# IN A CONVERTED PREFAB THAT NESTS ANOTHER
# =============================================================================

LAMP_GUID = "aaaabbbbccccdddd0000111122227777"
ROOM_GUID = "aaaabbbbccccdddd0000111122228888"


def _convert_room(tmp: Path, corner_active: int):
    """Room > Corner, with the lamp placed in the corner."""
    unity_root = tmp / "unity"
    unity_root.mkdir(parents=True, exist_ok=True)
    header = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
    (unity_root / "Lamp.prefab").write_text(
        header + _object_yaml(1, 401, "Lamp", 0, children=(402, 404))
        + _object_yaml(2, 402, "Shade", 401, children=(403,), active=0)
        + _object_yaml(3, 403, "Bulb", 402) + _object_yaml(4, 404, "Base", 401), encoding="utf-8")
    (unity_root / "Lamp.prefab.meta").write_text(f"fileFormatVersion: 2\nguid: {LAMP_GUID}\n", encoding="utf-8")
    (unity_root / "Room.prefab").write_text(
        header + _object_yaml(10, 410, "Room", 0, children=(411,))
        + _object_yaml(11, 411, "Corner", 410, active=corner_active)
        + f"""--- !u!1001 &500
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 411}}
    m_Modifications:
    - target: {{fileID: 1, guid: {LAMP_GUID}, type: 3}}
      propertyPath: m_Name
      value: Lamp
      objectReference: {{fileID: 0}}
  m_SourcePrefab: {{fileID: 100100000, guid: {LAMP_GUID}, type: 3}}
""", encoding="utf-8")
    (unity_root / "Room.prefab.meta").write_text(f"fileFormatVersion: 2\nguid: {ROOM_GUID}\n", encoding="utf-8")
    random.seed(7)
    processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
    assert processor.process_prefab(unity_root / "Lamp.prefab")
    assert processor.process_prefab(unity_root / "Room.prefab")
    room = json.loads((tmp / "out" / "Prefabs" / "Room.prefab").read_text(encoding="utf-8"))
    return room, processor._project_prefab_records[ROOM_GUID]


def test_a_prefabs_entity_map_keeps_the_structure_of_the_prefab_placed_in_it():
    with tempfile.TemporaryDirectory() as tmp:
        room, record = _convert_room(Path(tmp), corner_active=1)
        placed = record["nested"]["500"]
        assert placed["alias"] in room["Instances"] and placed["parent"] == "11"
        assert placed["prefab"]["inactive"] == ["2"] and placed["prefab"]["parents"] == {"2": "1", "3": "2", "4": "1"}
        assert placed["ids"][instance_object_id("500", "2")] == "2"
        # Nothing is switched: the lamp's placement carries no state patch.
        assert _switched(room["Instances"][placed["alias"]]["Patches"]) == {}


def test_a_prefab_placed_below_a_switched_off_object_is_written_off_altogether():
    with tempfile.TemporaryDirectory() as tmp:
        room, record = _convert_room(Path(tmp), corner_active=0)
        lamp = record["nested"]["500"]["prefab"]["entity_aliases"]
        switched = _switched(room["Instances"][record["nested"]["500"]["alias"]]["Patches"])
        assert switched == {"/ContainerEntity": False, f"/Entities/{lamp['1']}": False,
                            f"/Entities/{lamp['4']}": False}


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
