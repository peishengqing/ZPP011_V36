# -*- coding: utf-8 -*-
"""v44.59 接线回归：月度总览 / 归档增量自动回填 / 审核操作记录 / 行级快捷键 /
物料画像联动 / Word 报告导出。"""
import os
import sqlite3

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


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


def test_v4459_menu_entries_and_methods(win):
    texts = _all_menu_texts(win)
    assert "跨月偏差总览" in texts
    assert "审核操作记录" in texts
    assert "导出 Word 报告（.docx）…" in texts
    for name in ("_show_monthly_overview", "_show_audit_activity",
                 "_export_word_report", "_keyboard_move_row",
                 "_keyboard_toggle_read", "_keyboard_toggle_quarantine"):
        assert callable(getattr(win, name, None)), "缺少方法 %s" % name


def test_v4459_keyboard_shortcuts_registered(win):
    from PySide6.QtGui import QShortcut
    keys = {sc.key().toString() for sc in win.findChildren(QShortcut)}
    for k in ("Alt+J", "Alt+K", "Alt+R", "Alt+Q"):
        assert k in keys, "缺少行级快捷键 %s（现有 %s）" % (k, sorted(keys))


def test_monthly_overview_dialog_with_data(qapp, tmp_path, monkeypatch):
    from core import monthly_archive_store as store

    dbpath = str(tmp_path / "monthly_archive.db")
    monkeypatch.setattr(store, "DB_PATH", dbpath)
    monkeypatch.setattr(store, "_CONN", None, raising=False)
    monkeypatch.setattr(store, "_DDL_DONE", False, raising=False)
    store.save_archive([
        {"factory": "1101", "material_code": "20000001", "material_name": "白糖",
         "biz_month": "2026-09", "period_dev": 10, "peak_dev": 10,
         "corrected": 0, "file_count": 1, "last_file": "a.xlsx"},
        {"factory": "1101", "material_code": "20000001", "material_name": "白糖",
         "biz_month": "2026-10", "period_dev": 20, "peak_dev": 20,
         "corrected": 0, "file_count": 1, "last_file": "b.xlsx"},
    ])
    from gui_pyside6.dialogs.monthly_overview_dialog import MonthlyOverviewDialog
    dlg = MonthlyOverviewDialog()
    assert dlg.month_combo.count() == 2
    assert dlg.table.rowCount() == 1
    assert "2026-10" in dlg.summary_label.text()
    assert "扩大 1" in dlg.summary_label.text()
    dlg.deleteLater()


def test_material_profile_link_buttons(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QWidget
    from core import read_status as rs
    from gui_pyside6.dialogs import material_profile_dialog as mpd

    dbpath = str(tmp_path / "audit.db")
    monkeypatch.setattr(rs, "DB_PATH", dbpath)
    monkeypatch.setattr(rs, "_CONN", None, raising=False)
    monkeypatch.setattr(rs, "_DDL_DONE", False, raising=False)
    rs.init_db()
    con = sqlite3.connect(dbpath)
    con.execute(
        "CREATE TABLE IF NOT EXISTS quarantine_records ("
        "uid TEXT PRIMARY KEY, reason TEXT DEFAULT '', quarantined_at TIMESTAMP, "
        "restored_at TIMESTAMP NULL, reason_basis TEXT DEFAULT '')")
    con.commit()
    con.close()
    did = "1101|2026-10-15|PO1|20005693"
    rs.record_deviation_change(did, "备注原因", "", "补备注", "补备注")
    monkeypatch.setattr(mpd, "_DB_PATH", dbpath)

    class _VM:
        df = None

    class _MW(QWidget):
        view_model = _VM()

    mw = _MW()
    dlg = mpd.MaterialProfileDialog("20005693", parent=mw, name="白糖")
    assert hasattr(dlg, "_btn_timeline")
    assert dlg._latest_data_id == did
    assert dlg._btn_timeline.isEnabled()
    dlg.deleteLater()
    mw.deleteLater()


def test_auto_backfill_helper_skips_without_dir(tmp_path, monkeypatch):
    from gui_pyside6.utils import monthly_auto_backfill as mab

    class _MW:
        def log(self, *a, **k):
            pass

    monkeypatch.setattr("config.paths.get_data_dir",
                        lambda: str(tmp_path / "does_not_exist"))
    assert mab.kick_auto_backfill(_MW()) is None


def test_auto_backfill_requires_source_under_data_dir(tmp_path, monkeypatch):
    """分析的文件不在数据目录下（测试临时文件 / 别处打开的文件）→ 不回填。"""
    from gui_pyside6.utils import monthly_auto_backfill as mab

    class _MW:
        def log(self, *a, **k):
            pass

    monkeypatch.setattr("config.paths.get_data_dir", lambda: str(tmp_path))
    other = tmp_path.parent / "elsewhere_zzp011" / "x.xlsx"
    assert mab.kick_auto_backfill(_MW(), source_file=str(other)) is None
