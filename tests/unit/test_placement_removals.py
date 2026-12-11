"""Unit tests for what a placement takes away from its prefab, and for a
component that is switched off (production_port I.2, found on the Layer0
scenes of the Del Lago Layover project).

The lobby scene alone removes 783 colliders and 8 renderers from the prefabs
it places, and switches 144 more colliders off. Before, the converter
counted such overrides and wrote the prefab whole: every wall a designer
had made walkable was solid again.

  - A component switched off (``m_Enabled: 0``) shows and does nothing in
    Unity. O3DE has no such switch on a mesh or a collider, so it is not
    written - in a prefab, and through a placement's override.
  - A component a placement removes is taken out of the placed prefab by
    patches at the end of the placement's patches.
  - A rigid body's values a placement sets are patched.
  - An override with nothing to be carried into is named with its reason.
"""

import json
import random
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from integrated_asset_processor import CoverageTracker, IntegratedAssetProcessor
from platforms.unity.asset_database import AssetDatabase
from platforms.unity.builtin_meshes import BUILTIN_MESH_GUID
from platforms.unity.types import GameObject, Transform
from targets.o3de.prefab_writer import (
    not_carried_reason, removed_component_patches, rigidbody_override_patches,
)


# =============================================================================
# A COMPONENT SWITCHED OFF IN THE PREFAB ITSELF
# =============================================================================

def _prefab(components: str, documents: str) -> str:
    return f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &100
GameObject:
  m_Component:
  - component: {{fileID: 400}}{components}
  m_Name: Ramp
--- !u!4 &400
Transform:
  m_GameObject: {{fileID: 100}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children: []
  m_Father: {{fileID: 0}}
{documents}"""


def _box(file_id: int, enabled: int, size: int) -> str:
    return f"""--- !u!65 &{file_id}
BoxCollider:
  m_GameObject: {{fileID: 100}}
  m_IsTrigger: 0
  m_Enabled: {enabled}
  m_Size: {{x: {size}, y: {size}, z: {size}}}
  m_Center: {{x: 0, y: 0, z: 0}}
"""


def _cube(enabled: int) -> str:
    return f"""--- !u!33 &3300
MeshFilter:
  m_GameObject: {{fileID: 100}}
  m_Mesh: {{fileID: 10202, guid: {BUILTIN_MESH_GUID}, type: 0}}
--- !u!23 &2300
MeshRenderer:
  m_GameObject: {{fileID: 100}}
  m_Enabled: {enabled}
  m_Materials:
  - {{fileID: 2100000, guid: 9e14b91c124f40844babf8171a66d570, type: 2}}
"""


def _component_list(*file_ids) -> str:
    return "".join(f"\n  - component: {{fileID: {file_id}}}" for file_id in file_ids)


def _convert(tmp: Path, text: str):
    unity_root = tmp / "unity"
    unity_root.mkdir(parents=True, exist_ok=True)
    prefab = unity_root / "Ramp.prefab"
    prefab.write_text(text, encoding="utf-8")
    (unity_root / "Ramp.prefab.meta").write_text("fileFormatVersion: 2\nguid: aaaabbbbccccdddd0000111122229999\n",
                                                 encoding="utf-8")
    random.seed(7)
    processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
    assert processor.process_prefab(prefab)
    emitted = json.loads((tmp / "out" / "Prefabs" / "Ramp.prefab").read_text(encoding="utf-8"))
    entities = {entity["Name"]: entity["Components"] for entity in emitted["Entities"].values()}
    record = processor.to_outputs()["prefabs"]["aaaabbbbccccdddd0000111122229999"]
    return entities, record


def test_a_collider_switched_off_is_not_written_and_keeps_its_place():
    """The first of two boxes is off: only the second is written, under its
    own key, and it keeps its place among the object's colliders."""
    with tempfile.TemporaryDirectory() as tmp:
        entities, record = _convert(Path(tmp), _prefab(_component_list(6501, 6502), _box(6501, 0, 1) + _box(6502, 1, 2)))
        assert set(entities) == {"Ramp"}
        assert "EditorColliderComponent_[6501]" not in entities["Ramp"]
        box = entities["Ramp"]["EditorColliderComponent_[6502]"]
        assert box["ShapeConfiguration"]["Box"]["Configuration"] == [2.0, 2.0, 2.0]
        assert "EditorStaticRigidBodyComponent" in entities["Ramp"]
        assert list(record["collider_owners"]) == ["6502"], "a collider that is off has no place to be removed from"


def test_an_object_whose_only_collider_is_off_gets_no_rigid_body():
    with tempfile.TemporaryDirectory() as tmp:
        entities, record = _convert(Path(tmp), _prefab(_component_list(6501), _box(6501, 0, 1)))
        assert "EditorStaticRigidBodyComponent" not in entities["Ramp"] and record["static_body_entities"] == []


def test_a_renderer_switched_off_shows_no_model():
    """The ramps of the Office pack's stairs: a cube that only collides."""
    with tempfile.TemporaryDirectory() as tmp:
        text = _prefab(_component_list(3300, 2300, 6501), _cube(0) + _box(6501, 1, 1))
        entities, record = _convert(Path(tmp), text)
        assert "AZ::Render::EditorMeshComponent" not in entities["Ramp"]
        assert "EditorColliderComponent_[6501]" in entities["Ramp"], "its collider stays"
        assert record["mesh_components"] == {}


def test_the_entity_map_says_where_each_collider_and_model_was_written():
    with tempfile.TemporaryDirectory() as tmp:
        text = _prefab(_component_list(3300, 2300, 6501, 6502), _cube(1) + _box(6501, 1, 1) + _box(6502, 1, 2))
        entities, record = _convert(Path(tmp), text)
        own = record["entity_aliases"]["100"]
        assert record["collider_owners"]["6501"] == {
            "entity": own, "components": ["EditorColliderComponent_[6501]"], "static_body": True, "object": "100"}
        assert record["collider_owners"]["6502"] == {
            "entity": own, "components": ["EditorColliderComponent_[6502]"], "static_body": True, "object": "100"}
        assert record["static_body_entities"] == [own]
        assert record["mesh_components"]["100"][0] == "AZ::Render::EditorMeshComponent"


# =============================================================================
# WHAT A PLACEMENT TAKES AWAY
# =============================================================================

# The entity map of a wall: a model with a material, two boxes on its
# entity, a third that its stretched lamp hands to the container, a script,
# and the lamp's rigid body.
SIDECAR = {
    "root_entity": "Entity_[1]",
    "entity_aliases": {"100": "Entity_[1]", "101": "Entity_[2]"},
    "collider_owners": {
        "6501": {"entity": "Entity_[1]", "components": ["EditorColliderComponent_[6501]"], "static_body": True,
                 "object": "100"},
        "6502": {"entity": "Entity_[1]", "components": ["EditorColliderComponent_[6502]"], "static_body": True,
                 "object": "100"},
        "6503": {"entity": "ContainerEntity", "components": ["EditorColliderComponent_[6503]"], "static_body": True,
                 "object": "101"},
    },
    "static_body_entities": ["ContainerEntity", "Entity_[1]"],
    "mesh_components": {"100": ["AZ::Render::EditorMeshComponent", "EditorMaterialComponent"]},
    "renderer_owners": {"2300": "100"},
    "mesh_owners": {"3300": "100"},
    "light_owners": {},
    "rigidbody_owners": {"5400": "101"},
}

# The same wall converted before colliders were components: its second box
# had an entity of its own.
OLDER = dict(SIDECAR, collider_owners={
    "6501": {"entity": "Entity_[1]", "own": False, "object": "100",
             "components": ["EditorBoxShapeComponent", "EditorShapeColliderComponent"]},
    "6502": {"entity": "Entity_[9]", "own": True, "object": "100",
             "components": ["EditorBoxShapeComponent", "EditorShapeColliderComponent"]},
}, static_body_objects=["100"])
del OLDER["static_body_entities"]


def _placement(removed=(), overrides=()) -> GameObject:
    go = GameObject(file_id="7000", name="Wall", transform=Transform(), is_prefab_instance=True)
    go.prefab_removed_components = [{"fileID": int(file_id), "guid": "ab", "type": 3} for file_id in removed]
    go.prefab_modifications = [{"target": {"fileID": int(target)}, "propertyPath": path, "value": value}
                               for target, path, value in overrides]
    return go


def _paths(patches):
    return [(patch["op"], patch["path"]) for patch in patches]


def test_a_removed_collider_leaves_its_entity():
    coverage = CoverageTracker()
    patches = removed_component_patches(_placement(removed=["6501"]), SIDECAR, coverage)
    assert _paths(patches) == [("remove", "/Entities/Entity_[1]/Components/EditorColliderComponent_[6501]")]
    assert (coverage.removed_components, coverage.removed_components_carried) == (1, 1)


def test_a_collider_on_the_container_leaves_it_with_its_static_body():
    patches = removed_component_patches(_placement(removed=["6503"]), SIDECAR, CoverageTracker())
    assert _paths(patches) == [("remove", "/ContainerEntity/Components/EditorColliderComponent_[6503]"),
                               ("remove", "/ContainerEntity/Components/EditorStaticRigidBodyComponent")]


def test_the_last_collider_takes_the_static_rigid_body_with_it():
    patches = removed_component_patches(_placement(removed=["6501", "6502"]), SIDECAR, CoverageTracker())
    assert _paths(patches)[-1] == ("remove", "/Entities/Entity_[1]/Components/EditorStaticRigidBodyComponent")
    assert len(patches) == 3


def test_a_collider_switched_off_by_the_placement_goes_like_a_removed_one():
    coverage = CoverageTracker()
    patches = removed_component_patches(_placement(overrides=[("6502", "m_Enabled", 0)]), SIDECAR, coverage)
    assert _paths(patches) == [("remove", "/Entities/Entity_[1]/Components/EditorColliderComponent_[6502]")]
    assert coverage.prefab_overrides["m_Enabled"]["handled"] == 1


def test_an_older_runs_collider_entity_goes_whole_and_its_object_loses_its_body_last():
    patches = removed_component_patches(_placement(removed=["6502"]), OLDER, CoverageTracker())
    assert _paths(patches) == [("remove", "/Entities/Entity_[9]")]
    patches = removed_component_patches(_placement(removed=["6501", "6502"]), OLDER, CoverageTracker())
    assert _paths(patches)[-1] == ("remove", "/Entities/Entity_[1]/Components/EditorStaticRigidBodyComponent")
    assert len(patches) == 4


def test_a_removed_renderer_and_its_filter_take_the_model_and_its_materials_once():
    patches = removed_component_patches(_placement(removed=["2300", "3300"]), SIDECAR, CoverageTracker())
    assert _paths(patches) == [("remove", "/Entities/Entity_[1]/Components/AZ::Render::EditorMeshComponent"),
                               ("remove", "/Entities/Entity_[1]/Components/EditorMaterialComponent")]


def test_a_removed_script_was_never_written_and_counts_as_carried():
    coverage = CoverageTracker()
    assert removed_component_patches(_placement(removed=["11400"]), SIDECAR, coverage) == []
    assert (coverage.removed_components, coverage.removed_components_carried) == (1, 1)


def test_without_this_versions_entity_map_nothing_is_called_carried():
    coverage = CoverageTracker()
    assert removed_component_patches(_placement(removed=["6501"]), {"root_entity": "Entity_[1]"}, coverage) == []
    assert (coverage.removed_components, coverage.removed_components_carried) == (1, 0)


def test_switching_on_what_the_prefab_has_off_is_not_carried():
    coverage = CoverageTracker()
    assert removed_component_patches(_placement(overrides=[("6501", "m_Enabled", 1)]), SIDECAR, coverage) == []
    assert coverage.prefab_overrides["m_Enabled"]["handled"] == 0
    assert "m_Enabled" in coverage.to_dict()["unhandled_override_paths"]


# =============================================================================
# A RIGID BODY'S VALUES
# =============================================================================

def test_a_rigid_bodys_overridden_values_are_patched():
    coverage = CoverageTracker()
    overrides = [{"target": {"fileID": 5400}, "propertyPath": path, "value": value}
                 for path, value in (("m_Mass", 12.5), ("m_UseGravity", 0), ("m_IsKinematic", 1), ("m_Drag", "0.3"))]
    patches = rigidbody_override_patches(overrides, SIDECAR, coverage)
    base = "/Entities/Entity_[2]/Components/EditorRigidBodyComponent/Configuration"
    assert [(patch["path"], patch["value"]) for patch in patches] == [
        (f"{base}/Mass", 12.5), (f"{base}/Gravity Enabled", False), (f"{base}/Kinematic", True),
        (f"{base}/Linear damping", 0.3)]
    assert all(patch["op"] == "add" for patch in patches)
    assert coverage.to_dict()["unhandled_override_paths"] == []


def test_a_value_the_rigid_body_component_has_no_place_for_is_unhandled():
    coverage = CoverageTracker()
    overrides = [{"target": {"fileID": 5400}, "propertyPath": "m_Interpolate", "value": 1},
                 {"target": {"fileID": 9999}, "propertyPath": "m_Mass", "value": 3}]
    assert rigidbody_override_patches(overrides, SIDECAR, coverage) == []
    assert coverage.to_dict()["unhandled_override_paths"] == ["m_Interpolate"], "another object's mass is not this one's"


# =============================================================================
# WHAT HAS NOTHING TO BE CARRIED INTO
# =============================================================================

def test_unitys_own_bookkeeping_is_named_with_its_reason_not_as_unhandled():
    assert "siblings" in not_carried_reason("m_RootOrder")
    assert not_carried_reason("m_LocalEulerAnglesHint.x") and not_carried_reason("m_StaticEditorFlags")
    assert "collision layers" in not_carried_reason("m_Layer")
    assert not_carried_reason("m_LocalPosition.x") == "" and not_carried_reason("m_Materials.Array.data[0]") == ""

    coverage = CoverageTracker()
    coverage.record_modification("m_RootOrder", handled=False, example_value=3,
                                 not_carried=not_carried_reason("m_RootOrder"))
    coverage.record_modification("m_Interpolate", handled=False, example_value=1)
    report = coverage.to_dict()
    assert report["unhandled_override_paths"] == ["m_Interpolate"]
    assert report["prefab_overrides"]["m_RootOrder"]["not_carried"] == not_carried_reason("m_RootOrder")


# =============================================================================
# A MATERIAL SAVED BY UNITY 5
# =============================================================================

UNITY_5_MATERIAL = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  serializedVersion: 5
  m_Name: shadow-blob
  m_Shader: {fileID: 10101, guid: 0000000000000000e000000000000000, type: 0}
  m_SavedProperties:
    serializedVersion: 2
    m_TexEnvs:
      data:
        first:
          name: _MainTex
        second:
          m_Texture: {fileID: 2800000, guid: 0432a597d216d9045b11740029f86dc1, type: 3}
          m_Scale: {x: 1, y: 1}
          m_Offset: {x: 0, y: 0}
      data:
        first:
          name: _BumpMap
        second:
          m_Texture: {fileID: 0}
          m_Scale: {x: 1, y: 1}
          m_Offset: {x: 0, y: 0}
    m_Floats:
      data:
        first:
          name: _Cutoff
        second: 0.5
      data:
        first:
          name: _Glossiness
        second: 0.25
    m_Colors:
      data:
        first:
          name: _Color
        second: {r: 0, g: 0, b: 0, a: 0.5}
"""


def test_a_material_in_unity_5s_form_is_read_like_any_other():
    """One ``data`` entry per property, the same key over and over: a plain
    YAML reader keeps the last one, and the scene that showed such a
    material failed whole."""
    with tempfile.TemporaryDirectory() as tmp:
        material = Path(tmp) / "shadow-blob.mat"
        material.write_text(UNITY_5_MATERIAL, encoding="utf-8")
        database = AssetDatabase(Path(tmp))
        parsed = database.parse_material(material)
        assert parsed is not None and parsed["name"] == "shadow-blob"
        saved = database.material_yaml_cache[str(material)]["m_SavedProperties"]
        assert [next(iter(entry)) for entry in saved["m_TexEnvs"]] == ["_MainTex", "_BumpMap"]
        assert saved["m_Floats"] == [{"_Cutoff": 0.5}, {"_Glossiness": 0.25}]
        assert saved["m_Colors"] == [{"_Color": {"r": 0, "g": 0, "b": 0, "a": 0.5}}]
        assert parsed["properties"]["baseColor.color"][:3] == [0.0, 0.0, 0.0]


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
