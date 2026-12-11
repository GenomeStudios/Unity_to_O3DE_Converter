"""Unit tests for how a collider becomes a PhysX Primitive Collider and where
it goes (multi_collider I.2, proof T.2).

Every Unity box, sphere and capsule is an ``EditorColliderComponent`` on its
host: its object's entity, or - when that entity carries a scale by axis -
the nearest entity above that carries none, with Unity's scale worked into
the shape and its place carried through the entities between. A capsule
that lies along Unity's X or Z is turned by the collider's own rotation.
No entity is made for a collider.
"""

import json
import math
import random
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
import matrix3
from integrated_asset_processor import IntegratedAssetProcessor
from platforms.unity.components.colliders import (
    BOX, CAPSULE, MIN_SIZE, SPHERE, carried, component_key, primitive_shape, scaled,
)
from targets.o3de.prefab_writer import instance_non_uniform_scale_patches, quaternion_to_euler


def _capsule(direction=1, center=(0.0, 0.0, 0.0), radius=0.1, height=2.0):
    return {"type": "CapsuleCollider", "direction": direction, "center": center,
            "radius": radius, "height": height, "global_index": 0}


def _sphere(radius=0.5, center=(0.0, 0.0, 0.0)):
    return {"type": "SphereCollider", "center": center, "radius": radius, "global_index": 0}


def _box(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0)):
    return {"type": "BoxCollider", "center": center, "size": size, "global_index": 0}


def _close(a, b, tolerance=1e-9) -> bool:
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_close(x, y, tolerance) for x, y in zip(a, b))
    return abs(a - b) <= tolerance


# =============================================================================
# THE SHAPE
# =============================================================================

def test_a_box_swaps_y_and_z_and_keeps_no_side_of_zero():
    centre, turn, shape = primitive_shape(_box(center=(0.5, 1.0, 0.25), size=(1.0, 2.0, 0.0)), (1, 1, 1))
    assert centre == [0.5, 0.25, 1.0] and turn == matrix3.IDENTITY
    assert shape == {"ShapeType": BOX, "Box": {"Configuration": [1.0, MIN_SIZE, 2.0]}}


def test_a_negative_side_is_its_magnitude():
    _, _, shape = primitive_shape(_box(size=(0.03, -0.02, 1.39)), (1, 1, 1))
    assert shape["Box"]["Configuration"] == [0.03, 1.39, 0.02]


def test_an_upright_capsule_stands_unturned():
    centre, turn, shape = primitive_shape(_capsule(direction=1, center=(0.0, 1.0, 0.0)), (1, 1, 1))
    assert centre == [0.0, 0.0, 1.0] and turn == matrix3.IDENTITY
    assert shape == {"ShapeType": CAPSULE, "Capsule": {"Height": 2.0, "Radius": 0.1}}


def test_a_capsule_along_unitys_x_is_turned_onto_x_and_one_along_z_onto_o3des_y():
    """The rope barrier of the Tirgames pack: no entity of its own any more."""
    _, along_x, _ = primitive_shape(_capsule(direction=0), (1, 1, 1))
    _, along_z, _ = primitive_shape(_capsule(direction=2), (1, 1, 1))
    assert _close(matrix3.mat_vec(along_x, [0.0, 0.0, 1.0]), [1.0, 0.0, 0.0])
    assert _close([abs(v) for v in matrix3.mat_vec(along_z, [0.0, 0.0, 1.0])], [0.0, 1.0, 0.0])


def test_a_stretched_objects_scale_goes_into_the_capsule_as_unity_applies_it():
    """A pole three times as tall: height by the scale along the capsule,
    radius by the larger of the two across it, the centre by each axis."""
    centre, _, shape = primitive_shape(_capsule(direction=1, center=(0.0, 1.0, 0.0), radius=0.1, height=2.0),
                                       (1.5, 1.2, 3.0))                  # O3DE axes: Unity (1.5, 3.0, 1.2)
    assert _close(centre, [0.0, 0.0, 3.0])
    assert _close(shape["Capsule"]["Height"], 6.0) and _close(shape["Capsule"]["Radius"], 0.15)


def test_a_sphere_takes_the_largest_magnitude_and_a_mirror_puts_it_on_the_other_side():
    centre, _, shape = primitive_shape(_sphere(radius=0.5, center=(1.0, 0.5, 0.25)), (-2.0, 2.0, 2.0))
    assert centre == [-2.0, 0.5, 1.0]                                   # Unity (x, y, z) -> O3DE (x, z, y)
    assert shape == {"ShapeType": SPHERE, "Sphere": {"Radius": 1.0}}, "a size has no sign"


def test_every_size_scales_by_one_factor():
    _, _, capsule = primitive_shape(_capsule(), (1, 1, 1))
    assert scaled(capsule, 2.0)["Capsule"] == {"Height": 4.0, "Radius": 0.2}


# =============================================================================
# CARRYING A COLLIDER UP TO ITS HOST
# =============================================================================

def test_o3des_euler_angles_turn_back_into_the_same_rotation():
    rng = random.Random(3)
    for _ in range(50):
        quaternion = [rng.uniform(-1, 1) for _ in range(4)]
        norm = math.sqrt(sum(value * value for value in quaternion))
        quaternion = [value / norm for value in quaternion]
        assert _close(matrix3.o3de_euler_matrix(quaternion_to_euler(quaternion)),
                      matrix3.quat_to_matrix(quaternion), 1e-9)


def test_a_place_is_carried_through_each_entitys_move_turn_and_even_scale():
    """A collider one metre along X of an entity turned a quarter about Z,
    scaled by two and standing at (5, 0, 0): it lies two metres along Y of
    the entity's place, turned with it, twice as large."""
    centre, turn, factor = carried([1.0, 0.0, 0.0], matrix3.IDENTITY, 1.0, [([5.0, 0.0, 0.0], [0.0, 0.0, 90.0], 2.0)])
    assert _close(centre, [5.0, 2.0, 0.0]) and factor == 2.0
    assert _close(matrix3.mat_vec(turn, [1.0, 0.0, 0.0]), [0.0, 1.0, 0.0])


def test_each_collider_has_a_key_of_its_own_on_any_host():
    assert component_key("100", {"type": "BoxCollider", "file_id": "6500"}) == "EditorColliderComponent_[6500]"
    assert component_key("100", {"type": "MeshCollider", "file_id": "6501"}) == "EditorMeshColliderComponent_[6501]"
    assert component_key("100", {"type": "SphereCollider", "global_index": 2}) == "EditorColliderComponent_[100_2]"


# =============================================================================
# IN A CONVERTED PREFAB
# =============================================================================

def _prefab(scale, direction) -> str:
    return f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &100
GameObject:
  m_Component:
  - component: {{fileID: 400}}
  m_Name: Stand
--- !u!4 &400
Transform:
  m_GameObject: {{fileID: 100}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_Children:
  - {{fileID: 401}}
  m_Father: {{fileID: 0}}
--- !u!1 &101
GameObject:
  m_Component:
  - component: {{fileID: 401}}
  - component: {{fileID: 13600}}
  m_Name: Pole
--- !u!4 &401
Transform:
  m_GameObject: {{fileID: 101}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 2, y: 0, z: 0}}
  m_LocalScale: {{x: {scale[0]}, y: {scale[1]}, z: {scale[2]}}}
  m_Children: []
  m_Father: {{fileID: 400}}
--- !u!136 &13600
CapsuleCollider:
  m_GameObject: {{fileID: 101}}
  m_IsTrigger: 0
  m_Radius: 0.1
  m_Height: 2
  m_Direction: {direction}
  m_Center: {{x: 0, y: 1, z: 0}}
"""


def _convert(tmp: Path, scale, direction) -> dict:
    unity_root = tmp / "unity"
    unity_root.mkdir(parents=True, exist_ok=True)
    prefab = unity_root / "Stand.prefab"
    prefab.write_text(_prefab(scale, direction), encoding="utf-8")
    (unity_root / "Stand.prefab.meta").write_text("fileFormatVersion: 2\nguid: aaaabbbbccccdddd0000111122226666\n",
                                                  encoding="utf-8")
    random.seed(7)
    processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
    assert processor.process_prefab(prefab)
    emitted = json.loads((tmp / "out" / "Prefabs" / "Stand.prefab").read_text(encoding="utf-8"))
    return {entity["Name"]: entity for entity in emitted["Entities"].values()}


def _colliders(entity: dict) -> list:
    return [component for component in entity["Components"].values()
            if component.get("$type") == "EditorColliderComponent"]


def test_an_upright_capsule_is_a_primitive_collider_on_the_object_itself():
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (1, 1, 1), 1)
        assert set(entities) == {"Stand", "Pole"}, "no entity is made for a collider"
        [capsule] = _colliders(entities["Pole"])
        assert capsule["ShapeConfiguration"] == {"ShapeType": CAPSULE, "Capsule": {"Height": 2.0, "Radius": 0.1}}
        assert capsule["ColliderConfiguration"]["Position"] == [0.0, 0.0, 1.0]
        assert "Rotation" not in capsule["ColliderConfiguration"]
        assert capsule["DebugDrawSettings"] == {"LocallyEnabled": False}
        assert "EditorStaticRigidBodyComponent" in entities["Pole"]["Components"]
        assert not any("Shape" in key and "Collider" not in key for key in entities["Pole"]["Components"])


def test_a_lying_capsule_is_turned_on_its_own_object():
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (1, 1, 1), 0)
        assert set(entities) == {"Stand", "Pole"}
        [capsule] = _colliders(entities["Pole"])
        rotation = capsule["ColliderConfiguration"]["Rotation"]
        assert _close(matrix3.mat_vec(matrix3.quat_to_matrix(rotation), [0.0, 0.0, 1.0]), [1.0, 0.0, 0.0], 1e-6)


def test_a_stretched_objects_capsule_goes_to_the_entity_above_with_unitys_shape():
    """The pole keeps its scale by axis for its model; its capsule sits on
    the stand, three times as tall, where the pole's capsule stands."""
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (1, 3, 1), 1)
        pole, stand = entities["Pole"]["Components"], entities["Stand"]["Components"]
        assert pole["EditorNonUniformScaleComponent"]["NonUniformScale"] == [1.0, 1.0, 3.0]
        assert not _colliders(entities["Pole"]) and "EditorStaticRigidBodyComponent" not in pole
        [capsule] = _colliders(entities["Stand"])
        assert capsule["ShapeConfiguration"]["Capsule"] == {"Height": 6.0, "Radius": 0.1}
        assert _close(capsule["ColliderConfiguration"]["Position"], [2.0, 0.0, 3.0])
        assert "EditorStaticRigidBodyComponent" in stand


# =============================================================================
# AN OLDER RUN'S ENTITY MAP
# =============================================================================

def test_an_older_map_whose_root_carries_a_capsule_shape_still_refuses_a_scale():
    """A prefab converted with shape colliders, whose entity map has no
    objects: its root's capsule shape would not cook beside the scale."""
    warnings = []
    sidecar = {"root_entity": "Entity_[1]", "entity_aliases": {"100": "Entity_[1]"},
               "root_refuses_non_uniform_scale": True}
    assert instance_non_uniform_scale_patches((1, 1, 3), sidecar, 5, "StripPole01_300cm", warnings.append) == []
    assert any("capsule or sphere" in line for line in warnings), warnings


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
