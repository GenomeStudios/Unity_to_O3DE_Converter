"""Unit tests for the model import setting check (targets.o3de.import_settings).

Covers:
  - A project with no Registry, or one that does not set the key: False, and
    a warning naming the setting and the template file.
  - The template's ``Registry/assimp_settings.setreg``: True, no warning.
  - Merge order: ``user/Registry`` overrides ``Registry``; within a folder a
    later file (by name) overrides an earlier one.
  - A file that is not JSON, or holds the key as a non-boolean, is skipped.
  - No project to check (None): no warning.
  - A Stage 1 run (``stage_runner.run_asset_processor``) into a project
    without the setting logs the warning and keeps it in its coverage.
"""

import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from targets.o3de.import_settings import SETTING, reads_root_transform, root_transform_warning


# =============================================================================
# HELPERS
# =============================================================================

def _setting(value) -> dict:
    return {"O3DE": {"Preferences": {"SceneAPI": {"AssImpReadRootTransform": value}}}}


def _write(project: Path, relative: str, body) -> None:
    path = project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")


# =============================================================================
# TESTS
# =============================================================================

def test_project_without_the_setting_warns():
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        assert reads_root_transform(project) is False          # no Registry at all
        _write(project, "Registry/physxsystemconfiguration.setreg", {"Amazon": {"Gems": {}}})
        assert reads_root_transform(project) is False          # other settings only
        warning = root_transform_warning(project)
        assert warning is not None
        assert SETTING in warning and "assimp_settings.setreg" in warning


def test_template_file_reads_the_root_transform():
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        _write(project, "Registry/assimp_settings.setreg", _setting(True))
        assert reads_root_transform(project) is True
        assert root_transform_warning(project) is None


def test_user_registry_overrides_project_registry():
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        _write(project, "Registry/assimp_settings.setreg", _setting(True))
        _write(project, "user/Registry/local.setreg", _setting(False))
        assert reads_root_transform(project) is False


def test_later_file_in_a_folder_overrides_an_earlier_one():
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        _write(project, "Registry/a_first.setreg", _setting(False))
        _write(project, "Registry/b_second.setreg", _setting(True))
        assert reads_root_transform(project) is True


def test_unreadable_or_odd_values_are_skipped():
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        _write(project, "Registry/assimp_settings.setreg", _setting(True))
        _write(project, "Registry/broken.setreg", "{ not json")
        _write(project, "Registry/string.setreg", _setting("true"))
        assert reads_root_transform(project) is True


def test_no_project_no_warning():
    assert root_transform_warning(None) is None


def test_asset_stage_run_carries_the_warning():
    """A Stage 1 run into a project without the setting logs the warning and
    keeps it in the run's coverage; with the template file it does neither."""
    from stage_runner import run_asset_processor
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "OldProject"
        output = project / "Assets" / "Pack"
        output.mkdir(parents=True)
        _write(project, "project.json", {"project_name": "OldProject"})
        unity = Path(tmp) / "Unity" / "Assets"
        unity.mkdir(parents=True)

        def run():
            lines = []
            result = run_asset_processor(str(unity), str(output), [], material_settings=None,
                                         mesh_settings=None, collision_settings=None, strip_lods=False,
                                         convert_smoothness_to_roughness=False, log=lines.append)
            return [line for line in lines if "[Warning]" in line], result.outputs["coverage"]["warnings"]

        shown, kept = run()
        assert len(shown) == 1 and SETTING in shown[0]
        assert kept == [shown[0][len("[Warning] "):]]
        _write(project, "Registry/assimp_settings.setreg", _setting(True))
        assert run() == ([], [])


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
