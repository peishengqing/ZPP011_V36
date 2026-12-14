# -*- coding: utf-8 -*-
"""自动包偏差看板（自动包物料偏差数量绝对值 > 10kg）回归。

口径（2026-12-13 裴哥确认，2026-12-13 更正为绝对值）：自动包 = 物料名称含「自动包」
的物料行；偏差数量由主表 bias_calculator 统一算出；本视图只筛「物料名称含自动包 且
偏差数量绝对值 > 10kg」的行（正负偏差都算）。与翻箱守恒看板无关——翻箱看的是
「投入产出」净含量守恒差额KG，本视图看物料自身偏差数量。阈值固定
AUTO_PKG_DEVIATION_LIMIT_KG（默认 10kg）。
"""
import os
import sys

import pandas as pd
import pytest
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QAbstractItemView, QMessageBox

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from gui_pyside6.dialogs.auto_package_deviation_dialog import (  # noqa: E402
    AUTO_PKG_DEVIATION_LIMIT_KG, AutoPackageDeviationDialog,
    build_export_rows, compute_auto_package_deviation_rows)

# 表头下标：0 订单日期 1 流程订单 2 工厂 3 车间 4 产品物料描述 5 物料编码
# 6 物料名称 7 单位 8 定额 9 实际 10 偏差数量(kg) 11 净偏差数量(kg) 12 净偏差率(%)
# 13 偏差率(%) 14 偏差金额(含税) 15 备注 16 已读(v44.46) 17 是否自动包
# （v44.50 起净偏差两列插在偏差数量后、偏差率前，已读/是否自动包 顺延 +2）
_J, _dq, _net, _netrate, _ws, _flag, _read = 6, 10, 11, 12, 3, 17, 16


def _base():
    return {"订单日期": "2026-11-01", "流程订单": "1", "工厂": "食品厂",
            "工厂名称": "食品厂", "车间": "一车间", "物料名称": "", "偏差数量": None}


def _df():
    """自动包偏差用例（含边界与排除项）：
    - 自动包 偏差数量 15 (>10) 一车间          入选
    - 自动包 偏差数量 -15（绝对值>10）一车间    入选（绝对值口径）
    - 自动包 偏差数量 8（绝对值<10）一车间      不入选
    - 自动包 偏差数量 10.0（边界：绝对值=10）  不入选
    - 自动包 偏差数量 10.0001 (>10) 二车间      入选
    - 非自动包 偏差数量 30                    不入选
    - 自动包 偏差数量 NaN                     不入选（无偏差无判断）
    - 自动包 偏差数量 20 二车间               入选

    净偏差两列（v44.50）：模拟替代料抵扣后净值（入选行净偏差数量 ≠ 毛偏差数量），
    看板只展示主表净偏差抵消结果，不重算。
    """
    return pd.DataFrame([
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=15.0,
             净偏差数量=12.0, **{"净偏差率(%)": 5.0}),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=-15.0,
             净偏差数量=-8.0, **{"净偏差率(%)": -2.0}),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=8.0,
             净偏差数量=8.0, **{"净偏差率(%)": 0.0}),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=10.0,
             净偏差数量=10.0, **{"净偏差率(%)": 0.0}),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=10.0001,
             净偏差数量=6.0, **{"净偏差率(%)": 1.0}),
        dict(_base(), 物料名称="普通原料", 偏差数量=30.0,
             净偏差数量=30.0, **{"净偏差率(%)": 0.0}),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=float("nan"),
             净偏差数量=float("nan"), **{"净偏差率(%)": float("nan")}),
        dict(_base(), 车间="二车间", 物料名称="自动包玉米粒", 偏差数量=20.0,
             净偏差数量=2.0, **{"净偏差率(%)": 0.5}),
    ])


def _df_neg():
    """负偏差口径：绝对值超过阈值才入选。"""
    return pd.DataFrame([
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=-15.0),   # 入选（绝对值 15）
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=-8.0),     # 不入选（绝对值 8）
        dict(_base(), 车间="二车间", 物料名称="自动包玉米粒", 偏差数量=-20.0),  # 入选
    ])


@pytest.fixture
def board(qapp):
    dlg = AutoPackageDeviationDialog(_df(), None)
    yield dlg
    dlg.deleteLater()


def _col(table, j):
    return [table.item(i, j).text() for i in range(table.rowCount())]


# ---------------------------------------------------------------- 筛选口径
def test_shows_only_big_auto_package_rows(board):
    """只显示「自动包 + 偏差数量绝对值 > 10kg」的行：绝对值口径入选正负偏差，
    边界 10 不入选、非自动包不入选。"""
    names = _col(board.table_view, _J)
    flags = _col(board.table_view, _flag)
    assert names == ["自动包玉米粒"] * 4, \
        "应只显示 4 行（15 / -15 / 10.0001 / 二车间20），8 / 10 / 30 / NaN 行都不得入选"
    assert set(flags) == {"是"}
    devs = _col(board.table_view, _dq)
    assert all(abs(float(v)) > AUTO_PKG_DEVIATION_LIMIT_KG for v in devs), \
        "显示出来的偏差数量绝对值都必须大于 10kg"


def test_negative_deviation_included(qapp):
    """负偏差同样按绝对值判断：绝对值>10 的负偏差入选，绝对值<10 的负偏差不入选。
    v44.45 起默认 |偏差数量| 降序，-20（绝对值 20）应排最前。"""
    d = AutoPackageDeviationDialog(_df_neg(), None)
    assert d.table_view.rowCount() == 2, "应只有 -15 与 -20 入选"
    devs = _col(d.table_view, _dq)
    assert abs(float(devs[0])) == 20.0, "默认 |偏差数量| 降序，绝对值 20 排最前"
    assert abs(float(devs[1])) == 15.0, "绝对值 15 的第二"
    d.deleteLater()


def test_boundary_not_included(qapp):
    """偏差数量绝对值恰好等于阈值（10kg）不入选（口径是严格大于）。"""
    d = AutoPackageDeviationDialog(_df(), None)
    assert d.table_view.rowCount() == 4, "偏差数量绝对值=10 的行不得入选"
    d.deleteLater()


def test_workshop_filter(qapp):
    """车间筛选：只显示所选车间的行。"""
    d = AutoPackageDeviationDialog(_df(), None)
    d.cmb_workshop.setCurrentText("二车间")
    d._on_workshop_changed()
    assert d.table_view.rowCount() == 1
    assert d.table_view.item(0, _ws).text() == "二车间"
    assert d.table_view.item(0, _flag).text() == "是"
    d.deleteLater()


def test_empty_source_marks(qapp, monkeypatch):
    """没有数据要明确告诉用户，不静默返回空。"""
    shown = []
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: shown.append(a[2])))
    d = AutoPackageDeviationDialog(pd.DataFrame(), None)
    assert shown and "暂无数据" in shown[0]
    assert d.table_view.rowCount() == 0
    d.deleteLater()


def test_missing_deviation_column_does_not_crash(qapp):
    """主表缺「偏差数量」列时不报错，直接给出空态提示。"""
    df = _df().drop(columns=["偏差数量"])
    d = AutoPackageDeviationDialog(df, None)
    assert d.table_view.rowCount() == 0
    d.deleteLater()


def test_rows_and_stats_consistent(qapp):
    """看板显示的行与纯函数口径一致（计数/合计同源，数与板对得上）。"""
    rows = compute_auto_package_deviation_rows(_df())
    assert len(rows) == 4
    assert list(rows["偏差数量"]) == [15.0, -15.0, 10.0001, 20.0]
    total = round(float(rows["偏差数量"].astype(float).sum()), 4)
    assert total == 30.0001, "偏差数量合计（15 + (-15) + 10.0001 + 20）"
    d = AutoPackageDeviationDialog(_df(), None)
    assert d.table_view.rowCount() == len(rows), \
        "看板行数必须与纯函数口径一致（避免数与板对不上）"
    d.deleteLater()


# ---------------------------------------------------------------- 联动 + 标记回归
# ---------------------------------------------------------------- 净偏差两列（v44.50）
def test_net_deviation_columns_shown(qapp):
    """v44.50：「净偏差数量(kg)」「净偏差率(%)」两列按主表净偏差抵消结果展示。

    入选 4 行（15/-15/10.0001/二车间20），默认 |偏差数量| 降序 → 二车间20 排最前：
    净偏差数量列应是 [2.0, 12.0, -8.0, 6.0]（行序对应 20/15/-15/10.0001）。
    """
    d = AutoPackageDeviationDialog(_df(), None)
    nets = _col(d.table_view, _net)
    assert nets == ["2.0", "12.0", "-8.0", "6.0"], \
        "净偏差数量列必须按 |偏差数量| 降序随行序展示主表净值"
    rates = _col(d.table_view, _netrate)
    assert rates == ["0.5", "5.0", "-2.0", "1.0"], \
        "净偏差率(%) 列与净偏差数量同序"
    d.deleteLater()


def test_net_columns_blank_when_missing(qapp):
    """v44.50：主表缺「净偏差数量」列（旧数据路径）→ 两列显示空白，不影响筛选。"""
    df = _df().drop(columns=["净偏差数量", "净偏差率(%)"])
    d = AutoPackageDeviationDialog(df, None)
    assert d.table_view.rowCount() == 4, "缺净偏差列只丢列值、不减行数"
    assert all(v == "" for v in _col(d.table_view, _net)), "缺列时净偏差数量显示空白"
    assert all(v == "" for v in _col(d.table_view, _netrate)), "缺列时净偏差率显示空白"
    d.deleteLater()


def test_export_maps_net_qty_to_header(qapp):
    """v44.50 回归（v44.44 偏差数量同款坑）：导出「净偏差数量(kg)」必须走
    _HEADER_ALIAS 映射取主表列「净偏差数量」，不得整列 NaN。"""
    rec = {
        "订单日期": "2026-12-08", "流程订单": "300558997", "工厂": "食品厂",
        "车间": "1车间", "单位": "KG", "定额": 116.01, "实际": 126.2,
        "偏差数量": 10.19, "净偏差数量": 8.5, "净偏差率(%)": 3.0,
        "偏差率(%)": 8.78, "偏差金额(含税)": 100.0, "是否自动包": "是",
    }
    out = pd.DataFrame(build_export_rows([rec]))
    assert out.iloc[0]["净偏差数量(kg)"] == 8.5, \
        "「净偏差数量」必须映射到导出列「净偏差数量(kg)」，不能是 NaN"
    assert out.iloc[0]["净偏差率(%)"] == 3.0
    assert out.iloc[0]["偏差数量(kg)"] == 10.19


def test_read_column_default_unread(qapp):
    """v44.46：默认无 _read 列 → 「已读」列全显示「未读」，且默认状态筛选
    （未读）不减行数（全部算未读）。"""
    d = AutoPackageDeviationDialog(_df(), None)
    assert d.cmb_read.currentText() == "未读", "状态筛选默认未读"
    assert d.table_view.rowCount() == 4, "无 _read 列时全部算未读，4 行都留"
    reads = _col(d.table_view, _read)
    assert set(reads) == {"未读"}, "缺 _read 列应全显示未读"
    d.deleteLater()


def test_read_status_filter(qapp):
    """v44.46：带 _read 列时，状态筛选 未读/已读/全部 各留对应行，「已读」列随 _read 显示。"""
    df = _df()
    df["_read"] = 0
    df.loc[0, "_read"] = 1   # 偏差 15 那行（index0）标记为已读
    d = AutoPackageDeviationDialog(df, None)
    # 默认未读：index0 已读被筛走，剩 3 行（-15 / 10.0001 / 二车间20）
    assert d.table_view.rowCount() == 3
    d.cmb_read.setCurrentText("已读")
    assert d.table_view.rowCount() == 1
    assert abs(float(d.table_view.item(0, _dq).text())) == 15.0, "已读筛出的正是偏差 15 那行"
    assert d.table_view.item(0, _read).text() == "已读", "已读列随 _read 显示"
    d.cmb_read.setCurrentText("全部")
    assert d.table_view.rowCount() == 4
    assert set(_col(d.table_view, _read)) == {"已读", "未读"}
    d.deleteLater()


def test_mark_read_syncs_status_filter(qapp, monkeypatch):
    """v44.46：批量标记已读后，_all_rows 的 _read 同步更新，切「已读」筛选能看到刚标记的行。"""
    df = _df()
    df["data_id"] = ["d%d" % i for i in range(len(df))]
    df["_read"] = 0

    class _VM:
        def __init__(self, d):
            self.df = d

    class _SM:
        def setDataFrame(self, d):
            self.last = d

    class _MW:
        def __init__(self, d):
            self.view_model = _VM(d.copy())
            self.source_model = _SM()
            self._master = d.copy()

        def _get_master_df(self):
            return self._master

        def _apply_column_visibility_by_name(self):
            pass

    mw = _MW(df.copy())
    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.save_read_status_batch",
        lambda recs: None)
    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.toast",
        lambda *a, **k: None)

    d = AutoPackageDeviationDialog(df, mw)
    d.table_view.selectAll()
    d.batch_mark_read()           # 4 行全标已读，_all_rows._read 同步为 1
    d.cmb_read.setCurrentText("已读")
    assert d.table_view.rowCount() == 4, "标记已读后切「已读」应能看到全部 4 行"
    assert all(v == "已读" for v in _col(d.table_view, _read))
    d.cmb_read.setCurrentText("未读")
    assert d.table_view.rowCount() == 0, "全已读后「未读」应筛空"
    d.deleteLater()


def test_batch_mark_read_no_columns_error(qapp, monkeypatch):
    """回归：批量标记已读不得抛 'list' object has no attribute 'columns'。

    根因：self._rows 是 list[dict]，而 build_data_id / snapshot_* 内部按 df.columns
    取列。修复后统一经 _rows_as_df() 转成 DataFrame 再传入。
    """
    df = _df()
    df["data_id"] = ["row-%d" % i for i in range(len(df))]
    master = df.copy()

    class _VM:
        def __init__(self, d):
            self.df = d

    class _SM:
        def setDataFrame(self, d):
            self.last = d

    class _MW:
        def __init__(self, d):
            self.view_model = _VM(d.copy())
            self.source_model = _SM()
            self._master = d.copy()

        def _get_master_df(self):
            return self._master

        def _apply_column_visibility_by_name(self):
            pass

    mw = _MW(master)
    saved = []
    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.save_read_status_batch",
        lambda recs: saved.append(recs))
    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.toast",
        lambda *a, **k: None)

    d = AutoPackageDeviationDialog(df, mw)
    d.table_view.selectAll()
    d.batch_mark_read()  # 关键：不得抛 AttributeError

    assert saved and len(saved[0]) == 4, "4 条入选行都应生成已读记录"
    assert all(rec[1] == 1 for rec in saved[0]), "批量标记应全部为已读(1)"
    d.deleteLater()


def test_double_click_and_drill_wired(qapp, monkeypatch):
    """回归：双击定位 + 右键「下钻该车间」两条联动入口都已接上。"""
    d = AutoPackageDeviationDialog(_df(), None)

    seen = {}

    def fake_locate(mw, rec, parent=None, link_source=""):
        seen["locate"] = link_source
        return True

    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.locate_row", fake_locate)
    monkeypatch.setattr(d, "accept", lambda: seen.__setitem__("accept", True))

    idx = d.table_view.model().index(0, 0)
    d.on_double_click(idx)
    assert seen.get("locate") == "自动包偏差", "双击应带 link_source=自动包偏差 定位主表"
    assert seen.get("accept") is True, "双击定位成功后应关窗让主表可见"

    # 右键菜单应含下钻项
    menu_texts = []

    class _Signal:
        def connect(self, fn):
            pass

    class _Action:
        def __init__(self):
            self.triggered = _Signal()

    class _Menu:
        def addAction(self, text):
            menu_texts.append(text)
            return _Action()

        def addSeparator(self):
            pass

        def exec_(self, p):
            pass

    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.QMenu", _Menu)
    rect = d.table_view.visualRect(idx)
    d.show_context_menu(rect.center())
    assert any("下钻" in t for t in menu_texts), "右键菜单应含「下钻该车间」"
    d.deleteLater()


def test_link_recall_stash(qapp, monkeypatch):
    """v44.47：联动成功关窗前把看板登记到主窗口 _link_return_board。

    自动包看板是模态 exec()+accept()，不像非模态看板走 handoff_to_main→_stash_board
    登记召回目标；不登记的话主表点「清除」联动横幅时 _recall_stashed_board 读到
    None，只会还原筛选、看板不回来（用户实测报的 bug）。修复后 on_double_click /
    右键下钻成功路径都先登记 self 再 accept()。"""
    df = _df()
    accepted = []

    class _MW:
        def __init__(self, d):
            self._link_return_board = None
            self.view_model = None
            self.source_model = None

        def _get_master_df(self):
            return None

    mw = _MW(df)

    d = AutoPackageDeviationDialog(df, mw)
    # accept() 在测试里不真关窗，只记录；_link_return_board 的登记发生在 accept 之前
    d.accept = lambda: accepted.append(True)
    # 打桩 locate_row 直接成功（mock 的 main_window 没有真实定位方法）
    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.locate_row",
        lambda mw, rec, parent=None, link_source="": True)

    idx = d.table_view.model().index(0, 0)
    d.on_double_click(idx)
    assert accepted, "定位成功后应 accept() 关窗"
    assert mw._link_return_board is d, "关窗前必须把看板登记为召回目标，清除联动才弹得回"
    d.deleteLater()


def test_table_no_header_sort_ext_selection(qapp):
    """v44.45：点列头假排序已关（数据层预排），且支持 Ctrl/Shift 多选。"""
    d = AutoPackageDeviationDialog(_df(), None)
    assert not d.table_view.isSortingEnabled(), "点列头排序必须关闭（数据层预排替代）"
    assert d.table_view.selectionMode() == QAbstractItemView.ExtendedSelection, \
        "必须 ExtendedSelection，批量标记才能作用多行"
    d.deleteLater()


def test_default_sort_by_abs_dev_desc(qapp):
    """v44.45 默认序：|偏差数量| 降序，最超标的排最前（数据层排完再填表）。"""
    d = AutoPackageDeviationDialog(_df(), None)
    assert _col(d.table_view, _dq) == ["20.0", "15.0", "-15.0", "10.0001"], \
        "默认按 |偏差数量| 降序"
    d.deleteLater()


def test_sort_asc_and_date_modes(qapp):
    """排序下拉：升序 / 订单日期新→旧 都真正生效。"""
    d = AutoPackageDeviationDialog(_df(), None)
    d.cmb_sort.setCurrentIndex(1)
    assert _col(d.table_view, _dq) == ["10.0001", "15.0", "-15.0", "20.0"], "升序应最小在前"
    d.cmb_sort.setCurrentIndex(2)
    assert d.table_view.rowCount() == 4, "按日期排序后行数不变"
    d.deleteLater()


def test_batch_multi_select_marks_all_rows(qapp, monkeypatch):
    """v44.45：选中多行批量标记已读，全部选中行都应生效（不再只读一行）。"""
    df = _df()
    df["物料编码"] = [str(i) for i in range(len(df))]

    class _VM:
        def __init__(self, d):
            self.df = d

    class _SM:
        def setDataFrame(self, d):
            self.last = d

    class _MW:
        def __init__(self, d):
            self.view_model = _VM(d.copy())
            self.source_model = _SM()
            self._master = d.copy()

        def _get_master_df(self):
            return self._master

        def _apply_column_visibility_by_name(self):
            pass

    mw = _MW(df.copy())
    saved = []
    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.save_read_status_batch",
        lambda recs: saved.append(recs))
    monkeypatch.setattr(
        "gui_pyside6.dialogs.auto_package_deviation_dialog.toast",
        lambda *a, **k: None)

    d = AutoPackageDeviationDialog(df, mw)
    sm = d.table_view.selectionModel()
    model = d.table_view.model()
    m = QItemSelectionModel
    sm.select(model.index(0, 0), m.Rows | m.ClearAndSelect)
    for r in (1, 2):
        sm.select(model.index(r, 0), m.Rows | m.Select)
    assert len(sm.selectedRows()) == 3, "ExtendedSelection 下 Ctrl 加选 3 行应都进选区"
    d.batch_mark_read()
    assert saved and len(saved[0]) == 3, "选中的 3 行都应生成已读记录"
    d.deleteLater()


def test_export_maps_deviation_qty_to_header(qapp):
    """回归：导出的「偏差数量(kg)」必须有值，不得因表头/记录键不一致整列 NaN。

    记录键是主表列名「偏差数量」，表头是「偏差数量(kg)」；显示靠 _HEADER_ALIAS
    映射，导出必须共用同一映射（build_export_rows），否则 pandas 取不到键。
    """
    rec = {
        "订单日期": "2026-12-08", "流程订单": "300558997", "工厂": "食品厂",
        "车间": "1车间", "单位": "KG", "定额": 116.01, "实际": 126.2,
        "偏差数量": 10.19, "偏差率(%)": 8.78, "偏差金额(含税)": 100.0,
        "是否自动包": "是",
    }
    out = pd.DataFrame(build_export_rows([rec]))
    assert "偏差数量(kg)" in out.columns
    assert out.iloc[0]["偏差数量(kg)"] == 10.19, \
        "记录的「偏差数量」必须映射到导出列「偏差数量(kg)」，不能是 NaN"
    assert out.iloc[0]["偏差金额(含税)"] == 100.0
    assert out.iloc[0]["偏差率(%)"] == 8.78, "偏差率是系统透传原值，导出须原样保留"
