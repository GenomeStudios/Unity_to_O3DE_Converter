"""
=============================================================================
ACTIVE STATE OF A PLACED PREFAB  (targets.o3de.active_state)
=============================================================================

An object Unity has switched off does not show, and neither does anything
below it: the objects of its own prefab, and those of every prefab nested
below it, however deep. A game's level is built on that. A set of furniture,
a room's population, a cut-scene's stage is one parent that a script
switches.

In O3DE an entity starts inactive by ``IsRuntimeActive: false`` and is
hidden in the Editor by its visibility component. The Editor hides what is
below a hidden entity; the runtime does not deactivate what is below an
inactive one. So every entity says for itself whether it starts active.

For a placed prefab that takes patches: onto its own entities, and onto the
entities of the prefabs nested in it (``/Instances/<alias>/...``). To write
them, a prefab's entity map keeps the prefab's *structure*: who is below
whom, who is switched off, and the same for every prefab nested in it.

    structure_of(entity map)        a prefab's structure
    switched(structure, switches)   the structure with objects switched
    states(structure)               {entity path: starts active}
    state_patches(...)              the patches for one placement
    nested_record(...)              what a prefab keeps of one nested in it
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from platforms.unity.model_import import instance_object_id

# The part of an entity map that is the prefab's structure.
STRUCTURE_KEYS = ("root_entity", "entity_aliases", "parents", "inactive", "extra_entities", "nested")


# =============================================================================
# A PREFAB'S STRUCTURE
# =============================================================================

def structure_of(sidecar: Optional[Dict]) -> Dict:
    """What a prefab's entity map says about its objects' active state:

      ``root_entity``     the alias of the root's entity
      ``entity_aliases``  {object id: alias of its entity}
      ``parents``         {object id: the id of the object above it}
      ``inactive``        the ids of the objects that are switched off
                          themselves
      ``extra_entities``  {object id: aliases of the entities made beside
                          its own (a collider's)}
      ``nested``          {id of a placement in this prefab: its record}
                          (``nested_record``)
    """
    return {key: (sidecar or {}).get(key) for key in STRUCTURE_KEYS}


def active_switches(modifications: List[Dict]) -> Dict[str, bool]:
    """``{object id: switched on}`` for the ``m_IsActive`` overrides among a
    placement's modifications; the last one for an object counts."""
    return {str((mod.get('target') or {}).get('fileID', '')): str(mod.get('value')) != '0'
            for mod in modifications if (mod.get('propertyPath') or '').strip() == 'm_IsActive'}


def switched(structure: Dict, switches: Dict[str, bool]) -> Tuple[Dict, Set[str]]:
    """The structure with these objects switched on or off, and the ids
    among ``switches`` that name an object of it.

    An id names an object of the prefab itself, or - by the id the prefab
    has for it - an object of a prefab nested in it, at any depth."""
    aliases = structure.get("entity_aliases") or {}
    off = set(structure.get("inactive") or [])
    found: Set[str] = set()
    for target, on in switches.items():
        if target in aliases:
            found.add(target)
            (off.discard if on else off.add)(target)

    nested = {}
    for placement, record in (structure.get("nested") or {}).items():
        inner = {record["ids"][target]: on for target, on in switches.items() if target in record["ids"]}
        if inner:
            prefab, inner_found = switched(record["prefab"], inner)
            found |= {target for target in switches if record["ids"].get(target) in inner_found}
            record = dict(record, prefab=prefab)
        nested[placement] = record
    return dict(structure, inactive=sorted(off), nested=nested), found


# =============================================================================
# WHICH ENTITIES START ACTIVE
# =============================================================================

def states(structure: Dict) -> Dict[str, bool]:
    """``{entity path: starts active}`` for every entity of one placement
    of the prefab, taking the placement itself to be on. A path is
    ``ContainerEntity``, ``Entities/<alias>``, or either below
    ``Instances/<alias>/`` for an entity of a nested prefab.

    An entity starts active when its object is switched on, and so is
    every object above it."""
    aliases = structure.get("entity_aliases") or {}
    parents = structure.get("parents") or {}
    extras = structure.get("extra_entities") or {}
    nested = structure.get("nested") or {}
    off = set(structure.get("inactive") or [])
    root = next((go_id for go_id, alias in aliases.items() if alias == structure.get("root_entity")), "")

    def shown(go_id: str) -> bool:
        seen = set()
        while go_id and go_id not in seen:
            if go_id in off:
                return False
            seen.add(go_id)
            go_id = parents.get(go_id) or (nested.get(go_id) or {}).get("parent") or ""
        return True

    result = {"ContainerEntity": shown(root)}
    for go_id, alias in aliases.items():
        on = shown(go_id)
        result[f"Entities/{alias}"] = on
        for extra in extras.get(go_id, []):
            result[f"Entities/{extra}"] = on
    for placement, record in nested.items():
        on = shown(placement)
        for path, inside in states(record["prefab"]).items():
            result[f"Instances/{record['alias']}/{path}"] = inside and on
    return result


def state_patches(sidecar: Optional[Dict], switches: Dict[str, bool],
                  placement_on: bool) -> Tuple[List[Dict], Set[str]]:
    """The patches that give one placement of a prefab its active states,
    and the ids among ``switches`` that name an object of it.

    ``switches`` are the placement's own ``m_IsActive`` overrides
    (``active_switches``); ``placement_on`` says whether everything above
    the placement is switched on. Only an entity whose state differs from
    what the prefab's files give it is patched."""
    given_structure = structure_of(sidecar)
    wanted_structure, found = switched(given_structure, switches)
    given = states(given_structure)
    patches: List[Dict] = []
    for path, inside in states(wanted_structure).items():
        wanted = inside and placement_on
        if wanted != given.get(path, True):
            patches.append({"op": "add", "path": f"/{path}/IsRuntimeActive", "value": wanted})
            patches.append({"op": "add", "path": f"/{path}/Components/EditorVisibilityComponent/VisibilityFlag",
                            "value": wanted})
    return patches, found


# =============================================================================
# A PREFAB NESTED IN ANOTHER
# =============================================================================

def nested_record(placement_id: str, parent_id: Optional[str], instance_alias: str,
                  sidecar: Optional[Dict], switches: Dict[str, bool]) -> Dict:
    """What a prefab's entity map keeps of one prefab placed in it:

      ``alias``   the placement's instance alias in this prefab
      ``parent``  the id of the object the placement hangs under
      ``prefab``  the placed prefab's structure, with this placement's own
                  switches worked in
      ``ids``     {the id this prefab has for an object of the placed
                  prefab: the id the placed prefab has for it}

    Unity makes the id of an object inside a placement from the
    placement's id and the object's own (``instance_object_id``); the same
    again for a placement inside that one. That is how a scene names an
    object three prefabs deep."""
    structure, _ = switched(structure_of(sidecar), switches)
    ids: Dict[str, str] = {}
    inside = list(structure.get("entity_aliases") or {})
    for record in (structure.get("nested") or {}).values():
        inside += list(record["ids"])
    for source in inside:
        try:
            ids[instance_object_id(placement_id, source)] = source
        except ValueError:
            continue                # an id that is no number names nothing a file could
    return {"alias": instance_alias, "parent": parent_id or "", "prefab": structure, "ids": ids}
