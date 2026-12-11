"""
=============================================================================
O3DE MODEL IMPORT SETTING  (targets.o3de.import_settings)
=============================================================================

The mesh import rules the converter writes (``assetinfo_writer``'s
``_RAW_FROM_PIPELINE``) were measured in a project that reads the root
transform of model files, the settings key

    /O3DE/Preferences/SceneAPI/AssImpReadRootTransform = true

Every project made from O3DE's templates sets it, in
``Registry/assimp_settings.setreg``. The engine's own default is false, kept
for projects older than the setting (``AssImpSceneWrapper.cpp``). Such a
project imports a Z-up FBX with no turn at all where the rules expect a half
turn about Z, so every mesh from a Z-up file comes out turned around (the
Del Lago Layover project on 2026-12-10: its couches and desks).

    reads_root_transform(project_dir)    the project's value of the key
    root_transform_warning(project_dir)  the warning for a project without it

Read-only: the converter never writes the project's settings.
=============================================================================
"""

import json
from pathlib import Path
from typing import Optional


# =============================================================================
# CONSTANTS
# =============================================================================

KEY_PATH = ("O3DE", "Preferences", "SceneAPI", "AssImpReadRootTransform")
SETTING = "/" + "/".join(KEY_PATH)

# The project's settings folders, in the order O3DE merges them: a later
# file overrides an earlier one.
REGISTRY_FOLDERS = ("Registry", "user/Registry")


# =============================================================================
# READING THE SETTING
# =============================================================================

def reads_root_transform(project_dir) -> bool:
    """Whether the O3DE project at ``project_dir`` sets the key true in its
    ``.setreg`` files: ``Registry/`` then ``user/Registry/``, each in name
    order, the last file that sets the key winning. A file that is not JSON
    is skipped. False when no file sets it, the engine's default."""
    value = False
    for folder in REGISTRY_FOLDERS:
        for setreg in sorted((Path(project_dir) / folder).glob("*.setreg")):
            found = _value_in(setreg)
            if found is not None:
                value = found
    return value


def _value_in(setreg: Path) -> Optional[bool]:
    """The key's value in one ``.setreg`` file, or None when it is not there."""
    try:
        node = json.loads(setreg.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for key in KEY_PATH:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node if isinstance(node, bool) else None


# =============================================================================
# THE WARNING
# =============================================================================

def root_transform_warning(project_dir) -> Optional[str]:
    """The warning for a conversion that writes into an O3DE project which
    does not read the root transform of model files. None when it does, or
    when there is no project to check."""
    if project_dir is None or reads_root_transform(project_dir):
        return None
    return (f"The O3DE project {Path(project_dir)} does not read the root transform of model files: "
            f"none of its Registry files sets {SETTING} to true. O3DE's project templates set it in "
            f"Registry/assimp_settings.setreg, and the converter's meshes assume it; without it, meshes "
            f"from Z-up FBX files come out turned half a turn. Copy that file from the engine's "
            f"Templates/DefaultProject/Template/Registry into the project's Registry folder, then have "
            f"the Asset Processor reprocess the project's models: it does not do that on its own.")
