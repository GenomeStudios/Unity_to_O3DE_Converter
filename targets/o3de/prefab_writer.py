"""
=============================================================================
O3DE PREFAB JSON WRITERS  (targets.o3de.prefab_writer)
=============================================================================

Construct O3DE ``.prefab`` JSON content from parsed source data. Plus
a ``<prefab>.entitymap.json`` sidecar record stashed on the worker for
nested-instance override propagation.

Public surface (canonical entry points)::

    from targets.o3de.prefab_writer import (
        create_o3de_prefab,
        create_container_entity,
        create_nested_prefab_instance,
        create_entity_recursive,
        make_bare_entity,
        generate_component_id,
        generate_entity_id,
        quaternion_to_euler,
        convert_to_o3de_coordinates,
        write_entity_map_sidecar,
        load_entity_map_sidecar,
    )

Each function takes the worker (``IntegratedAssetProcessor``) as its
first argument. The worker carries the state the writers need —
``log``, ``coverage``, ``asset_db``, ``asset_index``,
``asset_hint_root``, ``entity_id_counter``, ``component_processors``,
``_project_prefab_records``, ``_entity_map_cache``, ``stats``,
``platform``. Functions that don't actually use the worker
(``quaternion_to_euler``) accept it anyway for signature consistency
— the parameter is documented as optional in those cases.

These bodies were previously methods on
``IntegratedAssetProcessor``; the class now carries thin wrappers
that build a context and delegate. Behaviour is byte-identical to
the pre-extraction code path.
"""

from __future__ import annotations

import json
import math
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple

import matrix3
from platforms.unity.components.base import ProcessingContext
from targets.o3de.active_state import active_switches, nested_record, state_patches
from targets.o3de.placement_scale import (
    nested_placement_facts, object_records, placement_scale_patches, resolve_transform_overrides,
)
from platforms.unity.components.light import (
    PLACEMENT_DEFAULT, PLACEMENT_OPTION, SPOT_TURN_MATRIX, light_record, override_configuration,
    turns_its_entity,
)
from platforms.unity.types import GameObject, Transform
from platforms.unity.unconverted import PREFAB_NOTE_HEADING, placement_note_patches


# ---------------------------------------------------------------------------
# ID generators
# ---------------------------------------------------------------------------

def generate_component_id(worker) -> int:  # noqa: ARG001
    """Random O3DE component-id in the 16-digit range. The worker
    parameter is accepted for signature consistency with the rest of
    the writer family but isn't consulted."""
    return random.randint(1000000000000000, 9999999999999999)


def generate_entity_id(worker) -> str:
    """Return the next ``Entity_[N]`` id string and bump the worker's
    counter so subsequent calls are unique within a run."""
    worker.entity_id_counter += 1
    return f"Entity_[{worker.entity_id_counter}]"


# ---------------------------------------------------------------------------
# Quaternion / coordinate helpers
# ---------------------------------------------------------------------------

def quaternion_to_euler(quaternion: Tuple[float, float, float, float]) -> List[float]:
    """Convert quaternion ``[x, y, z, w]`` to the Euler angles, in degrees,
    that O3DE turns back into the same rotation. Pure function.

    O3DE builds a rotation from the ``Rotate`` field of a transform as
    ``rot = rotx * roty * rotz`` (``AZ::Quaternion::SetFromEulerRadians``).
    The angles are therefore read off the matrix ``Rx(a) * Ry(b) * Rz(c)``:

        R[0][2] =  sin(b)
        R[1][2] = -sin(a) cos(b)      R[2][2] = cos(a) cos(b)
        R[0][1] = -cos(b) sin(c)      R[0][0] = cos(b) cos(c)

    Any other order gives angles that are right for a turn about one axis
    and wrong as soon as two axes are involved."""
    x, y, z, w = quaternion

    r00 = 1 - 2 * (y * y + z * z)
    r01 = 2 * (x * y - z * w)
    r02 = 2 * (x * z + y * w)
    r12 = 2 * (y * z - x * w)
    r22 = 1 - 2 * (x * x + y * y)

    if abs(r02) < 0.999999:
        angle_x = math.atan2(-r12, r22)
        angle_y = math.asin(r02)
        angle_z = math.atan2(-r01, r00)
    else:
        # Looking straight along X: X and Z turn about the same line.
        # Put the whole of that turn on X.
        r11 = 1 - 2 * (x * x + z * z)
        r21 = 2 * (y * z + x * w)
        angle_x = math.atan2(r21, r11)
        angle_y = math.copysign(math.pi / 2, r02)
        angle_z = 0.0

    return [math.degrees(angle_x), math.degrees(angle_y), math.degrees(angle_z)]


def convert_to_o3de_coordinates(unity_transform: Transform
                                 ) -> Tuple[Transform, bool]:
    """Convert a Unity transform (Y-up, LH) to O3DE space (Z-up, RH).
    Returns ``(converted_transform, scale_was_non_uniform_flag)``.

    A Unity point ``(x, y, z)`` is the O3DE point ``(x, z, y)``. That swap
    is a mirror, and a mirror turns a rotation about an axis into the
    opposite rotation about the mirrored axis: the quaternion
    ``(x, y, z, w)`` becomes ``(-x, -z, -y, w)``. Swapping the components
    without the sign gives the inverse rotation, which is right only for
    no turn and for a half turn."""
    o3de_pos   = (unity_transform.position[0],
                  unity_transform.position[2],
                  unity_transform.position[1])
    qx, qy, qz, qw = unity_transform.rotation
    o3de_rot   = (-qx, -qz, -qy, qw)
    o3de_scale = (unity_transform.scale[0],
                  unity_transform.scale[2],
                  unity_transform.scale[1])
    converted = Transform(o3de_pos, o3de_rot, o3de_scale)
    return converted, not converted.is_uniform_scale()


# The key of an entity's one scale for all axes in its transform data. The
# engine also knows a "Scale" there: its legacy three-axis field, which a
# number written to is not read from (`EditorTransform::Reflect`).
UNIFORM_SCALE = "UniformScale"


# =============================================================================
# ACTIVE STATE
# An object Unity has switched off does not show, and neither does anything
# below it. In O3DE an entity starts inactive by ``IsRuntimeActive: false``
# and is hidden in the Editor by its visibility component. The Editor hides
# what is below a hidden entity; the runtime does not deactivate what is
# below an inactive one, so every entity below is marked as well.
#
# Here: the entities of a prefab's own file. What a placement switches, and
# how that reaches the prefabs nested in it, is ``targets.o3de.active_state``.
# =============================================================================

def inactive_objects(game_objects: Dict) -> set:
    """The ids of the objects that do not show in Unity: switched off
    themselves, or below an object that is."""
    hidden: set = set()

    def visit(go, parent_hidden: bool) -> None:
        is_hidden = parent_hidden or not go.is_active
        if is_hidden:
            hidden.add(go.file_id)
        for child_id in go.children_ids:
            child = game_objects.get(child_id)
            if child is not None and child.file_id not in seen:
                seen.add(child.file_id)
                visit(child, is_hidden)

    seen: set = set()
    for go in game_objects.values():
        if go.parent_id is None or go.parent_id not in game_objects:
            seen.add(go.file_id)
            visit(go, False)
    return hidden


def mark_inactive(entity: Dict) -> None:
    """Make one emitted entity start inactive and hidden in the Editor."""
    entity["IsRuntimeActive"] = False
    entity["Components"].setdefault("EditorVisibilityComponent", {
        "$type": "EditorVisibilityComponent"})["VisibilityFlag"] = False


def with_mesh_stretch(go: GameObject, o3de_transform: Transform, needs_nonuniform: bool):
    """An object's converted transform with its mesh's own stretch worked
    into the scale, and whether the scale now differs by axis.

    The stretch is the part of the model's size that the mesh import rule
    could not carry (``assetinfo_writer.source_mesh_stretch``), noted on the
    object as ``component_data["mesh_stretch"]``. It is the model's, not the
    object's: what hangs below the object is not stretched, and a non-uniform
    scale is not passed down either, which is why the entity can carry it."""
    stretch = go.component_data.get("mesh_stretch")
    if not stretch:
        return o3de_transform, needs_nonuniform
    scale = tuple(own * factor for own, factor in zip(o3de_transform.scale, stretch))
    return Transform(o3de_transform.position, o3de_transform.rotation, scale), True


def with_light_turn(go: GameObject, o3de_transform: Transform, needs_nonuniform: bool,
                    options: Optional[Dict]) -> Transform:
    """An object's converted transform, turned when its entity is to carry a
    spot light itself.

    An O3DE spot shines along its entity's +Z, the converted Unity object
    points its light along +Y. With the stage option ``spot_light_placement``
    at ``turn_entity`` (the default) an object that holds only the light has
    its own entity turned the quarter about X between the two, so no second
    entity is made for the light; the turn is noted on the object as
    ``component_data["light_turns_entity"]``, which the light processor and
    the conversion trace read. Any other object keeps its transform, and its
    spot goes on a child entity. So does one scaled differently by axis: the
    turn would carry the scale onto other axes."""
    placement = (options or {}).get(PLACEMENT_OPTION, PLACEMENT_DEFAULT)
    if needs_nonuniform or not turns_its_entity(go, placement):
        return o3de_transform
    turned = matrix3.mat_mul(matrix3.quat_to_matrix(o3de_transform.rotation), SPOT_TURN_MATRIX)
    go.component_data["light_turns_entity"] = True
    return Transform(o3de_transform.position, tuple(matrix3.matrix_to_quat(turned)), o3de_transform.scale)


def non_uniform_scale_component(component_id: int, scale) -> Dict:
    """An ``EditorNonUniformScaleComponent`` holding ``scale`` (O3DE axes).
    The engine reads the scale from ``NonUniformScale``
    (``EditorNonUniformScaleComponent::Reflect``); under any other key the
    component loads with a scale of one."""
    return {
        "$type": "EditorNonUniformScaleComponent",
        "Id": component_id,
        "NonUniformScale": [float(value) for value in scale],
    }


def gradient_gi_component(component_id: int, high, mid, low) -> Dict:
    """An ``EditorGradientGIComponent``: the level's ambient light as a
    gradient of three linear colours ``(r, g, b)`` - straight up, at the
    horizon, straight down.

    The component is the engine's "Gradient GI (IBL)"
    (``AtomLyIntegration/CommonFeatures/GradientGI``). It writes the colours
    as they are into a floating-point cubemap, so they are linear light. A
    level takes one: it shares a service with the Global Skylight (IBL)
    component and with itself, and the newest one wins."""
    def colour(rgb) -> List[float]:
        return [float(rgb[0]), float(rgb[1]), float(rgb[2]), 1.0]

    return {
        "$type": "{B2C3D4E5-F6A7-8901-BCDE-F12345678901} AZ::Render::EditorGradientGIComponent",
        "Id": component_id,
        "Controller": {
            "Configuration": {
                "HighColor": colour(high),
                "MidColor":  colour(mid),
                "LowColor":  colour(low),
            }
        },
    }


# ---------------------------------------------------------------------------
# Top-level prefab construction
# ---------------------------------------------------------------------------

def create_o3de_prefab(worker, root_go: GameObject, all_game_objects: Dict,
                       transform_map: Dict, material_mapping: Dict,
                       mesh_mapping: Dict,
                       fbx_material_labels: Dict[str, List[str]],
                       output_path: Path,
                       collider_pxmesh_mapping: Dict = None,
                       collision_config_mapping: Dict = None,
                       source_path: Optional[Path] = None) -> None:
    """Write an O3DE ``.prefab`` JSON file and record its entity map, from
    a parsed source scene-graph rooted at ``root_go``. ``source_path`` is
    the Unity prefab it is made from; without it the entity map looks the
    prefab up by the output file's name."""
    # Stashed on the worker so the per-entity ProcessingContext (built deep in
    # create_entity_recursive from worker.*) can read it without threading the
    # map through every recursive signature. {(guid, fileID): .pxmesh hint}.
    worker._collider_pxmesh_mapping = collider_pxmesh_mapping or {}
    # F-Collision: {file_id: {"layer": int|None, "group": uuid|None}} stamped
    # onto each collider's ColliderConfiguration. Same stash pattern.
    worker._collision_config_mapping = collision_config_mapping or {}
    # The objects Unity has switched off, and the entities the processors
    # make beside an object's own (a collider or a light on a child entity),
    # both for this prefab only.
    worker._inactive_ids = inactive_objects(all_game_objects)
    worker._extra_entities = {}
    # What this prefab keeps of each prefab placed in it, for the active
    # states of a placement of this one (`active_state.nested_record`).
    worker._nested_records = {}
    # ContainerEntity uses the root GameObject's name. It is the top host of
    # a collider whose object's entity carries a scale by axis.
    prefab_data = {
        "ContainerEntity": create_container_entity(worker, root_go),
        "Entities": {},
        "Instances": {},
    }
    worker._container = prefab_data["ContainerEntity"]

    entity_id_map: Dict[str, str] = {}

    # Find the actual root GameObject (should only be one with parent_id = None).
    root_entities = [go for go in all_game_objects.values() if go.parent_id is None]

    if not root_entities:
        worker.log("  ⚠ No root GameObject found")
        return

    if len(root_entities) > 1:
        worker.log(f"  ⚠ Multiple root GameObjects found ({len(root_entities)}), using first one")

    root_entity = root_entities[0]

    # Create the root entity with ContainerEntity as parent.
    root_entity_id = create_entity_recursive(
        worker, root_entity, all_game_objects, prefab_data["Entities"],
        prefab_data["Instances"], entity_id_map, material_mapping, mesh_mapping,
        fbx_material_labels,
        parent_entity_id="ContainerEntity",
    )

    # Set child order in ContainerEntity.
    if root_entity_id:
        prefab_data["ContainerEntity"]["Components"]["EditorEntitySortComponent"]["Child Entity Order"] = [root_entity_id]

    with open(output_path, 'w') as f:
        json.dump(prefab_data, f, indent=4)

    # Write the sidecar entity map. Anything that overrides a child of
    # this prefab from a parent prefab needs to translate Unity fileIDs
    # into the O3DE entity aliases used above.
    write_entity_map_sidecar(
        worker, output_path, root_entity, all_game_objects, entity_id_map,
        fbx_material_labels,
        transform_map=transform_map,
        source_path=source_path,
        with_model=set(mesh_mapping),
    )


# ---------------------------------------------------------------------------
# Entity-map sidecar (per-prefab record stashed on the worker)
# ---------------------------------------------------------------------------

def write_entity_map_sidecar(worker,
                              prefab_output_path: Path,
                              root_go: GameObject,
                              all_game_objects: Dict,
                              entity_id_map: Dict[str, str],
                              fbx_material_labels: Dict[str, List[str]],
                              transform_map: Optional[Dict[str, str]] = None,
                              source_path: Optional[Path] = None,
                              with_model: Optional[set] = None) -> None:
    """Build the per-prefab entity-map record and stash it on the worker.

    Two storage locations:
      1. ``worker._project_prefab_records[guid_or_stem]`` — persisted to
         the project file at end-of-run via ``to_outputs()``.
      2. ``worker._entity_map_cache[source_path]`` — used during the
         SAME run by override propagation to translate Unity fileIDs
         into O3DE entity aliases when a consumer prefab nests this one.

    Replaces the old ``<output>/.ImporterData/<stem>.entitymap.json``
    sidecar file. See the worker's earlier docstring for the schema."""
    # The Unity prefab this was made from. A caller that knows it says so:
    # two prefabs of one name in different folders are different prefabs.
    # Without it, the first prefab of the output file's name is taken (the
    # converter names an output after its source).
    source_guid: Optional[str] = None
    if source_path is not None:
        source_guid = worker.asset_db.path_to_guid(source_path)
    else:
        for guid, path in worker.asset_db.guid_to_path.items():
            if path.suffix == '.prefab' and path.stem == prefab_output_path.stem:
                source_path = path
                source_guid = guid
                break

    if source_guid:
        worker.asset_index["prefabs"][source_guid] = str(source_path) if source_path else ""

    # Only objects that show a model have a material component an override
    # could land on (see the material processor).
    material_slots = {
        go.file_id: list(go.material_guids)
        for go in all_game_objects.values()
        if go.material_guids and (with_model is None or go.file_id in with_model)
    }
    material_slot_labels = {
        file_id: list(labels)
        for file_id, labels in fbx_material_labels.items()
        if labels
    }
    go_names = {
        go.file_id: go.name for go in all_game_objects.values() if go.name
    }
    parents = {
        go.file_id: go.parent_id for go in all_game_objects.values()
        if go.parent_id and go.file_id in entity_id_map
    }

    try:
        output_rel = str(prefab_output_path.relative_to(worker.output_root)).replace("\\", "/")
    except Exception:
        output_rel = prefab_output_path.name

    record = {
        "source_guid":          source_guid or "",
        "source_path":          str(source_path) if source_path else "",
        "output_path":          output_rel,
        "root_entity":          entity_id_map.get(root_go.file_id, ""),
        "container_alias":      "ContainerEntity",
        "entity_aliases":       dict(entity_id_map),
        # The root's own scale as Unity stores it (Unity's axes). A placement
        # that sets one axis keeps the others from here.
        "root_scale":           [float(value) for value in root_go.transform.scale],
        # Where the root stands in the prefab itself (Unity's values). A
        # placement stands there when its own overrides name nothing
        # (`platforms.unity.prefab.lost_root`).
        "root_position":        [float(value) for value in root_go.transform.position],
        "root_rotation":        [float(value) for value in root_go.transform.rotation],
        # The root's mesh stretch, when it has one: a scale handed to the root
        # by a prefab that nests this one has to keep it.
        "root_mesh_stretch":    list(root_go.component_data.get("mesh_stretch") or []),
        # {Unity MeshRenderer file id: its GameObject's file id}. A material
        # override names the renderer, not the object.
        "renderer_owners":      {go.component_ids["MeshRenderer"]: go.file_id
                                 for go in all_game_objects.values()
                                 if "MeshRenderer" in go.component_ids and go.file_id in entity_id_map},
        # {Unity MeshFilter file id: its GameObject's file id}, for the
        # objects that show a model. An override of a mesh names the filter.
        "mesh_owners":          {go.component_ids["MeshFilter"]: go.file_id
                                 for go in all_game_objects.values()
                                 if "MeshFilter" in go.component_ids and go.file_id in entity_id_map
                                 and (with_model is None or go.file_id in with_model)},
        # {Unity Light file id: where its light was written and what an
        # override starts from (`light_record`)}. An override of a light's
        # range or colour names the Light.
        "light_owners":         {go.component_ids["Light"]: light_record(go)
                                 for go in all_game_objects.values()
                                 if "Light" in go.component_ids and light_record(go)},
        # For switching objects off and on from a prefab that nests this one:
        # each object's parent, the objects this prefab has switched off, and
        # the entities made beside an object's own.
        "parents":              parents,
        "inactive":             sorted(go.file_id for go in all_game_objects.values()
                                       if not go.is_active and go.file_id in entity_id_map),
        "extra_entities":       {go_id: list(ids) for go_id, ids in
                                 (getattr(worker, "_extra_entities", None) or {}).items() if ids},
        # The prefabs placed in this one, each with its own structure: a
        # switch reaches every entity below it, however deep it is nested.
        "nested":               dict(getattr(worker, "_nested_records", None) or {}),
        # {Unity collider file id: the entity it was written on (its host:
        # the object's own, one above it, or "ContainerEntity"), its
        # component, whether that entity holds a static rigid body, and its
        # object} (`colliders.ColliderProcessor`); the entities given a
        # static rigid body for their colliders; the components written for
        # what an object shows; and {Unity Rigidbody file id: its object}.
        # For a placement that removes a component, switches one off, or
        # sets a rigid body's values.
        "collider_owners":      {collider["file_id"]: dict(collider["emitted"], object=go.file_id)
                                 for go in all_game_objects.values() for collider in go.colliders
                                 if collider.get("file_id") and collider.get("emitted")},
        "static_body_entities": sorted({collider["emitted"]["entity"] for go in all_game_objects.values()
                                        for collider in go.colliders
                                        if (collider.get("emitted") or {}).get("static_body")}),
        # Whether the container is editor-only when it holds no collider (the
        # Meshes tab's setting); one that holds colliders is kept in the game.
        "container_editor_only": bool((getattr(worker, "_mesh_settings", None) or {})
                                      .get("prefab_wrapper_editor_only", True)),
        "mesh_components":      {go.file_id: list(go.component_data["mesh_components"])
                                 for go in all_game_objects.values()
                                 if go.component_data.get("mesh_components") and go.file_id in entity_id_map},
        "rigidbody_owners":     {go.component_ids["Rigidbody"]: go.file_id
                                 for go in all_game_objects.values()
                                 if go.has_rigidbody and "Rigidbody" in go.component_ids
                                 and go.file_id in entity_id_map},
        # Every object as a placement with a scale of its own needs it
        # (`placement_scale.object_records`).
        "objects":              object_records(all_game_objects, entity_id_map,
                                               getattr(worker, "_collision_config_mapping", None)),
        # {Unity Transform file id: its GameObject's file id}. An override on
        # an object's transform names the transform, not the object.
        "transform_owners":     {str(transform_id): str(owner)
                                 for transform_id, owner in (transform_map or {}).items()
                                 if str(owner) in entity_id_map},
        "material_slots":       material_slots,
        "material_slot_labels": material_slot_labels,
        "go_names":             go_names,
        "written_at":           datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    # Project-outputs map keyed by GUID where available, else by stem.
    outputs_key = source_guid or f"path:{prefab_output_path.stem}"
    worker._project_prefab_records[outputs_key] = record

    # In-memory cache keyed by source path for cross-prefab reads.
    if source_path:
        worker._entity_map_cache[str(source_path)] = record

    worker.log(f"  ✓ Recorded entity map for {prefab_output_path.stem} "
                f"(guid={source_guid or 'n/a'})")


def load_entity_map_sidecar(worker, source_prefab_path: Path) -> Optional[Dict]:
    """Return the entity-map record for the given Unity source prefab,
    or None if it hasn't been processed in the current run. Reads from
    the worker's in-memory cache populated by
    ``write_entity_map_sidecar``."""
    return worker._entity_map_cache.get(str(source_prefab_path))


# ---------------------------------------------------------------------------
# Container + nested-instance + bare-entity emitters
# ---------------------------------------------------------------------------

class NestedTarget(NamedTuple):
    """What a nested prefab instance points at.

    ``converted``   the converted prefab file the instance's ``Source`` names
    ``entity_map``  its entity map, for the placement's overrides (None when
                    this run did not convert it and no reference holds it)
    ``provider``    the reference project that converted it; "" for this
                    project's own
    """
    converted:  Path
    entity_map: Optional[Dict]
    provider:   str


def nested_prefab_target(worker, guid: str) -> Optional[NestedTarget]:
    """Where the nested prefab of a Unity guid is converted, and its entity
    map: a reference project's converted prefab first (pack_references D.3),
    then this project's own - written by this run (a nested prefab is
    converted before the one that nests it) or by an earlier one. None when
    no converted file exists: an instance would name a file the engine
    cannot load."""
    if not guid:
        return None
    provided = getattr(worker, "reference_prefabs", {}).get(guid)
    if provided is not None:
        reference, record = provided
        converted = reference.converted_prefab(guid)
        if converted is not None and converted.is_file():
            return NestedTarget(converted, record, reference.name)
    source = worker.asset_db.resolve_guid(guid)
    if source is None or source.suffix != ".prefab":
        return None
    converted = worker.prefab_output_path(source, make=False)
    if not converted.is_file():
        return None
    return NestedTarget(converted, load_entity_map_sidecar(worker, source), "")


def note_missing_nested_prefab(worker, go: GameObject, prefab_path: Optional[Path]) -> None:
    """A nested prefab converted nowhere - not by this project, not by a
    reference project: named in the coverage, warned about, and noted on
    the empty entity that stands in its place."""
    guid = go.prefab_source_guid
    name = prefab_path.name if prefab_path is not None else guid
    worker.coverage.record_missing_prefab(guid)
    if prefab_path is None:
        where = "is outside this project's source and no reference project converted it"
    else:
        where = "is not converted by this project nor by a reference project"
    worker.coverage.warn(f"Nested prefab '{name}' (placed as '{go.name}') {where}: "
                         f"an empty entity with a note stands in its place.")
    go.component_data.setdefault("unconverted", []).append(
        f"a placement of '{name}', which is not converted")


def entity_map_by_guid(worker, guid: str) -> Optional[Dict]:
    """The entity map of the prefab with this Unity guid: a reference
    project's, else this run's when it has converted it already."""
    target = nested_prefab_target(worker, guid)
    return target.entity_map if target is not None else None


def create_container_entity(worker, root_go: GameObject) -> Dict:
    """Build the prefab's top-level ContainerEntity dict from
    ``root_go``.

    The wrapper is emitted editor-only by default (stripped/dissolved at
    runtime); the Meshes tab's ``mesh_processor.prefab_wrapper_editor_only``
    toggle can turn that off so the container survives into the game."""
    mesh_settings = getattr(worker, "_mesh_settings", None) or {}
    editor_only = bool(mesh_settings.get("prefab_wrapper_editor_only", True))
    return {
        "Id":   "ContainerEntity",
        "Name": root_go.name,
        "Components": {
            "EditorDisabledCompositionComponent": {
                "$type": "EditorDisabledCompositionComponent",
                "Id": generate_component_id(worker),
            },
            "EditorEntityIconComponent": {
                "$type": "EditorEntityIconComponent",
                "Id": generate_component_id(worker),
            },
            "EditorEntitySortComponent": {
                "$type": "EditorEntitySortComponent",
                "Id": generate_component_id(worker),
                "Child Entity Order": [],
            },
            "EditorInspectorComponent": {
                "$type": "EditorInspectorComponent",
                "Id": generate_component_id(worker),
            },
            "EditorLockComponent": {
                "$type": "EditorLockComponent",
                "Id": generate_component_id(worker),
            },
            "EditorOnlyEntityComponent": {
                "$type": "EditorOnlyEntityComponent",
                "Id": generate_component_id(worker),
                "IsEditorOnly": editor_only,
            },
            "EditorPendingCompositionComponent": {
                "$type": "EditorPendingCompositionComponent",
                "Id": generate_component_id(worker),
            },
            "EditorPrefabComponent": {
                "$type": "EditorPrefabComponent",
                "Id": generate_component_id(worker),
            },
            "EditorVisibilityComponent": {
                "$type": "EditorVisibilityComponent",
                "Id": generate_component_id(worker),
            },
            "TransformComponent": {
                "$type": "{27F1E1A1-8D9D-4C3B-BD3A-AFB9762449C0} TransformComponent",
                "Id": generate_component_id(worker),
                "Parent Entity": "",
            },
        },
    }


def create_nested_prefab_instance(worker, go: GameObject, prefab_path: Optional[Path],
                                   parent_entity_id: str,
                                   target: Optional[NestedTarget] = None) -> Dict:
    """Emit a nested-prefab Instance entry with JSON-patch overrides.

    Tier 1 = Transform (translate/rotate/scale on ContainerEntity).
    Tier 2 = m_IsActive (the object and everything below it switched
              off or on — ``targets.o3de.active_state``).
    Tier 3 = m_Materials.Array.data[N] (the slot's entry added on the
              entity of the renderer the override targets —
              ``material_override_patches``; label key = FBX-internal
              material name at slot N).

    Source path is computed by walking up from ``prefab_path`` looking
    for the O3DE project root (``project.json``) and returning the
    file's project-relative path with original case. The pre-2026-05-31
    formula (``{asset_hint_root}/prefabs/<name>``) coupled the Source
    path to the lowercased asset-hint root, which worked on Windows by
    accident (case-insensitive FS) and broke on Linux/macOS.

    ``target`` is ``nested_prefab_target(...)``: the converted file and the
    entity map, a reference project's when one converted the prefab.
    Without it they are where this run writes ``prefab_path``."""
    from integrated_asset_processor import _project_relative_path
    # ``prefab_path`` is the Unity source file. The Source of an instance
    # names the CONVERTED prefab: a reference project's, or where this run
    # writes it. The engine wants one prefab named by one string wherever it
    # is nested, so this must be the spelling the scene converter uses for
    # the same file: its path from the O3DE project root, case kept.
    converted_prefab = target.converted if target is not None else worker.prefab_output_path(prefab_path)
    prefab_name = converted_prefab.name
    rel = _project_relative_path(converted_prefab)
    source_path = rel if rel else f"{worker.asset_hint_root}/prefabs/{prefab_name}"
    o3de_transform, _ = convert_to_o3de_coordinates(go.transform)
    euler             = quaternion_to_euler(o3de_transform.rotation)

    # PARENT RE-PARENT (always emitted).
    patches: List[Dict] = [
        {
            "op":    "replace",
            "path":  "/ContainerEntity/Components/TransformComponent/Parent Entity",
            "value": f"../{parent_entity_id}",
        }
    ]

    # TIER 1 — Transform overrides on the ContainerEntity.
    if any(abs(v) > 0.0001 for v in o3de_transform.position):
        for i, axis_val in enumerate(o3de_transform.position):
            patches.append({
                "op":    "replace",
                "path":  f"/ContainerEntity/Components/TransformComponent/Transform Data/Translate/{i}",
                "value": axis_val,
            })

    if any(abs(v) > 0.0001 for v in euler):
        for i, axis_val in enumerate(euler):
            patches.append({
                "op":    "replace",
                "path":  f"/ContainerEntity/Components/TransformComponent/Transform Data/Rotate/{i}",
                "value": axis_val,
            })

    # Scale: what the placement sets, on the instance's root entity.
    sidecar = target.entity_map if target is not None else load_entity_map_sidecar(worker, prefab_path)
    patches += instance_scale_patches(go, sidecar, generate_component_id(worker), worker.coverage.warn,
                                      lambda guid: entity_map_by_guid(worker, guid))

    # TIER 2 + TIER 3 — walk modifications by propertyPath.
    entity_aliases = (sidecar or {}).get("entity_aliases", {})
    material_slot_labels = (sidecar or {}).get("material_slot_labels", {})

    if go.prefab_modifications and not sidecar:
        worker.coverage.warn(
            f"No entity-map sidecar for source prefab '{prefab_name}' — "
            f"non-transform overrides on nested instance '{go.name}' cannot be targeted."
        )

    # Which of the instance's entities start active: what the placement
    # switches itself, and all of it off when it sits below an object that
    # is switched off. That reaches the prefabs nested in it as well.
    state, switched_objects = state_patches(sidecar, active_switches(go.prefab_modifications),
                                            go.file_id not in getattr(worker, "_inactive_ids", ()))
    patches += state

    # What this prefab adds onto the placed one's objects and the converter
    # has no counterpart for (a variant's scripts on its base): a note on
    # each such object's entity.
    added = go.component_data.get("added_unconverted")
    if added:
        patches += placement_note_patches(added, sidecar, lambda: generate_component_id(worker),
                                          PREFAB_NOTE_HEADING)

    # Transform overrides on objects inside the instance.
    patches += child_transform_patches(go.prefab_modifications, sidecar, go.name, worker.coverage.warn)

    # Overrides of the lights inside the instance.
    patches += light_override_patches(go.prefab_modifications, sidecar, worker.coverage)

    # Overrides of the meshes inside the instance.
    patches += mesh_override_patches(go.prefab_modifications, sidecar,
                                     getattr(worker, "model_hint_for", None), go.name, worker.coverage)

    # Material-slot overrides arrive as multiple property entries on the
    # same target. Collect them first to know the slot count per target.
    material_overrides: Dict[str, Dict[int, str]] = {}

    # Values of the rigid bodies inside the instance.
    patches += rigidbody_override_patches(go.prefab_modifications, sidecar, worker.coverage)

    for mod in go.prefab_modifications:
        prop_path = (mod.get('propertyPath') or '').strip()
        value     = mod.get('value', None)
        objref    = mod.get('objectReference') or {}
        target    = mod.get('target') or {}
        target_id = str(target.get('fileID', ''))

        if (overrides_a_light(mod, sidecar) or prop_path in ('m_Mesh', 'm_Enabled')
                or overrides_a_rigidbody(mod, sidecar)):
            continue
        if not_carried_reason(prop_path):
            worker.coverage.record_modification(prop_path, handled=False, example_value=value,
                                                not_carried=not_carried_reason(prop_path))
            continue

        # Transform/name overrides were already projected onto go.transform / go.name
        # and emitted above. Mark them as handled in the coverage tracker.
        if prop_path == 'm_Name' or prop_path.startswith(
            ('m_LocalPosition.', 'm_LocalRotation.', 'm_LocalScale.')
        ):
            worker.coverage.record_modification(prop_path, handled=True, example_value=value)
            continue

        # --- Tier 2: m_IsActive (on the GameObject) ---
        if prop_path == 'm_IsActive':
            worker.coverage.record_modification(prop_path, handled=target_id in switched_objects,
                                                example_value=value)
            continue

        # --- Tier 3: material slot override ---
        m = re.match(r'^m_Materials\.Array\.data\[(\d+)\]$', prop_path)
        if m:
            slot_idx = int(m.group(1))
            new_guid = objref.get('guid', '') if isinstance(objref, dict) else ''
            if not new_guid:
                worker.coverage.record_modification(prop_path, handled=False,
                                                     example_value="<no guid>")
                continue
            slot_map = material_overrides.setdefault(target_id, {})
            slot_map[slot_idx] = new_guid
            continue

        # Catch-all: unhandled override.
        worker.coverage.record_modification(
            prop_path, handled=False,
            example_value=value if value not in (None, '') else objref,
        )

    # Emit material slot patches now that we have all slots per target.
    patches += material_override_patches(
        material_overrides, sidecar, worker.material_hint_for, go.name, worker.coverage)

    # What the placement takes away: last, so nothing above patches what is gone.
    patches += removed_component_patches(go, sidecar, worker.coverage)

    # Sibling fields (added components / added GOs) — record and skip.
    for _ in go.prefab_added_components:    worker.coverage.record_added_component()
    for _ in go.prefab_added_gameobjects:   worker.coverage.record_added_gameobject()
    if go.prefab_added_components or go.prefab_added_gameobjects:
        worker.coverage.warn(
            f"Nested instance '{go.name}' has added components or "
            f"added GameObjects that are not yet propagated to O3DE patches."
        )

    return {
        "Source":  source_path,
        "Patches": patches,
    }


# =============================================================================
# WHAT A PLACEMENT TAKES AWAY, AND WHAT IT SETS ON A RIGID BODY
# =============================================================================

# Overrides that have nothing to be carried into, by the first part of their
# path, each with its reason. They are counted and named, not called unhandled.
NOT_CARRIED = {
    'm_RootOrder':                 "the object's place among its siblings",
    'm_LocalEulerAnglesHint':      "the Inspector's own display of a rotation",
    'm_ConstrainProportionsScale': "a switch of the Inspector",
    'm_StaticEditorFlags':         "Unity's static flags (batching, baked lighting, navigation)",
    'm_Layer':                     "Unity's layer; collision layers are set in the conversion project",
    'm_TagString':                 "Unity's tag",
    'm_Icon':                      "the object's icon in the Unity editor",
    'm_DynamicOccludee':           "Unity's occlusion culling",
    'm_StaticShadowCaster':        "Unity's shadow caching",
    'm_ScaleInLightmap':           "baked lighting",
    'm_ReceiveGI':                 "baked lighting",
    'm_LightProbeUsage':           "baked lighting",
    'm_ReflectionProbeUsage':      "reflection probes",
    'm_MotionVectors':             "a switch of Unity's renderer",
}

# A rigid body's values as Unity stores them, and as the rigid body component holds them.
RIGIDBODY_FIELDS = {
    'm_Mass':        ('Mass', float),
    'm_Drag':        ('Linear damping', float),
    'm_AngularDrag': ('Angular damping', float),
    'm_UseGravity':  ('Gravity Enabled', lambda value: str(value) != '0'),
    'm_IsKinematic': ('Kinematic', lambda value: str(value) != '0'),
}


def not_carried_reason(prop_path: str) -> str:
    """Why an override has nothing to be carried into; "" when it has."""
    return NOT_CARRIED.get((prop_path or '').split('.', 1)[0], "")


def overrides_a_rigidbody(mod: Dict, sidecar: Optional[Dict]) -> bool:
    """Whether an override names a rigid body of the source prefab."""
    owners = (sidecar or {}).get("rigidbody_owners") or {}
    return str((mod.get('target') or {}).get('fileID', '')) in owners


def rigidbody_override_patches(modifications: List[Dict], sidecar: Optional[Dict], coverage) -> List[Dict]:
    """The patches for the values a placement sets on the rigid bodies of
    its prefab: mass, damping, gravity, kinematic (``RIGIDBODY_FIELDS``). An
    override of anything else on a rigid body is counted as not carried."""
    sidecar = sidecar or {}
    owners, aliases = sidecar.get("rigidbody_owners") or {}, sidecar.get("entity_aliases") or {}
    patches = []
    for mod in modifications:
        target = str((mod.get('target') or {}).get('fileID', ''))
        if target not in owners:
            continue
        path, value = (mod.get('propertyPath') or '').strip(), mod.get('value')
        field, alias = RIGIDBODY_FIELDS.get(path), aliases.get(owners[target])
        if field is None or alias is None or value in (None, ''):
            coverage.record_modification(path, handled=False, example_value=value)
            continue
        patches.append({"op": "add",
                        "path": f"/Entities/{alias}/Components/EditorRigidBodyComponent/Configuration/{field[0]}",
                        "value": field[1](value)})
        coverage.record_modification(path, handled=True, example_value=value)
    return patches


def taken_away(go: GameObject, sidecar: Optional[Dict]) -> Tuple[List[str], Dict[str, bool]]:
    """What a placement takes away from its prefab: the file ids of the
    components it removes (``m_RemovedComponents``), and ``{file id:
    switched on}`` for the ones whose ``m_Enabled`` it sets. A light's
    switch is the lights' own matter (``light_override_patches``)."""
    removed = [str(reference.get('fileID', '')) for reference in go.prefab_removed_components
               if isinstance(reference, dict)]
    lights = (sidecar or {}).get("light_owners") or {}
    switched = {str((mod.get('target') or {}).get('fileID', '')): str(mod.get('value')) != '0'
                for mod in go.prefab_modifications if (mod.get('propertyPath') or '').strip() == 'm_Enabled'
                and str((mod.get('target') or {}).get('fileID', '')) not in lights}
    return removed, switched


def entity_path(alias: str) -> str:
    """Where an entity of a prefab is in the prefab's file: its container,
    or one of its entities."""
    return "/ContainerEntity" if alias == "ContainerEntity" else f"/Entities/{alias}"


def removed_component_patches(go: GameObject, sidecar: Optional[Dict], coverage) -> List[Dict]:
    """The patches for what a placement takes away from its prefab: the
    components it removes (``m_RemovedComponents``) and the ones it switches
    off (``m_Enabled`` set to 0). Both are components that are not there in
    O3DE, which has no such switch on a mesh or a collider.

      - a collider: its component leaves the entity it was written on (its
        object's, or the one above that hosts it), and that entity's static
        rigid body goes with the last collider it holds. (An older run gave
        some colliders an entity of their own: that entity goes.);
      - a mesh renderer, or the mesh filter beside it: the object's model
        and materials go.
    A component of another kind (a script, an animator) was never written,
    so there is nothing to take away; it counts as carried. One the entity
    map does not know (it lies in a prefab nested in the placed one) is
    counted as not carried.

    ``m_Enabled`` set to 1 on a collider or a renderer switches on what the
    prefab has off; that component was not written, and the override is
    counted as not carried.

    These patches belong at the end of a placement's patches: nothing may
    patch an entity or a component after it is gone."""
    sidecar = sidecar or {}
    colliders = sidecar.get("collider_owners") or {}
    aliases = sidecar.get("entity_aliases") or {}
    shown = sidecar.get("mesh_components") or {}
    owner_of_mesh = dict(sidecar.get("mesh_owners") or {})
    owner_of_mesh.update(sidecar.get("renderer_owners") or {})

    removed, switched = taken_away(go, sidecar)
    gone = list(dict.fromkeys(removed + [file_id for file_id, enabled in switched.items() if not enabled]))

    patches: List[Dict] = []
    carried, unshown = set(), set()
    for file_id in gone:
        where = colliders.get(file_id)
        owner = owner_of_mesh.get(file_id)
        if where is not None:
            if where.get("own"):
                # An older run gave the collider an entity of its own.
                patches.append({"op": "remove", "path": f"/Entities/{where['entity']}"})
            else:
                patches += [{"op": "remove", "path": f"{entity_path(where['entity'])}/Components/{component}"}
                            for component in where["components"]]
            carried.add(file_id)
        elif owner is not None and owner in aliases:
            if owner in shown and owner not in unshown:
                patches += [{"op": "remove", "path": f"/Entities/{aliases[owner]}/Components/{component}"}
                            for component in shown[owner]]
                unshown.add(owner)
            carried.add(file_id)
        elif _is_unwritten(file_id, sidecar):
            carried.add(file_id)

    # An entity left without a collider needs no static rigid body.
    for host in sidecar.get("static_body_entities") or []:
        held = {file_id for file_id, where in colliders.items() if where.get("entity") == host}
        if held and held <= set(gone):
            patches.append({"op": "remove", "path": f"{entity_path(host)}/Components/EditorStaticRigidBodyComponent"})
    # (An older run listed the objects whose own entity got one.)
    for object_id in sidecar.get("static_body_objects") or []:
        own = {file_id for file_id, where in colliders.items() if where["object"] == object_id}
        if own and own <= set(gone) and object_id in aliases:
            patches.append({"op": "remove",
                            "path": f"/Entities/{aliases[object_id]}/Components/EditorStaticRigidBodyComponent"})

    for file_id in removed:
        coverage.record_removed_component(carried=file_id in carried)
    for file_id, enabled in switched.items():
        handled = _is_unwritten(file_id, sidecar) or (not enabled and file_id in carried)
        coverage.record_modification('m_Enabled', handled=handled, example_value=int(enabled))
    return patches


def _is_unwritten(file_id: str, sidecar: Dict) -> bool:
    """Whether a component of the source prefab is one the converter writes
    nothing for: it is none of the colliders, renderers, filters, lights and
    rigid bodies the entity map knows. Then there is nothing to take away.
    A map without the lists of this version says nothing."""
    if "collider_owners" not in sidecar:
        return False
    known = set()
    for listed in ("collider_owners", "renderer_owners", "mesh_owners", "light_owners", "rigidbody_owners"):
        known.update(sidecar.get(listed) or {})
    return file_id not in known


def overridden_root_scale(modifications: List[Dict]) -> Dict[str, float]:
    """The scale a placement sets on its instance's own root, by Unity axis
    (``{"y": 3.0}``); empty when it sets none. Unity stores an axis only
    when the placement changes it."""
    from platforms.unity.prefab import root_override_target, targets_root

    root_target = root_override_target(modifications)
    overridden: Dict[str, float] = {}
    for modification in modifications:
        path = (modification.get('propertyPath') or '').strip()
        if path.startswith('m_LocalScale.') and path[-1] in "xyz" and targets_root(modification, root_target):
            try:
                overridden[path[-1]] = float(modification.get('value'))
            except (TypeError, ValueError):
                pass
    return overridden


def inside_transform_overrides(modifications: List[Dict], sidecar: Optional[Dict],
                               instance_name: str, warn) -> Tuple[Dict, Dict]:
    """What a placement sets on the transforms *inside* its prefab (a door
    moved in its frame, a trigger box sized to its room, a drawer of a
    cabinet nested two deep pulled open), as
    ``placement_scale.resolve_transform_overrides`` sorts them: the ones on
    the prefab's own objects and nested placements, and the ones further
    inside a nested placement. The placement's own root is not among them.
    A transform the prefab's entity map does not hold is reported through
    ``warn``."""
    from platforms.unity.prefab import root_override_target

    root_target = root_override_target(modifications)
    if root_target is None:
        return {}, {}       # nothing tells the instance's overrides from its objects'
    values_of: Dict[str, Dict[str, float]] = {}
    for mod in modifications:
        path = str(mod.get('propertyPath', '') or '')
        target = str((mod.get('target') or {}).get('fileID', ''))
        if target == root_target or not path.startswith(('m_LocalPosition.', 'm_LocalRotation.', 'm_LocalScale.')):
            continue
        try:
            values_of.setdefault(target, {})[path] = float(mod.get('value'))
        except (TypeError, ValueError):
            continue
    own, inner, unknown = resolve_transform_overrides(values_of, sidecar)
    for target in sorted(unknown):
        warn(f"Transform override on an object inside nested instance '{instance_name}' "
             f"(transform fileID={target}) not emitted — the source prefab's entity map "
             f"does not hold that object.")
    return own, inner


def root_scale_patches(unity, written, sidecar: Dict, component_id: int, instance_name: str, warn,
                       prefix: str = "") -> Optional[List[Dict]]:
    """The patches that give a placed prefab's root entity the scale
    ``unity`` (Unity's axes) where it stands at ``written`` now. ``prefix``
    is where the placed prefab is in the file that is patched ("" or
    ``/Instances/<alias>``). None when the scale cannot be written.

    A scale that is the same on all axes becomes the entity's
    ``UniformScale``; any other an ``EditorNonUniformScaleComponent`` on
    it, with the uniform scale set to one."""
    scale = (unity[0], unity[2], unity[1])                       # O3DE's axes
    # One number for all axes; a negative one is a mirror, which the
    # entity's uniform scale cannot hold.
    same_on_all_axes = max(scale) - min(scale) < 0.0001 and scale[0] > 0.0
    root_alias = sidecar.get("root_entity")
    components = f"{prefix}/Entities/{root_alias}/Components"
    uniform_path = f"{components}/TransformComponent/Transform Data/{UNIFORM_SCALE}"
    stretched = any(abs(factor - 1.0) > 1e-9 for factor in (sidecar.get("root_mesh_stretch") or []))
    if same_on_all_axes and not stretched:
        patches = [{"op": "add", "path": uniform_path, "value": scale[0]}]
        if max(written) - min(written) >= 0.0001 or min(written) <= 0.0:
            # The root stands at a scale by axis now: taken back.
            patches.append({"op": "add", "path": f"{components}/EditorNonUniformScaleComponent/NonUniformScale",
                            "value": [1.0, 1.0, 1.0]})
        return patches

    by_axis = instance_non_uniform_scale_patches(scale, sidecar, component_id, instance_name, warn, prefix)
    # The root entity's own uniform scale would multiply with the component's.
    return ([{"op": "add", "path": uniform_path, "value": 1.0}] + by_axis) if by_axis else None


def instance_scale_patches(go: GameObject, sidecar: Optional[Dict], component_id: int, warn,
                           nested_sidecar=None) -> List[Dict]:
    """The patches for the scale a placement gives its prefab, and for what
    it sets on the transforms inside it (``placement_scale``).
    ``nested_sidecar`` gives the entity map of a prefab by its guid, for
    the prefabs nested in the placed one.

    In Unity a placed prefab's root has the prefab root's own scale unless
    the placement overrides it, and it overrides axis by axis: an axis it
    does not name keeps the prefab's. The converted prefab's root entity
    carries the root's own scale already (``create_entity_recursive``), so a
    placement that names no axis writes nothing here.

    One that does replaces the root entity's scale with the result. A scale
    that is the same on all axes becomes the entity's ``UniformScale``; any
    other an ``EditorNonUniformScaleComponent`` on it, with the uniform
    scale set to one (``instance_non_uniform_scale_patches``). The container
    entity gets no scale: it would multiply with the root's own, where Unity
    replaces.

    ``sidecar`` is the source prefab's entity map (its root entity, the
    root's stored scale and mesh stretch). Without it only the container can
    be reached, and a scale that is the same on all axes is written there."""
    overridden = overridden_root_scale(go.prefab_modifications)
    # What a scale by axis above the placement hands down to it (Unity's
    # axes; `platforms.unity.scale_carry`). The engine passes none of it on.
    inherited = go.component_data.get("inherited_scale")
    sidecar = sidecar or {}
    stored = sidecar.get("root_scale") or [1.0, 1.0, 1.0]
    # What the placement sets on transforms inside its prefab. With the
    # prefab's objects known they are carried with the scale; without,
    # `child_transform_patches` writes what it can.
    inside, further = (inside_transform_overrides(go.prefab_modifications, sidecar, go.name, warn)
                       if sidecar.get("objects") else ({}, {}))
    # What the placement switches on or off: a collider of an object that
    # starts switched off stays on its object's entity. The colliders it
    # removes or switches off are taken from where the prefab holds them
    # (`removed_component_patches`): the scale does not move them first.
    switches = active_switches(go.prefab_modifications)
    removed, switched = taken_away(go, sidecar)
    gone = set(removed) | {file_id for file_id, enabled in switched.items() if not enabled}
    if not overridden and not inherited:
        if not inside and not further:
            return []
        return placement_scale_patches(stored, sidecar, lambda: generate_component_id(None), warn, go.name,
                                       overrides=inside, nested_sidecar=nested_sidecar, inner=further,
                                       switches=switches, gone=gone)
    unity = [overridden.get(axis, stored[index]) * (inherited[index] if inherited else 1.0)
             for index, axis in enumerate("xyz")]
    scale = (unity[0], unity[2], unity[1])                       # O3DE's axes
    # What the new scale means for the objects below the root, for every
    # object's colliders and for the placements nested in the prefab.
    carried = placement_scale_patches(unity, sidecar, lambda: generate_component_id(None), warn, go.name,
                                      overrides=inside, nested_sidecar=nested_sidecar, inner=further,
                                      switches=switches, gone=gone)

    if not sidecar.get("root_entity"):
        if max(scale) - min(scale) < 0.0001 and scale[0] > 0.0:
            return [{"op": "replace",
                     "path": f"/ContainerEntity/Components/TransformComponent/Transform Data/{UNIFORM_SCALE}",
                     "value": scale[0]}]
        return instance_non_uniform_scale_patches(scale, sidecar, component_id, go.name, warn)

    root = root_scale_patches(unity, stored, sidecar, component_id, go.name, warn)
    return (root + carried) if root is not None else []


def instance_non_uniform_scale_patches(scale, sidecar: Optional[Dict], component_id: int,
                                       instance_name: str, warn, prefix: str = "") -> List[Dict]:
    """The patch that gives a nested instance a non-uniform scale (O3DE
    axes): an ``EditorNonUniformScaleComponent`` added to the instance's
    root entity.

    The container entity cannot carry it: the engine applies a non-uniform
    scale to an entity's own mesh and shapes and passes nothing down. On the
    root entity it scales what the root shows, which is the whole of a
    prefab made of one object. For a prefab with more objects the ones below
    the root keep their size and place, and that is reported."""
    root_alias = (sidecar or {}).get("root_entity")
    if not root_alias:
        warn(f"Non-uniform scale on nested instance '{instance_name}' {tuple(scale)} not emitted — "
             f"the source prefab's entity map is not known.")
        return []
    # With the prefab's objects known, the objects below follow the scale and
    # the colliders of a scaled object move to the entity above that carries
    # none (`placement_scale`). Without them neither can be done, and an
    # older run's entity map may say its root carries a capsule or sphere
    # shape collider, which the engine refuses beside a non-uniform scale:
    carries = bool((sidecar or {}).get("objects"))
    if not carries and (sidecar or {}).get("root_refuses_non_uniform_scale"):
        warn(f"Non-uniform scale on nested instance '{instance_name}' {tuple(scale)} not emitted — "
             f"its root carries a capsule or sphere collider, which the engine does not allow "
             f"beside a non-uniform scale.")
        return []
    if not carries and len((sidecar or {}).get("entity_aliases") or {}) > 1:
        warn(f"Non-uniform scale on nested instance '{instance_name}' {tuple(scale)} is set on its root "
             f"only: O3DE does not pass a non-uniform scale down, so the objects below the root keep "
             f"their size and place.")
    # The root's own mesh stretch stays in the scale it is handed.
    stretch = (sidecar or {}).get("root_mesh_stretch") or [1.0, 1.0, 1.0]
    return [{
        "op":    "add",
        "path":  f"{prefix}/Entities/{root_alias}/Components/EditorNonUniformScaleComponent",
        "value": non_uniform_scale_component(
            component_id, [own * factor for own, factor in zip(scale, stretch)]),
    }]


def material_override_patches(material_overrides: Dict[str, Dict[int, str]], sidecar: Optional[Dict],
                              hint_for_guid, instance_name: str, coverage) -> List[Dict]:
    """The patches for an instance's material overrides.

    ``material_overrides`` is ``{target file id: {slot: material guid}}`` as
    Unity writes them: the target is the MeshRenderer inside the source
    prefab, the slot its place in the renderer's material list.
    ``sidecar`` is the source prefab's entity map, which says which entity
    was made of the object that carries that renderer and how the model
    names its material slots. ``hint_for_guid`` gives a converted material's
    hint (converting it if need be), or None.

    A slot is set by the model's label for it; slot 0 also sets the
    entity's default slot, which is what shows when a label is not found.
    The patch adds the slot's entry whole, so it lands whether the entity
    had a material there or not. What cannot be placed is reported to
    ``coverage``."""
    sidecar = sidecar or {}
    owners = sidecar.get("renderer_owners", {})
    aliases = sidecar.get("entity_aliases", {})
    labels = sidecar.get("material_slot_labels", {})
    slots_of = sidecar.get("material_slots", {})

    def not_placed(slot_map: Dict[int, str]) -> None:
        for slot, guid in slot_map.items():
            coverage.record_modification(f'm_Materials.Array.data[{slot}]', handled=False, example_value=guid)

    patches: List[Dict] = []
    for target_id, slot_map in material_overrides.items():
        owner = owners.get(target_id, target_id)        # an older map knows objects only
        alias = aliases.get(owner)
        if not alias or not slots_of.get(owner):
            coverage.warn(
                f"Material override on instance '{instance_name}' targets fileID={target_id}, "
                f"which is no renderer with materials in the source prefab's entity map — skipped.")
            not_placed(slot_map)
            continue

        slot_labels = labels.get(owner, []) or []
        base = f"/Entities/{alias}/Components/EditorMaterialComponent/Controller/Configuration"
        for slot, guid in sorted(slot_map.items()):
            hint = hint_for_guid(guid)
            if not hint:
                coverage.record_missing_material(guid)
                not_placed({slot: guid})
                continue
            entry = {"MaterialAsset": {"assetHint": hint}}
            label = slot_labels[slot] if slot < len(slot_labels) else ""
            if not label and slot != 0:
                coverage.warn(
                    f"Material override on instance '{instance_name}' slot {slot}: the source "
                    f"prefab's entity map names no label for that slot — skipped.")
                not_placed({slot: guid})
                continue
            if label:
                # A label goes into the path as one segment (JSON pointer escapes).
                segment = label.replace("~", "~0").replace("/", "~1")
                patches.append({"op": "add", "path": f"{base}/materialsByLabel/{segment}", "value": entry})
            if slot == 0:
                patches.append({"op": "add", "path": f"{base}/materials/{{}}", "value": entry})
            coverage.record_modification(f'm_Materials.Array.data[{slot}]', handled=True, example_value=hint)
    return patches


def mesh_override_patches(modifications: List[Dict], sidecar: Optional[Dict], model_hint_for,
                          instance_name: str, coverage) -> List[Dict]:
    """The patches for an instance's overrides of the meshes inside it.

    A prefab variant may show another mesh than the prefab it is made from
    (the NatureManufacture pack's `prefab_grass_03_3` shows a lower level of
    detail of the same model). Unity stores that as an override of
    ``m_Mesh`` on the MeshFilter inside the source prefab. ``sidecar`` is
    the source prefab's entity map, which says which entity was made of the
    object that carries that filter; ``model_hint_for(guid, file id, owner)``
    gives the model of a mesh reference, converting it if need be.

    The patch sets the entity's model whole. Its material slots keep the
    labels of the mesh it had: two meshes of one model file mostly share
    them. What cannot be placed is reported to ``coverage``."""
    sidecar = sidecar or {}
    owners, aliases = sidecar.get("mesh_owners", {}), sidecar.get("entity_aliases", {})
    patches: List[Dict] = []
    for modification in modifications:
        if (modification.get('propertyPath') or '').strip() != 'm_Mesh':
            continue
        reference = modification.get('objectReference') or {}
        alias = aliases.get(owners.get(str((modification.get('target') or {}).get('fileID', ''))))
        hint = (model_hint_for(reference.get('guid', ''), str(reference.get('fileID', '')), instance_name)
                if alias and reference.get('guid') and model_hint_for else None)
        if hint:
            patches.append({
                "op":    "add",
                "path":  f"/Entities/{alias}/Components/AZ::Render::EditorMeshComponent"
                         f"/Controller/Configuration/ModelAsset",
                "value": {"assetHint": hint},
            })
        coverage.record_modification('m_Mesh', handled=bool(hint), example_value=reference.get('guid', ''))
    return patches


def light_override_patches(modifications: List[Dict], sidecar: Optional[Dict], coverage) -> List[Dict]:
    """The patches for an instance's overrides of the lights inside it.

    Unity writes one modification per property (``m_Range``, ``m_Intensity``,
    ``m_Color.r``, ...), each naming the Light inside the source prefab.
    ``sidecar`` is that prefab's entity map: its ``light_owners`` say which
    entity and component each light was written on. What a property sets is
    the light processor's knowledge (``override_configuration``); a value is
    added whole, so it lands whether the prefab wrote one there or not.

    Every modification that names a known light is reported to ``coverage``
    here, used or not: the caller skips them (``overrides_a_light``)."""
    owners = (sidecar or {}).get("light_owners", {})
    by_light: Dict[str, Dict[str, object]] = {}
    for modification in modifications:
        if overrides_a_light(modification, sidecar):
            target_id = str((modification.get('target') or {}).get('fileID', ''))
            by_light.setdefault(target_id, {})[(modification.get('propertyPath') or '').strip()] = \
                modification.get('value')

    patches: List[Dict] = []
    for target_id, properties in by_light.items():
        record = owners[target_id]
        values, used = override_configuration(record, properties)
        base = f"/Entities/{record['entity']}/Components/{record['component']}/Controller/Configuration"
        for key, value in values.items():
            patches.append({"op": "add", "path": f"{base}/{key}", "value": value})
        for path, value in properties.items():
            coverage.record_modification(path, handled=path in used, example_value=value)
    return patches


def overrides_a_light(modification: Dict, sidecar: Optional[Dict]) -> bool:
    """Whether a modification names a light the source prefab's entity map
    knows (see ``light_override_patches``)."""
    target_id = str((modification.get('target') or {}).get('fileID', ''))
    return target_id in (sidecar or {}).get("light_owners", {})


def child_transform_patches(modifications: List[Dict], sidecar: Optional[Dict],
                            instance_name: str, warn) -> List[Dict]:
    """The patches for an instance's transform overrides that target an
    object *inside* it (a door moved in its frame), not the instance itself.

    ``sidecar`` is the source prefab's entity map: it says which entity was
    made of the object that owns the targeted transform. A position is
    patched one axis at a time (Unity ``x, y, z`` is O3DE ``x, z, y``); every
    entity is written with a ``Translate``, so the path exists. A rotation
    can only be set whole, so it needs all four numbers of the override; a
    scale is set when it is the same on all three axes. What cannot be
    placed is reported through ``warn``.

    This is what an entity map of an older run allows. With the prefab's
    objects known (``objects``), the overrides are carried with the
    placement's scale instead, each object's own transform taken with the
    new values in place (``instance_scale_patches``), and this writes
    nothing."""
    from platforms.unity.prefab import root_override_target

    if (sidecar or {}).get("objects"):
        return []
    root_target = root_override_target(modifications)
    if root_target is None:
        return []           # nothing tells the instance's overrides from its objects'

    values_of: Dict[str, Dict[str, float]] = {}
    for mod in modifications:
        path   = str(mod.get('propertyPath', '') or '')
        target = str((mod.get('target') or {}).get('fileID', ''))
        if target != root_target and path.startswith(('m_LocalPosition.', 'm_LocalRotation.', 'm_LocalScale.')):
            try:
                values_of.setdefault(target, {})[path] = float(mod.get('value'))
            except (TypeError, ValueError):
                continue

    owners  = (sidecar or {}).get("transform_owners", {})
    aliases = (sidecar or {}).get("entity_aliases", {})
    patches: List[Dict] = []
    for target, values in values_of.items():
        alias = aliases.get(owners.get(target, ""))
        if not alias:
            warn(f"Transform override on an object inside nested instance '{instance_name}' "
                 f"(transform fileID={target}) not emitted — the source prefab's entity map "
                 f"does not hold that object.")
            continue
        base = f"/Entities/{alias}/Components/TransformComponent/Transform Data"

        for axis, index in (("x", 0), ("y", 2), ("z", 1)):
            if f"m_LocalPosition.{axis}" in values:
                patches.append({"op": "replace", "path": f"{base}/Translate/{index}",
                                "value": values[f"m_LocalPosition.{axis}"]})

        rotation = [values.get(f"m_LocalRotation.{axis}") for axis in "xyzw"]
        if all(value is not None for value in rotation):
            converted, _ = convert_to_o3de_coordinates(Transform(rotation=tuple(rotation)))
            patches.append({"op": "add", "path": f"{base}/Rotate",
                            "value": quaternion_to_euler(converted.rotation)})
        elif any(value is not None for value in rotation):
            warn(f"Rotation override on an object inside nested instance '{instance_name}' "
                 f"holds only part of the rotation — not emitted.")

        scale = [values.get(f"m_LocalScale.{axis}") for axis in "xyz"]
        if all(value is not None for value in scale) and max(scale) - min(scale) < 0.0001:
            patches.append({"op": "add", "path": f"{base}/{UNIFORM_SCALE}", "value": scale[0]})
        elif any(value is not None for value in scale):
            warn(f"Scale override on an object inside nested instance '{instance_name}' "
                 f"is not one scale for all axes — not emitted.")
    return patches


def make_bare_entity(worker, entity_id: str, name: str,
                      parent_entity_id: str) -> Dict:
    """Create a minimal O3DE entity (for child collider entities)."""
    return {
        "Id":   entity_id,
        "Name": name,
        "Components": {
            "TransformComponent": {
                "$type": "{27F1E1A1-8D9D-4C3B-BD3A-AFB9762449C0} TransformComponent",
                "Id": generate_component_id(worker),
                "Parent Entity": parent_entity_id,
            },
            "EditorDisabledCompositionComponent": {
                "$type": "EditorDisabledCompositionComponent",
                "Id": generate_component_id(worker),
            },
            "EditorEntityIconComponent": {
                "$type": "EditorEntityIconComponent",
                "Id": generate_component_id(worker),
            },
            "EditorInspectorComponent": {
                "$type": "EditorInspectorComponent",
                "Id": generate_component_id(worker),
            },
            "EditorLockComponent": {
                "$type": "EditorLockComponent",
                "Id": generate_component_id(worker),
            },
            "EditorOnlyEntityComponent": {
                "$type": "EditorOnlyEntityComponent",
                "Id": generate_component_id(worker),
            },
            "EditorPendingCompositionComponent": {
                "$type": "EditorPendingCompositionComponent",
                "Id": generate_component_id(worker),
            },
            "EditorVisibilityComponent": {
                "$type": "EditorVisibilityComponent",
                "Id": generate_component_id(worker),
            },
        },
    }


# ---------------------------------------------------------------------------
# Recursive entity walker
# ---------------------------------------------------------------------------

def create_entity_recursive(worker, go: GameObject, all_game_objects: Dict,
                             entities_dict: Dict, instances_dict: Dict,
                             entity_id_map: Dict,
                             material_mapping: Dict, mesh_mapping: Dict,
                             fbx_material_labels: Dict[str, List[str]],
                             parent_entity_id: str = None) -> str:
    """Recursively create entities or instances in JSON format."""
    # Check if this is a prefab instance.
    if go.is_prefab_instance and go.prefab_source_guid:
        instance_id = f"Instance_[{worker.entity_id_counter}]"
        worker.entity_id_counter += 1

        # The converted prefab this one nests: a reference project's, or
        # this project's own (``nested_prefab_target``).
        prefab_path = worker.asset_db.resolve_guid(go.prefab_source_guid)
        target = nested_prefab_target(worker, go.prefab_source_guid)
        if target is not None:
            # Create instance entry.
            instances_dict[instance_id] = create_nested_prefab_instance(
                worker, go, prefab_path, parent_entity_id, target=target,
            )
            if getattr(worker, "trace", None) is not None:
                worker.trace.record_instance(go, instance_id, prefab_path or target.converted,
                                             instances_dict[instance_id])
            if hasattr(worker, "_nested_records"):
                nested_map = target.entity_map
                worker._nested_records[go.file_id] = dict(
                    nested_record(go.file_id, go.parent_id, instance_id, nested_map,
                                  active_switches(go.prefab_modifications)),
                    **nested_placement_facts(go, overridden_root_scale(go.prefab_modifications), nested_map))
            return f"{instance_id}/ContainerEntity"
        # Converted nowhere: an empty entity with a note stands in its place,
        # and the coverage names it (an instance would name a file that
        # does not exist, and the engine would not load the prefab).
        note_missing_nested_prefab(worker, go, prefab_path)

    entity_id = generate_entity_id(worker)
    entity_id_map[go.file_id] = entity_id

    o3de_transform, needs_nonuniform = convert_to_o3de_coordinates(go.transform)

    # Use provided parent_entity_id or look up from entity_id_map.
    if parent_entity_id is None:
        if go.parent_id and go.parent_id in entity_id_map:
            parent_entity_id = entity_id_map[go.parent_id]
        else:
            parent_entity_id = ""

    # Where a prefab's root stands is not the prefab's to say: whoever
    # places it gives its position and rotation (Unity stores both on every
    # placement), and the container entity carries them. So the root
    # entity's own position and rotation are left out.
    #
    # Its scale is kept. A placement only stores a scale it changes; one
    # that changes nothing has the prefab root's own (a rock saved at twice
    # its model's size is that large wherever it is placed).
    is_prefab_root = (parent_entity_id == "ContainerEntity")
    transform_rule = "axis_swap"        # for the conversion trace
    if is_prefab_root and (
        any(abs(v) > 0.0001 for v in o3de_transform.position)
        or any(abs(v) > 0.0001 for v in quaternion_to_euler(o3de_transform.rotation))
    ):
        worker.log(
            f"  [Transform] Leaving out the root's position and rotation on "
            f"'{go.name}' (pos={o3de_transform.position}) — a prefab is "
            f"placed by whoever instances it, on the ContainerEntity."
        )
        o3de_transform   = Transform((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), o3de_transform.scale)
        transform_rule   = "root_discarded"

    o3de_transform, needs_nonuniform = with_mesh_stretch(go, o3de_transform, needs_nonuniform)
    o3de_transform = with_light_turn(go, o3de_transform, needs_nonuniform,
                                     getattr(worker, "options", None))

    entity = {
        "Id":   entity_id,
        "Name": go.name,
        "Components": {
            "EditorDisabledCompositionComponent": {
                "$type": "EditorDisabledCompositionComponent",
                "Id": generate_component_id(worker),
            },
            "EditorEntityIconComponent": {
                "$type": "EditorEntityIconComponent",
                "Id": generate_component_id(worker),
            },
            "EditorInspectorComponent": {
                "$type": "EditorInspectorComponent",
                "Id": generate_component_id(worker),
            },
            "EditorLockComponent": {
                "$type": "EditorLockComponent",
                "Id": generate_component_id(worker),
            },
            "EditorPendingCompositionComponent": {
                "$type": "EditorPendingCompositionComponent",
                "Id": generate_component_id(worker),
            },
            "EditorVisibilityComponent": {
                "$type": "EditorVisibilityComponent",
                "Id": generate_component_id(worker),
            },
        },
    }

    # Add TransformComponent.
    transform_component = {
        "$type": "{27F1E1A1-8D9D-4C3B-BD3A-AFB9762449C0} TransformComponent",
        "Id": generate_component_id(worker),
        "Parent Entity": parent_entity_id,
    }

    # Convert quaternion to Euler for rotation check.
    euler = quaternion_to_euler(o3de_transform.rotation)

    # Add Transform Data only if entity has non-default transform.
    has_rotation    = any(abs(v) > 0.0001 for v in euler)
    has_scale       = not needs_nonuniform and abs(o3de_transform.scale[0] - 1.0) > 0.0001

    # The position is always written, also when it is zero: a prefab that
    # nests this one may move the object, and a patch can replace one axis
    # of a position only where the position exists (`child_transform_patches`).
    transform_data: Dict = {"Translate": list(o3de_transform.position)}
    if has_rotation:
        transform_data["Rotate"] = euler
    if has_scale:
        transform_data[UNIFORM_SCALE] = o3de_transform.scale[0]
    transform_component["Transform Data"] = transform_data

    entity["Components"]["TransformComponent"] = transform_component

    if needs_nonuniform:
        entity["Components"]["EditorNonUniformScaleComponent"] = non_uniform_scale_component(
            generate_component_id(worker), o3de_transform.scale)
        # The engine applies this scale to the entity's own mesh and shapes
        # only. Unity scales everything below as well: the parser has carried
        # it down to the objects below already (`platforms.unity.scale_carry`).

    # In the file's entities before its children are written: a child's
    # collider may go on it (`colliders.host_of`).
    entities_dict[entity_id] = entity

    # Component Processors — emit phase (mesh, material, physics, …).
    # Each processor runs in WEIGHT order and may add child entities.
    ctx = ProcessingContext(
        material_mapping      = material_mapping,
        mesh_mapping          = mesh_mapping,
        fbx_material_labels   = fbx_material_labels,
        collider_pxmesh_mapping = getattr(worker, "_collider_pxmesh_mapping", {}),
        collision_config      = getattr(worker, "_collision_config_mapping", {}),
        entities_dict         = entities_dict,
        entity_id_map         = entity_id_map,
        generate_component_id = (lambda: generate_component_id(worker)),
        generate_entity_id    = (lambda: generate_entity_id(worker)),
        make_bare_entity      = (lambda eid, name, parent:
                                  make_bare_entity(worker, eid, name, parent)),
        log                   = worker.log,
        stats                 = worker.stats,
        container             = getattr(worker, "_container", None),
        inactive_ids          = getattr(worker, "_inactive_ids", set()),
    )

    # For the conversion trace: which processor added which component or
    # child entity, and whether one of them rewrote the transform.
    trace = getattr(worker, "trace", None)
    component_owner: Dict[str, str] = {}
    child_owner: Dict[str, str] = {}
    transform_modified_by = ""

    made_child_ids: List[str] = []
    for processor in worker.component_processors:
        keys_before = set(entity["Components"])
        transform_before = json.dumps(entity["Components"]["TransformComponent"], sort_keys=True) \
            if trace is not None else ""
        child_ids = processor.emit(go, entity, ctx)
        made_child_ids.extend(child_ids)
        if trace is not None:
            owner = type(processor).__name__
            for key in set(entity["Components"]) - keys_before:
                component_owner[key] = owner
            for child_id in child_ids:
                child_owner[child_id] = owner
            if json.dumps(entity["Components"]["TransformComponent"], sort_keys=True) != transform_before:
                transform_modified_by = owner

    if trace is not None:
        trace.record_entity(go, entity, transform_rule, component_owner, child_owner,
                            transform_modified_by)

    # Child entities: GO children + any a processor made (a spot light's).
    child_order: List[str] = []
    for child_id in go.children_ids:
        if child_id in all_game_objects:
            child_entity_id = create_entity_recursive(
                worker, all_game_objects[child_id], all_game_objects,
                entities_dict, instances_dict, entity_id_map,
                material_mapping, mesh_mapping, fbx_material_labels,
                entity_id,
            )
            if child_entity_id:
                child_order.append(child_entity_id)

    child_order.extend(made_child_ids)

    # The entities the processors made beside this one (a light on a
    # child), for the entity map; and the object's active state.
    if made_child_ids:
        getattr(worker, "_extra_entities", {}).setdefault(go.file_id, []).extend(made_child_ids)
    if go.file_id in getattr(worker, "_inactive_ids", ()):
        mark_inactive(entity)
        for child_id in made_child_ids:
            mark_inactive(entities_dict[child_id])

    if child_order:
        entity["Components"]["EditorEntitySortComponent"] = {
            "$type": "EditorEntitySortComponent",
            "Id": generate_component_id(worker),
            "Child Entity Order": child_order,
        }

    return entity_id
