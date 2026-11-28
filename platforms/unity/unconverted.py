"""
=============================================================================
WHAT THE CONVERTER MAKES NOTHING OF  (platforms.unity.unconverted)
=============================================================================

A level of a game holds more than what it shows: scripts, cameras,
timelines, animators, effects, sprites, a user interface. The converter has
no counterpart for them. But the object each one sat on is converted and
keeps its place, its parent and its name - and it says what it carried.

Every such object's entity gets a note (the engine's Comment component)
listing the Unity components that had nothing to be converted into: a script
by its class name, a camera or a virtual camera with its lens, anything else
by its type. Whoever ports the gameplay finds every piece where it was, and
reads off the entity what it was.

A scene also adds scripts onto objects of the prefabs it places, and so
does a prefab onto the one it is a variant of. Those get a note of their
own, on the entity of that object inside the placement.

An object's Unity tag, when it has one, becomes the entity's tag (the
engine's Tag component): gameplay code finds its objects by it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

NOTE_HEADING = "From Unity, not converted:"
SCENE_NOTE_HEADING = "Added by the Unity scene, not converted:"
PREFAB_NOTE_HEADING = "Added by a Unity prefab that places this one, not converted:"

# What the name of an added note starts with among an entity's components;
# its component id follows, so a prefab's note and a scene's on one entity
# both stay.
ADDED_NOTE = "UnityNote_"

# An object of a placed prefab that the file itself refers to, as the owner
# of a component the file adds onto it. The file keeps only what it is a
# copy of and which placement it belongs to; the two are spelled
# m_CorrespondingSourceObject and m_PrefabInstance since Unity 2018.3,
# m_PrefabParentObject and m_PrefabInternal before.
STRIPPED_OBJECT = re.compile(r'--- !u!1 &(\d+) stripped\nGameObject:\n(.*?)(?=--- !u!|\Z)', re.DOTALL)
STRIPPED_SOURCE = re.compile(r'm_(?:CorrespondingSourceObject|PrefabParentObject): \{fileID: (\d+)')
STRIPPED_PLACEMENT = re.compile(r'm_(?:PrefabInstance|PrefabInternal): \{fileID: (\d+)')

# Components that go with another one and say nothing on their own: the
# renderer of a particle system or an effect, and the data a render pipeline
# keeps beside every light and camera (scripts, known by their class name).
SILENT = frozenset(("Transform", "RectTransform", "ParticleSystemRenderer", "CanvasRenderer", "VFXRenderer",
                    "LODGroup", "UniversalAdditionalLightData", "UniversalAdditionalCameraData",
                    "HDAdditionalLightData", "HDAdditionalCameraData"))

# Unity's name for an object without a tag.
UNTAGGED = "Untagged"


# =============================================================================
# ONE COMPONENT
# =============================================================================

def component_of(document: Dict) -> Optional[Dict]:
    """A file's document as ``{"type", "data"}`` when it is a component of
    an object, None otherwise (a scene's settings have no object)."""
    for comp_type, comp_data in document.items():
        if isinstance(comp_data, dict) and str((comp_data.get("m_GameObject") or {}).get("fileID", "0")) != "0":
            return {"type": comp_type, "data": comp_data}
    return None


def describe(comp_type: str, comp_data: Dict,
             script_name: Optional[Callable[[str], str]] = None,
             object_name: Optional[Callable[[str], str]] = None) -> Optional[str]:
    """One line about a component the converter has no counterpart for, or
    None for one that needs no line (``SILENT``).

    ``script_name`` gives a script's class name by its guid;
    ``object_name`` the name of the object a transform belongs to, by the
    transform's file id (for what a virtual camera follows and looks at)."""
    if comp_type in SILENT:
        return None
    off = ", switched off" if str(comp_data.get("m_Enabled", 1)) == "0" else ""

    if comp_type == "MonoBehaviour":
        guid = str((comp_data.get("m_Script") or {}).get("guid", "") or "")
        name = (script_name(guid) if script_name and guid else "") or (f"script {guid[:8]}" if guid else "script")
        if name in SILENT:
            return None
        return f"{name} (script){off}{_virtual_camera(comp_data, object_name) if 'm_Lens' in comp_data else ''}"

    if comp_type == "Camera":
        if str(comp_data.get("orthographic", 0)) == "1":
            lens = f"orthographic, size {_number(comp_data.get('orthographic size'))}"
        else:
            lens = f"field of view {_number(comp_data.get('field of view'))}"
        return (f"Camera{off}: {lens}, near {_number(comp_data.get('near clip plane'))}, "
                f"far {_number(comp_data.get('far clip plane'))}")

    return f"{comp_type}{off}"


def _virtual_camera(comp_data: Dict, object_name: Optional[Callable[[str], str]]) -> str:
    """What a Cinemachine virtual camera is set to, for its line: its
    priority, its lens, and what it follows and looks at."""
    lens = comp_data.get("m_Lens") or {}
    parts = [f"priority {_number(comp_data.get('m_Priority'))}"]
    if str(lens.get("Orthographic", 0)) == "1":
        parts.append(f"orthographic, size {_number(lens.get('OrthographicSize'))}")
    else:
        parts.append(f"field of view {_number(lens.get('FieldOfView'))}")
    parts.append(f"near {_number(lens.get('NearClipPlane'))}, far {_number(lens.get('FarClipPlane'))}")
    for label, key in (("follows", "m_Follow"), ("looks at", "m_LookAt")):
        target = str((comp_data.get(key) or {}).get("fileID", "0") or "0")
        if target != "0":
            name = object_name(target) if object_name else ""
            parts.append(f"{label} '{name}'" if name else f"{label} an object of a placed prefab")
    return ": " + ", ".join(parts)


def _number(value) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return "?"


# =============================================================================
# ON THE PARSED OBJECTS
# =============================================================================

def lines_by_object(components: Dict[str, Dict],
                    script_name: Optional[Callable[[str], str]] = None,
                    object_name: Optional[Callable[[str], str]] = None) -> Dict[str, List[str]]:
    """``{object file id: its lines}`` for these components, each object's
    in the order given. ``components`` is ``{component file id: {"type",
    "data"}}``, as the parsers keep what they read."""
    lines: Dict[str, List[str]] = {}
    for component in components.values():
        line = describe(component["type"], component["data"], script_name, object_name)
        if line:
            owner = str(component["data"].get("m_GameObject", {}).get("fileID", ""))
            lines.setdefault(owner, []).append(line)
    return lines


def note_unconverted(game_objects: Dict, components: Dict[str, Dict],
                     script_name: Optional[Callable[[str], str]] = None,
                     transform_owner: Optional[Dict[str, str]] = None) -> Dict[str, List[str]]:
    """Put on every parsed object what it carried that is not converted, as
    ``component_data["unconverted"]`` (a list of lines), after what a
    processor already noted there. ``transform_owner`` maps a transform's
    file id to its object's.

    Returns the lines of the owners that are not among ``game_objects``,
    by their file id: in a scene, the objects of placed prefabs that the
    scene adds components onto."""
    def object_name(transform_id: str) -> str:
        owner = game_objects.get((transform_owner or {}).get(transform_id, ""))
        return owner.name if owner is not None else ""

    elsewhere: Dict[str, List[str]] = {}
    for owner_id, lines in lines_by_object(components, script_name, object_name).items():
        go = game_objects.get(owner_id)
        if go is not None:
            go.component_data.setdefault("unconverted", []).extend(lines)
        else:
            elsewhere[owner_id] = lines
    return elsewhere


def stripped_objects(text: str) -> Dict[str, Tuple[str, str]]:
    """``{file id of a stripped object: (file id of the placement it belongs
    to, file id of the object in the placed prefab)}`` for a scene's or a
    prefab's text."""
    found: Dict[str, Tuple[str, str]] = {}
    for anchor, body in STRIPPED_OBJECT.findall(text):
        source, placement = STRIPPED_SOURCE.search(body), STRIPPED_PLACEMENT.search(body)
        if source and placement and placement.group(1) != '0':
            found[anchor] = (placement.group(1), source.group(1))
    return found


def added_onto_placements(elsewhere: Dict[str, List[str]],
                          stripped: Dict[str, Tuple[str, str]]) -> Dict[str, Dict[str, List[str]]]:
    """What a file adds onto objects of the prefabs it places: ``{placement
    file id: {the object's file id in the placed prefab: its lines}}``.
    ``elsewhere`` is what ``note_unconverted`` returns, ``stripped`` the
    file's ``stripped_objects``."""
    added: Dict[str, Dict[str, List[str]]] = {}
    for owner_id, lines in elsewhere.items():
        if owner_id in stripped:
            placement, source_object = stripped[owner_id]
            added.setdefault(placement, {}).setdefault(source_object, []).extend(lines)
    return added


def tag_of(go_data: Dict) -> str:
    """A GameObject's Unity tag, or "" when it has none."""
    tag = str(go_data.get("m_TagString", "") or "")
    return "" if tag == UNTAGGED else tag


# =============================================================================
# WHAT IS WRITTEN
# =============================================================================

def note_component(component_id, lines: List[str], heading: str = NOTE_HEADING) -> Dict:
    """The Comment component that carries these lines. The engine reads the
    text from "Configuration" (LmbrCentral's EditorCommentComponent)."""
    return {
        "$type":         "EditorCommentComponent",
        "Id":            component_id,
        "Configuration": "\n".join([heading] + [f"- {line}" for line in lines]),
    }


def tag_component(component_id, tag: str) -> Dict:
    """The Tag component that carries this tag. The engine reads the tags
    from "Tags" (LmbrCentral's EditorTagComponent)."""
    return {"$type": "EditorTagComponent", "Id": component_id, "Tags": [tag]}


def placement_note_patches(lines_by_source_object: Dict[str, List[str]], sidecar: Optional[Dict],
                           generate_component_id: Callable[[], int],
                           heading: str = SCENE_NOTE_HEADING) -> List[Dict]:
    """The patches that note, inside one placement, what the scene (or the
    prefab) that places it adds onto its objects: each object's lines on its
    entity, under ``heading``. ``lines_by_source_object``
    is keyed by the id the placed prefab has for the object: one of its
    own, or one of a prefab nested in it. Lines for an object the converted
    prefab has no entity for go on the placement itself."""
    patches: List[Dict] = []
    on_the_placement: List[str] = []
    for object_id, lines in lines_by_source_object.items():
        entity = entity_path(sidecar or {}, object_id)
        if entity:
            patches.append(_added_note(entity, generate_component_id(), lines, heading))
        else:
            on_the_placement += lines
    if on_the_placement:
        patches.append(_added_note("/ContainerEntity", generate_component_id(), on_the_placement, heading))
    return patches


def _added_note(entity: str, component_id, lines: List[str], heading: str) -> Dict:
    return {"op": "add", "path": f"{entity}/Components/{ADDED_NOTE}{component_id}",
            "value": note_component(component_id, lines, heading)}


def entity_path(structure: Dict, object_id: str) -> str:
    """Where, in a placement of a prefab, the entity of one of its objects
    is: ``/Entities/<alias>``, or that below ``/Instances/<alias>`` for an
    object of a prefab nested in it (``targets.o3de.active_state`` says how
    a prefab's entity map knows those). "" when it holds no such object."""
    aliases = structure.get("entity_aliases") or {}
    if object_id in aliases:
        return f"/Entities/{aliases[object_id]}"
    for record in (structure.get("nested") or {}).values():
        inner = (record.get("ids") or {}).get(object_id)
        below = entity_path(record.get("prefab") or {}, inner) if inner is not None else ""
        if below:
            return f"/Instances/{record['alias']}{below}"
    return ""


# =============================================================================
# SCRIPT NAMES
# =============================================================================

class ScriptNames:
    """A script's class name by its guid: the name of its file.

    The project's own scripts are known to the asset database. A script of
    a package (Cinemachine, the UI, Timeline) lies in the Unity project's
    ``Library/PackageCache``; those are read once, when the first such guid
    is asked for. A script compiled into a library goes by the library's
    name."""

    def __init__(self, resolve_guid: Callable[[str], Optional[Path]], assets_root: Path):
        self._resolve_guid = resolve_guid
        self._assets_root = Path(assets_root)
        self._package_scripts: Optional[Dict[str, str]] = None
        self._names: Dict[str, str] = {}

    def __call__(self, guid: str) -> str:
        if guid not in self._names:
            path = self._resolve_guid(guid)
            if path is None:
                self._names[guid] = self._from_packages(guid)
            else:
                self._names[guid] = path.stem if path.suffix == ".cs" else f"a script of {path.name}"
        return self._names[guid]

    def _from_packages(self, guid: str) -> str:
        if self._package_scripts is None:
            self._package_scripts = {}
            project = next((folder for folder in [self._assets_root] + list(self._assets_root.parents)
                            if (folder / "Library" / "PackageCache").is_dir()), None)
            for meta in (project / "Library" / "PackageCache").rglob("*.cs.meta") if project else ():
                try:
                    text = meta.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                at = text.find("guid: ")
                if at >= 0:
                    self._package_scripts[text[at + 6:at + 38]] = meta.name[:-len(".cs.meta")]
        return self._package_scripts.get(guid, "")
