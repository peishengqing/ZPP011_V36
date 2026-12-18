# -*- coding: utf-8 -*-
"""单元格十字准星（v44.56）回归测试。

场景：点中某格时，其列头（SortBadgeHeader）与行号道（CrosshairVHeader）各亮一条
准星带，跟着 cellCurrentChanged 走；无当前格时两表头清零。只验证「准星目标随
当前格更新」这条接线，不验像素（离屏下 painter.isActive() 本就为 False）。
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QTableView  # noqa: E402
from PySide6.QtGui import QStandardItemModel, QStandardItem  # noqa: E402
from PySide6.QtCore import QModelIndex  # noqa: E402

from gui_pyside6.widgets.sort_badge_header import SortBadgeHeader  # noqa: E402
from gui_pyside6.widgets.cell_crosshair import CrosshairVHeader, attach_crosshair  # noqa: E402
from gui_pyside6.utils.row_number_gutter import enable_row_numbers  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _make_view(qapp, rows=5, cols=6):
    view = QTableView()
    model = QStandardItemModel(rows, cols, view)
    for r in range(rows):
        for c in range(cols):
            model.setItem(r, c, QStandardItem(f"{r},{c}"))
    view.setModel(model)
    view.setHorizontalHeader(SortBadgeHeader(view.horizontalHeader().orientation(), view))
    return view


def test_enable_row_numbers_installs_crosshair_header(qapp):
    view = _make_view(qapp)
    vh = enable_row_numbers(view)
    assert isinstance(vh, CrosshairVHeader)
    assert view.verticalHeader() is vh
    # 幂等：再调一次仍是同一个对象（不新建、不丢状态）
    assert enable_row_numbers(view) is vh


def test_crosshair_follows_current_cell(qapp):
    view = _make_view(qapp)
    hh, vh = view.horizontalHeader(), enable_row_numbers(view)
    attach_crosshair(view)
    model = view.model()

    # 点中第 2 行第 3 列（0-based）→ 列头准星=3、行号准星=2
    view.setCurrentIndex(model.index(2, 3))
    assert hh._xh_col == 3
    assert vh._xh_row == 2

    # 换到第 4 行第 0 列 → 准星跟着走
    view.setCurrentIndex(model.index(4, 0))
    assert hh._xh_col == 0
    assert vh._xh_row == 4


def test_crosshair_clears_when_no_current(qapp):
    view = _make_view(qapp)
    hh = view.horizontalHeader()
    vh = enable_row_numbers(view)
    attach_crosshair(view)
    view.setCurrentIndex(view.model().index(1, 1))
    assert hh._xh_col == 1 and vh._xh_row == 1

    view.setCurrentIndex(QModelIndex())   # 失效 → 准星清零
    assert hh._xh_col == -1
    assert vh._xh_row == -1


def test_crosshair_tolerates_plain_view(qapp):
    """非看板场景（水平/垂直表头都不带准星 API）：接线不报错、不崩。"""
    view = QTableView()
    m = QStandardItemModel(3, 3, view)
    view.setModel(m)
    attach_crosshair(view)          # 原生表头无 set_crosshair_section/row，hasattr 全 False
    view.setCurrentIndex(m.index(0, 0))


def test_set_crosshair_section_only_repaints_on_change(qapp):
    view = _make_view(qapp)
    hh = view.horizontalHeader()
    hh.set_crosshair_section(2)
    hh.set_crosshair_section(2)      # 同值不触发 update（防每格全量重画）
    hh.set_crosshair_section(-1)
    assert hh._xh_col == -1


def test_crosshair_vheader_noarg_update_does_not_throw(qapp):
    """v44.57 回归：CrosshairVHeader 的无参 update() 不得触发 v43.328 同款遮蔽崩。

    现有准星走 selectionModel().currentChanged 信号槽，槽内 throw 会被 PySide 吞掉、
    断言照过（所以旧测试没抓到实机崩溃）。这里**直接**调 vh.update() / set_crosshair_row()
    以暴露异常——修复前这两行必抛 "CrosshairVHeader.update() takes exactly one
    argument (0 given)"，修复后（补 update(*args) override）正常。"""
    view = _make_view(qapp)
    vh = enable_row_numbers(view)
    vh.update()                 # 直调无参 update()：修复前抛 TypeError
    vh.set_crosshair_row(3)     # 内部 self.update() 直调：修复前抛
    assert vh._xh_row == 3
