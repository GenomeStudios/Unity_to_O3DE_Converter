"""Unit tests for the colliders of mirrored, stretched and many-collider
objects in a converted prefab (multi_collider I.2, proof T.2).

  - All of an object's colliders are components on one entity, beside one
    static rigid body: a desk with six boxes is one entity.
  - PhysX makes no primitive collider on a mirrored entity (it takes no
    convex mesh with a negative scale), and stretches a sphere or capsule
    there. So the colliders of an object whose entity carries a scale by
    axis go to the entity above that carries none, Unity's scale worked into
    them: the mirror into where the centre lies, the stretch into the sizes.
  - Not past a switched-off object, and not away from a dynamic rigid body.
"""

import json
import random
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from integrated_asset_processor import IntegratedAssetProcessor


# =============================================================================
# IN A CONVERTED PREFAB
# =============================================================================

def _prefab(scale, boxes, board_extra: str = "", stand_scale=(1, 1, 1), board_active: int = 1) -> str:
    """A 'Stand' with one child 'Board' of the given scale, carrying the
    given box colliders as (centre, size) pairs. ``board_extra`` adds a
    component document to the board (fileID 5400: a Rigidbody)."""
    components = "".join(f"\n  - component: {{fileID: {6500 + index}}}" for index in range(len(boxes)))
    if board_extra:
        components += "\n  - component: {fileID: 5400}"
    colliders = "".join(f"""--- !u!65 &{6500 + index}
BoxCollider:
  m_GameObject: {{fileID: 101}}
  m_IsTrigger: 0
  m_Size: {{x: {size[0]}, y: {size[1]}, z: {size[2]}}}
  m_Center: {{x: {centre[0]}, y: {centre[1]}, z: {centre[2]}}}
""" for index, (centre, size) in enumerate(boxes))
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
  m_LocalScale: {{x: {stand_scale[0]}, y: {stand_scale[1]}, z: {stand_scale[2]}}}
  m_Children:
  - {{fileID: 401}}
  m_Father: {{fileID: 0}}
--- !u!1 &101
GameObject:
  m_Component:
  - component: {{fileID: 401}}{components}
  m_Name: Board
  m_IsActive: {board_active}
--- !u!4 &401
Transform:
  m_GameObject: {{fileID: 101}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: {scale[0]}, y: {scale[1]}, z: {scale[2]}}}
  m_Children: []
  m_Father: {{fileID: 400}}
{colliders}{board_extra}"""


RIGIDBODY = """--- !u!54 &5400
Rigidbody:
  m_GameObject: {fileID: 101}
  m_Mass: 2
  m_UseGravity: 1
  m_IsKinematic: 0
"""


def _convert(tmp: Path, scale, boxes, **options) -> dict:
    """The converted prefab: {entity name: components}, with the container
    under its own name."""
    unity_root = tmp / "unity"
    unity_root.mkdir(parents=True, exist_ok=True)
    prefab = unity_root / "Stand.prefab"
    prefab.write_text(_prefab(scale, boxes, **options), encoding="utf-8")
    (unity_root / "Stand.prefab.meta").write_text("fileFormatVersion: 2\nguid: aaaabbbbccccdddd0000111122227777\n",
                                                  encoding="utf-8")
    random.seed(7)
    processor = IntegratedAssetProcessor(unity_root, tmp / "out", log_callback=lambda line: None)
    assert processor.process_prefab(prefab)
    emitted = json.loads((tmp / "out" / "Prefabs" / "Stand.prefab").read_text(encoding="utf-8"))
    entities = {entity["Name"]: entity["Components"] for entity in emitted["Entities"].values()}
    entities["(container)"] = emitted["ContainerEntity"]["Components"]
    return entities


def _boxes(components: dict) -> dict:
    """{component key: (Position or None, box sides)} of the primitive colliders on one entity."""
    return {key: (component["ColliderConfiguration"].get("Position"),
                  component["ShapeConfiguration"]["Box"]["Configuration"])
            for key, component in components.items() if component.get("$type") == "EditorColliderComponent"}


def test_a_desks_boxes_are_components_of_one_entity_with_one_static_body():
    """The brief's case: a desk with six boxes was the desk's entity and five
    collider entities below it."""
    boxes = [((0, 0.75, 0), (2, 0.05, 1))] + [((x, 0.37, z), (0.05, 0.74, 0.05))
                                             for x in (-0.95, 0.95) for z in (-0.45, 0.45)] + [((0, 0.4, 0.4), (1.8, 0.6, 0.05))]
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (1, 1, 1), boxes)
        assert set(entities) == {"Stand", "Board", "(container)"}, "no entity is made for a collider"
        written = _boxes(entities["Board"])
        assert sorted(written) == [f"EditorColliderComponent_[{6500 + index}]" for index in range(6)]
        assert written["EditorColliderComponent_[6500]"] == ([0.0, 0.0, 0.75], [2.0, 1.0, 0.05])
        assert "EditorStaticRigidBodyComponent" in entities["Board"]
        assert "EditorStaticRigidBodyComponent" not in entities["Stand"]
        assert entities["(container)"]["EditorOnlyEntityComponent"]["IsEditorOnly"] is True, "the wrapper as set"


def test_a_box_on_a_mirrored_object_goes_above_with_its_centre_on_the_other_side():
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (-1, 1, 1), [((0.5, 0, 0), (1, 2, 3))])
        board, stand = entities["Board"], entities["Stand"]
        assert board["EditorNonUniformScaleComponent"]["NonUniformScale"] == [-1.0, 1.0, 1.0], "the model is mirrored"
        assert not _boxes(board) and "EditorStaticRigidBodyComponent" not in board
        assert _boxes(stand) == {"EditorColliderComponent_[6500]": ([-0.5, 0.0, 0.0], [1.0, 3.0, 2.0])}
        assert "EditorStaticRigidBodyComponent" in stand


def test_a_mirrored_and_stretched_objects_box_carries_the_stretch_in_its_sides():
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (-2, 1, 3), [((0.5, 0, 0), (1, 2, 3))])
        # Unity's (x, y, z) is O3DE's (x, z, y); the sizes, not the signs.
        assert _boxes(entities["Stand"]) == {"EditorColliderComponent_[6500]": ([-1.0, 0.0, 0.0], [2.0, 9.0, 2.0])}


def test_two_boxes_of_a_stretched_board_go_above_together():
    """Three boards of Prefab_Bridge_3 carry two boxes each."""
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (0.75, 1, 0.5), [((0, 0, 0), (4, 1, 1)), ((0, 1, 0), (4, 1, 1))])
        assert _boxes(entities["Stand"]) == {"EditorColliderComponent_[6500]": (None, [3.0, 0.5, 1.0]),
                                             "EditorColliderComponent_[6501]": ([0.0, 0.0, 1.0], [3.0, 0.5, 1.0])}
        assert not _boxes(entities["Board"])


def test_a_stretched_root_hands_its_colliders_to_the_container():
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (-1, 1, 1), [((0.5, 0, 0), (1, 2, 3))], stand_scale=(2, 1, 1))
        # The board's mirror and the stand's stretch: the stand and the board
        # carry a scale by axis, so the container is the nearest host.
        assert not _boxes(entities["Stand"]) and not _boxes(entities["Board"])
        assert _boxes(entities["(container)"]) == {"EditorColliderComponent_[6500]": ([-1.0, 0.0, 0.0],
                                                                                      [2.0, 3.0, 2.0])}
        assert "EditorStaticRigidBodyComponent" in entities["(container)"]
        # An editor-only container is not in the game, and its colliders with it.
        assert entities["(container)"]["EditorOnlyEntityComponent"]["IsEditorOnly"] is False


def test_a_switched_off_object_keeps_its_collider():
    """Above it, the collider would collide while the object is off."""
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (2, 1, 1), [((0.5, 0, 0), (1, 2, 3))], board_active=0)
        [(key, component)] = [(key, c) for key, c in entities["Board"].items()
                              if c.get("$type") == "EditorColliderComponent"]
        # The engine applies the board's scale by axis to it.
        assert component["ColliderConfiguration"]["Position"] == [0.5, 0.0, 0.0]
        assert component["ShapeConfiguration"]["Box"]["Configuration"] == [1.0, 3.0, 2.0]
        assert component["HasNonUniformScale"] is True and component["ShapeConfiguration"]["HasNonUniformScale"]
        assert not _boxes(entities["Stand"])


def test_a_dynamic_body_keeps_its_colliders():
    with tempfile.TemporaryDirectory() as tmp:
        entities = _convert(Path(tmp), (2, 1, 1), [((0.5, 0, 0), (1, 2, 3))], board_extra=RIGIDBODY)
        board = entities["Board"]
        assert "EditorRigidBodyComponent" in board and "EditorStaticRigidBodyComponent" not in board
        assert list(_boxes(board)) == ["EditorColliderComponent_[6500]"] and not _boxes(entities["Stand"])


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
