# -*- coding: utf-8 -*-
"""v44.18 完整订单弹窗单元测试（offscreen）。"""
import json
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pandas as pd

from PySide6.QtWidgets import QTableWidget, QMessageBox

from gui_pyside6.dialogs import full_order_dialog as fod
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


# ------------------------------------------------------------------ #
# v44.20：弹窗内「添加为替代料配对」
# ------------------------------------------------------------------ #
def _select_rows(dlg, row_idxs):
    """在弹窗表格选中指定行（SelectRows 行为下等价框选整行）。

    注意：ClearAndSelect 会清掉前一次选择，累积多行须先 clearSelection()
    再用 Select 标志逐行追加。
    """
    from PySide6.QtCore import QItemSelectionModel
    model = dlg._table.model()
    selm = dlg._table.selectionModel()
    selm.clearSelection()
    flag = QItemSelectionModel.SelectionFlag.Select
    for i in row_idxs:
        selm.select(model.index(i, 0), flag)


def test_product_cols_before_material_code(qapp):
    """v44.51：主表含「产品物料号码/描述」时，两列出现在物料编码前面、取值正确；
    主表不含这两列时自动跳过，既有 8 列不受影响。"""
    df = pd.DataFrame({
        '流程订单': ['PO-001', 'PO-001'],
        '产品物料号码': ['P-100', 'P-100'],
        '产品物料描述': ['达利园', '达利园'],
        '产量': [1200.0, 800.0],
        '物料编码': ['MAT-A', 'MAT-B'],
        '物料名称': ['面粉', '糖'],
        '数量-定额': [100.0, 50.0],
        '数量-实际': [100.0, 0.0],
    })
    dlg = FullOrderDialog('PO-001', 'MAT-A', df, parent=None)
    tbl = _table(dlg)
    labels = [tbl.horizontalHeaderItem(j).text() for j in range(tbl.columnCount())]
    assert labels.index('产品物料号码') == 0
    assert labels.index('产品物料描述') == 1
    assert labels.index('产量') == 2
    assert labels.index('物料编码') == 3
    assert tbl.item(0, 0).text() == 'P-100'
    assert tbl.item(0, 1).text() == '达利园'
    assert tbl.item(0, 2).text() == '1200'
    # 无产品物料列 → 自动跳过，列序回到原样
    dlg2 = FullOrderDialog('PO-001', 'MAT-A', _make_df(), parent=None)
    labels2 = [_table(dlg2).horizontalHeaderItem(j).text()
               for j in range(_table(dlg2).columnCount())]
    assert '产品物料号码' not in labels2
    assert labels2[0] == '物料编码'


def test_extract_triple(qapp):
    """三元组提取：工厂中文名归一化 + 编码/名称候选兜底。"""
    dlg = FullOrderDialog('PO-001', 'MAT-A', _make_df(), parent=None)
    rec = {"工厂": "云南达利-食品厂", "物料编码": "60000001", "物料描述": "白砂糖"}
    assert dlg._extract_triple(rec) == ("1101", "60000001", "白砂糖")
    rec2 = {"factory": "1102", "物料号": "X1", "name": "瓶盖"}
    assert dlg._extract_triple(rec2) == ("1102", "X1", "瓶盖")


def test_add_pair_needs_two_rows(qapp):
    """选中不足/超过 2 行 → 信息提示，不进入核对弹窗。"""
    dlg = FullOrderDialog('PO-001', 'MAT-A', _make_df(), parent=None)
    _select_rows(dlg, [0])
    msg = {}
    orig = QMessageBox.information
    QMessageBox.information = lambda *a, **k: msg.setdefault('called', True)
    try:
        dlg._add_alt_pair_from_selection()
    finally:
        QMessageBox.information = orig
    assert msg.get('called'), "选 1 行应提示需选 2 行"


def test_add_pair_exists_skipped(qapp, tmp_path, monkeypatch):
    """两编码已在 alt_pairs.json 配对 → 拦截提示（文案含"无需重复添加"）。"""
    dlg = FullOrderDialog('PO-001', 'MAT-A', _make_df(), parent=None)
    cfg = tmp_path / "alt_pairs.json"
    cfg.write_text(json.dumps([
        [["1101", "MAT-A", "面粉"], ["1101", "MAT-B", "糖"]],
    ]), encoding="utf-8")
    monkeypatch.setattr(fod, "_alt_pairs_path", lambda: str(cfg))
    _select_rows(dlg, [0, 1])  # MAT-A / MAT-B
    calls = []
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: calls.append(a)))
    dlg._add_alt_pair_from_selection()
    assert calls, "已配对应拦截"
    assert "无需重复添加" in calls[0][2]


def test_add_pair_success_path(qapp, tmp_path, monkeypatch):
    """未配对 2 行 → 走 alt_controller 核对弹窗 → 成功后 toast。"""
    dlg = FullOrderDialog('PO-001', 'MAT-A', _make_df(), parent=None)
    cfg = tmp_path / "alt_pairs.json"
    cfg.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(fod, "_alt_pairs_path", lambda: str(cfg))
    fake_mw = type("M", (), {"alt_controller": None})()
    added = {}
    ctrl = type("C", (), {
        "show_add_from_rows_dialog": lambda self_, parent, a, b: (
            added.update(a=a, b=b), True)[1]
    })()
    fake_mw.alt_controller = ctrl
    monkeypatch.setattr(dlg, "parent", lambda: fake_mw)
    toasts = []
    monkeypatch.setattr(fod, "toast", lambda msg, level, parent=None: toasts.append(msg))
    _select_rows(dlg, [0, 1])  # MAT-A / MAT-B
    dlg._add_alt_pair_from_selection()
    assert added["a"] == ("", "MAT-A", "面粉")
    assert added["b"] == ("", "MAT-B", "糖")
    assert toasts and "MAT-A" in toasts[0] and "MAT-B" in toasts[0]
