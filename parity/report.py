"""
=============================================================================
PARITY REPORT
=============================================================================

Joins the three records of a cycle and says, element by element, whether the
converted result is where Unity has it.

    truth dump (Unity)  --identity chain-->  trace (converter)  --alias-->  O3DE record

Elements of a prefab, each with its own verdict:

    transform   an object's transform in the prefab frame
    mesh        a render mesh: its vertices in place
    collider    a collider: its geometry in place
    materials   the materials on a renderer

A verdict is ``pass``, ``fail``, ``uncooked`` (its assets did not cook),
``unmatched`` (no O3DE entity for the Unity object), ``unmeasured`` (nothing
to measure it with) or ``lod_stripped`` (a lower level of detail the
converter drops on purpose).

A failing element carries its **residual** (the correction that would put it
right) and a **signature**; elements with one signature form a cluster.

Writes ``report.json`` (everything) and ``report.md`` (to read) into the
bed's report folder. The previous report is kept beside them for the next
run's difference.
"""

from __future__ import annotations

import fnmatch
import json
import re
import shutil
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

import compare as cmp
import level_bake
import views
from platforms.unity.components import build_dispatch_table, load_component_processors
from platforms.unity.model_import import instance_object_id
from platforms.unity.unconverted import ADDED_NOTE, SILENT
from records import (O3deRecord, Trace, box_corners, file_name_of, latest_truth, matrix_from_rows,
                     matrix_from_trs, transform_points)

STATUS_ORDER = ["fail", "unmatched", "uncooked", "unmeasured", "lod_stripped", "pass"]
SCALE_TOLERANCE = 1e-3          # relative
MATCHED_SHARE = 0.97            # share of a mesh's vertices that must find their partner
LOST = ("fail", "uncooked", "unmatched")   # verdicts that are a loss against a pass
CONVEX_SLACK = 5.0              # a cooked hull is an approximation: this many times the tolerance
FLOAT_STEPS = 4                 # a position may be this many steps of a 32-bit float off


# =============================================================================
# ONE CYCLE'S RECORDS
# =============================================================================

class Cycle:
    """Everything a comparison reads, loaded once."""

    def __init__(self, bed) -> None:
        self.bed = bed
        self.truth = latest_truth(bed.truth_base)
        self.trace = Trace(bed.convert_dir / "trace")
        self.record = O3deRecord(bed.probe_dir / "o3de")
        self.recipe = level_bake.read_recipe(bed.o3de_root / "Levels" / bed.level)
        self.cook = _read_json(bed.cook_dir / "cook.json")
        self.tolerance = bed.config["tolerance"]
        self.tolerance_m = self.tolerance["geometry_mm"] / 1000.0

        # O3DE entities by (instance path below the level, alias), by id, and children.
        self.entities: Dict[Tuple[str, str], dict] = {}
        self.by_id: Dict[str, dict] = {}
        self.children: Dict[str, List[dict]] = defaultdict(list)
        for entity in self.record.entities:
            path = "/".join(entity["prefab"]["instancePath"].split("/")[1:])
            self.entities[(path, entity["prefab"]["alias"])] = entity
            self.by_id[entity["id"]] = entity
            self.children[entity["parent"]].append(entity)

        # The baked level's cells, by the converted prefab each one holds,
        # and the converted prefab of each Unity prefab (by guid: names repeat).
        self.cells = {cell["source"]: cell for cell in self.recipe.get("instances", [])}
        self.converted = bed.converted()
        self.failed_sources = {Path(source).name.lower(): reasons
                               for source, reasons in (self.cook.get("failed") or {}).items()}
        self._import_cache: Dict[Tuple[str, str], dict] = {}
        # Geometry of the prefab being compared, in the prefab frame, for its
        # sheet of views. None when no sheet is wanted.
        self.drawables: Optional[List[dict]] = None

    def scene_file(self, entry: dict) -> Path:
        """The Unity scene file of a scene the truth dump holds."""
        return Path(self.truth.catalog.get("projectPath", "")) / entry["assetPath"]

    def cell_for(self, entry: dict) -> Optional[dict]:
        """The cell of the baked level that holds a Unity prefab's converted one."""
        return self.cells.get(self.converted.get(entry["guid"], ""))

    def draw(self, side: str, kind: str, points: np.ndarray, edges: np.ndarray) -> None:
        if self.drawables is not None:
            self.drawables.append(views.drawable(side, kind, points, edges))


def _read_json(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# =============================================================================
# THE JOIN
# From a Unity object to the O3DE entity made from it.
# =============================================================================

def resolve_entity(cycle: Cycle, top_alias: str, item: dict):
    """Follow a Unity object's identity chain through the trace. Returns
    ``(entity, trace record of that entity, "")`` or ``(None, None, why)``."""
    path = top_alias
    for link in item["identity"]:
        traced = cycle.trace.prefab(link["guid"])
        if traced is None:
            return None, None, f"the converter did not process {Path(link['assetPath']).name or link['guid']}"
        if link["instanceFileId"]:
            nested = next((i for i in traced["instances"] if i["go_file_id"] == link["instanceFileId"]), None)
            if nested is not None:
                path = f"{path}/{nested['instance_alias']}"
                continue
            # An instance of a model file has no prefab of its own: the
            # converter makes its objects entities of this prefab, under the
            # ids Unity gives them here.
            if not any(e["go_file_id"] == link["fileId"] for e in traced["entities"]):
                return None, None, "its nested instance is not in the trace"
        traced_entity = next((e for e in traced["entities"] if e["go_file_id"] == link["fileId"]), None)
        if traced_entity is None:
            return None, None, "the object is not in the trace"
        entity = cycle.entities.get((path, traced_entity["entity_id"]))
        if entity is None:
            return None, traced_entity, "the entity is not in the level"
        return entity, traced_entity, ""
    return None, None, "its identity chain ends inside an instance"


def entity_matrix(entity: dict) -> np.ndarray:
    """An entity's exact world matrix: Transform 2's when it serves one,
    else its transform with its non-uniform scale applied."""
    if entity.get("transform2World"):
        return matrix_from_rows(entity["transform2World"])
    world = matrix_from_rows(entity["world"])
    if entity.get("nonUniformScale"):
        world = world @ np.diag(list(entity["nonUniformScale"]) + [1.0])
    return world


# =============================================================================
# VERDICTS
# =============================================================================

# The bits Unity's mesh compression keeps of a vertex position, by importer
# setting. Measured for "High" (flat panels of 3.5, 7 and 14 m come out of
# Unity up to one step of size / 1023 off on each axis, whatever the file
# says); the other settings are not measured and get no allowance.
POSITION_BITS = {"High": 10}


def truth_quantum_mm(cycle: Cycle, mesh_key: str, unity_local: np.ndarray, frame_unity: np.ndarray) -> float:
    """How far a vertex of Unity's own mesh can stand from where the file
    has it, in millimetres. Unity's mesh compression stores a position in a
    fixed number of bits over the mesh's largest extent, so each axis is off
    by up to one step of it; this is the length of one step on all three
    axes, at the object's scale. Zero where the compression is off or its
    bits are not known."""
    bits = POSITION_BITS.get(cycle.truth.mesh_compression(mesh_key))
    if not bits or len(unity_local) == 0:
        return 0.0
    largest = float(np.ptp(unity_local, axis=0).max())
    scale = float(np.linalg.norm(frame_unity[:3, :3], axis=0).max())
    return largest * scale / (2 ** bits - 1) * float(np.sqrt(3.0)) * 1000.0


def placement_verdict(cycle: Cycle, fit: dict, expected: np.ndarray, quantum_mm: float = 0.0) -> Tuple[bool, bool]:
    """Whether a fitted placement (``compare.fit_placement``) is in place:
    ``(within the tolerance plus the truth's own noise, within the tolerance
    alone)``. ``quantum_mm`` is ``truth_quantum_mm``: on a mesh of a few
    vertices the noise left after the fit says too little, because the fit
    takes most of a shift that is the same for all of them.

    The truth's vertices are noisy, and not independently: Unity's mesh
    compression moves a whole face at once. An offset smaller than the noise
    left after the fit cannot be told from that rounding, so the noise is
    allowed on top of the position tolerance. For the turn the allowance is
    the angle that noise subtends at the reach of the points *from the axis
    of the fitted turn*: a pencil can turn about its length by a degree
    before any vertex moves a tenth of a millimetre, and its fit does."""
    if fit["matched"] < MATCHED_SHARE:
        return False, False
    reach_mm = cmp.spread_about_axis(expected, fit.get("rotation_axis")) * 1000.0
    noise_mm = max(fit["noise_mm"], quantum_mm)
    noise_deg = float(np.degrees(np.arctan2(noise_mm, max(reach_mm, 1e-6))))
    strict = (fit["offset_mm"] <= cycle.tolerance["position_mm"]
              and fit["rotation_deg"] <= cycle.tolerance["rotation_deg"])
    allowed = (fit["offset_mm"] <= cycle.tolerance["position_mm"] + noise_mm
               and fit["rotation_deg"] <= cycle.tolerance["rotation_deg"] + noise_deg)
    return allowed, strict


def transform_element(cycle: Cycle, expected: np.ndarray, actual: np.ndarray, traced: dict) -> dict:
    delta = cmp.transform_delta(expected, actual)
    tolerance = cycle.tolerance
    # The engine holds a position in 32-bit floats. Far from the origin one
    # step of those is more than the tolerance (2.4 mm at 20 km, where a
    # sky's sun stands): a position is not held to less than a few steps.
    reach_mm = float(np.max(np.abs(expected[:3, 3]))) * 1000.0
    wrong = []
    if delta["position_mm"] > max(tolerance["position_mm"], FLOAT_STEPS * reach_mm * 2.0 ** -23):
        wrong.append("position")
    if delta["rotation_deg"] > tolerance["rotation_deg"]:
        wrong.append(f"rotation {delta['rotation_class']}")
    if delta["scale_error"] > SCALE_TOLERANCE:
        wrong.append("scale")
    if delta["mirror_mismatch"]:
        wrong.append("mirror")
    element = {"kind": "transform", "status": "fail" if wrong else "pass", "delta": delta,
               "rule": traced.get("rule", "")}
    if wrong:
        element["signature"] = "transform: " + " + ".join(wrong) + f" [{traced.get('rule', '')}]"
        element["residual"] = (f"position off {delta['position_mm']:.1f} mm, rotation off "
                               f"{delta['rotation_deg']:.2f} deg ({delta['rotation_class']}), "
                               f"scale {_fmt(delta['actual_scale'])} for {_fmt(delta['expected_scale'])}")
    return element


def mesh_element(cycle: Cycle, item: dict, entity: dict, traced: dict, frame_unity: np.ndarray,
                 frame_o3de: np.ndarray) -> dict:
    truth_key = cycle.truth.mesh_key(item["mesh"])
    element = {"kind": "mesh", "mesh": item["mesh"]["name"], "fbx": Path(item["mesh"]["assetPath"]).name}
    mesh_guid = item["mesh"].get("guid", "")
    facts = _fbx_context(cycle, element["fbx"], item["mesh"]["name"], mesh_guid)
    element["fbx_facts"] = facts

    # A file whose job failed in the Asset Processor did not cook, whatever
    # the Editor still shows for it: an older model can linger in the cache.
    cook_errors = cycle.failed_sources.get(element["fbx"].lower())
    if cook_errors is not None:
        return {**element, "status": "uncooked",
                "residual": "its FBX job failed: " + (cook_errors[0] if cook_errors else "no error line")}

    mesh = entity.get("mesh")
    if mesh is None:
        # The entity shows no model. Either the converter named none, or the
        # model it named was never produced, or it exists and is not shown.
        hints: List[str] = []
        for component in traced.get("components", []):
            _collect_hints(component.get("emitted"), hints)
        models = [hint for hint in hints if hint.lower().endswith(".azmodel")]
        if not models:
            return {**element, "status": "fail", "signature": "mesh: the converter emitted no model",
                    "residual": "the entity has no mesh component"}
        element["model"] = models[0]
        if not (cycle.bed.o3de_root / "Cache" / "pc" / models[0]).is_file():
            return {**element, "status": "uncooked",
                    "residual": f"the model the prefab names was not produced: {models[0]}",
                    "signature": "mesh: the model the prefab names was not produced"}
        return {**element, "status": "fail", "signature": "mesh: model produced and not shown",
                "residual": "the entity shows no model"}
    if not mesh["ready"]:
        return {**element, "status": "uncooked", "model": mesh["asset"]}

    unity_local = cycle.truth.mesh_positions(truth_key)
    model_local = cycle.record.model_positions(mesh["key"])
    expected = cmp.unity_points_to_o3de(transform_points(frame_unity, unity_local))
    actual = transform_points(frame_o3de, model_local)
    cycle.draw("unity", "mesh", expected, views.triangle_edges(cycle.truth.mesh_indices(truth_key)))
    cycle.draw("o3de", "mesh", actual, views.triangle_edges(cycle.record.model_indices(mesh["key"])))
    gate = cmp.noise_gate(expected, cycle.tolerance_m)
    fit = cmp.fit_placement(actual, expected, gate)
    element.update({"model": mesh["asset"], "fit": fit, "distance": cmp.two_way_distance(actual, expected),
                    "vertices": [len(unity_local), len(model_local)]})

    # Import parity: the model in its own space against Unity's mesh in its own.
    cache_key = (truth_key, mesh["key"])
    if cache_key not in cycle._import_cache:
        unity_mapped = cmp.unity_points_to_o3de(unity_local)
        residual = cmp.find_residual(model_local, unity_mapped, cmp.noise_gate(unity_mapped, cycle.tolerance_m))
        kind = cmp.residual_class(residual, cycle.tolerance_m)
        rule = _visual_rule(cycle, element["fbx"], item["mesh"]["name"], mesh_guid)
        cycle._import_cache[cache_key] = {
            "mesh": item["mesh"]["name"], "fbx": element["fbx"], "model": mesh["asset"], "facts": facts,
            "class": kind + explain_shift(residual, rule, cycle.tolerance_m),
            "text": cmp.describe_residual(residual, cycle.tolerance_m), "residual": residual,
            "rule": rule,
        }
    imported = cycle._import_cache[cache_key]
    element["import"] = {"class": imported["class"], "text": imported["text"]}

    # The verdict is on where the mesh sits (see placement_verdict).
    element["truth_quantum_mm"] = truth_quantum_mm(cycle, truth_key, unity_local, frame_unity)
    allowed, strict = placement_verdict(cycle, fit, expected, element["truth_quantum_mm"])
    if allowed and abs(fit["scale"] - 1.0) <= SCALE_TOLERANCE * 5:
        element["status"] = "pass"
        if not strict:
            element["within_rounding"] = True
        return element

    residual = cmp.find_residual(actual, expected, gate)
    kind = cmp.residual_class(residual, cycle.tolerance_m)
    element["status"] = "fail"
    element["residual"] = cmp.describe_residual(residual, cycle.tolerance_m)
    if kind == "none":
        # The search finds nothing to correct, yet the fit is off: the two
        # meshes are in place and are not the same set of vertices.
        kind = "different vertices"
        element["residual"] = (f"in place, but only {fit['matched'] * 100:.0f} % of the vertices have a partner; "
                               f"fit offset {fit['offset_mm']:.1f} mm, rotation {fit['rotation_deg']:.2f} deg")
    element["signature"] = f"mesh: in place {kind} | import {imported['class']} | {_facts_text(facts)}"
    return element


def _visual_rule(cycle: Cycle, fbx_name: str, mesh_name: str, mesh_guid: str = "") -> dict:
    """The coordinate rule the converter wrote for one mesh node, from the
    last assetinfo write of its file: ``{"translation", "rotation",
    "translation_source"}``, empty when it wrote none."""
    write = cycle.trace.last_assetinfo(fbx_name, mesh_guid) or {}
    for group in write.get("groups", []):
        if group["kind"] == "visual" and group["node_paths"] and \
                group["node_paths"][0].split(".")[-1] == mesh_name:
            return {"translation": group["translation"], "rotation": group["rotation"],
                    "translation_source": group["translation_source"]}
    return {}


def explain_shift(residual: dict, rule: dict, tolerance_m: float, slack_m: float = 0.006) -> str:
    """Relate the shift a model needs to the translation its rule carries.
    Returns text to append to the residual's class, or an empty string.

    The slack covers Unity's vertex noise and the rounding of the rule."""
    if not residual["found"] or residual["name"] != "identity":
        return ""
    shift = np.asarray(residual["shift"])
    if np.linalg.norm(shift) <= tolerance_m:
        return ""
    translation = rule.get("translation")
    if not translation:
        return " (the rule has no translation)"
    source = rule.get("translation_source") or "rule"
    if np.linalg.norm(shift + np.asarray(translation)) <= slack_m:
        return f" = minus the rule's {source} translation"
    if np.linalg.norm(shift) < 0.01:
        return f" under 1 cm (the rule's {source} translation is close)"
    return f" (differs from the rule's {source} translation)"


def _fbx_context(cycle: Cycle, fbx_name: str, mesh_name: str, mesh_guid: str = "") -> dict:
    """What the trace knows about the file a mesh comes from."""
    facts = cycle.trace.facts_of(fbx_name, mesh_guid)
    write = cycle.trace.last_assetinfo(fbx_name, mesh_guid) or {}
    node = (facts.get("nodes") or {}).get(mesh_name, {})
    return {
        "up_axis":    {1: "Y-up", 2: "Z-up"}.get(write.get("up_axis"), "unknown up"),
        "mesh_nodes": len(facts.get("geometries") or []),
        "node":       "sub node" if node.get("parent") else "root node",
        "writes":     len(cycle.trace.assetinfo_writes(fbx_name, mesh_guid)),
    }


def _facts_text(facts: dict) -> str:
    count = "single-mesh" if facts["mesh_nodes"] <= 1 else "multi-mesh"
    return f"{facts['up_axis']}, {count} FBX, {facts['node']}"


# ----- Colliders ------------------------------------------------------------

def unity_collider_geometry(cycle: Cycle, collider: dict, frame_unity: np.ndarray) -> Optional[dict]:
    """A Unity collider in the prefab frame, O3DE axes: corner or vertex
    points for a box or a mesh, centre(s) and radius for a sphere or a
    capsule. None for a kind that is not measured."""
    kind = collider["type"]
    _, _, scale, _ = cmp.decompose(frame_unity)

    if kind == "Box":
        corners = box_corners(collider["center"], collider["size"])
        points = cmp.unity_points_to_o3de(transform_points(frame_unity, corners))
        cycle.draw("unity", "collider", points, views.box_edges())
        return {"kind": kind, "points": points}

    if kind == "Sphere":
        center = cmp.unity_points_to_o3de(transform_points(frame_unity, np.array([collider["center"]])))[0]
        return {"kind": kind, "center": center, "radius": collider["radius"] * float(scale.max())}

    if kind == "Capsule":
        axis = int(collider["direction"])
        others = [index for index in range(3) if index != axis]
        radius = collider["radius"] * float(scale[others].max())
        height = max(collider["height"] * float(scale[axis]), 2.0 * radius)
        direction = frame_unity[:3, axis] / max(float(scale[axis]), 1e-12)
        center = transform_points(frame_unity, np.array([collider["center"]]))[0]
        ends = np.array([center - direction * (height / 2.0 - radius),
                         center + direction * (height / 2.0 - radius)])
        ends = cmp.unity_points_to_o3de(ends)
        return {"kind": kind, "ends": ends, "radius": radius}

    if kind == "Mesh" and collider["hasMesh"]:
        key = cycle.truth.mesh_key(collider["mesh"])
        local = cycle.truth.mesh_positions(key)
        points = cmp.unity_points_to_o3de(transform_points(frame_unity, local))
        cycle.draw("unity", "collider", points, views.triangle_edges(cycle.truth.mesh_indices(key)))
        return {"kind": "Convex" if collider["convex"] else "Mesh", "points": points,
                "quantum_mm": truth_quantum_mm(cycle, key, local, frame_unity)}
    return None


# The entity an older converter made for a collider that could not sit on its
# object's own: "<object>_Collider_<n>", n the collider's place in Unity's list.
COLLIDER_ENTITY = re.compile(r"_Collider_(\d+)$")

NO_POINTS = np.empty((0, 3))


def collider_pairs(cycle: Cycle, objects: List[dict], matched: Dict[int, Tuple[dict, dict]],
                   frames: Dict[int, np.ndarray], container: dict,
                   container_inverse: np.ndarray) -> Dict[int, dict]:
    """Which O3DE collider shape stands for which Unity collider, over one
    placed prefab: ``{object index: {"geometry": [Unity's, per collider],
    "shapes": [the shape's points, per collider], "left_over": n}}``.

    ``matched`` gives each object its entity and trace record, ``frames``
    its matrix in the prefab frame (Unity's axes). Points are in the prefab
    frame (O3DE's axes); a collider no shape stands for has none.

    A collider's shape may sit on its object's own entity, or on an entity
    above it up to the prefab's container: the converter puts a collider
    there when its object's entity carries a scale by axis, which no
    primitive collider takes. An older converter gave such a collider an
    entity of its own below the object, named after the collider's place
    (``COLLIDER_ENTITY``); that name pairs it.

    The rest is paired by where the shapes stand, nearest first: one entity
    holds its colliders in an order its components do not fix, and a host
    above holds the colliders of several objects. A collider that is
    switched off or has nothing to measure claims no shape. A shape no
    collider claims is left over on the object whose entity holds it (the
    container's, on the root object)."""
    shapes: List[np.ndarray] = []           # every shape of the prefab, by id
    on_entity: Dict[str, List[int]] = {}    # entity id -> its shapes' ids

    def shapes_of(entity: dict) -> List[int]:
        if entity["id"] not in on_entity:
            on_entity[entity["id"]] = []
            for shape in entity["colliders"]:
                pose = matrix_from_rows(shape["bodyWorld"]) @ matrix_from_trs(
                    shape["localPosition"], shape["localRotation"], 1.0)
                points = transform_points(container_inverse @ pose, cycle.record.collider_positions(shape["key"]))
                cycle.draw("o3de", "collider", points,
                           views.triangle_edges(cycle.record.collider_indices(shape["key"])))
                on_entity[entity["id"]].append(len(shapes))
                shapes.append(points)
        return on_entity[entity["id"]]

    by_index = {item["index"]: item for item in objects}
    paired: Dict[int, dict] = {}
    owned: Dict[int, List[int]] = {}        # object index -> the shapes left over there count for
    candidates = []                         # (cost, object index, collider place, shape id)
    for index, (entity, traced) in matched.items():
        item = by_index[index]
        geometry = [None if not collider.get("enabled", True)
                    else unity_collider_geometry(cycle, collider, frames[index])
                    for collider in item["colliders"]]
        paired[index] = {"geometry": geometry, "shapes": [NO_POINTS] * len(geometry), "left_over": 0}
        places = [place for place, measured in enumerate(geometry) if measured is not None]

        # Older form: an entity of the collider's own, below the object. All
        # it holds stands for the collider its name gives.
        named: Dict[int, int] = {}          # shape id -> the collider place its entity names
        child_ids = {child["entity_id"] for child in (traced or {}).get("child_entities", [])}
        owned[index] = list(shapes_of(entity))
        for child in cycle.children.get(entity["id"], []):
            if child["prefab"]["alias"] not in child_ids or not shapes_of(child):
                continue
            numbered = COLLIDER_ENTITY.search(child["name"])
            if numbered and int(numbered.group(1)) < len(geometry):
                named[len(shapes)] = int(numbered.group(1))
                owned[index].append(len(shapes))
                shapes.append(np.concatenate([shapes[shape_id] for shape_id in shapes_of(child)]))
            else:
                owned[index] += shapes_of(child)

        pool = list(owned[index])
        for above in entities_above(cycle, entity, container):
            pool += shapes_of(above)
        for shape_id in pool:
            for place in places:
                if shape_id in named:
                    if named[shape_id] == place:
                        candidates.append((-1.0, index, place, shape_id))
                    continue
                candidates.append((bounds_distance(geometry[place], shapes[shape_id]), index, place, shape_id))

    claimed, filled = set(), set()
    for _, index, place, shape_id in sorted(candidates, key=lambda candidate: candidate[0]):
        if shape_id in claimed or (index, place) in filled:
            continue
        claimed.add(shape_id)
        filled.add((index, place))
        paired[index]["shapes"][place] = shapes[shape_id]

    # What is left on an object's entity stands for its switched-off
    # colliders first (a shape where Unity has none), then is left over.
    for index in paired:
        switched_off = [place for place, collider in enumerate(by_index[index]["colliders"])
                        if not collider.get("enabled", True)]
        spare = [shape_id for shape_id in owned[index] if shape_id not in claimed]
        for place, shape_id in zip(switched_off, spare):
            claimed.add(shape_id)
            paired[index]["shapes"][place] = shapes[shape_id]
        paired[index]["left_over"] = sum(1 for shape_id in owned[index] if shape_id not in claimed)
    root = objects[0]["index"] if objects else None
    container_left = sum(1 for shape_id in shapes_of(container) if shape_id not in claimed)
    if container_left and root in paired:
        paired[root]["left_over"] += container_left
    return paired


def entities_above(cycle: Cycle, entity: dict, container: dict) -> List[dict]:
    """The entities above one, nearest first, up to and with the container
    of the prefab it is in."""
    above: List[dict] = []
    current = entity
    while current["id"] != container["id"] and len(above) < 256:
        current = cycle.by_id.get(current["parent"])
        if current is None:
            break
        above.append(current)
    return above


def bounds_distance(geometry: dict, points: np.ndarray) -> float:
    """How far a shape's bounds lie from a Unity collider's, in metres: the
    largest difference of the six faces of the two boxes, both in the
    prefab frame. Enough to pair a shape with its collider, not to judge
    it (``collider_elements`` does that)."""
    if "points" in geometry:
        low, high = geometry["points"].min(axis=0), geometry["points"].max(axis=0)
    elif geometry["kind"] == "Sphere":
        low, high = geometry["center"] - geometry["radius"], geometry["center"] + geometry["radius"]
    else:
        low = geometry["ends"].min(axis=0) - geometry["radius"]
        high = geometry["ends"].max(axis=0) + geometry["radius"]
    if len(points) == 0:
        return float("inf")
    return float(max(np.abs(points.min(axis=0) - low).max(), np.abs(points.max(axis=0) - high).max()))


def collider_elements(cycle: Cycle, item: dict, paired: dict) -> List[dict]:
    """The elements of one object's colliders, each against the shape
    ``collider_pairs`` found for it."""
    shapes, left_over = paired["shapes"], paired["left_over"]
    elements = []
    for index, collider in enumerate(item["colliders"]):
        element = {"kind": "collider", "collider": collider["type"], "index": index}
        if not collider.get("enabled", True):
            # Switched off in Unity: nothing collides, and nothing must here.
            if len(shapes[index]) == 0:
                elements.append({**element, "status": "pass", "expected": "none: the collider is switched off"})
            else:
                elements.append({**element, "status": "fail",
                                 "residual": "Unity's collider is switched off; O3DE holds a shape",
                                 "signature": "collider: a shape though switched off in Unity"})
            continue
        geometry = paired["geometry"][index]
        if geometry is None:
            elements.append({**element, "status": "unmeasured"})
            continue
        element["collider"] = geometry["kind"]
        if len(shapes[index]) == 0:
            elements.append({**element, "status": "fail", "residual": "no collider shape in O3DE",
                             "signature": f"collider {geometry['kind']}: no shape in O3DE"})
            continue

        actual = np.unique(np.round(shapes[index], 6), axis=0)
        limit = cycle.tolerance["geometry_mm"]
        if geometry["kind"] == "Sphere":
            worst = cmp.sphere_surface_distances(actual, geometry["center"], geometry["radius"]).max()
            distance = {"max_mm": float(worst * 1000.0), "measure": "surface"}
            expected = None
        elif geometry["kind"] == "Capsule":
            worst = cmp.capsule_surface_distances(actual, geometry["ends"][0], geometry["ends"][1],
                                                  geometry["radius"]).max()
            distance = {"max_mm": float(worst * 1000.0), "measure": "surface"}
            expected = None
        elif geometry["kind"] == "Convex":
            # A cooked hull moves vertices: compare the two boxes.
            expected = geometry["points"]
            worst = max(np.abs(actual.min(axis=0) - expected.min(axis=0)).max(),
                        np.abs(actual.max(axis=0) - expected.max(axis=0)).max())
            distance = {"max_mm": float(worst * 1000.0), "measure": "bounds"}
            limit = limit * CONVEX_SLACK + geometry["quantum_mm"]
        elif geometry["kind"] == "Mesh":
            # Unity's vertices carry compression noise: judge where the mesh
            # sits, as for a render mesh (placement_verdict).
            expected = geometry["points"]
            fit = cmp.fit_placement(actual, expected, cmp.noise_gate(expected, cycle.tolerance_m))
            allowed, strict = placement_verdict(cycle, fit, expected, geometry["quantum_mm"])
            distance = {"max_mm": float(fit["offset_mm"]), "measure": "fit", "rotation_deg": fit["rotation_deg"],
                        "matched": fit["matched"], "noise_mm": fit["noise_mm"]}
            if allowed:
                elements.append({**element, "distance": distance, "status": "pass",
                                 **({} if strict else {"within_rounding": True})})
                continue
            distance["max_mm"] = max(distance["max_mm"], limit * 2)     # not in place: it must not pass below
        else:
            expected = geometry["points"]
            distance = {**cmp.two_way_distance(actual, expected), "measure": "points"}

        element["distance"] = distance
        if distance["max_mm"] <= limit:
            elements.append({**element, "status": "pass"})
            continue

        if expected is not None:
            gate = (cmp.noise_gate(expected, cycle.tolerance_m) if geometry["kind"] in ("Mesh", "Convex")
                    else cycle.tolerance_m)
            residual = cmp.find_residual(actual, expected, gate)
            text = cmp.describe_residual(residual, cycle.tolerance_m)
            kind_class = cmp.residual_class(residual, cycle.tolerance_m)
        else:
            text, kind_class = f"off the Unity surface by {distance['max_mm']:.1f} mm", "off surface"
        elements.append({**element, "status": "fail", "residual": text,
                         "signature": f"collider {geometry['kind']}: {kind_class}"})

    if left_over:
        elements.append({"kind": "collider", "collider": "extra", "status": "fail",
                         "residual": f"{left_over} more shape(s) in O3DE than colliders in Unity",
                         "signature": "collider: more shapes in O3DE than in Unity"})
    return elements


# ----- Materials ------------------------------------------------------------

def material_element(item: dict, traced: dict) -> dict:
    """Are the materials on the renderer the ones Unity has, by name? The
    slot each sits on is not checked.

    A material that is no asset of the project (Unity's own default, which a
    cube made in the editor carries) has nothing to be converted from; a
    renderer left without a material shows the engine's default, as Unity
    shows its own. Such materials are listed, not asked for."""
    in_project = [material for material in item["materials"]
                  if material["name"] and material.get("assetPath", "").startswith("Assets/")]
    not_assets = sorted({material["name"].lower() for material in item["materials"]
                         if material["name"] and material not in in_project})
    wanted = sorted({material["name"].lower() for material in in_project})
    hints: List[str] = []
    for component in traced.get("components", []):
        _collect_hints(component.get("emitted"), hints)
    emitted = sorted({Path(hint).name.split(".")[0].lower() for hint in hints
                      if ".azmaterial" in hint.lower() or ".material" in hint.lower()})
    element = {"kind": "materials", "unity": wanted, "o3de": emitted}
    if not_assets:
        element["unity_not_project_assets"] = not_assets
    if wanted == emitted:
        return {**element, "status": "pass"}
    missing = sorted(set(wanted) - set(emitted))
    return {**element, "status": "fail",
            "residual": f"missing in O3DE: {missing}; only in O3DE: {sorted(set(emitted) - set(wanted))}",
            "signature": "materials: " + ("none emitted" if not emitted else "set differs")}


def _collect_hints(value, hints: List[str]) -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            if key == "assetHint" and isinstance(inner, str):
                hints.append(inner)
            else:
                _collect_hints(inner, hints)
    elif isinstance(value, list):
        for inner in value:
            _collect_hints(inner, hints)


# =============================================================================
# ONE PREFAB
# =============================================================================

def compare_prefab(cycle: Cycle, entry: dict) -> dict:
    hierarchy = cycle.truth.hierarchy(entry)
    name = cycle.bed.label(entry["assetPath"])
    result = {"name": name, "guid": entry["guid"], "assetPath": entry["assetPath"],
              "objects": [], "notes": []}
    objects = hierarchy["objects"]

    cook_errors = cycle.failed_sources.get(Path(entry["assetPath"]).name.lower())
    if cook_errors is not None:
        result["notes"].append("its prefab job failed in the Asset Processor: " + (cook_errors[0] if cook_errors else ""))

    cell = cycle.cell_for(entry)
    container = cycle.entities.get((cell["alias"], "ContainerEntity")) if cell else None
    if not objects or cycle.trace.prefab(entry["guid"]) is None or container is None:
        reason = ("it is empty in Unity" if not objects else
                  "the converter wrote no prefab for it" if cycle.trace.prefab(entry["guid"]) is None else
                  "its instance is not in the level")
        result.update({"status": "unmatched", "notes": result["notes"] + [reason]})
        return result

    container_inverse = np.linalg.inv(matrix_from_rows(container["world"]))
    root_matrix = matrix_from_rows(objects[0]["matrix"])
    to_prefab_frame = cmp.prefab_frame(root_matrix)
    result["root_stored"] = {"position": objects[0]["localPosition"], "rotation": objects[0]["localRotation"],
                             "scale": objects[0]["localScale"]}

    # Renderers of lower levels of detail are dropped by the converter on purpose.
    stripped = set()
    for item in objects:
        kept = set(item["lods"][0]["rendererObjects"]) if item["lods"] else set()
        for level in item["lods"][1:]:
            stripped.update(index for index in level["rendererObjects"] if index not in kept)

    # Every object's entity first: a collider's shape may sit on another
    # object's entity (`collider_pairs`).
    resolved = {item["index"]: resolve_entity(cycle, cell["alias"], item) for item in objects}
    frames = {item["index"]: to_prefab_frame @ matrix_from_rows(item["matrix"]) for item in objects}
    pairs = collider_pairs(cycle, objects,
                           {index: (entity, traced) for index, (entity, traced, _) in resolved.items()
                            if entity is not None},
                           frames, container, container_inverse)

    matched_ids = set()
    for item in objects:
        record = {"index": item["index"], "path": item["path"], "elements": []}
        result["objects"].append(record)
        frame_unity = frames[item["index"]]
        entity, traced, why = resolved[item["index"]]

        if entity is None:
            status = "lod_stripped" if item["index"] in stripped else "unmatched"
            record["elements"].append({"kind": "object", "status": status, "residual": why,
                                       "signature": f"object: {why}"})
            continue
        matched_ids.add(entity["id"])
        frame_o3de = container_inverse @ entity_matrix(entity)

        record["entity"] = entity["prefab"]["alias"]
        record["elements"].append(transform_element(
            cycle, cmp.unity_matrix_to_o3de(frame_unity), own_transform(frame_o3de, traced), traced))
        if item["hasMesh"] and item["hasRenderer"] and shows_a_mesh(cycle, item):
            if item.get("rendererEnabled", True):
                record["elements"].append(mesh_element(cycle, item, entity, traced, frame_unity, frame_o3de))
                record["elements"].append(material_element(item, traced))
            else:
                record["elements"].append(hidden_mesh_element(item, entity))
        if item["colliders"] or pairs[item["index"]]["left_over"]:
            record["elements"] += collider_elements(cycle, item, pairs[item["index"]])

    statuses = [element["status"] for record in result["objects"] for element in record["elements"]]
    result["status"] = next((status for status in STATUS_ORDER if status in statuses), "pass")
    result["counts"] = {status: statuses.count(status) for status in STATUS_ORDER if status in statuses}
    return result


def hidden_mesh_element(item: dict, entity: dict) -> dict:
    """An object whose renderer Unity has switched off shows nothing: its
    entity must hold no model."""
    element = {"kind": "mesh", "mesh": item["mesh"]["name"], "expected": "none: the renderer is switched off"}
    if entity.get("mesh") is None:
        return {**element, "status": "pass"}
    return {**element, "status": "fail", "residual": "Unity's renderer is switched off; O3DE shows the model",
            "signature": "mesh: shown though its renderer is off in Unity"}


def shows_a_mesh(cycle: Cycle, item: dict) -> bool:
    """Whether an object's mesh has anything to show. A model file may hold
    a mesh without vertices; Unity shows nothing for it, the converter emits
    nothing for it, and there is nothing to measure."""
    record = cycle.truth.meshes.get(cycle.truth.mesh_key(item["mesh"]))
    return record is None or record.get("vertexCount", 0) > 0


# =============================================================================
# ONE SCENE
# Where each placed prefab instance stands in the converted level.
# =============================================================================

def compare_scene(cycle: Cycle, entry: dict) -> Optional[dict]:
    """Compare the world placement of every prefab instance of a Unity scene
    with its container entity in the converted level. None when the level
    was not probed."""
    name = cycle.bed.level_name(cycle.scene_file(entry))
    folder = cycle.bed.probe_dir / f"scene_{file_name_of(cycle.bed.level_path(cycle.scene_file(entry)))}" / "o3de"
    traced = cycle.trace.scene(name)
    if not (folder / "record.json").is_file() or traced is None:
        return None

    record = O3deRecord(folder)
    containers = {"/".join(entity["prefab"]["instancePath"].split("/")[1:]): entity
                  for entity in record.entities if entity["prefab"]["isContainer"]}
    roots = instance_roots(record, containers)
    aliases = {instance.get("unity_instance_file_id", instance["go_file_id"]): instance["instance_alias"]
               for instance in traced["instances"]}
    objects = cycle.truth.hierarchy(entry)["objects"]

    # Objects of the scene itself (a light, a camera): by their file id.
    own = {entity["prefab"]["alias"]: entity for entity in record.entities
           if "/" not in entity["prefab"]["instancePath"] and not entity["prefab"]["isContainer"]}
    own_aliases = {entity["go_file_id"]: entity["entity_id"] for entity in traced["entities"]}
    own_traces = {entity["go_file_id"]: entity for entity in traced["entities"]}

    # What each placement holds, on both sides (see placement_shows).
    unity_placements: Dict[str, List[dict]] = defaultdict(list)
    for item in objects:
        unity_placements[item["identity"][0]["instanceFileId"]].append(item)
    o3de_placements: Dict[str, List[dict]] = defaultdict(list)
    placed_entities: Dict[Tuple[str, str], dict] = {}        # (placement path, alias) -> entity
    for entity in record.entities:
        parts = entity["prefab"]["instancePath"].split("/")
        if len(parts) > 1:
            o3de_placements[parts[1]].append(entity)
            placed_entities[("/".join(parts[1:]), entity["prefab"]["alias"])] = entity

    rows = []
    for item in objects:
        link = item["identity"][0]
        if not link["instanceFileId"]:
            row = {"name": item["name"], "path": item["path"], "source": "(scene object)"}
            entity = own.get(own_aliases.get(link["fileId"], ""))
            if entity is None:
                row.update({"status": "unmatched", "signature": "scene: object not in the level",
                            "residual": "the converter made no entity for it"})
            elif in_user_interface(item):
                row.update({"status": "unmeasured", "residual": USER_INTERFACE})
            else:
                expected = cmp.unity_matrix_to_o3de(matrix_from_rows(item["matrix"]))
                measured = own_transform(entity_matrix(entity), own_traces.get(link["fileId"]))
                element = transform_element(cycle, expected, measured, {"rule": "scene object"})
                row.update({key: element[key] for key in ("status", "delta") if key in element})
                if element["status"] == "fail":
                    row["signature"] = element["signature"].replace("transform:", "scene:")
                    row["residual"] = element["residual"]
            rows.append(row)
            continue

        parent = objects[item["parent"]] if item["parent"] >= 0 else None
        placed = item["isInstanceRoot"] and (
            parent is None or parent["identity"][0]["instanceFileId"] != link["instanceFileId"])
        if not placed:
            continue
        row = {"name": item["name"], "path": item["path"], "source": Path(item["instanceSourcePath"]).stem}
        alias = aliases.get(link["instanceFileId"])
        container = containers.get(alias) if alias else None
        # A model file placed in the scene is no prefab: the converter makes
        # its objects entities of the level itself, under the ids Unity
        # gives them there.
        model_object = instance_object_id(link["instanceFileId"], link["fileId"]) if alias is None else ""
        model_entity = own.get(own_aliases.get(model_object, ""))
        if model_entity is not None:
            expected = cmp.unity_matrix_to_o3de(matrix_from_rows(item["matrix"]))
            measured = own_transform(entity_matrix(model_entity), own_traces.get(model_object))
            element = transform_element(cycle, expected, measured, {"rule": "scene model"})
            row.update({key: element[key] for key in ("status", "delta") if key in element})
            if element["status"] == "fail":
                row["signature"] = element["signature"].replace("transform:", "scene:")
                row["residual"] = element["residual"]
        elif container is None and not item["instanceSourcePath"]:
            # Unity shows a placeholder here: the project has lost the prefab,
            # and there is nothing a level could hold for it.
            row.update({"status": "unmeasured",
                        "residual": "the Unity project has lost the prefab this placement names"})
        elif container is None:
            row.update({"status": "unmatched", "signature": "scene: instance not in the level",
                        "residual": "the converter placed no instance for it" if alias is None
                                    else "its instance is not in the level"})
        elif in_user_interface(item):
            row.update({"status": "unmeasured", "residual": USER_INTERFACE})
        else:
            expected = cmp.unity_matrix_to_o3de(matrix_from_rows(item["matrix"]))
            # Measured at the placed prefab's own root, which carries a
            # non-uniform scale of the placement (see instance_roots).
            placed = roots.get(alias, container)
            measured = entity_matrix(placed)
            if placed is not container:
                measured = own_transform(measured, prefab_root_trace(cycle, item.get("instanceSourceGuid", "")))
            element = transform_element(cycle, expected, measured, {"rule": "scene instance"})
            row.update({key: element[key] for key in ("status", "delta") if key in element})
            if element["status"] == "fail":
                row["signature"] = element["signature"].replace("transform:", "scene:")
                row["residual"] = element["residual"]
            # In place: does it show and collide with what Unity's does?
            row["shows"] = placement_shows(cycle, unity_placements[link["instanceFileId"]],
                                           o3de_placements.get(alias.split("/")[0], []))
            differs = [what for what, (unity, o3de) in row["shows"].items() if unity is not None and unity != o3de]
            if differs and row["status"] == "pass":
                row.update({"status": "fail", "signature": f"scene: {' and '.join(differs)} differ [scene instance]",
                            "residual": "; ".join(f"{what}: Unity {row['shows'][what][0]}, O3DE {row['shows'][what][1]}"
                                                  for what in differs)})
            # And does every object inside it stand where Unity's does?
            row["inside"] = objects_inside(cycle, unity_placements[link["instanceFileId"]], alias.split("/")[0],
                                           placed_entities)
            if row["inside"]["off"] and row["status"] == "pass":
                row.update({"status": "fail", "signature": "scene: objects inside not in place [scene instance]",
                            "residual": f"{row['inside']['off']} of {row['inside']['objects']} object(s) inside; "
                                        f"the worst: {row['inside']['worst']}"})
        rows.append(row)

    lighting = lighting_row(cycle, entry, folder)
    if lighting is not None:
        rows.append(lighting)

    entity_of = entities_of_objects(cycle, objects, aliases, own, own_aliases, placed_entities)
    rows += structure_rows(objects, record, entity_of)
    rows.append(notes_row(cycle, objects, entity_of, record))

    statuses = [row["status"] for row in rows]
    return {"name": name, "level_probe": record.done,
            "counts": {status: statuses.count(status) for status in STATUS_ORDER if status in statuses},
            "instances": rows}


def entities_of_objects(cycle: Cycle, objects: List[dict], aliases: Dict[str, str], own: Dict[str, dict],
                        own_aliases: Dict[str, str],
                        placed_entities: Dict[Tuple[str, str], dict]) -> Dict[int, dict]:
    """``{a Unity object's index: its entity}`` for every object of a scene
    that has one - the scene's own, the placements, and what is inside
    them."""
    entity_of: Dict[int, dict] = {}
    for item in objects:
        link = item["identity"][0]
        if not link["instanceFileId"]:
            entity = own.get(own_aliases.get(link["fileId"], ""))
        elif link["instanceFileId"] in aliases:
            entity, _ = _entity_in_placement(cycle, aliases[link["instanceFileId"]].split("/")[0], item,
                                             placed_entities)
        else:
            # An object of a model file placed straight in the scene.
            try:
                entity = own.get(own_aliases.get(instance_object_id(link["instanceFileId"], link["fileId"]), ""))
            except ValueError:
                entity = None
        if entity is not None:
            entity_of[item["index"]] = entity
    return entity_of


USER_INTERFACE = "an object of a user interface: where its layout puts it is not converted"


def in_user_interface(item: dict) -> bool:
    """Whether a Unity object is laid out by a user interface (it has a rect
    transform in place of a transform). Unity works out where such an object
    stands from its anchors and the size of its canvas, or of the screen.
    The converter keeps the object, its parent and its state, not that."""
    return "RectTransform" in item.get("components", [])


def structure_rows(objects: List[dict], record, entity_of: Dict[int, dict]) -> List[dict]:
    """Two rows about a scene as a whole, over every object that has an
    entity (``entities_of_objects``):

      - the hierarchy: each object's entity hangs under the entity of the
        object Unity has it under. (An entity that only places a prefab,
        its container, is passed over: Unity has no such object.)
      - the active state: each entity starts active exactly when its object
        is active in Unity, itself and everything above it. A parent that
        is switched off takes all below it along.

    This is what a port of a level's gameplay stands on: which pieces
    belong to which group, and which group a switch turns on and off."""
    by_id = {entity["id"]: entity for entity in record.entities}

    def parent_entity(entity: dict) -> Optional[dict]:
        """The entity above, passing over the ones that only place a prefab."""
        above = by_id.get(entity["parent"])
        while above is not None and above["prefab"]["isContainer"]:
            above = by_id.get(above["parent"])
        return above

    active: Dict[int, bool] = {}
    for item in objects:                                    # parents come before their children
        above = active.get(item["parent"], True) if item["parent"] >= 0 else True
        active[item["index"]] = bool(item.get("activeSelf", True)) and above

    misplaced, wrong_state, parents_compared, states_compared = [], [], 0, 0
    for item in objects:
        entity = entity_of.get(item["index"])
        if entity is None:
            continue
        if "startsActive" in entity:
            states_compared += 1
            if bool(entity["startsActive"]) != active[item["index"]]:
                wrong_state.append(f"{item['path']} ({'on' if active[item['index']] else 'off'} in Unity)")
        if item["parent"] >= 0 and item["parent"] in entity_of:
            parents_compared += 1
            above = parent_entity(entity)
            if above is None or above["id"] != entity_of[item["parent"]]["id"]:
                misplaced.append(f"{item['path']} (under '{above['name'] if above else 'nothing'}')")

    def row(name: str, compared: int, wrong: List[str], what: str) -> dict:
        result = {"name": name, "path": f"{compared} object(s) compared", "source": "(scene structure)",
                  "status": "fail" if wrong else "pass"}
        if wrong:
            result["signature"] = f"scene: {what}"
            result["residual"] = f"{len(wrong)} of {compared}: " + "; ".join(wrong[:5])
            result["all"] = wrong
        return result

    return [row("(hierarchy)", parents_compared, misplaced, "objects under another parent than in Unity"),
            row("(active state)", states_compared, wrong_state, "objects that start active where Unity has them off, or the reverse")]


# What Unity calls the components the converter has a counterpart for, or
# that say nothing on their own (`platforms.unity.unconverted.SILENT`).
CONVERTED_COMPONENTS = frozenset(build_dispatch_table(load_component_processors())) | SILENT
NOTE_TYPE, TAG_TYPE = "EditorCommentComponent", "EditorTagComponent"


def notes_row(cycle: Cycle, objects: List[dict], entity_of: Dict[int, dict], record) -> dict:
    """One row about what a scene's objects carry that the converter has no
    counterpart for (scripts, animators, timelines, cameras), over every
    object that has an entity:

      - each such component Unity lists on the object is named in a note
        on the entity (`platforms.unity.unconverted`), a script by the
        class name Unity itself gives it;
      - the engine took the note for a Comment component;
      - the object's Unity tag is the entity's tag.

    What a note says is read from the converted files (the entity's own
    prefab, and the level's patch for what the scene adds onto a placed
    prefab); that the component is there is read from the probe."""
    files: Dict[str, dict] = {}

    def converted(template: str) -> dict:
        if template not in files:
            files[template] = _read_json(cycle.bed.o3de_root / template)
        return files[template]

    # The level's own file: the one its own entities come from.
    level = converted(next((entity["prefab"]["template"] for entity in record.entities
                           if "/" not in entity["prefab"]["instancePath"]), ""))

    def written(entity: dict) -> Tuple[List[str], List[str]]:
        """The lines of an entity's notes, and its tags, as the files have them."""
        prefab = entity["prefab"]
        components = (converted(prefab["template"]).get("Entities", {}).get(prefab["alias"], {})
                      .get("Components", {}))
        notes = [c for c in components.values() if isinstance(c, dict) and c.get("$type") == NOTE_TYPE]
        tags = [tag for c in components.values() if isinstance(c, dict) and c.get("$type") == TAG_TYPE
                for tag in c.get("Tags", [])]
        # What the scene adds onto an object of a placed prefab, and what a
        # prefab adds onto an object of one it places (a variant onto its
        # base): a patch of that placement, by the entity's path below it.
        # The files from the level down to the entity's own prefab each
        # hold the next one as an instance.
        placements = prefab["instancePath"].split("/")[1:]
        holder = level
        for depth, placement in enumerate(placements):
            instance = holder.get("Instances", {}).get(placement, {})
            inside = "".join(f"/Instances/{below}" for below in placements[depth + 1:])
            added_here = (f"{inside}/Entities/{prefab['alias']}/Components/{ADDED_NOTE}",
                          f"/ContainerEntity/Components/{ADDED_NOTE}")
            notes += [patch["value"] for patch in instance.get("Patches", [])
                      if patch["path"].startswith(added_here)]
            holder = converted(instance.get("Source", ""))
        lines = [line[2:] for note in notes for line in note.get("Configuration", "").split("\n")
                 if line.startswith("- ")]
        return lines, tags

    def named(component: str, lines: List[str]) -> bool:
        return any(line == component or line.startswith((f"{component} ", f"{component},", f"{component}:"))
                   for line in lines)

    compared, wrong = 0, []
    for item in objects:
        entity = entity_of.get(item["index"])
        if entity is None:
            continue
        expected = [component for component in item.get("components", []) if component not in CONVERTED_COMPONENTS]
        tag = item.get("tag", "Untagged")
        if not expected and tag == "Untagged":
            continue
        compared += 1
        lines, tags = written(entity)
        missing = [component for component in expected if not named(component, lines)]
        if missing:
            wrong.append(f"{item['path']} (not noted: {', '.join(missing[:4])})")
        elif expected and entity.get("notes", 1) < 1:
            wrong.append(f"{item['path']} (its note is no Comment component in the engine)")
        elif tag != "Untagged" and (tags != [tag] or entity.get("tags", 1) != 1):
            wrong.append(f"{item['path']} (tag '{tag}' in Unity, {tags or 'none'} here)")

    row = {"name": "(notes)", "path": f"{compared} object(s) compared", "source": "(scene structure)",
           "status": "fail" if wrong else "pass"}
    if wrong:
        row["signature"] = "scene: unconverted components not noted, or a tag not carried"
        row["residual"] = f"{len(wrong)} of {compared}: " + "; ".join(wrong[:5])
        row["all"] = wrong
    return row


def objects_inside(cycle: Cycle, unity_objects: List[dict], placement_alias: str,
                   placed_entities: Dict[Tuple[str, str], dict]) -> dict:
    """Where the objects of one placement stand, each against Unity's:
    ``{"objects": compared, "off": out of tolerance, "worst": the worst one}``.

    A placement's root says where the placement stands. What a placement
    does to its prefab shows below the root: a scale by axis or a mirror
    reaches every object inside it in Unity, and in O3DE only by the
    patches the converter writes for it. An object the converter made no
    entity for (a lower level of detail, a nested model it does not know)
    is not compared."""
    compared, off, worst, worst_text = 0, 0, 0.0, ""
    for item in unity_objects:
        entity, traced = _entity_in_placement(cycle, placement_alias, item, placed_entities)
        if entity is None or in_user_interface(item):
            continue
        expected = cmp.unity_matrix_to_o3de(matrix_from_rows(item["matrix"]))
        element = transform_element(cycle, expected, own_transform(entity_matrix(entity), traced), traced or {})
        compared += 1
        if element["status"] != "fail":
            continue
        off += 1
        delta = element["delta"]
        size = delta["position_mm"] + 1000.0 * delta["scale_error"] + delta["rotation_deg"]
        if size >= worst:
            worst, worst_text = size, f"{item['path'].split('/')[-1]}: {element['residual']}"
    return {"objects": compared, "off": off, "worst": worst_text}


def _entity_in_placement(cycle: Cycle, placement_alias: str, item: dict,
                         placed_entities: Dict[Tuple[str, str], dict]):
    """The entity made of an object inside a scene's placement, and its
    trace record; (None, None) when there is none. The object's identity
    chain starts with its id in the scene; the links after that are followed
    through the trace as for a prefab (``resolve_entity``)."""
    path = placement_alias
    for link in item["identity"][1:]:
        traced = cycle.trace.prefab(link["guid"])
        if traced is None:
            return None, None
        if link["instanceFileId"]:
            nested = next((i for i in traced["instances"] if i["go_file_id"] == link["instanceFileId"]), None)
            if nested is not None:
                path = f"{path}/{nested['instance_alias']}"
                continue
        traced_entity = next((e for e in traced["entities"] if e["go_file_id"] == link["fileId"]), None)
        if traced_entity is None:
            return None, None
        return placed_entities.get((path, traced_entity["entity_id"])), traced_entity
    return None, None


def placement_shows(cycle: Cycle, unity_objects: List[dict], entities: List[dict]) -> Dict[str, list]:
    """What one placement of a scene shows and collides with, as
    ``{"models": [in Unity, in O3DE], "collider shapes": [in Unity, in O3DE]}``.

    This is how a placement's own changes to its prefab are judged: a
    collider or a renderer it removes or switches off is one fewer here, on
    both sides or the row fails.

    In Unity: the mesh renderers that are switched on and show a mesh, and
    the colliders that are switched on and have a shape, over every object
    of the placement - also the objects that are switched off as a whole,
    since an entity that starts inactive still holds its components. A
    placement with a LOD group is not counted for models (the lower levels
    are dropped on purpose): its count is None."""
    has_lods = any(item["lods"] for item in unity_objects)
    models = sum(1 for item in unity_objects
                 if item["hasMesh"] and item["hasRenderer"] and item.get("rendererEnabled", True)
                 and not item.get("skinned") and shows_a_mesh(cycle, item))
    shapes = sum(1 for item in unity_objects for collider in item["colliders"]
                 if collider.get("enabled", True)
                 and (collider["type"] in ("Box", "Sphere", "Capsule") or (collider["type"] == "Mesh" and collider["hasMesh"])))
    return {"models": [None if has_lods else models, sum(1 for entity in entities if entity.get("mesh"))],
            "collider shapes": [shapes, sum(len(entity["colliders"]) for entity in entities)]}


# The quarter turn about X the converter gives an entity that carries its
# spot light itself (platforms.unity.components.light.SPOT_TURN_MATRIX).
LIGHT_TURN = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, -1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]])


def own_transform(matrix: np.ndarray, traced: Optional[dict]) -> np.ndarray:
    """An entity's matrix as the object's own transform: without what the
    converter put on the entity for its mesh or its light."""
    return without_light_turn(without_mesh_stretch(matrix, traced), traced)


def without_light_turn(matrix: np.ndarray, traced: Optional[dict]) -> np.ndarray:
    """An entity's matrix with the turn for its spot light taken out.

    An O3DE spot shines along its entity's +Z, the converted Unity object
    points along +Y. An object that holds only the light has its own entity
    turned between the two (the trace's ``light_turn``); the transform row
    is about the object's transform, which is the one before the turn."""
    if not (traced or {}).get("light_turn"):
        return matrix
    return matrix @ LIGHT_TURN.T


def without_mesh_stretch(matrix: np.ndarray, traced: Optional[dict]) -> np.ndarray:
    """An entity's matrix with its mesh's own stretch taken out of the scale.

    A model whose size differs by axis in a way the import rule cannot hold
    gets the rest as part of its entity's non-uniform scale (the trace's
    ``mesh_stretch``). That part belongs to the mesh, and the mesh row
    measures it; the transform row is about the object's own transform."""
    stretch = (traced or {}).get("mesh_stretch")
    if not stretch:
        return matrix
    return matrix @ np.diag([1.0 / factor for factor in stretch] + [1.0])


def prefab_root_trace(cycle: Cycle, prefab_guid: str) -> Optional[dict]:
    """The trace record of a converted prefab's root entity."""
    traced = cycle.trace.prefab(prefab_guid) if prefab_guid else None
    return next((entity for entity in (traced or {}).get("entities", [])
                 if entity.get("parent_entity_id") == "ContainerEntity"), None)


def instance_roots(record, containers: Dict[str, dict]) -> Dict[str, dict]:
    """For each placed prefab, by the same key as its container: the
    prefab's own root entity, where there is exactly one entity under the
    container.

    Unity's instance root is both things at once. In O3DE the container
    places the instance, and the root entity under it stands at the same
    spot - but a placement's non-uniform scale can only sit on the root
    entity, since a container passes none down. So a placement is measured
    at its root entity."""
    under: Dict[str, List[dict]] = defaultdict(list)
    for entity in record.entities:
        if not entity["prefab"]["isContainer"]:
            under[entity["parent"]].append(entity)
    roots = {}
    for key, container in containers.items():
        inside = [entity for entity in under.get(container["id"], [])
                  if entity["prefab"]["instancePath"] == container["prefab"]["instancePath"]]
        if len(inside) == 1:
            roots[key] = inside[0]
    return roots


# ----- The level's ambient light ----------------------------------------------

GRADIENT_GI = "Gradient GI (IBL)"       # the component's name in the Editor
AMBIENT_COLOURS = (("High", "m_AmbientSkyColor"), ("Mid", "m_AmbientEquatorColor"), ("Low", "m_AmbientGroundColor"))
COLOUR_TOLERANCE = 0.002


def unity_ambient_colours(scene_file: Path) -> Optional[Dict[str, List[float]]]:
    """The three ambient colours a Unity scene lights with, by their Unity
    names; None when the file holds none. In Unity's one-colour ambient mode
    (``m_AmbientMode: 3``) that colour, stored as the sky's, counts for all
    three: the other two are stored but not used."""
    try:
        text = Path(scene_file).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    colours = {}
    for _, key in AMBIENT_COLOURS:
        match = re.search(key + r":\s*\{r:\s*([-\d.e]+),\s*g:\s*([-\d.e]+),\s*b:\s*([-\d.e]+)", text)
        if match is None:
            return None
        colours[key] = [float(value) for value in match.groups()]
    mode = re.search(r"m_AmbientMode:\s*(\d+)", text)
    if mode is not None and mode.group(1) == "3":
        colours = {key: list(colours["m_AmbientSkyColor"]) for key in colours}
    return colours


def lighting_row(cycle: Cycle, entry: dict, folder: Path) -> Optional[dict]:
    """The level's ambient light: the three colours the Unity scene file
    stores against the ones the Editor holds in the level's Gradient GI
    component, read back by the probe session. A row like an instance's;
    None for a scene without ambient colours."""
    wanted = unity_ambient_colours(Path(cycle.truth.catalog.get("projectPath", "")) / entry["assetPath"])
    if wanted is None:
        return None
    row = {"name": "Gradient GI", "path": "(level)", "source": "(scene lighting)"}

    properties = _read_json(folder / "properties.json")
    held = [components[GRADIENT_GI] for components in properties.values() if GRADIENT_GI in components]
    if len(held) != 1:
        return {**row, "status": "fail", "signature": "scene: lighting",
                "residual": f"{len(held)} Gradient GI component(s) in the level, one wanted"}

    misses = []
    for label, key in AMBIENT_COLOURS:
        value = next((text for path, text in held[0].items() if label in path.split("|")[-1]), None)
        numbers = [float(number) for number in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", value or "")][:3]
        if len(numbers) < 3 or max(abs(a - b) for a, b in zip(numbers, wanted[key])) > COLOUR_TOLERANCE:
            misses.append(f"{label} is {numbers or value} for Unity's {wanted[key]}")
    if misses:
        return {**row, "status": "fail", "signature": "scene: lighting", "residual": "; ".join(misses)}
    return {**row, "status": "pass", "colours": wanted}


def scene_clusters(scene: dict) -> List[dict]:
    clusters: Dict[str, dict] = {}
    for row in scene["instances"]:
        if "signature" not in row:
            continue
        cluster = clusters.setdefault(row["signature"], {"signature": row["signature"], "instances": 0,
                                                         "prefabs": set(), "example": ""})
        cluster["instances"] += 1
        cluster["prefabs"].add(row["source"])
        cluster["example"] = cluster["example"] or f"{row['name']}: {row['residual']}"
    ordered = sorted(clusters.values(), key=lambda c: -c["instances"])
    for cluster in ordered:
        cluster["prefabs"] = sorted(cluster["prefabs"])
    return ordered


# =============================================================================
# DIFFERENCE FROM THE PREVIOUS RUN
# =============================================================================

def difference(previous: dict, current: dict) -> dict:
    """What changed between two reports: clusters that closed or opened, and
    the elements that passed before and do not now (regressions: failing,
    uncooked or unmatched) or the reverse (fixed)."""
    def element_statuses(report: dict) -> Dict[str, str]:
        found = {}
        for prefab in report.get("prefabs", []):
            for record in prefab.get("objects", []):
                seen: Dict[str, int] = defaultdict(int)
                for element in record["elements"]:
                    label = element["kind"]
                    seen[label] += 1
                    # The object's index tells apart objects that share a path.
                    found[f"{prefab['name']} / {record['path']} #{record['index']} / "
                          f"{label} {seen[label]}"] = element["status"]
        return found

    before, after = element_statuses(previous), element_statuses(current)
    signatures_before = {cluster["signature"] for cluster in previous.get("clusters", [])}
    signatures_after = {cluster["signature"] for cluster in current.get("clusters", [])}
    return {
        "clusters_closed": sorted(signatures_before - signatures_after),
        "clusters_opened": sorted(signatures_after - signatures_before),
        "regressions":     sorted(key for key, status in after.items()
                                  if status in LOST and before.get(key) == "pass"),
        "fixed":           sorted(key for key, status in after.items()
                                  if status == "pass" and before.get(key) in LOST),
    }


# =============================================================================
# CLUSTERS AND SUMMARY
# =============================================================================

def build_clusters(prefabs: List[dict]) -> List[dict]:
    """Group the failing and unmatched elements by signature, largest first."""
    clusters: Dict[str, dict] = {}
    for prefab in prefabs:
        for record in prefab.get("objects", []):
            for element in record["elements"]:
                signature = element.get("signature")
                if not signature or element["status"] not in ("fail", "unmatched", "uncooked"):
                    continue
                cluster = clusters.setdefault(signature, {
                    "signature": signature, "kind": element["kind"], "elements": 0,
                    "prefabs": set(), "example": ""})
                cluster["elements"] += 1
                cluster["prefabs"].add(prefab["name"])
                if not cluster["example"]:
                    cluster["example"] = f"{prefab['name']} / {record['path']}: {element.get('residual', '')}"
    ordered = sorted(clusters.values(), key=lambda c: (-len(c["prefabs"]), -c["elements"], c["signature"]))
    for cluster in ordered:
        cluster["prefabs"] = sorted(cluster["prefabs"])
    return ordered


def summarise(prefabs: List[dict]) -> dict:
    elements = defaultdict(lambda: defaultdict(int))
    for prefab in prefabs:
        for record in prefab.get("objects", []):
            for element in record["elements"]:
                elements[element["kind"]][element["status"]] += 1
    return {
        "prefabs": {status: sum(1 for p in prefabs if p["status"] == status)
                    for status in STATUS_ORDER if any(p["status"] == status for p in prefabs)},
        "elements": {kind: dict(counts) for kind, counts in sorted(elements.items())},
        # Meshes that pass only because their offset is inside the noise of
        # Unity's own vertices (see mesh_element).
        "within_rounding": sum(1 for prefab in prefabs for record in prefab.get("objects", [])
                               for element in record["elements"] if element.get("within_rounding")),
    }


def _fmt(values) -> str:
    return "(" + ", ".join(f"{v:.3f}" for v in values) + ")"


# =============================================================================
# WRITING
# =============================================================================

def write_report(cycle: Cycle, report: dict) -> Path:
    """Write report.json and report.md. The report that was there becomes
    report_previous.json, and the new one carries its difference from it
    when both cover the same prefabs."""
    folder = cycle.bed.report_dir
    folder.mkdir(parents=True, exist_ok=True)
    current = folder / "report.json"
    if current.is_file():
        previous = _read_json(current)
        if {p["name"] for p in previous.get("prefabs", [])} == {p["name"] for p in report["prefabs"]}:
            shutil.copyfile(current, folder / "report_previous.json")
            report["difference"] = difference(previous, report)
    current.write_text(json.dumps(report, indent=1), encoding="utf-8")
    (folder / "report.md").write_text(render_markdown(report), encoding="utf-8")
    return folder / "report.md"


def render_markdown(report: dict) -> str:
    summary, tolerance = report["summary"], report["tolerance"]
    lines = [
        f"# Parity report: {report['bed']}",
        "",
        f"Truth: Unity {report['unity_version']}, {report['truth_dump']}. "
        f"Tolerance: {tolerance['position_mm']} mm position, {tolerance['rotation_deg']} deg rotation, "
        f"{tolerance['geometry_mm']} mm geometry.",
        "",
        "## Prefabs",
        "",
        "| Status | Prefabs |",
        "|---|---|",
    ]
    lines += [f"| {status} | {count} |" for status, count in summary["prefabs"].items()]
    lines += ["", "## Elements", "", "| Kind | " + " | ".join(STATUS_ORDER) + " |",
              "|---|" + "---|" * len(STATUS_ORDER)]
    for kind, counts in summary["elements"].items():
        lines.append(f"| {kind} | " + " | ".join(str(counts.get(status, 0)) for status in STATUS_ORDER) + " |")

    lines += ["", f"Meshes passing within Unity's own vertex rounding (offset inside the noise of the fit): "
                  f"{summary.get('within_rounding', 0)}."]
    lines += ["", "## Cook", ""]
    if report["cook_failed"]:
        lines += [f"- `{Path(source).name}`: {reasons[0] if reasons else 'no error line'}"
                  for source, reasons in sorted(report["cook_failed"].items())]
    else:
        lines.append("No failed job.")

    lines += ["", "## Mesh import (model space against Unity's mesh space)", "",
              "| What the model needs to match Unity's mesh | Meshes | FBX kinds |", "|---|---|---|"]
    for row in report["import_classes"]:
        lines.append(f"| {row['class']} | {row['count']} | {row['facts']} |")

    lines += ["", "## Clusters", "",
              "| # | Prefabs | Elements | Signature | Example |", "|---|---|---|---|---|"]
    for number, cluster in enumerate(report["clusters"], 1):
        lines.append(f"| {number} | {len(cluster['prefabs'])} | {cluster['elements']} | "
                     f"{cluster['signature']} | {cluster['example']} |")

    for scene in report.get("scenes", []):
        lines += ["", f"## Scene: {scene['name']} (placement of each instance)", "",
                  ", ".join(f"{count} {status}" for status, count in scene["counts"].items()) or "no instance", "",
                  "| Instances | Prefabs | Signature | Example |", "|---|---|---|---|"]
        lines += [f"| {cluster['instances']} | {len(cluster['prefabs'])} | {cluster['signature']} | {cluster['example']} |"
                  for cluster in scene["clusters"]]

    change = report.get("difference")
    if change:
        lines += ["", "## Difference from the previous run", "",
                  f"- clusters closed: {len(change['clusters_closed'])}",
                  f"- clusters opened: {len(change['clusters_opened'])}",
                  f"- elements fixed: {len(change['fixed'])}",
                  f"- regressions: {len(change['regressions'])}"]
        lines += [f"  - regression: {key}" for key in change["regressions"][:40]]
        lines += [f"  - opened: {signature}" for signature in change["clusters_opened"][:20]]
        lines += [f"  - closed: {signature}" for signature in change["clusters_closed"][:20]]

    lines += ["", "## Prefabs, one line each", "",
              "The sheet shows front, top and left views: Unity's geometry wide and pale, O3DE's thin on top.", "",
              "| Prefab | Status | Elements | Sheet | Notes |", "|---|---|---|---|---|"]
    for prefab in report["prefabs"]:
        counts = ", ".join(f"{count} {status}" for status, count in prefab.get("counts", {}).items())
        sheet = f"[views]({prefab['sheet']})" if prefab.get("sheet") else ""
        lines.append(f"| {prefab['name']} | {prefab['status']} | {counts} | {sheet} | {'; '.join(prefab['notes'])} |")
    return "\n".join(lines) + "\n"


# =============================================================================
# ENTRY
# =============================================================================

def run_compare(bed, arguments) -> int:
    started = time.time()
    cycle = Cycle(bed)
    only = getattr(arguments, "only", "")
    # A bed whose project marks prefabs measures those; Unity's dump holds
    # every prefab of the scope.
    marked = bed.marked_asset_paths()
    entries = [entry for entry in cycle.truth.prefab_entries()
               if (not only or fnmatch.fnmatch(Path(entry["assetPath"]).stem.lower(), only.lower()))
               and (marked is None or entry["assetPath"].lower() in marked)]

    sheets = bed.report_dir / "sheets"
    if sheets.exists() and not only:
        shutil.rmtree(sheets)
    prefabs = []
    for entry in entries:
        cycle.drawables = []
        prefab = compare_prefab(cycle, entry)
        summary = ", ".join(f"{count} {status}" for status, count in prefab.get("counts", {}).items())
        sheet = f"sheets/{file_name_of(prefab['name'])}.png"
        views.write_sheet(bed.report_dir / sheet, prefab["name"], prefab["status"],
                          summary or "; ".join(prefab["notes"]), cycle.drawables)
        prefab["sheet"] = sheet
        prefabs.append(prefab)
    cycle.drawables = None
    prefabs.sort(key=lambda prefab: (STATUS_ORDER.index(prefab["status"]), prefab["name"]))

    import_rows: Dict[str, dict] = {}
    for imported in cycle._import_cache.values():
        row = import_rows.setdefault(imported["class"], {"class": imported["class"], "count": 0, "kinds": defaultdict(int)})
        row["count"] += 1
        row["kinds"][_facts_text(imported["facts"])] += 1
    import_classes = [{"class": row["class"], "count": row["count"],
                       "facts": "; ".join(f"{count} {kind}" for kind, count in sorted(row["kinds"].items()))}
                      for row in sorted(import_rows.values(), key=lambda row: -row["count"])]

    report = {
        "bed":            bed.config["name"],
        "unity_version":  cycle.truth.done.get("unityVersion", ""),
        "truth_dump":     cycle.truth.dump_dir.name,
        "tolerance":      cycle.tolerance,
        "summary":        summarise(prefabs),
        "cook_failed":    cycle.cook.get("failed") or {},
        "import_classes": import_classes,
        "imports":        [{**{key: value for key, value in imported.items() if key != "residual"},
                            "shift": imported["residual"]["shift"],
                            "turn": imported["residual"]["name"],
                            "turn_matrix": imported["residual"]["rotation"],
                            "scale": imported["residual"]["scale"],
                            "explained": imported["residual"]["found"]}
                           for imported in cycle._import_cache.values()],
        "clusters":       build_clusters(prefabs),
        "prefabs":        prefabs,
        "scenes":         [],
    }
    for entry in cycle.truth.scene_entries():
        scene = compare_scene(cycle, entry)
        if scene is not None:
            scene["clusters"] = scene_clusters(scene)
            report["scenes"].append(scene)
    report_file = write_report(cycle, report)

    print(f"[compare] {len(prefabs)} prefab(s) in {time.time() - started:.0f} s: "
          + ", ".join(f"{count} {status}" for status, count in report["summary"]["prefabs"].items()))
    for kind, counts in report["summary"]["elements"].items():
        print(f"[compare]   {kind:<10} " + ", ".join(f"{count} {status}" for status, count in sorted(counts.items())))
    print(f"[compare]   meshes passing within Unity's rounding: {report['summary']['within_rounding']}")
    print(f"[compare] {len(report['clusters'])} cluster(s); the largest:")
    for cluster in report["clusters"][:12]:
        print(f"[compare]   {len(cluster['prefabs']):>3} prefab(s) {cluster['elements']:>4} element(s)  {cluster['signature']}")
    for scene in report["scenes"]:
        print(f"[compare] scene {scene['name']}: "
              + ", ".join(f"{count} {status}" for status, count in scene["counts"].items()))
        for cluster in scene["clusters"][:6]:
            print(f"[compare]   {cluster['instances']:>4} instance(s)  {cluster['signature']}")
    change = report.get("difference")
    if change:
        unchanged = not any(change.values())
        print("[compare] against the previous run: " + ("no change" if unchanged else
              f"{len(change['fixed'])} fixed, {len(change['regressions'])} regression(s), "
              f"{len(change['clusters_closed'])} cluster(s) closed, {len(change['clusters_opened'])} opened"))
        for key in change["regressions"][:10]:
            print(f"[compare]   regression: {key}")
    print(f"[compare] report: {report_file}")
    return 0
