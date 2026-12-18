# -*- coding: utf-8 -*-
"""v44.59：审核操作记录 / 审核进度（audit_activity）回归。"""
import pytest

from core import read_status as rs
from core import quarantine_manager as qm
from core import audit_activity as aa


@pytest.fixture
def act_env(tmp_path, monkeypatch):
    dbpath = str(tmp_path / "audit.db")
    monkeypatch.setattr(rs, "_CONN", None, raising=False)
    monkeypatch.setattr(rs, "DB_PATH", dbpath)
    monkeypatch.setattr(qm, "DB_PATH", dbpath)
    rs.init_db()
    return dbpath


def test_activity_and_progress(act_env):
    rs.save_read_status("D1", 1, "fp1", read_source="manual")
    rs.save_read_status("D2", 0, "fp2")
    qm.add_quarantine("D3", "手动:财务要求隔离")
    qm.remove_quarantine("D3")
    rs.record_deviation_change("D1", "备注原因", "旧", "新", reason="补备注")

    prog = aa.progress_summary()
    assert prog["read"] == 1 and prog["unread"] == 1
    assert prog["restored"] == 1 and prog["quarantine"] == 0
    assert prog["changes"] >= 1

    acts = aa.recent_activity(limit=100)
    kinds = [a["kind"] for a in acts]
    assert "read" in kinds and "unread" in kinds
    assert "quarantine" in kinds and "restore" in kinds and "change" in kinds
    times = [a["time"] for a in acts]
    assert times == sorted(times, reverse=True)


def test_activity_kind_filter(act_env):
    rs.save_read_status("D1", 1, "fp")
    acts = aa.recent_activity(kind="read")
    assert acts and all(a["kind"] == "read" for a in acts)


def test_activity_empty_db(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "DB_PATH", str(tmp_path / "missing" / "audit.db"))
    assert aa.recent_activity() == []
    assert aa.progress_summary()["read"] == 0


def test_activity_dialog_builds(qapp, act_env):
    rs.save_read_status("D1", 1, "fp")
    from gui_pyside6.dialogs.audit_activity_dialog import AuditActivityDialog
    dlg = AuditActivityDialog()
    assert "已读 1" in dlg.summary.text()
    assert dlg.table.rowCount() >= 1
    dlg.deleteLater()
