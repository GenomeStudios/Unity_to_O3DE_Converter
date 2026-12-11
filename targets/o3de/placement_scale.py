"""
=============================================================================
A PLACEMENT'S SCALE, CARRIED INTO THE PLACED PREFAB  (targets.o3de.placement_scale)
=============================================================================

A placement may give its prefab a scale of its own: a cabinet mirrored to
stand against the other wall, a wall stretched to close a gap. In Unity that
scale is the root's, and reaches everything below it. A converted prefab was
written for the root's own scale, and O3DE makes less of another one:

  - a scale that differs by axis sits in a component on the root entity and
    reaches nothing below it (``platforms.unity.scale_carry``);
  - a primitive collider on an entity with a scale by axis becomes the
    engine's convex approximation, and under a mirror no shape at all.

So a placement whose scale is not the prefab's own patches the placed prefab
as if it had been written for that scale:

  - every object below the root gets the place, rotation and scale the scale
    carry gives it under the new root scale;
  - every object's box, sphere and capsule colliders are laid out again by
    the collider writer's rules for the scale their entity now has: one whose
    entity gains a scale by axis moves to the entity above that carries none
    (the container, under a stretched or mirrored placement), and the
    difference to what the prefab holds becomes patches of components. No
    entity is made for a collider.

The same goes for what a placement sets on a transform *inside* its prefab:
a trigger box sized to its room, a lamp's light turned, a drawer pulled
open. The object's own transform is taken with that value in place, the
scales are carried down anew, and what comes out differently is patched.

And it goes through the prefabs nested in the placed one: a nested
placement's place and rotation are patched on its container
(``/Instances/<alias>/ContainerEntity``), and when the scale its root
stands at changes, the nested prefab is patched the same way, one level
down.

What this takes is kept in the prefab's entity map, under ``objects``
(``object_records``): each object's own transform as Unity stores it, its
parent, and its colliders as parsed; and under ``nested`` what is known of
each placement in it (``nested_placement_facts``).
"""

from __future__ import annotations

import copy
import json
from typing import Callable, Dict, List, Optional, Set, Tuple

import matrix3
from platforms.unity.components import colliders
from platforms.unity.scale_carry import carry_scales_down
from platforms.unity.types import GameObject, Transform
from targets.o3de.active_state import states, structure_of, switched

SCALE_COMPONENT = 'EditorNonUniformScaleComponent'

# Numbers within this of each other are one number in a patch.
SAME = 1e-6


# =============================================================================
# WHAT THE ENTITY MAP KEEPS
# =============================================================================

def object_records(game_objects: Dict, entity_id_map: Dict[str, str],
                   collision_config: Optional[Dict] = None) -> Dict[str, Dict]:
    """``{object file id: what a placement needs to know of it}`` for every
    object of a prefab that has an entity, and every placement nested in it:

      - ``parent``: its parent's file id (None for the root);
      - ``position``, ``rotation``, ``scale``: its own transform as Unity
        stores it, before any scale was carried down to it;
      - ``placement``: whether it is a nested placement, not an object;
      - ``mesh_stretch``, ``light_turn``: what the writer worked into its
        entity's transform beside the object's own;
      - ``colliders``: its colliders as parsed, each with where it was
        written; ``collision``: its collision layer and group; ``dynamic``:
        whether it has a dynamic rigid body, which keeps its colliders."""
    records: Dict[str, Dict] = {}
    for go in game_objects.values():
        if go.file_id not in entity_id_map and not go.is_prefab_instance:
            continue
        own = go.component_data.get("own_transform") or go.transform
        parent = go.parent_id if go.parent_id in game_objects else None
        records[str(go.file_id)] = {
            "name":         go.name,
            "parent":       str(parent) if parent is not None else None,
            "position":     [float(value) for value in own.position],
            "rotation":     [float(value) for value in own.rotation],
            "scale":        [float(value) for value in own.scale],
            "placement":    bool(go.is_prefab_instance),
            "mesh_stretch": [float(value) for value in go.component_data.get("mesh_stretch") or []],
            "light_turn":   bool(go.component_data.get("light_turns_entity")),
            "colliders":    json.loads(json.dumps(go.colliders)),
            "collision":    (collision_config or {}).get(str(go.file_id)),
            "dynamic":      bool(go.has_rigidbody),
        }
    return records


# =============================================================================
# THE PATCHES
# =============================================================================

def nested_placement_facts(go: GameObject, root_scale_overrides: Dict[str, float],
                           sidecar: Optional[Dict]) -> Dict:
    """What a prefab's entity map keeps of a placement in it, beside its
    structure (``active_state.nested_record``), for a placement of the
    prefab that moves or scales it:

      ``source_guid``     the guid of the prefab it places
      ``root_scale``      the scale it sets on its root, by Unity axis
      ``root_transform``  the id the prefab has for the placed root's
                          transform: an override names the root by it
      ``transforms``      {the id the prefab has for a transform inside the
                          placement, at any depth: the id the placed prefab
                          has for it}
    """
    from platforms.unity.model_import import instance_object_id

    sidecar = sidecar or {}
    root = next((object_id for object_id, alias in (sidecar.get("entity_aliases") or {}).items()
                 if alias == sidecar.get("root_entity")), None)
    transform = next((transform_id for transform_id, owner in (sidecar.get("transform_owners") or {}).items()
                      if owner == root), None)
    # Every transform the placed prefab knows: its own objects', and the ones
    # of the prefabs nested in it, by the ids it has for those.
    inside = list(sidecar.get("transform_owners") or {})
    for record in (sidecar.get("nested") or {}).values():
        inside += list(record.get("transforms") or {})
    transforms: Dict[str, str] = {}
    try:
        root_transform = instance_object_id(go.file_id, transform) if transform else ""
        transforms = {instance_object_id(go.file_id, known): known for known in inside}
    except ValueError:
        root_transform = ""
    return {"source_guid": go.prefab_source_guid or "", "root_scale": dict(root_scale_overrides),
            "root_transform": root_transform, "transforms": transforms}


def resolve_transform_overrides(values_by_transform: Dict[str, Dict[str, float]],
                                sidecar: Optional[Dict]) -> Tuple[Dict, Dict, List[str]]:
    """Whose transform each override of a placement names, by the placed
    prefab's entity map:

      - ``{id of an object of the prefab, or of a placement nested in it
        (for that placement's root): values}``;
      - ``{id of a nested placement: {the id its prefab has for the
        transform: values}}`` for a transform further inside, to be
        resolved again one prefab down;
      - the transform ids the entity map does not hold."""
    sidecar = sidecar or {}
    owners = sidecar.get("transform_owners") or {}
    records = sidecar.get("objects") or {}
    nested = sidecar.get("nested") or {}
    own: Dict[str, Dict[str, float]] = {}
    inner: Dict[str, Dict[str, Dict[str, float]]] = {}
    unknown: List[str] = []
    for transform_id, values in values_by_transform.items():
        if owners.get(transform_id) in records:
            own.setdefault(owners[transform_id], {}).update(values)
            continue
        for placement, record in nested.items():
            if transform_id == record.get("root_transform") and placement in records:
                own.setdefault(placement, {}).update(values)
                break
            if transform_id in (record.get("transforms") or {}):
                inner.setdefault(placement, {}).setdefault(record["transforms"][transform_id], {}).update(values)
                break
        else:
            unknown.append(transform_id)
    return own, inner, unknown


def entity_of_transform(sidecar: Optional[Dict], transform_id: str,
                        nested_sidecar: Optional[Callable[[str], Optional[Dict]]] = None) -> str:
    """The entity made of the object a transform belongs to, as an entity
    reference reads it from outside a placement of the prefab:
    ``Entity_[m]``, or ``Instance_[k]/Entity_[m]`` for an object of a prefab
    nested in it. "" when the entity map holds no such transform."""
    sidecar = sidecar or {}
    alias = (sidecar.get("entity_aliases") or {}).get((sidecar.get("transform_owners") or {}).get(transform_id, ""))
    if alias:
        return alias
    for record in (sidecar.get("nested") or {}).values():
        inside = (record.get("transforms") or {}).get(transform_id)
        if inside is None:
            continue
        source = nested_sidecar(record.get("source_guid", "")) if nested_sidecar else None
        below = entity_of_transform(source, inside, nested_sidecar)
        return f"{record['alias']}/{below}" if below else ""
    return ""


def placement_scale_patches(root_scale, sidecar: Optional[Dict], generate_component_id: Callable[[], int],
                            warn: Callable[[str], None], placement_name: str = "",
                            overrides: Optional[Dict[str, Dict[str, float]]] = None,
                            written_scale=None, prefix: str = "",
                            nested_sidecar: Optional[Callable[[str], Optional[Dict]]] = None,
                            inner: Optional[Dict[str, Dict[str, Dict[str, float]]]] = None,
                            switches: Optional[Dict[str, bool]] = None,
                            gone: Optional[Set[str]] = None) -> List[Dict]:
    """The patches that make a placed prefab what it would be had it been
    written for ``root_scale`` (Unity's axes) instead of its root's own,
    and with the transform values of ``overrides`` in place: the transforms
    of the objects below the root, every object's primitive colliders, and
    the placements nested in it. The root entity's own scale is not among
    them (``prefab_writer.instance_scale_patches`` writes it).

      ``overrides``       {id of an object, or of a placement nested in the
                          prefab: {Unity property path: value}}
      ``written_scale``   the root scale the placed prefab stands at before
                          these patches: its own, unless the prefab that
                          nests it gave it another
      ``prefix``          where the placed prefab is in the file that is
                          patched: "" or ``/Instances/<alias>``
      ``nested_sidecar``  the entity map of a prefab by its guid, for the
                          prefabs nested in this one
      ``inner``           overrides of transforms further inside a nested
                          placement (``resolve_transform_overrides``)
      ``switches``        the placement's own ``m_IsActive`` overrides
                          (``active_state.active_switches``): a collider of
                          an object that starts switched off stays on its
                          object's entity
      ``gone``            the file ids of the colliders the placement
                          removes or switches off: they are taken from where
                          the prefab holds them (``prefab_writer.
                          removed_component_patches``), and left alone here

    Empty when the prefab's entity map holds no ``objects`` (an older run),
    or when nothing comes out differently."""
    sidecar = sidecar or {}
    overrides = overrides or {}
    inner = inner or {}
    records = sidecar.get("objects") or {}
    aliases = sidecar.get("entity_aliases") or {}
    root_id = next((object_id for object_id, record in records.items()
                    if record["parent"] is None and aliases.get(object_id) == sidecar.get("root_entity")), None)
    if root_id is None:
        return []

    stored = list(written_scale or sidecar.get("root_scale") or [1.0, 1.0, 1.0])
    # The engine passes a scale that is one positive number down itself; only
    # a collider on the container stands outside the root and misses it.
    on_container = any((collider.get("emitted") or {}).get("entity") == "ContainerEntity"
                       for record in records.values() for collider in record["colliders"])
    if (_is_one_positive_number(stored) and _is_one_positive_number(root_scale) and not overrides and not inner
            and not on_container):
        return []
    written = _carried(records, root_id, stored, {})
    wanted = _carried(records, root_id, root_scale, overrides)
    # Which objects start active: in the prefab's file, and in this placement.
    structure = structure_of(sidecar)
    started = states(structure)
    placed = states(switched(structure, switches)[0]) if switches else started

    patches: List[Dict] = []
    left_behind = []
    fields_before: Dict[str, Dict] = {}
    fields_after: Dict[str, Dict] = {}
    for object_id, record in records.items():
        before = fields_before[object_id] = _entity_fields(written[object_id], record)
        after = fields_after[object_id] = _entity_fields(wanted[object_id], record)
        if record["placement"]:
            nested = _nested_patches(prefix, (sidecar.get("nested") or {}).get(object_id), record,
                                     written[object_id], before, wanted[object_id], after,
                                     overrides.get(object_id) or {}, inner.get(object_id) or {},
                                     nested_sidecar, generate_component_id, warn)
            if nested is None:
                left_behind.append(record["name"])
            else:
                patches += nested
            continue
        alias = aliases.get(object_id)
        if alias is not None and object_id != root_id:
            patches += _transform_patches(prefix, alias, before, after, generate_component_id)
    patches += _collider_patches(prefix, sidecar, root_id, fields_before, fields_after, started, placed,
                                 generate_component_id, warn, placement_name, gone or set())
    if left_behind:
        warn(f"The placement '{placement_name}' moves or scales placements nested in its prefab "
             f"({', '.join(sorted(set(left_behind))[:4])}) whose prefab's entity map is not known: "
             f"those keep their size and place.")
    return patches


# =============================================================================
# A PLACEMENT NESTED IN THE PLACED PREFAB
# =============================================================================

def _nested_patches(prefix: str, nested: Optional[Dict], record: Dict, go_before: GameObject, before: Dict,
                    go_after: GameObject, after: Dict, own_overrides: Dict[str, float],
                    inside_overrides: Dict[str, Dict[str, float]],
                    nested_sidecar: Optional[Callable[[str], Optional[Dict]]],
                    generate_component_id: Callable[[], int], warn: Callable[[str], None]) -> Optional[List[Dict]]:
    """The patches for one placement nested in the placed prefab: its place
    and rotation on its container, and - when the scale its root stands at
    changes, or a transform inside it is overridden (``inside_overrides``,
    by the ids its own prefab has) - its root's scale and everything that
    follows inside. None when something changes and the nested prefab is
    not known."""
    from targets.o3de import prefab_writer as writer

    source = nested_sidecar(nested.get("source_guid", "")) if nested and nested_sidecar else None
    if nested is None:
        return [] if _same(before, after) and not own_overrides and not inside_overrides else None

    inside = f"{prefix}/Instances/{nested['alias']}"
    data = f"{inside}/ContainerEntity/Components/TransformComponent/Transform Data"
    patches: List[Dict] = []
    # The container's place and rotation, written as its placement writes them.
    for field, key in (("Translate", "translate"), ("Rotate", "rotate")):
        if not _same(before[key], after[key]):
            patches += [{"op": "replace", "path": f"{data}/{field}/{index}", "value": value}
                        for index, value in enumerate(after[key])]

    scale_before = _placed_root_scale(nested, source, go_before, {})
    scale_after = _placed_root_scale(nested, source, go_after, own_overrides)
    rescaled = not _same(scale_before, scale_after)
    if not rescaled and not inside_overrides:
        return patches
    if source is None:
        return None
    root = writer.root_scale_patches(scale_after, scale_before, source, generate_component_id(),
                                     record["name"], warn, inside) if rescaled else []
    own, further, unknown = resolve_transform_overrides(inside_overrides, source)
    for transform_id in unknown:
        warn(f"Transform override on an object inside '{record['name']}' (transform fileID={transform_id}) "
             f"not emitted: its prefab's entity map does not hold that object.")
    return patches + (root or []) + placement_scale_patches(
        scale_after, source, generate_component_id, warn, record["name"], overrides=own,
        written_scale=scale_before, prefix=inside, nested_sidecar=nested_sidecar, inner=further)


def _placed_root_scale(nested: Dict, source: Optional[Dict], go: GameObject,
                       own_overrides: Dict[str, float]) -> List[float]:
    """The scale a nested placement's root stands at (Unity's axes): what
    the placement sets, else the placed prefab's own, times what it
    inherits from a scale by axis above it."""
    stored = (source or {}).get("root_scale") or [1.0, 1.0, 1.0]
    overridden = dict(nested.get("root_scale") or {})
    overridden.update({path[-1]: value for path, value in own_overrides.items() if path.startswith("m_LocalScale.")})
    inherited = go.component_data.get("inherited_scale") or (1.0, 1.0, 1.0)
    return [float(overridden.get(axis, stored[index])) * float(inherited[index]) for index, axis in enumerate("xyz")]


# =============================================================================
# THE PREFAB'S OBJECTS UNDER ONE ROOT SCALE
# =============================================================================

def _carried(records: Dict[str, Dict], root_id: str, root_scale,
             overrides: Dict[str, Dict[str, float]]) -> Dict[str, GameObject]:
    """The prefab's objects with their transforms as the scale carry leaves
    them when the root's own scale is ``root_scale`` and the objects named
    in ``overrides`` have those values in their own transforms. (A nested
    placement's scale is not its transform's: ``_placed_root_scale``.)"""
    objects: Dict[str, GameObject] = {}
    for object_id, record in records.items():
        own = {"m_LocalPosition": list(record["position"]), "m_LocalRotation": list(record["rotation"]),
               "m_LocalScale": list(root_scale if object_id == root_id else record["scale"])}
        for path, value in (overrides.get(object_id) or {}).items():
            field, _, axis = path.partition(".")
            if field in own and axis in ("x", "y", "z", "w") and "xyzw".index(axis) < len(own[field]) \
                    and not (record["placement"] and field == "m_LocalScale"):
                own[field]["xyzw".index(axis)] = float(value)
        go = GameObject(file_id=object_id, name=record["name"], parent_id=record["parent"],
                        transform=Transform(tuple(own["m_LocalPosition"]), tuple(own["m_LocalRotation"]),
                                            tuple(float(value) for value in own["m_LocalScale"])),
                        is_prefab_instance=record["placement"])
        go.colliders = copy.deepcopy(record["colliders"])
        if record["mesh_stretch"]:
            go.component_data["mesh_stretch"] = list(record["mesh_stretch"])
        objects[object_id] = go
    for go in objects.values():
        if go.parent_id in objects:
            objects[go.parent_id].children_ids.append(go.file_id)
    carry_scales_down(objects)
    return objects


def _entity_fields(go: GameObject, record: Dict) -> Dict:
    """What the prefab writer puts into an object's entity for its
    transform: the position, the rotation as Euler angles, and the scale as
    one number or, when it differs by axis, as three (O3DE's axes)."""
    from platforms.unity.components.light import SPOT_TURN_MATRIX
    from targets.o3de import prefab_writer as writer

    converted, by_axis = writer.convert_to_o3de_coordinates(go.transform)
    converted, by_axis = writer.with_mesh_stretch(go, converted, by_axis)
    rotation = converted.rotation
    if record["light_turn"] and not by_axis:
        turned = matrix3.mat_mul(matrix3.quat_to_matrix(rotation), SPOT_TURN_MATRIX)
        rotation = tuple(matrix3.matrix_to_quat(turned))
    return {
        "translate":   [float(value) for value in converted.position],
        "rotate":      [float(value) for value in writer.quaternion_to_euler(rotation)],
        "uniform":     None if by_axis else float(converted.scale[0]),
        "non_uniform": [float(value) for value in converted.scale] if by_axis else None,
    }


# =============================================================================
# AN OBJECT'S TRANSFORM
# =============================================================================

def _transform_patches(prefix: str, alias: str, before: Dict, after: Dict,
                       generate_component_id: Callable[[], int]) -> List[Dict]:
    """The patches that turn an entity's transform from ``before`` into
    ``after`` (``_entity_fields``)."""
    from targets.o3de import prefab_writer as writer

    components = f"{prefix}/Entities/{alias}/Components"
    data = f"{components}/TransformComponent/Transform Data"
    patches: List[Dict] = []
    if not _same(before["translate"], after["translate"]):
        patches.append({"op": "add", "path": f"{data}/Translate", "value": after["translate"]})
    if not _same(before["rotate"], after["rotate"]):
        patches.append({"op": "add", "path": f"{data}/Rotate", "value": after["rotate"]})

    if after["non_uniform"] is not None:
        if before["uniform"] is not None and abs(before["uniform"] - 1.0) > SAME:
            patches.append({"op": "add", "path": f"{data}/{writer.UNIFORM_SCALE}", "value": 1.0})
        if before["non_uniform"] is None:
            patches.append({"op": "add", "path": f"{components}/{SCALE_COMPONENT}",
                            "value": writer.non_uniform_scale_component(generate_component_id(), after["non_uniform"])})
        elif not _same(before["non_uniform"], after["non_uniform"]):
            patches.append({"op": "add", "path": f"{components}/{SCALE_COMPONENT}/NonUniformScale",
                            "value": after["non_uniform"]})
    else:
        if before["non_uniform"] is not None:
            patches.append({"op": "remove", "path": f"{components}/{SCALE_COMPONENT}"})
        if not _same(before["uniform"] if before["uniform"] is not None else 1.0, after["uniform"]):
            patches.append({"op": "add", "path": f"{data}/{writer.UNIFORM_SCALE}", "value": after["uniform"]})
    return patches


# =============================================================================
# THE COLLIDERS
# =============================================================================

def _collider_patches(prefix: str, sidecar: Dict, root_id: str, before: Dict[str, Dict], after: Dict[str, Dict],
                      started: Dict[str, bool], placed: Dict[str, bool],
                      generate_component_id: Callable[[], int], warn: Callable[[str], None],
                      placement_name: str, gone: Set[str]) -> List[Dict]:
    """The patches that move the placed prefab's colliders from where the
    prefab holds them to where this placement puts them.

    A collider whose object's entity gains a scale by axis goes to the
    entity above that carries none (the container, under a stretched or
    mirrored placement), and comes back to its object when the scale goes;
    one that stays is written again for its entity's new frame. An entity
    gains its static rigid body with its first collider and loses it with
    its last, and a container that holds colliders is kept in the game.
    Both sides are laid out by the collider writer's own rules
    (``collider_layout``): what differs is patched, and nothing else."""
    records = sidecar.get("objects") or {}
    if not any(record["colliders"] for record in records.values()):
        return []
    if "static_body_entities" not in sidecar:
        warn(f"The placement '{placement_name}' scales a prefab converted before colliders were "
             f"components: its colliders keep their place. Convert that prefab again.")
        return []
    aliases = sidecar.get("entity_aliases") or {}
    held_before, bodies_before = collider_layout(records, aliases, root_id, before, started, gone)
    held_after, bodies_after = collider_layout(records, aliases, root_id, after, placed, gone)

    def components(host: str) -> str:
        return f"{prefix}{'/ContainerEntity' if host == 'ContainerEntity' else f'/Entities/{host}'}/Components"

    patches: List[Dict] = []
    for host, key in held_before:
        if (host, key) not in held_after:
            patches.append({"op": "remove", "path": f"{components(host)}/{key}"})
    for (host, key), component in held_after.items():
        if not _same(held_before.get((host, key)), component):
            patches.append({"op": "add", "path": f"{components(host)}/{key}",
                            "value": dict(component, Id=generate_component_id())})
    for host in sorted(bodies_after - bodies_before):
        patches.append({"op": "add", "path": f"{components(host)}/{colliders.STATIC_BODY}",
                        "value": {"$type": colliders.STATIC_BODY, "Id": generate_component_id()}})
    for host in sorted(bodies_before - bodies_after):
        patches.append({"op": "remove", "path": f"{components(host)}/{colliders.STATIC_BODY}"})
    # A container that holds colliders is kept in the game (`colliders.keep_in_game`).
    editor_only = bool(sidecar.get("container_editor_only", True))
    was, now = (editor_only and "ContainerEntity" not in bodies for bodies in (bodies_before, bodies_after))
    if was != now:
        patches.append({"op": "add", "path": f"{components('ContainerEntity')}/{colliders.EDITOR_ONLY}/IsEditorOnly",
                        "value": now})
    return patches


def collider_layout(records: Dict[str, Dict], aliases: Dict[str, str], root_id: str,
                    fields: Dict[str, Dict], active: Dict[str, bool],
                    gone: Optional[Set[str]] = None) -> Tuple[Dict[Tuple[str, str], Dict], set]:
    """Where the colliders of a prefab's objects go when the objects'
    entities have ``fields`` (``_entity_fields``) and start active as
    ``active`` says (``active_state.states``): ``{(host, component key):
    the primitive's component}``, and the hosts that hold a static rigid
    body. A host is an entity alias or ``ContainerEntity``. The colliders
    named in ``gone`` (a placement takes them away) are left out.

    The rules are the collider writer's (``colliders.host_of``, with the
    same shape and carrying functions); a mesh collider stays on its
    object's entity and is counted for that entity's body only."""
    object_of = {alias: object_id for object_id, alias in aliases.items()}
    held: Dict[Tuple[str, str], Dict] = {}
    bodies = set()
    for object_id, record in records.items():
        own = aliases.get(object_id)
        if record["placement"] or own is None:
            continue
        for collider in record["colliders"]:
            if collider.get("off") or collider.get("file_id") in (gone or ()):
                continue
            if collider["type"] not in colliders.PRIMITIVE_TYPES:
                if not record.get("dynamic"):
                    bodies.add(own)
                continue
            host, chain = _host(object_id, records, aliases, fields, active)
            scaled_entity = host == own and fields[object_id]["non_uniform"] is not None
            scale = _object_scale(fields[object_id], record) if host != own else [1.0, 1.0, 1.0]
            centre, turn, shape = colliders.primitive_shape(collider, scale)
            if scaled_entity:
                centre, shape = colliders.without_stretch(centre, shape, record["mesh_stretch"] or None)
            centre, turn, factor = colliders.carried(
                centre, turn, 1.0, [_written_transform(link, root_id, fields) for link in chain])
            held[(host, colliders.component_key(object_id, collider))] = colliders.primitive_component(
                collider, centre, turn, colliders.scaled(shape, factor), record.get("collision"), 0, scaled_entity)
            if host == "ContainerEntity" or not records[object_of[host]].get("dynamic"):
                bodies.add(host)
    return held, bodies


def _host(object_id: str, records: Dict[str, Dict], aliases: Dict[str, str], fields: Dict[str, Dict],
          active: Dict[str, bool]) -> Tuple[str, List[str]]:
    """The entity an object's primitive collider goes on, and the objects
    its place is carried through to get there (``colliders.host_of``)."""
    own = aliases[object_id]
    if (fields[object_id]["non_uniform"] is None or records[object_id].get("dynamic")
            or not active.get(f"Entities/{own}", True)):
        return own, []
    chain: List[str] = []
    current = object_id
    while fields[current]["non_uniform"] is not None:
        chain.append(current)
        parent = records[current]["parent"]
        if parent is None:
            return "ContainerEntity", chain
        if parent not in records or records[parent]["placement"] or parent not in aliases or len(chain) > 256:
            return own, []
        current = parent
    return aliases[current], chain


def _object_scale(fields: Dict, record: Dict) -> List[float]:
    """The scale Unity gives an object's colliders in its entity's frame:
    the entity's scale by axis without the model's own stretch
    (``colliders.object_scale``)."""
    stretch = record["mesh_stretch"] or [1.0, 1.0, 1.0]
    return [float(value) / float(factor) for value, factor in zip(fields["non_uniform"], stretch)]


def _written_transform(object_id: str, root_id: str, fields: Dict[str, Dict]) -> Tuple[List[float], List[float], float]:
    """An object's entity's move, turn and even scale as the writer puts
    them into its TransformComponent: the root's place and turn are left to
    its container, and a turn or an even scale too small to write is none
    (``prefab_writer.create_entity_recursive``)."""
    field = fields[object_id]
    even = field["uniform"] if field["uniform"] is not None and abs(field["uniform"] - 1.0) > 0.0001 else 1.0
    if object_id == root_id:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], even
    turn = field["rotate"] if any(abs(value) > 0.0001 for value in field["rotate"]) else [0.0, 0.0, 0.0]
    return list(field["translate"]), list(turn), even


# =============================================================================
# HELPERS
# =============================================================================

def _same(a, b) -> bool:
    """Whether two written values are the same but for the ids of entities
    and components, and for the noise of the arithmetic."""
    if isinstance(a, dict) and isinstance(b, dict):
        keys = (set(a) | set(b)) - {"Id"}
        return all(key in a and key in b and _same(a[key], b[key]) for key in keys)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= SAME * max(1.0, abs(a), abs(b))
    return a == b


def _is_one_positive_number(scale) -> bool:
    """Whether a scale is the same positive number on every axis."""
    return min(scale) > 0.0 and max(scale) - min(scale) < 1e-4
