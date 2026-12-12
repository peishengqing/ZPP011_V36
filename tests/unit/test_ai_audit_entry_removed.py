# -*- coding: utf-8 -*-
"""v44.40 回归：AI 审核入口已下线，历史审核数据照常显示。

裴哥 2026-12-12「直接把ai审核给他取消了」。
要点：
1. 「审核」菜单里没有「AI 审核」动作，左栏没有「AI审核结果」导航——入口不再误导人；
2. audit_controller.run_ai_audit / AIAuditWorker / _open_ai_audit_result_dialog
   方法与证据三表全部保留，历史 6494 行审核结果与 3 万条归因照常显示，一行数据不动；
3. 「AI建议」列不再被强制清空也不重要——它本来就一直被清空（v44.38 起历史回落只读，
   此处只确认入口与数据恢复路径互不影响）。
"""
import os

import pandas as pd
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
            texts += [a.text() for a in menu.actions()]
    return texts


def test_audit_menu_has_no_ai_entry(win):
    """「审核」菜单不许再有「AI 审核」。"""
    assert not any("AI 审核" == t.strip() for t in _all_menu_texts(win)), \
        "AI 审核入口应已下线（v44.40）"


def test_left_nav_has_no_ai_entry(win):
    """左栏不许再有「AI审核结果」导航行。"""
    from PySide6.QtWidgets import QPushButton
    labels = [b.text() for b in win.left_panel_component.left_panel.findChildren(QPushButton)
              if b.objectName() == "navItem"]
    assert "AI审核结果" not in labels, "左栏 AI审核结果 导航应已下线（v44.40）"


def test_ai_audit_machinery_is_preserved(win):
    """浅取消：方法与看板入口保留，历史数据仍能程序化打开，一行代码不删。"""
    assert hasattr(win.audit_controller, "run_ai_audit")
    assert hasattr(win, "_open_ai_audit_result_dialog")
    assert hasattr(win, "_show_audit_summary")      # 审核证据汇总（F1）
    assert hasattr(win, "_show_attribution_list")   # 归因建议清单（F2）


def test_main_table_still_restores_audit_result_column(win, monkeypatch):
    """历史审核结果仍由数据预处理恢复到主表（read_status → 审核结果列）。"""
    import core.read_status as rsc
    rsc.init_db()
    rsc.save_read_status("食品厂|2026-12-08|100390572|20000853", 1, "")
    try:
        import sqlite3
        con = sqlite3.connect(rsc.DB_PATH)
        con.execute("UPDATE read_status SET audit_result='合格' WHERE data_id=?",
                    ("食品厂|2026-12-08|100390572|20000853",))
        con.commit()
        con.close()
    except Exception:
        pass

    from gui_pyside6.services.data_service import DataService
    svc = DataService()
    df = pd.DataFrame({
        "工厂": ["食品厂"], "订单日期": ["2026-12-08"], "流程订单": ["100390572"],
        "物料编码": ["20000853"], "物料名称": ["白糖"], "实际数量": [100.0],
        "定额": [98.0], "偏差数量": [2.0], "偏差率(%)": [2.04],
    })
    out = svc.preprocess_audit_data(df)
    assert "审核结果" in out.columns
    assert str(out.at[0, "审核结果"]) == "合格"
