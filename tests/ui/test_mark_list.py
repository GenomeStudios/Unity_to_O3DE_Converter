"""UI test for the stage pickers' checklist (`main_app.MarkList`): a
highlight of many rows checked or unchecked at once, Space on a highlight,
the filter field, Check All / Uncheck All on the rows shown, and the
prefab tab saving the marks into the project (pack_references I.1)."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.harness import run_module_tests
from tests.fixtures.qt_app import get_qt_app

_app = get_qt_app()

from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QListWidget

import main_app
from main_app import MarkList, MarkRow


# =============================================================================
# HELPERS
# =============================================================================

KEYS = ["Office/Props/Chair.prefab", "Office/Props/Desk.prefab",
        "Office/Walls/W_1x.prefab", "Tirgames/Bar/Stool.prefab",
        "Tirgames/Bar/Counter.prefab"]


def _filled_list(marks=()):
    """A MarkList holding KEYS, with ``marks`` checked, and a counter of
    how many times it fired marks_changed."""
    mark_list = MarkList()
    mark_list.set_rows([MarkRow(key, key) for key in KEYS], set(marks))
    fired = []
    mark_list.marks_changed.connect(lambda: fired.append(True))
    return mark_list, fired


def _highlight(mark_list, *keys):
    """Highlight the rows of ``keys``, as Ctrl-clicks would."""
    mark_list.list.clearSelection()
    for i in range(mark_list.list.count()):
        item = mark_list.list.item(i)
        if item.data(Qt.UserRole) in keys:
            item.setSelected(True)


def _press_space(mark_list):
    event = QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier, " ")
    _app.sendEvent(mark_list.list, event)


# =============================================================================
# TESTS
# =============================================================================

def test_list_takes_a_highlight_of_many_rows():
    mark_list, _ = _filled_list()
    assert mark_list.list.selectionMode() == QListWidget.ExtendedSelection


def test_set_rows_checks_the_marks_and_fires_nothing():
    mark_list, fired = _filled_list(marks={KEYS[0]})
    mark_list.set_rows([MarkRow(key, key) for key in KEYS], {KEYS[1], KEYS[2]})
    assert mark_list.marks() == {KEYS[1], KEYS[2]}
    assert mark_list.list.item(1).checkState() == Qt.Checked
    assert mark_list.list.item(0).checkState() == Qt.Unchecked
    assert not fired


def test_check_and_uncheck_highlighted_rows_in_one_action():
    mark_list, fired = _filled_list()
    _highlight(mark_list, KEYS[0], KEYS[1], KEYS[3])
    mark_list.check_highlighted(True)
    assert mark_list.marks() == {KEYS[0], KEYS[1], KEYS[3]}
    assert len(fired) == 1
    _highlight(mark_list, KEYS[1], KEYS[3])
    mark_list.check_highlighted(False)
    assert mark_list.marks() == {KEYS[0]}
    assert len(fired) == 2


def test_space_checks_a_mixed_highlight_and_unchecks_a_checked_one():
    mark_list, fired = _filled_list(marks={KEYS[0]})
    _highlight(mark_list, KEYS[0], KEYS[1])
    _press_space(mark_list)
    assert mark_list.marks() == {KEYS[0], KEYS[1]}
    _press_space(mark_list)
    assert mark_list.marks() == set()
    assert len(fired) == 2


def test_filter_shows_rows_holding_every_word():
    mark_list, _ = _filled_list()
    mark_list.filter_edit.setText("office PROPS")
    shown = [item.data(Qt.UserRole) for item in mark_list.shown_items()]
    assert shown == [KEYS[0], KEYS[1]]
    assert mark_list.check_all_btn.text() == "Check All Shown"
    mark_list.filter_edit.setText("")
    assert len(mark_list.shown_items()) == len(KEYS)
    assert mark_list.check_all_btn.text() == "Check All"


def test_check_all_and_uncheck_all_act_on_the_rows_shown():
    mark_list, fired = _filled_list(marks={KEYS[2]})
    mark_list.filter_edit.setText("Tirgames/")
    mark_list.check_shown(True)
    assert mark_list.marks() == {KEYS[2], KEYS[3], KEYS[4]}
    mark_list.filter_edit.setText("")
    mark_list.check_shown(False)
    assert mark_list.marks() == set()
    assert len(fired) == 2


def test_a_highlighted_row_the_filter_hides_is_left_alone():
    mark_list, _ = _filled_list()
    _highlight(mark_list, KEYS[0], KEYS[3])
    mark_list.filter_edit.setText("Office/")
    mark_list.check_highlighted(True)
    assert mark_list.marks() == {KEYS[0]}


def test_an_action_that_changes_nothing_fires_nothing():
    mark_list, fired = _filled_list(marks=set(KEYS))
    mark_list.check_shown(True)
    assert not fired


def test_prefab_tab_saves_the_marks_into_the_project():
    from project_manager import project_manager
    with tempfile.TemporaryDirectory() as td:
        for key in KEYS:
            path = Path(td) / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("%YAML 1.1\n", encoding="utf-8")
        project = project_manager().new_project("MarkListTest", scope_root=Path(td))
        tab = main_app.PrefabProcessorTab()
        marks = tab._prefab_marks
        assert marks.list.count() == len(KEYS)
        marks.filter_edit.setText("Tirgames/")
        marks.check_shown(True)
        saved = project.stage_settings("asset_processor")["selected_prefabs"]
        assert saved == sorted([KEYS[3], KEYS[4]])


if __name__ == "__main__":
    raise SystemExit(run_module_tests(globals()))
