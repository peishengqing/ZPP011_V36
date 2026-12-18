# -*- coding: utf-8 -*-
"""v44.58 接线回归：数据体检入口、月报关账/PDF/变更摘要入口、微信草稿格式入口。

这四项都是「核心/对话框早已写好、全仓零入口」：本文件钉住
  - 菜单栏有对应入口 + MainWindow 有打开方法；
  - 三个弹窗都能在 offscreen 下正常构造；
  - 微信草稿配置保存不再因 format_func 序列化失败；配置能驱动草稿输出。
"""
import json
import os

import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GOLDEN_XLSX = os.path.join(ROOT, "tests", "fixtures", "golden",
                           "_drink9_zpp011_wx.xlsx")


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    import core.read_status as rsc
    import gui_pyside6.main_window as mwmod
    from core.alert_monitor import AlertMonitor
    from core.config_manager import ConfigManager
    from domain.alt_material import alt_manager

    monkeypatch.setattr(rsc, "DB_PATH", str(tmp_path / "audit.db"))
    monkeypatch.setattr(rsc, "_CONN", None)
    monkeypatch.setattr(rsc, "_DDL_DONE", False)
    monkeypatch.setattr(mwmod, "ConfigManager",
                        lambda *a, **k: ConfigManager(config_path=tmp_path / "config.json"))
    monkeypatch.setattr(alt_manager, "_get_config_path", lambda: str(tmp_path / "alt_pairs.json"))
    monkeypatch.setattr(AlertMonitor, "start", lambda self: None)
    monkeypatch.setattr(mwmod.MainWindow, "_seed_monitor_baseline", lambda self: None)
    monkeypatch.setattr(mwmod.MainWindow, "_scan_monitor_dir", lambda self, *a, **k: None)
    # 真正在跑的是 FileMonitorController 的 2s QTimer —— 不掐它就会扫真实数据目录
    # (E:\ZPP011导出文件原数据) 并在 5s 后拉起 AnalysisWorker（leaked QThread → 全量崩溃）。
    from gui_pyside6.controllers.file_monitor_controller import FileMonitorController
    monkeypatch.setattr(FileMonitorController, "_toggle_folder_monitor",
                        lambda self, checked: None)
    monkeypatch.setattr(FileMonitorController, "_scan_monitor_dir", lambda self: None)

    w = mwmod.MainWindow()
    for attr in ("_monitor_timer", "_countdown_timer"):
        obj = getattr(w, attr, None)
        if obj is not None:
            obj.stop()
    yield w
    w.close()
    w.deleteLater()


def _all_menu_texts(win):
    texts = []
    for act in win.menuBar().actions():
        menu = act.menu()
        if menu is not None:
            for a in menu.actions():
                texts.append(a.text())
                sub = a.menu()
                if sub is not None:
                    texts.extend(x.text() for x in sub.actions())
    return texts


def test_v4458_menu_entries_exist(win):
    texts = _all_menu_texts(win)
    assert "导入前数据体检…" in texts
    assert "月报关账与变更摘要…" in texts
    assert "微信草稿格式…" in texts
    for name in ("_show_data_health", "_show_change_summary_dialog",
                 "_show_wechat_draft_config"):
        assert callable(getattr(win, name, None)), "缺少入口方法 %s" % name


def test_data_health_dialog_runs_on_golden(qapp):
    from gui_pyside6.dialogs.data_health_dialog import DataHealthDialog
    dlg = DataHealthDialog(file_path=GOLDEN_XLSX)
    assert dlg._report is not None
    assert dlg._report["rows"] > 0
    assert "体检分" in dlg.body.toPlainText()
    assert dlg.export_btn.isEnabled()
    dlg.deleteLater()


def test_change_summary_dialog_builds_offscreen(qapp):
    from gui_pyside6.dialogs.change_summary_dialog import ChangeSummaryDialog

    class _VM:
        df = pd.DataFrame()

    class _MW:
        view_model = _VM()

    dlg = ChangeSummaryDialog(main_window=_MW())
    assert dlg.month_combo.count() >= 1      # 首项「（全部 / 不按月）」
    assert "当前主表无数据" in dlg.info.toPlainText()
    for b in (dlg.refresh_btn, dlg.pdf_btn, dlg.close_month_btn):
        assert b is not None
    dlg.deleteLater()


def test_wechat_config_save_is_json_safe(tmp_path, monkeypatch):
    """DEFAULT_CONFIG 里带 format_func（lambda）—— 旧保存必 TypeError，现必须成功。"""
    from gui_pyside6.utils import wechat_draft_config as wc
    monkeypatch.setattr(wc, "CONFIG_FILE", str(tmp_path / "wechat_draft_config.json"))
    assert wc._save_wechat_draft_config(wc.DEFAULT_CONFIG) is True
    with open(wc.CONFIG_FILE, encoding="utf-8") as f:
        data = json.load(f)
    assert [x["key"] for x in data["fields"]][:2] == ["date", "order"]
    assert all("format_func" not in x for x in data["fields"])
    loaded = wc.load_wechat_draft_config()
    assert wc.is_default_fields(loaded) is True


def test_wechat_dialog_loads_fields_on_open(qapp, tmp_path, monkeypatch):
    """v44.58 修：原先行 _init_ui() 再 load 配置，字段列表永远是空的。"""
    from gui_pyside6.utils import wechat_draft_config as wc
    monkeypatch.setattr(wc, "CONFIG_FILE", str(tmp_path / "wechat_draft_config.json"))
    from gui_pyside6.dialogs.wechat_draft_config_dialog import WechatDraftConfigDialog
    dlg = WechatDraftConfigDialog()
    assert dlg.field_list.count() == len(wc.DEFAULT_FIELDS)
    dlg.deleteLater()


def test_wechat_draft_uses_custom_fields(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from gui_pyside6.utils import wechat_draft_config as wc
    monkeypatch.setattr(wc, "CONFIG_FILE", str(tmp_path / "wechat_draft_config.json"))
    wc._save_wechat_draft_config({
        "header": "偏差沟通",
        "fields": [
            {"key": "code", "label": "料号", "aliases": ["物料编码"], "show_empty": True},
            {"key": "name", "label": "品名", "aliases": ["物料名称"], "show_empty": True},
            {"key": "dev_qty", "label": "偏差", "aliases": ["偏差数量"], "show_empty": True},
        ],
    })

    class _SM:
        def __init__(self, df):
            self._df = df

        def getDataFrame(self):
            return self._df

    class _Bar:
        def showMessage(self, *a, **k):
            pass

    class _Stub:
        pass

    df = pd.DataFrame([{
        "订单日期": "2026-11-12", "流程订单": "A1",
        "物料编码": "30001234", "物料名称": "面粉",
        "偏差数量": "-0.3", "车间": "一车间",
    }])
    stub = _Stub()
    stub.source_model = _SM(df)
    stub.statusBar = lambda: _Bar()
    from gui_pyside6.controllers.interaction_controller import InteractionController
    ctrl = InteractionController(stub)
    QApplication.clipboard().setText("")
    ctrl._copy_wechat_draft([0])
    text = QApplication.clipboard().text()
    assert "料号：30001234" in text
    assert "品名：面粉" in text
    assert "偏差：-0.3" in text
    assert "订单号" not in text        # 未选字段不应出现
