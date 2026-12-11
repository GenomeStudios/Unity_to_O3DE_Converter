"""
=============================================================================
RIGIDBODY COMPONENT PROCESSOR  (WEIGHT = 75)

Handles:  Rigidbody
Emits:    EditorRigidBodyComponent

Runs before the collider processor (weight 100), so that an object's dynamic
rigid body is on its entity before its colliders are placed: they stay with
it. An entity that holds colliders and no dynamic body gets its static rigid
body from the collider processor (`colliders.give_static_body`), wherever
the colliders went.
=============================================================================
"""

from typing import Callable, Dict, List

from .base import ComponentProcessor, ProcessingContext


class RigidbodyComponentProcessor(ComponentProcessor):
    """
    Parse phase:
      Sets go.has_rigidbody = True and stores all relevant Unity Rigidbody
      properties in go.rigidbody_data (mass, drag, angular drag, gravity,
      kinematic flag, constraint bitmask).

    Emit phase:
      go.has_rigidbody is True: adds EditorRigidBodyComponent with full
      configuration, including axis-swapped constraint lock flags.
    """

    WEIGHT  = 75
    HANDLES = ['Rigidbody']
    EMITS   = ['EditorRigidBodyComponent']

    # -------------------------------------------------------------------------
    # PARSE
    # -------------------------------------------------------------------------

    def parse(self, comp_type: str, comp_data: Dict,
              go, log: Callable[[str], None]) -> None:
        go.has_rigidbody = True
        go.rigidbody_data = {
            'mass':         float(comp_data.get('m_Mass',          1.0)),
            'drag':         float(comp_data.get('m_Drag',          0.0)),
            'angular_drag': float(comp_data.get('m_AngularDrag',   0.05)),
            'use_gravity':  comp_data.get('m_UseGravity',  1) == 1,
            'is_kinematic': comp_data.get('m_IsKinematic', 0) == 1,
            'constraints':  int(comp_data.get('m_Constraints',     0)),
        }
        rb = go.rigidbody_data
        log(
            f"    [Physics] Rigidbody → mass={rb['mass']}, "
            f"kinematic={rb['is_kinematic']}, gravity={rb['use_gravity']}, "
            f"constraints=0b{rb['constraints']:07b}"
        )

    # -------------------------------------------------------------------------
    # EMIT
    # -------------------------------------------------------------------------

    def emit(self, go, entity: Dict, ctx: ProcessingContext) -> List[str]:
        if go.has_rigidbody:
            self._emit_dynamic(go, entity, ctx)
            ctx.stats["Rigid bodies"] = ctx.stats.get("Rigid bodies", 0) + 1
        return []

    # -------------------------------------------------------------------------

    def _emit_dynamic(self, go, entity: Dict, ctx: ProcessingContext) -> None:
        rb = go.rigidbody_data or {}

        config: Dict = {
            'Mass':            rb.get('mass',         1.0),
            'Linear damping':  rb.get('drag',         0.0),
            'Angular damping': rb.get('angular_drag', 0.05),
            'Gravity Enabled': rb.get('use_gravity',  True),
        }

        if rb.get('is_kinematic', False):
            config['Kinematic'] = True
            ctx.log(f"  [Physics] Kinematic mode enabled")

        # Unity constraint bitmask → O3DE lock flags
        # Unity: PosX=2  PosY=4  PosZ=8  RotX=16  RotY=32  RotZ=64
        # Axis swap: Unity Y → O3DE Z,  Unity Z → O3DE Y
        constraints = rb.get('constraints', 0)
        if constraints:
            if constraints & 2:   config['Lock Linear X']  = True
            if constraints & 4:   config['Lock Linear Z']  = True  # Y → Z
            if constraints & 8:   config['Lock Linear Y']  = True  # Z → Y
            if constraints & 16:  config['Lock Angular X'] = True
            if constraints & 32:  config['Lock Angular Z'] = True  # Y → Z
            if constraints & 64:  config['Lock Angular Y'] = True  # Z → Y
            ctx.log(f"  [Physics] Constraint locks applied from bitmask {constraints}")

        entity['Components']['EditorRigidBodyComponent'] = {
            '$type': 'EditorRigidBodyComponent',
            'Id': ctx.generate_component_id(),
            'Configuration': config,
        }
        ctx.log(
            f"  [Physics] ✓ EditorRigidBodyComponent — "
            f"mass={config['Mass']}, gravity={config['Gravity Enabled']}"
        )
