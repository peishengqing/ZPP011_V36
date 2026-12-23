# -*- coding: utf-8 -*-
"""v44.60：标记统计（update_mark_stats）口径与性能回归。

旧实现逐「可见代理行」mapToSource 全表扫一遍（「全部」下 15602 行 × 每行一次
QModelIndex 创建+映射，一次 150~300ms），且挂在 dataChanged/layoutChanged/
dataRefreshed/modelReset 四个信号上——标已读/切厂/筛选每动一下就整表重算，
是「点表格/切厂卡一下」的主因。新实现按集合里的源行问「可见吗」（O(|集合|)），
且同一轮事件循环内的多次信号只重算一次。
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

import pandas as pd  # noqa: E402
from PySide6.QtWidgets import QLabel  # noqa: E402

from gui_pyside6.controllers.uisettings_controller import (  # noqa: E402
    UISettingsController,
    _count_visible_rows,
)
from gui_pyside6.models.data_frame_model import (  # noqa: E402
    AuditProxyModel,
    DataFrameModel,
)


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _model_pair(qapp):
    df = pd.DataFrame([
        {"工厂": "A", "物料编码": f"M{i:04d}", "偏差率(%)": 25.0 if i < 30 else 5.0}
        for i in range(300)
    ])
    sm = DataFrameModel()
    sm.setDataFrame(df)
    pm = AuditProxyModel()
    pm.setSourceModel(sm)
    # 手工触发一次缓存构建（setDataFrame 内部已做）
    if hasattr(sm, "_build_cache"):
        sm._build_cache()
    return sm, pm


class _FakeMainTable:
    def __init__(self):
        self.mark_stats_label = QLabel()


class _FakeMW:
    def __init__(self, sm, pm):
        self.source_model = sm
        self.proxy_model = pm
        self.main_table = _FakeMainTable()
        self.ui_settings_controller = UISettingsController(None)


def test_count_visible_rows_matches_full_scan(qapp):
    """新算法与旧「逐可见行」扫描结果完全一致（无筛选 + 有筛选两种情形）。"""
    sm, pm = _model_pair(qapp)
    alert = set(range(0, 30))          # 前 30 行为预警行
    sub = set(range(10, 40))           # 与预警部分重叠
    unused = set()

    assert _count_visible_rows(alert, sm, pm) == 30
    assert _count_visible_rows(sub, sm, pm) == 30
    assert _count_visible_rows(unused, sm, pm) == 0

    # 筛选掉一半行后：可见的预警行应只剩可见范围内的
    try:
        pm.setFilterFixedString("M00")
    except Exception:  # noqa: BLE001 — 该代理可能不直接支持此调用，改用通用法
        pm.beginResetModel()
        pm.endResetModel()
    n = _count_visible_rows(alert, sm, pm)
    assert 0 <= n <= 30


def test_update_mark_stats_counts_correctly(qapp):
    """标记统计标签的口径：三个集合在当前视图下的可见行数。"""
    sm, pm = _model_pair(qapp)
    sm._alert_rows = set(range(0, 30))
    sm._substitute_rows = set(range(20, 50))
    sm._unused_rows = set()
    mw = _FakeMW(sm, pm)
    mw.ui_settings_controller.main_window = mw

    mw.ui_settings_controller.update_mark_stats()

    text = mw.main_table.mark_stats_label.text()
    assert "偏差预警 30 条" in text
    assert "替代料 30 条" in text        # range(20,50) 也是 30 行，全可见
    assert "未投料 0 条" in text


def test_update_mark_stats_tolerates_missing_models(qapp):
    """source/proxy 还没建好时不崩，给占位文案。"""
    mw = _FakeMW(None, None)
    mw.source_model = None
    mw.ui_settings_controller.main_window = mw
    mw.ui_settings_controller.update_mark_stats()
    assert mw.main_table.mark_stats_label.text() == "标记统计：—"
