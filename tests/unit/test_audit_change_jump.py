# -*- coding: utf-8 -*-
"""v44.36 回归：变动提醒 → 跳转主表 / 显示完整订单。

报障（裴哥 2026-12-12）：变动提醒跳转主看板或者显示完整订单。

根因：主表 data_id 是四段式「工厂|订单日期|流程订单|物料编码」，变动提醒弹窗双击
却拿表格里的「日期|流程订单|物料编码」三段拼回去找主表 → 永远对不上，每次都提示
「主表中未找到该记录」。即便对上了，主表当前筛选把这一行挡住时也只是关掉弹窗，
主表里什么也看不到。

覆盖：记录还原（四段 / 三段）、跳转后该行可见且被选中、被「未读/已读」或别的条件
挡住时也能跳过去且清除联动后原条件恢复、主表没有该行时的失败反馈、完整订单取
该工厂整片数据，以及驱动真实弹窗的双击 / 「显示完整订单」按钮 / 右键菜单。
"""
import os

import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

CHANGED = "食品厂|2026-12-01|300557699|10000042"      # 有变动的那一行（四段式 data_id）


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    """真实 MainWindow；已读库 / 配置 / 配对持久化 / SAP 目录扫描全部隔离。"""
    import core.read_status as rsc
    import gui_pyside6.main_window as mwmod
    from core.alert_monitor import AlertMonitor
    from core.config_manager import ConfigManager
    from domain.alt_material import alt_manager
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(rsc, "DB_PATH", str(tmp_path / "audit.db"))
    monkeypatch.setattr(rsc, "_CONN", None)
    monkeypatch.setattr(rsc, "_DDL_DONE", False)
    monkeypatch.setattr(mwmod, "ConfigManager",
                        lambda *a, **k: ConfigManager(config_path=tmp_path / "config.json"))
    # 配对增删会写 %APPDATA%\ZPP011\config\alt_pairs.json——测试里一律不落盘
    monkeypatch.setattr(alt_manager, "_get_config_path", lambda: str(tmp_path / "alt_pairs.json"))
    monkeypatch.setattr(AlertMonitor, "start", lambda self: None)
    # 不扫真实 SAP 导出目录
    monkeypatch.setattr(mwmod.MainWindow, "_seed_monitor_baseline", lambda self: None)
    monkeypatch.setattr(mwmod.MainWindow, "_scan_monitor_dir", lambda self, *a, **k: None)
    for _n in ("warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, _n, staticmethod(lambda *a, **k: QMessageBox.Ok))

    w = mwmod.MainWindow()
    w.alt_controller.alt_pairs = []
    for attr in ("_monitor_timer", "_countdown_timer"):
        obj = getattr(w, attr, None)
        if obj is not None:
            obj.stop()
    yield w
    w._clear_link_drilldown()
    w.deleteLater()


def _df():
    """四段式 data_id 的主表数据：食品厂两个订单 + 饮料厂一个订单；只有第一行有变动。"""
    rows = [
        ("食品厂", "2026-12-01", "300557699", "10000042", "面粉A", 0),
        ("食品厂", "2026-12-01", "300557699", "10000000", "面粉B", 1),
        ("食品厂", "2026-12-01", "300557699", "20000123", "白糖", 1),
        ("食品厂", "2026-12-02", "300557700", "10000042", "面粉A", 1),
        ("饮料厂", "2026-12-01", "300557701", "30000123", "瓶盖", 1),
    ]
    df = pd.DataFrame(rows, columns=["工厂", "订单日期", "流程订单", "物料编码", "物料名称", "_read"])
    df["data_id"] = (df["工厂"] + "|" + df["订单日期"] + "|" + df["流程订单"] + "|" + df["物料编码"])
    df["_post_audit_changed"] = [1, 0, 0, 0, 0]
    df["_quarantined"] = 0
    df["是否替代料"] = "否"
    df["车间"] = "一车间"
    df["定额"] = 1000.0
    df["实际"] = 1000.0
    df["净偏差数量"] = 0.0
    return df


def _load(w, df):
    from PySide6.QtWidgets import QApplication
    w.source_model.setDataFrame(df)
    w.view_model.df = df
    w.proxy_model = w.table_view.model()
    # 同应用里分析完成后的做法：屏蔽面板信号再归位（reset_filters_requested 会走到
    # filter_controller.reset → _on_filters_reset，与本文件要测的东西无关）
    w.filter_panel.blockSignals(True)
    try:
        w.filter_panel.reset_filters()
    finally:
        w.filter_panel.blockSignals(False)
    w.proxy_model.setCustomFilters({})
    w._link_snapshot = None
    QApplication.processEvents()


def _current_data_id(w):
    """主表当前行的 data_id（与 _current_main_position 同样的映射方式）。"""
    idx = w.table_view.selectionModel().currentIndex()
    if not idx.isValid():
        return ""
    src = w.proxy_model.mapToSource(idx)
    df = w.source_model.getDataFrame()
    return "" if not src.isValid() else str(df.iloc[src.row()]["data_id"])


def _change(df):
    return {"data_id": df.at[0, "data_id"], "field": "实际数量", "material_name": "面粉A",
            "old_value": 1000.0, "new_value": 900.0, "net_old": 0.0, "net_new": 100.0, "is_new": True}


class _FullOrderRecorder:
    """替身完整订单弹窗：记下入参，不真的弹。"""
    calls = []

    def __init__(self, order_key, target_material, df, target_name="", parent=None):
        self.__class__.calls.append((order_key, target_material, target_name, parent, df))

    def exec(self):
        return 0


@pytest.fixture
def full_order(monkeypatch):
    import gui_pyside6.dialogs.full_order_dialog as fo
    _FullOrderRecorder.calls = []
    monkeypatch.setattr(fo, "FullOrderDialog", _FullOrderRecorder)
    return _FullOrderRecorder.calls


# ---------------------------------------------------------------------------
# 记录还原
# ---------------------------------------------------------------------------

def test_record_keeps_the_full_four_segment_id():
    from gui_pyside6.main_window import MainWindow
    rec = MainWindow._audit_change_record({"data_id": CHANGED, "material_name": "面粉A"})
    assert rec == {"data_id": CHANGED, "工厂": "食品厂", "流程订单": "300557699",
                   "物料编码": "10000042", "物料名称": "面粉A"}


def test_record_handles_three_segment_ids_and_missing_fields():
    from gui_pyside6.main_window import MainWindow
    rec = MainWindow._audit_change_record({"data_id": "2026-12-01|300557699|10000042"})
    assert rec["流程订单"] == "300557699" and rec["物料编码"] == "10000042"
    assert "工厂" not in rec and "物料名称" not in rec
    assert MainWindow._audit_change_record({}) == {"data_id": ""}
    assert MainWindow._audit_change_record(None) == {"data_id": ""}


# ---------------------------------------------------------------------------
# 跳转主表
# ---------------------------------------------------------------------------

def test_jump_shows_and_selects_the_changed_row(win):
    df = _df()
    _load(win, df)
    assert win._jump_audit_change_to_main(_change(df)) is True

    cf = win.proxy_model.getCustomFilters()
    assert cf.get("_process_order") == "300557699"
    assert cf.get("_material_code") == "10000042"
    assert win.proxy_model.rowCount() == 1, "联动应收敛到「该订单的该物料」"
    assert win.main_table.link_banner.isVisible()
    assert "变动提醒" in win.main_table.link_banner_label.text()
    assert _current_data_id(win) == CHANGED, "跳过去之后这一行应当被选中"


def test_jump_beats_the_read_status_filter_and_clear_restores_it(win):
    df = _df()
    _load(win, df)
    win.proxy_model.setCustomFilters({"_read_status": "已读"})       # 只看已读 → 变动行被挡住
    assert not win._main_row_visible_for_data_id(CHANGED)

    assert win._jump_audit_change_to_main(_change(df)) is True
    assert win._main_row_visible_for_data_id(CHANGED), "未读筛选挡住了变动行，本次联动应放开它"
    assert win.proxy_model.getCustomFilters().get("_read_status") is None
    assert _current_data_id(win) == CHANGED

    win._clear_link_drilldown()
    assert win.proxy_model.getCustomFilters().get("_read_status") == "已读", "清除联动后原条件要回来"


def test_jump_beats_other_hiding_filters(win):
    df = _df()
    _load(win, df)
    win.proxy_model.setCustomFilters({"物料名称": "瓶盖"})           # 别的条件把这一行挡住
    assert not win._main_row_visible_for_data_id(CHANGED)

    assert win._jump_audit_change_to_main(_change(df)) is True
    assert win._main_row_visible_for_data_id(CHANGED)
    assert _current_data_id(win) == CHANGED

    win._clear_link_drilldown()
    assert win.proxy_model.getCustomFilters() == {"物料名称": "瓶盖"}


def test_jump_fails_visibly_and_leaves_the_filters_alone(win, monkeypatch):
    df = _df()
    _load(win, df)
    import gui_pyside6.utils.locate as locate_mod
    toasts = []
    monkeypatch.setattr(locate_mod, "toast", lambda msg, *a, **k: toasts.append(msg))

    assert win._jump_audit_change_to_main({"data_id": "食品厂|2026-12-01|999|1"}) is False
    assert toasts and "未在主表中找到" in toasts[0]
    assert win.proxy_model.getCustomFilters().get("_process_order") is None, "没定位到就不该动主表筛选"


# ---------------------------------------------------------------------------
# 显示完整订单
# ---------------------------------------------------------------------------

def test_full_order_takes_the_whole_factory_slice(win, full_order):
    df = _df()
    _load(win, df)
    assert win._show_full_order_for_audit_change(_change(df)) is True
    assert len(full_order) == 1
    order, mat, name, parent, data = full_order[0]
    assert order == "300557699" and mat == "10000042" and name == "面粉A" and parent is win
    assert len(data) == 4, "给的是该工厂的整片数据，不是只有弹窗里那几行"
    assert set(data["流程订单"]) == {"300557699", "300557700"}
    assert "饮料厂" not in set(data["工厂"]), "别的工厂的行不混进来"


def test_full_order_without_order_number_is_reported(win, full_order):
    df = _df()
    _load(win, df)
    assert win._show_full_order_for_audit_change({"data_id": "x|y"}) is False
    assert full_order == []


# ---------------------------------------------------------------------------
# 真实弹窗：双击 / 按钮 / 右键菜单
# ---------------------------------------------------------------------------

def _patch_dialog_exec(monkeypatch, inside):
    """把 QDialog.exec 换成「转去执行 inside(dialog)」，这样能驱动真实弹窗而不卡住。"""
    from PySide6.QtWidgets import QDialog
    seen = {}

    def _fake_exec(self):
        seen["dialog"] = self
        inside(self, seen)
        return 0

    monkeypatch.setattr(QDialog, "exec", _fake_exec)
    return seen


def _table(dialog):
    from PySide6.QtWidgets import QTableWidget
    return dialog.findChild(QTableWidget)


def test_dialog_double_click_jumps_to_the_row_and_closes(win, monkeypatch):
    from PySide6.QtWidgets import QDialog
    df = _df()
    _load(win, df)

    def _inside(dialog, seen):
        table = _table(dialog)
        seen["rows"] = table.rowCount()
        table.doubleClicked.emit(table.model().index(0, 0))
        seen["result"] = dialog.result()

    seen = _patch_dialog_exec(monkeypatch, _inside)
    win._show_audit_changes_dialog()
    assert seen["rows"] == 1, "弹窗里应只列出那一条变动"
    assert seen["result"] == QDialog.Accepted, "跳转成功后弹窗应当关闭"
    assert _current_data_id(win) == CHANGED
    assert win.proxy_model.getCustomFilters().get("_process_order") == "300557699"


def test_dialog_full_order_button_opens_the_order_and_keeps_the_dialog(win, monkeypatch, full_order):
    from PySide6.QtWidgets import QDialog, QPushButton
    df = _df()
    _load(win, df)

    def _inside(dialog, seen):
        buttons = [b for b in dialog.findChildren(QPushButton) if b.text() == "显示完整订单"]
        assert len(buttons) == 1, "弹窗里应有「显示完整订单」按钮"
        buttons[0].click()
        seen["result"] = dialog.result()

    seen = _patch_dialog_exec(monkeypatch, _inside)
    win._show_audit_changes_dialog()
    assert len(full_order) == 1 and full_order[0][0] == "300557699"
    assert seen["result"] != QDialog.Accepted, "看完完整订单变动提醒弹窗不关，接着处理下一条"
    assert win.proxy_model.getCustomFilters().get("_process_order") is None, "不动主表筛选"


def test_dialog_context_menu_offers_both_actions(win, monkeypatch, full_order):
    from PySide6.QtWidgets import QMenu
    from PySide6.QtCore import QPoint
    df = _df()
    _load(win, df)
    menu_seen = {}

    def _fake_menu_exec(self, *a, **k):
        menu_seen["actions"] = [act.text() for act in self.actions()]
        return next(act for act in self.actions() if act.text() == "显示完整订单")

    monkeypatch.setattr(QMenu, "exec_", _fake_menu_exec)

    def _inside(dialog, seen):
        _table(dialog).customContextMenuRequested.emit(QPoint(1, 1))

    _patch_dialog_exec(monkeypatch, _inside)
    win._show_audit_changes_dialog()
    assert "显示完整订单" in menu_seen["actions"]
    assert "定位到主表对应行" in menu_seen["actions"]
    assert "复制单元格" in menu_seen["actions"] and "标记为已读（选中行）" in menu_seen["actions"]
    assert len(full_order) == 1 and full_order[0][0] == "300557699"
