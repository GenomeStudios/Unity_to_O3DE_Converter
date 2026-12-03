"""
=============================================================================
PROJECT REFERENCES
=============================================================================

A conversion project can name other conversion projects as its references:
projects whose converted assets already sit in the same O3DE project, such as
the asset packs a game is built from.

    the game's project   converts its own prefabs and scenes
      references  ->     the packs' projects, read only

What a reference converted takes the place of this project's duplicate: a
prefab guid a reference provides is always resolved to the reference, and a
prefab marked in this project that a reference provides is not converted
again (pack_references D.3).

The project file lists the references under ``reference_projects``: paths
to the referenced ``.u2oproj.json`` files, relative to the project file's
folder when they were added from a saved project, absolute otherwise.

    load_references(project)          every reference, loaded, with its problem
    ReferenceProject                  what one reference offers
    provided_prefabs(references)      {prefab guid: (reference, its record)}
    provided_materials(references)    {material guid: its hint}
    provided_texture(references, ...) the file a reference wrote for a texture
    reference_fingerprint(project)    what the stages' input hashes take
    listed_path_for(project, file)    how a chosen file is written in the list
    absolute_reference_paths(project) the list with every path made absolute
    meta_guid(source_file)            the guid a ``.meta`` sidecar gives a file

A reference is read, never written. Its file is parsed once per change on
disk (``_read_project_file``); the records a ``ReferenceProject`` hands out
are that parse's own dicts and must not be changed.

This module imports no widgets.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


# =============================================================================
# ONE REFERENCE
# =============================================================================

@dataclass
class ReferenceProject:
    """What one referenced conversion project offers.

    ``listed``        the path as the project file lists it
    ``path``          that path resolved, or None when it cannot be
    ``name``          the referenced project's name
    ``asset_output``  where its asset stage writes (its prefab records'
                      ``output_path`` are relative to this folder)
    ``prefabs``       {source guid: prefab record}: the entity maps of the
                      prefabs it converted
    ``materials``     {material guid: material hint}
    ``meshes``        its asset index of meshes, as its outputs hold it
    ``textures``      {texture guid: the file it copied the texture to}
    ``asset_source``  the folder its asset stage converted from
    ``mirrored``      whether its output keeps the source's folders
    ``last_run``      when its asset stage last ran ("" if never)
    ``last_input_hash`` the input hash of that run
    ``problem``       why it cannot be used ("" when it can)
    ``note``          what is worth knowing but does not stop its use
    """
    listed:          str
    path:            Optional[Path]
    name:            str = ""
    asset_output:    Optional[Path] = None
    prefabs:         Dict[str, dict] = field(default_factory=dict)
    materials:       Dict[str, str] = field(default_factory=dict)
    meshes:          dict = field(default_factory=dict)
    textures:        Dict[str, str] = field(default_factory=dict)
    asset_source:    Optional[Path] = None
    mirrored:        bool = False
    last_run:        str = ""
    last_input_hash: str = ""
    problem:         str = ""
    note:            str = ""

    @property
    def usable(self) -> bool:
        """True when nothing stops this project from using the reference."""
        return not self.problem

    def converted_prefab(self, guid: str) -> Optional[Path]:
        """The file the reference converted the prefab of ``guid`` into, or
        None when it converted no such prefab."""
        record = self.prefabs.get(guid)
        if record is None or self.asset_output is None or not record.get("output_path"):
            return None
        return self.asset_output / record["output_path"]

    def converted_texture(self, guid: str, texture_source: Path, file_name: str) -> Optional[Path]:
        """The file ``file_name`` the reference wrote for a texture, or None.

        ``file_name`` is the copy's name, or the name of an image made from
        one of the texture's channels (``<stem>_Roughness.png``): such an
        image lies beside where the copy goes. The folder is found by the
        texture's guid in the reference's own records, else by the
        reference's layout rule (its source's folders kept, or one
        ``Textures`` folder)."""
        from integrated_asset_processor import mirrored_folder

        if self.asset_output is None:
            return None
        folders = []
        recorded = self.textures.get(guid)
        if recorded:
            folders.append(Path(recorded).parent)
        if self.mirrored and self.asset_source is not None:
            folders.append(self.asset_output / mirrored_folder(self.asset_source, Path(texture_source)))
        elif not self.mirrored:
            folders.append(self.asset_output / "Textures")
        for folder in folders:
            candidate = folder / file_name
            if candidate.is_file():
                return candidate
        return None

    def summary(self) -> str:
        """One line for a list: name, what it converted, when, and any
        problem or note."""
        if self.problem:
            return f"{self.name or self.listed}: {self.problem}"
        text = (f"{self.name}: {len(self.prefabs)} prefabs, {len(self.materials)} materials, "
                f"converted {self.last_run or 'never'}")
        return f"{text} ({self.note})" if self.note else text


# =============================================================================
# LOADING
# =============================================================================

# {resolved path: ((modification time, size), Project)}
_parsed: Dict[str, Tuple[Tuple[int, int], object]] = {}


def _read_project_file(path: Path):
    """The ``Project`` a conversion project file holds, parsed again only
    when the file changed on disk."""
    from project_manager import Project

    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    key = _same_file_key(path)
    cached = _parsed.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    project = Project.from_json(json.loads(path.read_text(encoding="utf-8")), path)
    _parsed[key] = (stamp, project)
    return project


def _same_file_key(path: Path) -> str:
    """A path's form for telling two paths of one file apart from two
    files: absolute, resolved, case folded where the system folds it."""
    return os.path.normcase(os.path.realpath(str(path)))


def _resolve_listed(project, listed: str) -> Optional[Path]:
    """A listed path, made absolute against the project file's folder.
    None for a relative path of a project that is not saved."""
    candidate = Path(listed)
    if candidate.is_absolute():
        return candidate
    if project.path is None:
        return None
    return Path(project.path).parent / candidate


def o3de_project_of(project) -> Optional[Path]:
    """The O3DE project this conversion project writes into: the folder with
    ``project.json`` above its asset stage's output, else above its scene
    stage's output, else its ``o3de_project_root`` when that holds one."""
    from integrated_asset_processor import _find_project_root

    for stage_key in ("asset_processor", "scene_converter"):
        output = (project.stage_settings(stage_key).get("output_path") or "").strip()
        if output:
            root = _find_project_root(Path(output))
            if root is not None:
                return root
    if project.o3de_project_root and (Path(project.o3de_project_root) / "project.json").is_file():
        return Path(project.o3de_project_root)
    return None


def load_reference(project, listed: str) -> ReferenceProject:
    """Load one reference of ``project`` and say what stops its use:
    a file that is missing or unreadable, the project itself, another
    source engine, or an output outside this project's O3DE project (D.4).
    A reference that converted nothing yet is usable, with a note."""
    from integrated_asset_processor import _find_project_root

    from project_manager import PROJECT_FILE_EXT

    path = _resolve_listed(project, listed)
    file_name = Path(listed).name
    if file_name.lower().endswith(PROJECT_FILE_EXT):
        file_name = file_name[:-len(PROJECT_FILE_EXT)]
    reference = ReferenceProject(listed=listed, path=path, name=file_name)
    if path is None:
        reference.problem = "a relative path, and this project is not saved"
        return reference
    if not path.is_file():
        reference.problem = f"file not found: {path}"
        return reference
    if project.path is not None and _same_file_key(path) == _same_file_key(Path(project.path)):
        reference.problem = "this is the project itself"
        return reference
    try:
        other = _read_project_file(path)
    except Exception as exc:
        reference.problem = f"cannot be read: {type(exc).__name__}: {exc}"
        return reference

    reference.name = other.name
    if other.source_engine != project.source_engine:
        reference.problem = (f"converts from {other.source_engine.display_name()}, "
                             f"this project from {project.source_engine.display_name()}")
        return reference

    platform = project.active_platform
    stage = (other.stages_by_platform.get(platform) or {}).get("asset_processor") or {}
    outputs = (other.outputs_by_platform.get(platform) or {}).get("asset_processor") or {}
    output = (stage.get("output_path") or "").strip()
    reference.asset_output = Path(output) if output else None
    reference.prefabs = {record.get("source_guid") or guid: record
                         for guid, record in (outputs.get("prefabs") or {}).items()}
    reference.materials = outputs.get("materials") or {}
    reference.meshes = outputs.get("meshes") or {}
    state_index = (other.outputs_by_platform.get(platform) or {}).get("state_index") or {}
    reference.textures = {guid: entry["output_files"][0]
                          for guid, entry in (state_index.get("textures") or {}).items()
                          if entry.get("output_files")}
    source = (stage.get("source_path") or "").strip() or (str(other.scope_root) if other.scope_root else "")
    reference.asset_source = Path(source) if source else None
    reference.mirrored = bool(stage.get("mirror_source_folders", False))
    reference.last_run = outputs.get("last_run") or ""
    reference.last_input_hash = outputs.get("last_input_hash") or ""

    if reference.asset_output is None:
        reference.problem = "it names no asset output folder"
        return reference
    theirs = _find_project_root(reference.asset_output)
    mine = o3de_project_of(project)
    if theirs is None:
        reference.problem = f"its output is in no O3DE project (no project.json above {output})"
    elif mine is not None and _same_file_key(theirs) != _same_file_key(mine):
        reference.problem = f"it converts into another O3DE project: {theirs}"
    elif not reference.prefabs and not reference.materials:
        reference.note = "converted nothing yet"
    return reference


def load_references(project) -> List[ReferenceProject]:
    """Every reference the project lists, in its order, loaded."""
    if project is None:
        return []
    return [load_reference(project, listed) for listed in (project.reference_projects or [])]


# =============================================================================
# WHAT THE REFERENCES PROVIDE
# =============================================================================

def provided_prefabs(references: List[ReferenceProject]) -> Dict[str, Tuple[ReferenceProject, dict]]:
    """{prefab guid: (reference, its record)} over the usable references.
    A guid two references provide is the first listed one's."""
    provided: Dict[str, Tuple[ReferenceProject, dict]] = {}
    for reference in references:
        if not reference.usable:
            continue
        for guid, record in reference.prefabs.items():
            provided.setdefault(guid, (reference, record))
    return provided


def provided_materials(references: List[ReferenceProject]) -> Dict[str, str]:
    """{material guid: material hint} over the usable references. A guid
    two references provide is the first listed one's."""
    provided: Dict[str, str] = {}
    for reference in references:
        if reference.usable:
            for guid, hint in reference.materials.items():
                provided.setdefault(guid, hint)
    return provided


def provided_texture(references: List[ReferenceProject], guid: str, texture_source: Path,
                     file_name: str) -> Optional[Path]:
    """The file a usable reference wrote for a texture (``converted_texture``),
    the first listed one's; None when none of them wrote it."""
    for reference in references:
        if reference.usable:
            found = reference.converted_texture(guid, texture_source, file_name)
            if found is not None:
                return found
    return None


def meta_guid(source_file: Path) -> Optional[str]:
    """The guid the ``.meta`` sidecar beside a source file gives it, or
    None when there is no readable sidecar."""
    meta = Path(str(source_file) + ".meta")
    try:
        match = re.search(r"^guid:\s*([0-9a-fA-F]+)", meta.read_text(encoding="utf-8", errors="ignore"),
                          re.MULTILINE)
    except OSError:
        return None
    return match.group(1) if match else None


# =============================================================================
# THE PROJECT FILE'S LIST
# =============================================================================

def listed_path_for(project, chosen: Path) -> str:
    """How a chosen reference file is written in the list: relative to the
    project file's folder for a saved project on the same drive, so the
    projects can move together; absolute otherwise."""
    chosen = Path(chosen)
    if project.path is not None:
        try:
            return Path(os.path.relpath(chosen, Path(project.path).parent)).as_posix()
        except ValueError:
            pass
    return str(chosen)


def absolute_reference_paths(project) -> List[str]:
    """The list with every path made absolute: for a copy of the project
    file written into another folder (``converter_cli.py run --project-out``),
    whose relative paths would no longer lead to the references."""
    paths = []
    for listed in project.reference_projects or []:
        resolved = _resolve_listed(project, listed)
        paths.append(str(resolved) if resolved is not None else listed)
    return paths


def reference_fingerprint(project) -> list:
    """What a stage's input hash takes from the references: each one's path
    and the last run of its asset stage. A reference converted again leaves
    the referencing project unsynchronized."""
    return [[reference.listed, str(reference.path or ""), reference.last_run,
             reference.last_input_hash, reference.problem]
            for reference in load_references(project)]
