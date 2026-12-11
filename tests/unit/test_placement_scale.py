"""Unit tests for a placement's scale carried into the placed prefab
(production_port I.2, found on the Layer0 scenes of the Del Lago Layover
project: 2953 placements of the lobby mirror their prefab, 1822 stretch it
by axis).

The proof is one of equivalence. A prefab whose root has the scale S,
converted as it is, and the same prefab with a root scale of one, converted
and then patched by a placement that sets S, must hold the same entities:
the same places, rotations and scales below the root, and the same
collider components on the same entities (the container's included: it
hosts the colliders of the objects a stretch or a mirror reaches).
"""

import copy
import json
import random
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from integrated_asset_processor import IntegratedAssetProcessor
from platforms.unity.types import GameObject, Transform
from targets.o3de.placement_scale import entity_of_transform, placement_scale_patches
from integrated_asset_processor import CoverageTracker
from targets.o3de.prefab_writer import instance_scale_patches, removed_component_patches

HALF = 0.5 ** 0.5
GUID = "aaaabbbbccccdddd0000111122223333"


# =============================================================================
# A PREFAB: a stand with a box and a sphere of its own, a board turned a
# quarter with two boxes, and a pole with an upright capsule below the board
# =============================================================================

def _prefab(root_scale) -> str:
    return f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &100
GameObject:
  m_Component:
  - component: {{fileID: 400}}
  - component: {{fileID: 6500}}
  - component: {{fileID: 13500}}
  m_Name: Stand
--- !u!4 &400
Transform:
  m_GameObject: {{fileID: 100}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: {root_scale[0]}, y: {root_scale[1]}, z: {root_scale[2]}}}
  m_Children:
  - {{fileID: 401}}
  m_Father: {{fileID: 0}}
--- !u!65 &6500
BoxCollider:
  m_GameObject: {{fileID: 100}}
  m_IsTrigger: 0
  m_Enabled: 1
  m_Size: {{x: 1, y: 2, z: 3}}
  m_Center: {{x: 0.5, y: 0, z: 0}}
--- !u!135 &13500
SphereCollider:
  m_GameObject: {{fileID: 100}}
  m_IsTrigger: 0
  m_Enabled: 1
  m_Radius: 0.5
  m_Center: {{x: 0, y: 1, z: 0}}
--- !u!1 &101
GameObject:
  m_Component:
  - component: {{fileID: 401}}
  - component: {{fileID: 6501}}
  - component: {{fileID: 6502}}
  m_Name: Board
--- !u!4 &401
Transform:
  m_GameObject: {{fileID: 101}}
  m_LocalRotation: {{x: 0, y: {HALF}, z: 0, w: {HALF}}}
  m_LocalPosition: {{x: 1, y: 0.5, z: 2}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children:
  - {{fileID: 402}}
  m_Father: {{fileID: 400}}
--- !u!65 &6501
BoxCollider:
  m_GameObject: {{fileID: 101}}
  m_IsTrigger: 0
  m_Enabled: 1
  m_Size: {{x: 2, y: 0.1, z: 0.5}}
  m_Center: {{x: 0.25, y: 0, z: 0}}
--- !u!65 &6502
BoxCollider:
  m_GameObject: {{fileID: 101}}
  m_IsTrigger: 0
  m_Enabled: 1
  m_Size: {{x: 0.2, y: 0.2, z: 0.2}}
  m_Center: {{x: 0, y: 0.3, z: 0}}
--- !u!1 &102
GameObject:
  m_Component:
  - component: {{fileID: 402}}
  - component: {{fileID: 13600}}
  m_Name: Pole
--- !u!4 &402
Transform:
  m_GameObject: {{fileID: 102}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0.5, y: 0, z: 0.25}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children: []
  m_Father: {{fileID: 401}}
--- !u!136 &13600
CapsuleCollider:
  m_GameObject: {{fileID: 102}}
  m_IsTrigger: 0
  m_Enabled: 1
  m_Radius: 0.1
  m_Height: 2
  m_Direction: 1
  m_Center: {{x: 0, y: 1, z: 0}}
"""


def _convert(root_scale, text: str = ""):
    """The prefab converted with this root scale (or from this text): its
    file, and its entity map."""
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        unity_root = tmp / "unity"
        unity_root.mkdir()
        prefab = unity_root / "Stand.prefab"
        prefab.write_text(text or _prefab(root_scale), encoding="utf-8")
        (unity_root / "Stand.prefab.meta").write_text(f"fileFormatVersion: 2\nguid: {GUID}\n", encoding="utf-8")
        random.seed(7)
        processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
        assert processor.process_prefab(prefab)
        written = json.loads((tmp / "out" / "Prefabs" / "Stand.prefab").read_text(encoding="utf-8"))
        return written, processor.to_outputs()["prefabs"][GUID]


def _placed(scale, sidecar) -> list:
    """The patches of a placement that sets this scale on the prefab's root."""
    go = GameObject(file_id="7000", name="Stand", transform=Transform(), is_prefab_instance=True)
    go.prefab_modifications = [{"target": {"fileID": 400}, "propertyPath": f"m_LocalScale.{axis}", "value": value}
                               for axis, value in zip("xyz", scale)]
    return instance_scale_patches(go, sidecar, 5, lambda line: None)


def _apply(prefab: dict, patches: list) -> dict:
    """A prefab with JSON patches applied (add and remove, as O3DE applies them)."""
    patched = copy.deepcopy(prefab)
    for patch in patches:
        *parents, last = patch["path"].lstrip("/").split("/")
        at = patched
        for key in parents:
            at = at[int(key)] if isinstance(at, list) else at[key]
        if patch["op"] == "remove":
            del at[last]
        elif isinstance(at, list):
            at[int(last)] = patch["value"]
        else:
            at[last] = patch["value"]
    return patched


def _strip_ids(value):
    if isinstance(value, dict):
        return {key: _strip_ids(inner) for key, inner in value.items() if key != "Id"}
    if isinstance(value, list):
        return [_strip_ids(inner) for inner in value]
    return round(value, 6) + 0.0 if isinstance(value, float) else value


KEPT = ("EditorNonUniformScaleComponent", "EditorStaticRigidBodyComponent", "EditorColliderComponent",
        "EditorMeshColliderComponent")


def _kept(components: dict, *more: str) -> dict:
    """An entity's scale, rigid body and collider components, by key (and
    the components named in ``more``)."""
    return {key: component for key, component in components.items()
            if component.get("$type", key) in KEPT + more}


def _shape(prefab: dict) -> dict:
    """What a converted prefab holds, by entity name, without ids: each
    entity's parent by name, its transform data, and its scale, rigid body
    and collider components; and the container's components of those kinds."""
    names = {alias: entity["Name"] for alias, entity in prefab["Entities"].items()}
    names["ContainerEntity"] = "ContainerEntity"
    shape = {"(container)": _strip_ids(_kept(prefab["ContainerEntity"]["Components"], "EditorOnlyEntityComponent"))}
    for entity in prefab["Entities"].values():
        components = entity["Components"]
        transform = components["TransformComponent"]
        data = dict(transform.get("Transform Data") or {})
        data.setdefault("Translate", [0.0, 0.0, 0.0])
        if all(abs(angle) < 1e-9 for angle in data.get("Rotate", [0.0])):
            data.pop("Rotate", None)
        if abs(data.get("UniformScale", 1.0) - 1.0) < 1e-9:
            data.pop("UniformScale", None)
        shape[entity["Name"]] = _strip_ids({
            "parent": names.get(transform.get("Parent Entity"), transform.get("Parent Entity")),
            "transform": data,
            "components": _kept(components),
        })
    return shape


def _assert_same_as_written_for(scale):
    base, sidecar = _convert((1, 1, 1))
    direct, _ = _convert(scale)
    patched = _apply(base, _placed(scale, sidecar))
    wanted, got = _shape(direct), _shape(patched)
    assert sorted(wanted) == sorted(got), (sorted(wanted), sorted(got))
    for name in wanted:
        assert got[name] == wanted[name], f"{name} under {scale}:\n  placed  {got[name]}\n  written {wanted[name]}"


# =============================================================================
# THE EQUIVALENCE
# =============================================================================

def test_a_placement_stretched_by_axis_equals_the_prefab_written_that_way():
    _assert_same_as_written_for((2, 1, 1))
    _assert_same_as_written_for((1, 3, 0.5))


def test_a_mirrored_placement_equals_the_prefab_written_that_way():
    _assert_same_as_written_for((-1, 1, 1))
    _assert_same_as_written_for((1, 1, -1))


def test_a_mirrored_and_scaled_placement_equals_the_prefab_written_that_way():
    """The lobby's commonest: (-1.3, 1.3, 1.3)."""
    _assert_same_as_written_for((-1.3, 1.3, 1.3))
    _assert_same_as_written_for((1.3, 1.3, -1.3))


def test_one_scale_for_all_axes_patches_only_the_root():
    base, sidecar = _convert((1, 1, 1))
    patches = _placed((1.3, 1.3, 1.3), sidecar)
    assert [patch["path"].split("/")[-1] for patch in patches] == ["UniformScale"]
    _assert_same_as_written_for((1.3, 1.3, 1.3))


# =============================================================================
# WHAT THE PATCHES ARE
# =============================================================================

def test_a_mirror_moves_the_colliders_to_the_container():
    """PhysX makes no primitive collider on a mirrored entity, and the
    mirror reaches every object of the prefab: each collider goes to the
    container, its centre on the other side. No entity is made."""
    base, sidecar = _convert((1, 1, 1))
    root = sidecar["root_entity"]
    patches = _placed((-1, 1, 1), sidecar)
    removed = [patch["path"] for patch in patches if patch["op"] == "remove"]
    assert f"/Entities/{root}/Components/EditorColliderComponent_[6500]" in removed
    assert f"/Entities/{root}/Components/EditorColliderComponent_[13500]" in removed
    assert f"/Entities/{root}/Components/EditorStaticRigidBodyComponent" in removed, "its last collider went"
    added = {patch["path"]: patch["value"] for patch in patches if patch["op"] == "add"}
    box = added["/ContainerEntity/Components/EditorColliderComponent_[6500]"]
    assert box["ColliderConfiguration"]["Position"] == [-0.5, 0.0, 0.0]
    assert box["ShapeConfiguration"]["Box"]["Configuration"] == [1.0, 3.0, 2.0]
    assert "/ContainerEntity/Components/EditorStaticRigidBodyComponent" in added
    assert added["/ContainerEntity/Components/EditorOnlyEntityComponent/IsEditorOnly"] is False, \
        "kept in the game with its colliders"
    assert not any(isinstance(value, dict) and "Name" in value for value in added.values()), "no entity is added"


def test_a_mirrored_placement_that_removes_a_collider_takes_it_away_once():
    """The removal takes the box from where the prefab holds it; the mirror
    does not move it to the container first, so nothing is removed twice."""
    base, sidecar = _convert((1, 1, 1))
    root = sidecar["root_entity"]
    go = GameObject(file_id="7000", name="Stand", transform=Transform(), is_prefab_instance=True)
    go.prefab_modifications = [{"target": {"fileID": 400}, "propertyPath": "m_LocalScale.x", "value": -1}]
    go.prefab_removed_components = [{"fileID": 6500, "guid": GUID, "type": 3}]
    patches = instance_scale_patches(go, sidecar, 5, lambda line: None) + \
        removed_component_patches(go, sidecar, CoverageTracker())
    removed = [patch["path"] for patch in patches if patch["op"] == "remove"]
    assert len(removed) == len(set(removed)), removed
    assert f"/Entities/{root}/Components/EditorColliderComponent_[6500]" in removed
    patched = _apply(base, patches)
    container = patched["ContainerEntity"]["Components"]
    assert "EditorColliderComponent_[6500]" not in container, "the removed box does not reach the container"
    assert "EditorColliderComponent_[13500]" in container, "the sphere moves as before"
    assert "EditorColliderComponent_[6500]" not in patched["Entities"][root]["Components"]


def test_what_hangs_below_the_root_gets_its_place_and_scale():
    base, sidecar = _convert((1, 1, 1))
    board = sidecar["entity_aliases"]["101"]
    patches = {patch["path"]: patch for patch in _placed((2, 1, 1), sidecar)}
    data = f"/Entities/{board}/Components/TransformComponent/Transform Data"
    assert patches[f"{data}/Translate"]["value"] == [2.0, 2.0, 0.5]              # Unity (2, 0.5, 2) -> O3DE (x, z, y)
    # Turned a quarter about Unity's Y, the board's own Z lies along the root's X.
    scale = patches[f"/Entities/{board}/Components/EditorNonUniformScaleComponent"]["value"]["NonUniformScale"]
    assert [round(value, 6) for value in scale] == [1.0, 2.0, 1.0]               # Unity (1, 1, 2) -> O3DE (x, z, y)


def test_an_older_entity_map_carries_nothing_and_says_so():
    warnings = []
    older = {"root_entity": "Entity_[1]", "entity_aliases": {"100": "Entity_[1]", "101": "Entity_[2]"},
             "root_scale": [1.0, 1.0, 1.0]}
    assert placement_scale_patches([2.0, 1.0, 1.0], older, lambda: 1, warnings.append) == []
    go = GameObject(file_id="7000", name="Stand", transform=Transform(), is_prefab_instance=True)
    go.prefab_modifications = [{"target": {"fileID": 400}, "propertyPath": "m_LocalScale.x", "value": 2}]
    instance_scale_patches(go, older, 5, warnings.append)
    assert any("objects below the root keep their size and place" in line for line in warnings)


# =============================================================================
# WHAT A PLACEMENT SETS ON A TRANSFORM INSIDE ITS PREFAB
# The lobby sizes the trigger box of every fixed camera to its room, turns
# desk lamps and pulls drawers open, all by overrides on objects inside.
# =============================================================================

# Unity stores these seven for the root of every placement; they tell the
# root's overrides from the ones on objects inside.
ROOT_SEVEN = [("m_LocalPosition.x", 0), ("m_LocalPosition.y", 0), ("m_LocalPosition.z", 0),
              ("m_LocalRotation.x", 0), ("m_LocalRotation.y", 0), ("m_LocalRotation.z", 0), ("m_LocalRotation.w", 1)]


def _placement(root_transform, overrides, sidecar, nested_sidecar=None, warn=lambda line: None) -> list:
    """The patches of a placement that sets these ``(transform id, path,
    value)`` overrides."""
    go = GameObject(file_id="7000", name="Placed", transform=Transform(), is_prefab_instance=True)
    go.prefab_modifications = [{"target": {"fileID": root_transform}, "propertyPath": path, "value": value}
                               for path, value in ROOT_SEVEN]
    go.prefab_modifications += [{"target": {"fileID": target}, "propertyPath": path, "value": value}
                                for target, path, value in overrides]
    return instance_scale_patches(go, sidecar, 5, warn, nested_sidecar)


def _with_transform(text: str, transform_id: int, line: str, new_line: str) -> str:
    """The prefab's text with one line of one transform replaced."""
    before, mark, after = text.partition(f"--- !u!4 &{transform_id}\n")
    assert mark and line in after, (transform_id, line)
    return before + mark + after.replace(line, new_line, 1)


def _assert_same_as_written(text: str, overrides) -> None:
    base, sidecar = _convert((1, 1, 1))
    direct, _ = _convert((1, 1, 1), text=text)
    wanted, got = _shape(direct), _shape(_apply(base, _placement(400, overrides, sidecar)))
    assert sorted(wanted) == sorted(got), (sorted(wanted), sorted(got))
    for name in wanted:
        assert got[name] == wanted[name], f"{name}:\n  placed  {got[name]}\n  written {wanted[name]}"


def test_a_scale_by_axis_set_on_an_object_inside_equals_the_prefab_written_that_way():
    """The board is stretched: its boxes are written for that, and the pole
    below it gets its place and its size."""
    text = _with_transform(_prefab((1, 1, 1)), 401, "m_LocalScale: {x: 1, y: 1, z: 1}",
                           "m_LocalScale: {x: 2, y: 1, z: 3}")
    _assert_same_as_written(text, [(401, "m_LocalScale.x", 2), (401, "m_LocalScale.z", 3)])


def test_a_place_and_a_rotation_set_on_objects_inside_equal_the_prefab_written_that_way():
    text = _with_transform(_prefab((1, 1, 1)), 401, "m_LocalPosition: {x: 1, y: 0.5, z: 2}",
                           "m_LocalPosition: {x: 3, y: 0.5, z: 2}")
    text = _with_transform(text, 402, "m_LocalRotation: {x: 0, y: 0, z: 0, w: 1}",
                           f"m_LocalRotation: {{x: {HALF}, y: 0, z: 0, w: {HALF}}}")
    _assert_same_as_written(text, [(401, "m_LocalPosition.x", 3), (402, "m_LocalRotation.x", HALF),
                                   (402, "m_LocalRotation.w", HALF)])


def test_one_axis_of_a_rotation_is_set_into_the_objects_own():
    """Unity stores only the numbers a placement changes. The pole's own
    rotation is (0, 0, 0, 1); a placement that sets x and w has the rest
    from there. Before, a rotation that came in parts was not written."""
    base, sidecar = _convert((1, 1, 1))
    pole = sidecar["entity_aliases"]["102"]
    patches = _placement(400, [(402, "m_LocalRotation.x", HALF), (402, "m_LocalRotation.w", HALF)], sidecar)
    assert [patch["path"] for patch in patches] == [
        f"/Entities/{pole}/Components/TransformComponent/Transform Data/Rotate"]


def test_a_transform_the_prefab_does_not_hold_is_reported():
    base, sidecar = _convert((1, 1, 1))
    warnings = []
    assert _placement(400, [(999, "m_LocalPosition.x", 3)], sidecar, warn=warnings.append) == []
    assert any("fileID=999" in line for line in warnings)


# =============================================================================
# THROUGH A PREFAB NESTED IN THE PLACED ONE
# A shelf that holds the stand: Shelf > the stand, placed at (1, 0, 2).
# =============================================================================

SHELF_GUID = "aaaabbbbccccdddd0000111122224444"


def _shelf() -> str:
    overrides = "".join(f"""
    - target: {{fileID: 400, guid: {GUID}, type: 3}}
      propertyPath: {path}
      value: {value}
      objectReference: {{fileID: 0}}""" for path, value in
                        [("m_LocalPosition.x", 1), ("m_LocalPosition.y", 0), ("m_LocalPosition.z", 2)] + ROOT_SEVEN[3:])
    return f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &200
GameObject:
  m_Component:
  - component: {{fileID: 500}}
  m_Name: Shelf
--- !u!4 &500
Transform:
  m_GameObject: {{fileID: 200}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children: []
  m_Father: {{fileID: 0}}
--- !u!1001 &900
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 500}}
    m_Modifications:{overrides}
    - target: {{fileID: 100, guid: {GUID}, type: 3}}
      propertyPath: m_Name
      value: Stand
      objectReference: {{fileID: 0}}
  m_SourcePrefab: {{fileID: 100100000, guid: {GUID}, type: 3}}
"""


def _convert_shelf():
    """The stand and the shelf that nests it, converted: the shelf's entity
    map, the stand's, and how a nested prefab's map is found."""
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        unity_root = tmp / "unity"
        unity_root.mkdir()
        for name, guid, text in (("Stand", GUID, _prefab((1, 1, 1))), ("Shelf", SHELF_GUID, _shelf())):
            (unity_root / f"{name}.prefab").write_text(text, encoding="utf-8")
            (unity_root / f"{name}.prefab.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
        random.seed(7)
        processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
        assert processor.process_prefab(unity_root / "Stand.prefab")
        assert processor.process_prefab(unity_root / "Shelf.prefab")
        maps = processor.to_outputs()["prefabs"]
        return maps[SHELF_GUID], maps[GUID], maps.get


def _inside(patches: list, inside: str) -> list:
    """The patches of a nested placement that reach into its prefab: its
    entities, and the colliders and rigid body its container hosts (its
    container's own place is the nesting prefab's to patch)."""
    return [patch for patch in patches if patch["path"].startswith(f"{inside}/Entities/")
            or patch["path"].startswith(f"{inside}/ContainerEntity/Components/Editor")]


def _without_ids(patches: list, prefix: str = "") -> list:
    return [_strip_ids({"op": patch["op"], "path": patch["path"][len(prefix):], "value": patch.get("value")})
            for patch in patches]


def test_a_prefabs_entity_map_says_how_to_reach_the_placement_nested_in_it():
    shelf, stand, _ = _convert_shelf()
    nested = shelf["nested"]["900"]
    assert nested["source_guid"] == GUID and nested["root_scale"] == {}
    # The id the shelf has for the stand's root transform: Unity makes it
    # from the placement's id and the transform's own.
    assert nested["root_transform"] == str(900 ^ 400)


def test_a_stretched_placement_moves_and_stretches_the_prefab_nested_in_it():
    """The nested stand gets its place under the stretch, and is patched
    inside exactly as a placement of the stand with that scale would be."""
    shelf, stand, maps = _convert_shelf()
    patches = _placement(500, [(500, "m_LocalScale.x", 2)], shelf, maps)
    inside = f"/Instances/{shelf['nested']['900']['alias']}"
    container = f"{inside}/ContainerEntity/Components/TransformComponent/Transform Data"
    by_path = {patch["path"]: patch.get("value") for patch in patches}
    # Unity (1, 0, 2) stretched to (2, 0, 2); O3DE has it as (x, z, y).
    assert [by_path[f"{container}/Translate/{index}"] for index in range(3)] == [2.0, 2.0, 0.0]
    assert _without_ids(_inside(patches, inside), inside) == _without_ids(_placed((2, 1, 1), stand))


def test_a_mirrored_placement_mirrors_the_prefab_nested_in_it():
    shelf, stand, maps = _convert_shelf()
    patches = _placement(500, [(500, "m_LocalScale.x", -1)], shelf, maps)
    inside = f"/Instances/{shelf['nested']['900']['alias']}"
    assert _without_ids(_inside(patches, inside), inside) == _without_ids(_placed((-1, 1, 1), stand))


def test_a_placement_that_moves_the_root_of_a_nested_prefab_patches_its_container():
    """A drawer pulled open, a portal's far end set: the scene names the
    nested prefab's root by the id the outer prefab has for its transform."""
    shelf, stand, maps = _convert_shelf()
    patches = _placement(500, [(900 ^ 400, "m_LocalPosition.x", 4)], shelf, maps)
    container = (f"/Instances/{shelf['nested']['900']['alias']}/ContainerEntity/Components/TransformComponent/"
                 f"Transform Data")
    assert patches == [{"op": "replace", "path": f"{container}/Translate/{index}", "value": value}
                       for index, value in enumerate([4.0, 2.0, 0.0])]


def test_a_placement_that_scales_the_root_of_a_nested_prefab_patches_it_inside():
    shelf, stand, maps = _convert_shelf()
    patches = _placement(500, [(900 ^ 400, "m_LocalScale.x", 2)], shelf, maps)
    inside = f"/Instances/{shelf['nested']['900']['alias']}"
    assert _without_ids(patches, inside) == _without_ids(_placed((2, 1, 1), stand))


def test_a_placement_that_moves_an_object_inside_a_nested_prefab_patches_it_there():
    """An elevator's door slid open, where the doors are a prefab nested in
    the elevator: the scene names the door's transform by the id the outer
    prefab has for it. It is patched as a placement of the nested prefab
    with that override would be, one level down."""
    shelf, stand, maps = _convert_shelf()
    patches = _placement(500, [(900 ^ 401, "m_LocalPosition.x", 3)], shelf, maps)
    inside = f"/Instances/{shelf['nested']['900']['alias']}"
    assert patches and all(patch["path"].startswith(f"{inside}/Entities/") for patch in patches)
    assert _without_ids(patches, inside) == _without_ids(_placement(400, [(401, "m_LocalPosition.x", 3)], stand))


def test_a_transform_inside_a_nested_prefab_has_its_entity_by_path():
    """What a scene hangs below an object of a nested prefab names its
    parent through the placement and the nested one."""
    shelf, stand, maps = _convert_shelf()
    assert entity_of_transform(shelf, str(900 ^ 401), maps) == (
        f"{shelf['nested']['900']['alias']}/{stand['entity_aliases']['101']}")
    assert entity_of_transform(shelf, "500", maps) == shelf["entity_aliases"]["200"]
    assert entity_of_transform(shelf, "12345", maps) == ""


def test_a_nested_prefab_whose_entity_map_is_not_known_is_reported():
    shelf, stand, _ = _convert_shelf()
    warnings = []
    _placement(500, [(500, "m_LocalScale.x", 2)], shelf, lambda guid: None, warnings.append)
    assert any("Stand" in line and "keep their size and place" in line for line in warnings)


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
