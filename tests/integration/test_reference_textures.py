"""Integration test for textures through reference projects
(pack_references I.5b).

A pack's material uses a colour map and a metallic-gloss map; its project
copies both and writes the roughness image made from the gloss map's alpha.
The game converts a material of its own (in the pack's folder, but used by no
pack prefab) with the same two maps and a normal map the pack never copied:

  - the colour map and the roughness image are named from the pack's output,
    by a path from the game's material to the pack's file, and not written
    again;
  - the normal map, which no reference copied, is copied into the game's
    output as before;
  - nothing is written into the pack's output.
"""

import json
import os
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from tests.integration.test_reference_scene import HEADER, _project, _ramp, _write
from integrated_asset_processor import MIRROR_OPTION
from project_references import load_references
from stage_runner import run_asset_processor, store_run

from PIL import Image

RAMP = "f1000000000000000000000000000001"
LOBBY = "f1000000000000000000000000000002"
GREY = "f1000000000000000000000000000011"
CARPET = "f1000000000000000000000000000012"
COLOUR = "f1000000000000000000000000000021"
GLOSS = "f1000000000000000000000000000022"
NORMAL = "f1000000000000000000000000000023"


# =============================================================================
# FIXTURES
# =============================================================================

def _material(name: str, textures: dict) -> str:
    entries = "".join(f"""
    - {slot}:
        m_Texture: {{fileID: 2800000, guid: {guid}, type: 3}}
        m_Scale: {{x: 1, y: 1}}
        m_Offset: {{x: 0, y: 0}}""" for slot, guid in textures.items())
    return HEADER + f"""--- !u!21 &2100000
Material:
  m_Name: {name}
  m_Shader: {{fileID: 46, guid: 0000000000000000f000000000000000, type: 0}}
  m_SavedProperties:
    m_TexEnvs:{entries}
    m_Floats:
    - _GlossMapScale: 1
    m_Colors:
    - _Color: {{r: 1, g: 1, b: 1, a: 1}}
"""


def _image(path: Path, guid: str, colour) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (4, 4), colour).save(path, format="PNG")
    Path(str(path) + ".meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")


def _convert(project, source: Path, output: Path, prefabs: list, references=None):
    random.seed(7)
    run = run_asset_processor(
        str(source), str(output), prefabs,
        material_settings=None, mesh_settings=None, collision_settings=None,
        strip_lods=True, convert_smoothness_to_roughness=True,
        log=lambda line: None, options={MIRROR_OPTION: True}, references=references)
    assert run.errors == 0, run.summary
    return run


def _bed(tmp: Path):
    """Returns (game material file, pack output, game output)."""
    o3de = tmp / "o3de"
    o3de.mkdir()
    (o3de / "project.json").write_text("{}", encoding="utf-8")
    unity = tmp / "unity" / "Assets"
    office = unity / "Office"
    _image(office / "Textures" / "grey.png", COLOUR, (128, 128, 128, 255))
    _image(office / "Textures" / "gloss.png", GLOSS, (0, 0, 0, 200))
    _image(office / "Textures" / "carpet_n.png", NORMAL, (128, 128, 255, 255))
    maps = {"_MainTex": COLOUR, "_MetallicGlossMap": GLOSS}
    _write(office / "Materials" / "Grey.mat", _material("Grey", maps), GREY)
    _write(office / "Materials" / "Carpet.mat", _material("Carpet", dict(maps, _BumpMap=NORMAL)), CARPET)
    _write(office / "Prefabs" / "Ramp.prefab", _ramp("Ramp", GREY), RAMP)
    _write(unity / "Game" / "Prefabs" / "Lobby.prefab", _ramp("Lobby", CARPET), LOBBY)

    convert = tmp / "convert"
    convert.mkdir()
    pack_output = o3de / "Assets" / "Office"
    pack = _project(convert / "Office.u2oproj.json", "Office Pack", office, pack_output)
    store_run(pack, pack, _convert(pack, office, pack_output, [office / "Prefabs" / "Ramp.prefab"]), "h")
    pack.path.write_text(json.dumps(pack.to_json()), encoding="utf-8")

    game_output = o3de / "Assets" / "Game"
    game = _project(convert / "Game.u2oproj.json", "Game", unity, game_output)
    game.reference_projects = ["Office.u2oproj.json"]
    _convert(game, unity, game_output, [unity / "Game" / "Prefabs" / "Lobby.prefab"], load_references(game))
    carpet = game_output / "Office" / "Materials" / "Carpet.material"
    return carpet, pack_output, game_output


def _texture_of(material: Path, slot: str) -> Path:
    written = json.loads(material.read_text(encoding="utf-8"))["propertyValues"][slot]
    return Path(os.path.normpath(material.parent / written))


# =============================================================================
# TESTS
# =============================================================================

def test_a_texture_the_pack_copied_is_named_from_the_packs_output():
    with tempfile.TemporaryDirectory() as folder:
        carpet, pack_output, _ = _bed(Path(folder))
        assert _texture_of(carpet, "baseColor.textureMap") == pack_output / "Textures" / "grey.png"
        written = json.loads(carpet.read_text(encoding="utf-8"))["propertyValues"]["baseColor.textureMap"]
        assert written.startswith("../") and not os.path.isabs(written), written


def test_the_packs_roughness_image_is_named_from_the_packs_output():
    with tempfile.TemporaryDirectory() as folder:
        carpet, pack_output, _ = _bed(Path(folder))
        assert _texture_of(carpet, "roughness.textureMap") == pack_output / "Textures" / "gloss_Roughness.png"


def test_a_texture_no_reference_copied_is_copied_into_the_games_output():
    with tempfile.TemporaryDirectory() as folder:
        carpet, _, game_output = _bed(Path(folder))
        normal = _texture_of(carpet, "normal.textureMap")
        assert normal == game_output / "Office" / "Textures" / "carpet_n.png" and normal.is_file()
        names = sorted(path.name for path in (game_output / "Office" / "Textures").iterdir())
        assert names == ["carpet_n.png"], names


def test_nothing_is_written_into_the_packs_output():
    with tempfile.TemporaryDirectory() as folder:
        _, pack_output, _ = _bed(Path(folder))
        names = sorted(path.name for path in (pack_output / "Textures").iterdir())
        assert names == ["gloss.png", "gloss_Roughness.png", "grey.png"], names


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
