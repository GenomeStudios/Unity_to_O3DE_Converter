"""
=============================================================================
COLLIDERS  (WEIGHT = 100)

Handles:  BoxCollider, SphereCollider, CapsuleCollider, MeshCollider
Emits:    EditorColliderComponent         PhysX Primitive Collider: a box, a sphere, a capsule
          EditorMeshColliderComponent     PhysX Mesh Collider: a mesh
          EditorStaticRigidBodyComponent  one per entity that holds colliders and no
                                          dynamic rigid body

Every collider of a Unity object becomes one component, and an object's
colliders sit together on one entity, which PhysX makes one actor of. No
entity is ever made for a collider.

WHERE A COLLIDER GOES (its host)
  - On its object's entity.
  - Unless that entity carries a scale by axis (EditorNonUniformScaleComponent).
    There the engine turns a primitive into a convex mesh of its points: a
    box comes out right, a sphere or a capsule stretched where Unity keeps
    it round, and under a mirror PhysX makes no shape at all (it takes no
    convex mesh with a negative scale). So the collider goes on the nearest
    entity above that carries no scale by axis - an object above, the
    prefab's root, or the prefab's container - with Unity's scale worked
    into its size and its place carried through the entities between. Each
    of those moves, turns and evenly scales what is below it: the engine
    hands no scale by axis down.
  - A collider stays on its object's entity when the object starts switched
    off (a host above would collide while the object is off) or carries a
    dynamic rigid body (its colliders are that body's shapes). There the
    engine's approximation stands.
  - A mesh collider stays on its object's entity: the engine scales a mesh
    by its entity's scale, a mirror included for a triangle mesh.
  - A prefab's container that holds colliders is kept in the game: by
    default it is editor-only, which the game leaves out with its colliders.

UNITY'S SCALE ON A COLLIDER
  The centre by the scale, sign and all (a mirrored object has its collider
  on the other side); a box's sides by the magnitude of the scale; a
  sphere's radius by the largest magnitude; a capsule's height by the
  magnitude along it and its radius by the larger one across it.

The pure parts (the shape, carrying it up, the component) are shared with
the patches a placement that stretches or mirrors its prefab gets
(``targets.o3de.placement_scale``).
=============================================================================
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence, Tuple

import matrix3

from .base import ComponentProcessor, ProcessingContext


# =============================================================================
# CONSTANTS
# =============================================================================

PRIMITIVE = 'EditorColliderComponent'          # PhysX Primitive Collider
MESH = 'EditorMeshColliderComponent'           # PhysX Mesh Collider
STATIC_BODY = 'EditorStaticRigidBodyComponent'
DYNAMIC_BODY = 'EditorRigidBodyComponent'
SCALE_COMPONENT = 'EditorNonUniformScaleComponent'
EDITOR_ONLY = 'EditorOnlyEntityComponent'      # a prefab's container is editor-only by default
UNIFORM_SCALE = 'UniformScale'                 # the TransformComponent's field

PRIMITIVE_TYPES = ('BoxCollider', 'SphereCollider', 'CapsuleCollider')
COLLIDER_TYPES = PRIMITIVE_TYPES + ('MeshCollider',)

# ``ShapeType`` of a Primitive Collider (Physics::ShapeType, written as its number).
SPHERE, BOX, CAPSULE = 0, 1, 2

# The smallest side, radius or height written, in metres: PhysX takes no
# size of zero ("Negative or zero values are invalid").
MIN_SIZE = 0.0001

# Unity's capsule direction (0 X, 1 Y, 2 Z) as an O3DE axis: Y and Z swap.
CAPSULE_AXIS = {0: 0, 1: 2, 2: 1}

# The turn that lays an O3DE capsule, which stands along its own Z, along
# each O3DE axis: Euler (0, 90, 0) for X, (90, 0, 0) for Y, none for Z.
CAPSULE_TURN = {
    0: [[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]],
    1: [[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]],
    2: matrix3.IDENTITY,
}

# Below this a collider's offset is none.
NO_OFFSET = 1e-6


# =============================================================================
# PARSE
# Unity's collider components, each as a dict on ``go.colliders``.
# =============================================================================

def _vector(value, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    value = value or {}
    return (float(value.get('x', default[0])), float(value.get('y', default[1])),
            float(value.get('z', default[2])))


def parse_collider(comp_type: str, comp_data: Dict, index: int) -> Dict:
    """A Unity collider as the converter keeps it: its kind, its place among
    the object's colliders (``global_index``), whether it is a trigger, and
    its shape in the object's own space (Unity's axes, unscaled):

      BoxCollider      center, size
      SphereCollider   center, radius
      CapsuleCollider  center, radius, height, direction (0 X, 1 Y, 2 Z)
      MeshCollider     mesh_guid, mesh_file_id (the sub-mesh), convex

    ``prefab.parse_component`` adds which component it is (``file_id``) and
    whether it is switched off (``off``)."""
    collider: Dict = {'type': comp_type, 'global_index': index,
                      'is_trigger': comp_data.get('m_IsTrigger', 0) == 1}
    if comp_type == 'MeshCollider':
        mesh = comp_data.get('m_Mesh') or {}
        collider.update(mesh_guid=mesh.get('guid', ''), mesh_file_id=str(mesh.get('fileID', '') or ''),
                        convex=comp_data.get('m_Convex', 0) == 1)
        return collider
    collider['center'] = _vector(comp_data.get('m_Center'), (0.0, 0.0, 0.0))
    if comp_type == 'BoxCollider':
        collider['size'] = _vector(comp_data.get('m_Size'), (1.0, 1.0, 1.0))
    elif comp_type == 'SphereCollider':
        collider['radius'] = float(comp_data.get('m_Radius', 0.5))
    else:
        collider.update(radius=float(comp_data.get('m_Radius', 0.5)), height=float(comp_data.get('m_Height', 2.0)),
                        direction=int(comp_data.get('m_Direction', 1)))
    return collider


# =============================================================================
# THE PROCESSOR
# =============================================================================

class ColliderProcessor(ComponentProcessor):
    """
    Parse phase:
      Appends each Unity collider to ``go.colliders`` (``parse_collider``).

    Emit phase:
      Writes every collider that is not switched off as one component on its
      host (see the module's notes), gives the host its static rigid body,
      and notes on the collider where it went (``emitted``).
    """

    WEIGHT  = 100
    HANDLES = list(COLLIDER_TYPES)
    EMITS   = [PRIMITIVE, MESH, STATIC_BODY]

    # -------------------------------------------------------------------------
    # PARSE
    # -------------------------------------------------------------------------

    def parse(self, comp_type: str, comp_data: Dict, go, log: Callable[[str], None]) -> None:
        collider = parse_collider(comp_type, comp_data, len(go.colliders))
        go.colliders.append(collider)
        log(f"    [Physics] {comp_type}[{collider['global_index']}], trigger={collider['is_trigger']}")

    # -------------------------------------------------------------------------
    # EMIT
    # -------------------------------------------------------------------------

    def emit(self, go, entity: Dict, ctx: ProcessingContext) -> List[str]:
        written = [collider for collider in go.colliders if not collider.get('off')]
        for collider in written:
            host, chain = host_of(go, entity, collider, ctx)
            key = component_key(go.file_id, collider)
            collision = ctx.collision_config.get(str(go.file_id))
            if collider['type'] == 'MeshCollider':
                component = mesh_collider_component(collider, mesh_hint(go, collider, ctx), collision,
                                                    ctx.generate_component_id())
            else:
                scaled_entity = host is entity and SCALE_COMPONENT in entity['Components']
                scale = object_scale(entity, go) if not scaled_entity else [1.0, 1.0, 1.0]
                centre, turn, shape = primitive_shape(collider, scale)
                if scaled_entity:
                    centre, shape = without_stretch(centre, shape, go.component_data.get('mesh_stretch'))
                centre, turn, factor = carried(centre, turn, 1.0, [entity_transform(link) for link in chain])
                component = primitive_component(collider, centre, turn, scaled(shape, factor), collision,
                                                ctx.generate_component_id(), scaled_entity)
            host['Components'][key] = component
            keep_in_game(host, ctx)
            static_body = give_static_body(host, ctx)
            collider['emitted'] = {"entity": host['Id'], "components": [key], "static_body": static_body}
            ctx.log(f"  [Physics] {collider['type']}[{collider['global_index']}] -> "
                    f"{'its entity' if host is entity else repr(host.get('Name', host['Id']))} as {key}")
        if written:
            ctx.stats["Colliders"] = ctx.stats.get("Colliders", 0) + len(written)
        return []


# =============================================================================
# WHERE A COLLIDER GOES
# =============================================================================

def host_of(go, entity: Dict, collider: Dict, ctx: ProcessingContext) -> Tuple[Dict, List[Dict]]:
    """The entity a collider is written on, and the entities its place is
    carried through to get there: the object's own first, the host left
    out (none when the host is the object's entity). See the module's
    notes for the rule."""
    if (collider['type'] == 'MeshCollider' or SCALE_COMPONENT not in entity['Components']
            or go.has_rigidbody or go.file_id in ctx.inactive_ids):
        return entity, []
    chain: List[Dict] = []
    current = entity
    while SCALE_COMPONENT in current['Components']:
        chain.append(current)
        above = entity_by_id(ctx, current['Components']['TransformComponent'].get('Parent Entity', ''))
        if above is None or len(chain) > 256:
            ctx.log(f"  [Physics] No entity above '{go.name}' without a scale by axis: "
                    f"its {collider['type']} stays on its own entity")
            return entity, []
        current = above
    return current, chain


def entity_by_id(ctx: ProcessingContext, entity_id: str) -> Optional[Dict]:
    """An entity of the file being written, the container included; None
    for one outside it (an entity of a placed prefab)."""
    if ctx.container is not None and entity_id == ctx.container.get('Id'):
        return ctx.container
    return ctx.entities_dict.get(entity_id)


def keep_in_game(host: Dict, ctx: ProcessingContext) -> None:
    """A container that holds colliders stays in the game. A prefab's
    container is written editor-only by default (the Meshes tab's
    ``prefab_wrapper_editor_only``), and the game leaves an editor-only
    entity out with everything on it."""
    if ctx.container is None or host is not ctx.container:
        return
    flag = host['Components'].get(EDITOR_ONLY)
    if flag is not None and flag.get('IsEditorOnly'):
        flag['IsEditorOnly'] = False


def give_static_body(host: Dict, ctx: ProcessingContext) -> bool:
    """Give a host its static rigid body, unless it has one already or has a
    dynamic one. Whether it holds a static one now."""
    components = host['Components']
    if DYNAMIC_BODY in components:
        return False
    if STATIC_BODY not in components:
        components[STATIC_BODY] = {'$type': STATIC_BODY, 'Id': ctx.generate_component_id()}
        ctx.stats["Rigid bodies"] = ctx.stats.get("Rigid bodies", 0) + 1
    return True


def component_key(object_id, collider: Dict) -> str:
    """The key of a collider's component on its host: one per Unity
    collider, by the collider's own file id, so that the colliders of
    several objects can share a host."""
    own = collider.get('file_id') or f"{object_id}_{collider.get('global_index', 0)}"
    return f"{MESH if collider['type'] == 'MeshCollider' else PRIMITIVE}_[{own}]"


# =============================================================================
# THE SHAPE
# =============================================================================

def object_scale(entity: Dict, go) -> List[float]:
    """The scale Unity gives an object's colliders in its entity's frame
    (O3DE's axes): the entity's scale by axis without the model's own
    stretch (``mesh_stretch``, the model's and not the object's). One on
    every axis when the entity carries none: its even scale is the
    engine's to apply."""
    component = entity['Components'].get(SCALE_COMPONENT)
    if not component:
        return [1.0, 1.0, 1.0]
    stretch = go.component_data.get('mesh_stretch') or [1.0, 1.0, 1.0]
    return [float(value) / float(factor) for value, factor in zip(component['NonUniformScale'], stretch)]


def primitive_shape(collider: Dict, scale: Sequence[float]) -> Tuple[List[float], List[List[float]], Dict]:
    """A Unity box, sphere or capsule in its object's entity frame, with
    Unity's ``scale`` (O3DE's axes) worked in as Unity applies it to a
    collider: ``(centre, turn, ShapeConfiguration)``, O3DE's axes."""
    sizes = [abs(float(value)) for value in scale]
    cx, cy, cz = collider.get('center', (0.0, 0.0, 0.0))
    centre = [float(cx) * scale[0], float(cz) * scale[1], float(cy) * scale[2]]   # Unity (x, y, z) -> O3DE (x, z, y)
    kind = collider['type']
    if kind == 'BoxCollider':
        bx, by, bz = collider.get('size', (1.0, 1.0, 1.0))
        sides = [max(abs(float(side)) * size, MIN_SIZE) for side, size in zip((bx, bz, by), sizes)]
        return centre, matrix3.IDENTITY, {'ShapeType': BOX, 'Box': {'Configuration': sides}}
    if kind == 'SphereCollider':
        radius = max(float(collider.get('radius', 0.5)) * max(sizes), MIN_SIZE)
        return centre, matrix3.IDENTITY, {'ShapeType': SPHERE, 'Sphere': {'Radius': radius}}
    axis = CAPSULE_AXIS.get(int(collider.get('direction', 1)), 2)
    across = max(size for index, size in enumerate(sizes) if index != axis)
    height = max(float(collider.get('height', 2.0)) * sizes[axis], MIN_SIZE)
    radius = max(float(collider.get('radius', 0.5)) * across, MIN_SIZE)
    return centre, CAPSULE_TURN[axis], {'ShapeType': CAPSULE, 'Capsule': {'Height': height, 'Radius': radius}}


def without_stretch(centre: List[float], shape: Dict, stretch) -> Tuple[List[float], Dict]:
    """A primitive that stays on an entity with a scale by axis takes that
    scale from the engine, the model's stretch with it: its centre and a
    box's sides come out smaller by the stretch, so that the engine's
    result is Unity's. (A sphere or a capsule there is the engine's
    stretched approximation either way.)"""
    if not stretch:
        return centre, shape
    centre = [value / float(factor) for value, factor in zip(centre, stretch)]
    if shape['ShapeType'] == BOX:
        sides = [max(value / float(factor), MIN_SIZE) for value, factor in zip(shape['Box']['Configuration'], stretch)]
        shape = dict(shape, Box={'Configuration': sides})
    return centre, shape


def scaled(shape: Dict, factor: float) -> Dict:
    """A ShapeConfiguration with every size times ``factor``."""
    if abs(factor - 1.0) < 1e-12:
        return shape
    if shape['ShapeType'] == BOX:
        return dict(shape, Box={'Configuration': [value * factor for value in shape['Box']['Configuration']]})
    if shape['ShapeType'] == SPHERE:
        return dict(shape, Sphere={'Radius': shape['Sphere']['Radius'] * factor})
    return dict(shape, Capsule={'Height': shape['Capsule']['Height'] * factor,
                                'Radius': shape['Capsule']['Radius'] * factor})


# =============================================================================
# CARRYING A COLLIDER UP TO ITS HOST
# =============================================================================

def entity_transform(entity: Dict) -> Tuple[List[float], List[float], float]:
    """An entity's own move, turn (O3DE's Euler degrees) and even scale, as
    its TransformComponent holds them."""
    data = entity['Components']['TransformComponent'].get('Transform Data') or {}
    return (list(data.get('Translate') or [0.0, 0.0, 0.0]), list(data.get('Rotate') or [0.0, 0.0, 0.0]),
            float(data.get(UNIFORM_SCALE, 1.0)))


def carried(centre: List[float], turn: List[List[float]], factor: float,
            transforms: Sequence[Tuple[List[float], List[float], float]]
            ) -> Tuple[List[float], List[List[float]], float]:
    """A collider's place, turn and size factor in the frame of the first
    entity of a chain, read in the frame of the entity above the last: each
    ``(move, Euler degrees, even scale)`` of ``transforms`` takes what is
    below it into the frame above."""
    for move, euler, even in transforms:
        rotation = matrix3.o3de_euler_matrix(euler)
        centre = [float(offset) + even * value for offset, value in zip(move, matrix3.mat_vec(rotation, centre))]
        turn = matrix3.mat_mul(rotation, turn)
        factor *= even
    return centre, turn, factor


# =============================================================================
# THE COMPONENTS
# =============================================================================

def primitive_component(collider: Dict, centre: List[float], turn: List[List[float]], shape: Dict,
                        collision: Optional[Dict], component_id, on_scaled_entity: bool = False) -> Dict:
    """A PhysX Primitive Collider (``EditorColliderComponent``) as the
    engine serializes it: the collider's offset and turn, its trigger flag,
    collision layer and group, and its shape. Debug drawing is off: on, the
    Editor draws every collider of a level over its model.

    ``on_scaled_entity``: the collider sits on an entity with a scale by
    axis, which the engine replaces by a convex mesh; the flag lets the
    export know that before the entity is activated."""
    configuration: Dict = {'MaterialSlots': {'Slots': [{'Name': 'Entire object'}]}}
    if collider.get('is_trigger'):
        configuration['Trigger'] = True
    if any(abs(value) > NO_OFFSET for value in centre):
        configuration['Position'] = [float(value) for value in centre]
    if not matrix3.is_identity(turn):
        configuration['Rotation'] = matrix3.matrix_to_quat(turn)
    apply_collision(configuration, collision)
    shape = dict(shape)
    component = {'$type': PRIMITIVE, 'Id': component_id, 'ColliderConfiguration': configuration,
                 'ShapeConfiguration': shape, 'DebugDrawSettings': {'LocallyEnabled': False}}
    if on_scaled_entity:
        shape['HasNonUniformScale'] = True
        component['HasNonUniformScale'] = True
    return component


def mesh_collider_component(collider: Dict, hint: Optional[str], collision: Optional[Dict],
                            component_id) -> Dict:
    """A PhysX Mesh Collider (``EditorMeshColliderComponent``) on the
    collision mesh ``hint`` (the sub-mesh's ``.pxmesh``), its trigger flag,
    collision layer and group. Without a hint it is written with no asset:
    the coverage report names it. Debug drawing is off, as for a primitive."""
    configuration: Dict = {'MaterialSlots': {'Slots': [{'Name': 'Entire object'}]}}
    if collider.get('is_trigger'):
        configuration['Trigger'] = True
    apply_collision(configuration, collision)
    component: Dict = {'$type': MESH, 'Id': component_id, 'ColliderConfiguration': configuration,
                       'DebugDrawSettings': {'LocallyEnabled': False}}
    if hint:
        component['ShapeConfiguration'] = {
            'PhysicsAsset': {
                'Asset': {'assetHint': hint},
                'Configuration': {'PhysicsAsset': {'loadBehavior': 'QueueLoad', 'assetHint': hint}},
            }
        }
    return component


def mesh_hint(go, collider: Dict, ctx: ProcessingContext) -> Optional[str]:
    """The ``.pxmesh`` of a mesh collider's sub-mesh ``(guid, fileID)``,
    resolved by the asset stage (``ctx.collider_pxmesh_mapping``). The guid
    falls back to the object's own render mesh when ``m_Mesh`` names none."""
    mesh_guid = collider.get('mesh_guid', '') or (go.mesh_guid or '')
    mesh_file_id = collider.get('mesh_file_id', '') or ''
    hint = ctx.collider_pxmesh_mapping.get((mesh_guid, mesh_file_id))
    if not hint:
        ctx.log(f"  [Physics] MeshCollider on '{go.name}': no .pxmesh for (guid={mesh_guid[:8] or 'none'}, "
                f"fileID={mesh_file_id or 'none'}); written without a physics asset")
    return hint


def apply_collision(configuration: Dict, collision: Optional[Dict]) -> None:
    """Stamp the collision layer ("from") and group ("to") the Collisions
    tab resolved for the collider's object (``{"layer": int | None,
    "group": uuid | None}``) onto a ColliderConfiguration. Left unset, the
    engine's default stands (ColliderConfiguration v7: ``CollisionLayer``
    ``{"Index": 0..63}``, ``CollisionGroupId`` ``{"GroupId": uuid}``)."""
    if not collision:
        return
    if collision.get("layer") is not None:
        configuration['CollisionLayer'] = {'Index': collision["layer"]}
    if collision.get("group"):
        configuration['CollisionGroupId'] = {'GroupId': collision["group"]}
