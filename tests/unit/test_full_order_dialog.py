# -*- coding: utf-8 -*-
"""v44.18 完整订单弹窗单元测试（offscreen）。"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pandas as pd

from PySide6.QtWidgets import QTableWidget

from gui_pyside6.dialogs.full_order_dialog import FullOrderDialog, _fmt, _pick


def _make_df():
    return pd.DataFrame({
        '流程订单': ['PO-001', 'PO-001', 'PO-001', 'PO-002'],
        '物料编码': ['MAT-A', 'MAT-B', 'MAT-C', 'MAT-D'],
        '物料名称': ['面粉', '糖', '纸箱', '瓶盖'],
        '数量-定额': [100.0, 50.0, 30.0, 10.0],
        '数量-实际': [100.0, 0.0, 35.0, 0.0],
        '净偏差数量': [0.0, -50.0, 5.0, -10.0],
    })


def _table(dlg):
    return dlg.findChild(QTableWidget)


def test_pick_column():
    cols = ['物料编码', '数量-实际']
    assert _pick(cols, ('物料编码', '物料号')) == '物料编码'
    assert _pick(cols, ('物料名', '物料描述')) is None
    assert _pick(['物料号'], ('物料编码', '物料号')) == '物料号'


def test_fmt_values():
    assert _fmt(None) == ''
    assert _fmt(float('nan')) == ''
    assert _fmt(0.0) == '0'
    assert _fmt(5.5) == '5.5'
    assert _fmt(100.0) == '100'
    assert _fmt('面粉') == '面粉'


def test_in_order_no_usage_shows_suspect(qapp):
    df = _make_df()
    # MAT-B 定额 50 实际 0（无耗用）→ 在清单中，横幅「漏投嫌疑」
    dlg = FullOrderDialog('PO-001', 'MAT-B', df, parent=None)
    assert '漏投嫌疑' in dlg._banner.text()
    assert _table(dlg).rowCount() == 3
    assert '共 3 个组件' in dlg._banner.text()


def test_not_in_order_shows_absent(qapp):
    df = _make_df()
    dlg = FullOrderDialog('PO-001', 'MAT-XXX', df, parent=None)
    assert '未在本订单清单中' in dlg._banner.text()


def test_target_name_shown_in_banner(qapp):
    """v44.19：传入 target_name 时横幅显示「名称（编码）」，判定口径不变。"""
    df = _make_df()
    dlg = FullOrderDialog('PO-001', 'MAT-B', df, target_name='糖')
    assert '糖（MAT-B）' in dlg._banner.text()
    assert '漏投嫌疑' in dlg._banner.text()
    # 无名称时回落纯编码
    dlg2 = FullOrderDialog('PO-001', 'MAT-A', df, target_name='')
    assert '「MAT-A」' in dlg2._banner.text()


def test_unknown_order_shows_missing(qapp):
    df = _make_df()
    dlg = FullOrderDialog('PO-999', 'MAT-A', df, parent=None)
    assert '未找到' in dlg._banner.text()


def test_data_id_fallback(qapp):
    df = pd.DataFrame({
        'data_id': ['F1|2026-11-01|PO-100|MAT-A', 'F1|2026-11-01|PO-100|MAT-B',
                    'F1|2026-11-01|PO-200|MAT-C'],
        '物料编码': ['MAT-A', 'MAT-B', 'MAT-C'],
        '数量-定额': [1.0, 2.0, 3.0],
    })
    dlg = FullOrderDialog('PO-100', 'MAT-B', df, parent=None)
    assert _table(dlg).rowCount() == 2
    assert '漏投嫌疑' in dlg._banner.text()


def test_empty_df(qapp):
    dlg = FullOrderDialog('PO-100', 'MAT-A', pd.DataFrame(), parent=None)
    assert '未找到' in dlg._banner.text()
