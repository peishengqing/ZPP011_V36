# -*- coding: utf-8 -*-
"""v44.58 F3 反馈闭环回归：audit_feedback 表 + 时间线 feedback 事件 + 采纳率。

F3 此前只在 3 处留了占位（反馈表未建、时间线 feedback_available=False、
汇总弹窗写「F3 未上线」）。本测试钉住闭环的关键契约：
  - write_feedback / get_feedback / get_latest_feedback / feedback_stats；
  - build_timeline 追加 kind='feedback' 事件并翻 feedback_available=True；
  - 证据卡采纳按钮真的落 audit_feedback；汇总弹窗显示采纳率；时间线底部显计数。
"""
import pytest

from core import read_status as rs
from core import audit_evidence as ae
from core import deviation_timeline as dt

DID = "1101|2026-10-15|0000123456|20005693"


@pytest.fixture
def fb_env(tmp_path, monkeypatch):
    dbpath = str(tmp_path / "audit.db")
    monkeypatch.setattr(rs, "_CONN", None, raising=False)
    monkeypatch.setattr(rs, "DB_PATH", dbpath)
    monkeypatch.setattr(ae, "DB_PATH", dbpath)
    rs.init_db()
    ae.ensure_audit_tables()
    return dbpath


def test_feedback_roundtrip_and_stats(fb_env):
    i1 = ae.write_feedback(DID, ae.DECISION_ACCEPT, audit_id="a1")
    i2 = ae.write_feedback(DID, ae.DECISION_REJECT, reason="原因不对", audit_id="a2")
    assert i2 > i1
    rows = ae.get_feedback(DID)
    assert [r["decision"] for r in rows] == ["accept", "reject"]
    assert rows[1]["reason"] == "原因不对"
    assert rows[1]["audit_id"] == "a2"
    latest = ae.get_latest_feedback(DID)
    assert latest["decision"] == "reject"
    st = ae.feedback_stats()
    assert (st["total"], st["accept"], st["reject"]) == (2, 1, 1)
    assert st["accept_rate"] == 50.0
    assert st["reason_dist"] == {"原因不对": 1}


def test_feedback_rejects_bad_decision(fb_env):
    with pytest.raises(ValueError):
        ae.write_feedback(DID, "maybe")


def test_feedback_stats_empty(fb_env):
    st = ae.feedback_stats()
    assert st["total"] == 0 and st["accept_rate"] is None and st["reason_dist"] == {}


def test_timeline_includes_feedback_event(fb_env):
    aid = ae.write_audit(DID, verdict="需关注", confidence="中", needs_human=True,
                         suggestion="补充备注", evidence_list=[])
    ae.write_feedback(DID, ae.DECISION_REJECT, reason="不认可", audit_id=aid)
    tl = dt.build_timeline(DID)
    assert tl["feedback_available"] is True
    fb = [e for e in tl["events"] if e["kind"] == "feedback"]
    assert len(fb) == 1
    assert fb[0]["title"] == "人工驳回"
    assert "不认可" in fb[0]["detail"]
    assert fb[0]["decision"] == "reject"


def test_evidence_card_dialog_accept_writes_feedback(fb_env, qapp):
    """证据卡「采纳此建议」按钮直接落 audit_feedback，界面状态同步刷新。"""
    from gui_pyside6.dialogs.evidence_card_dialog import EvidenceCardDialog
    ae.write_audit(DID, verdict="需关注", confidence="中", needs_human=False,
                   suggestion="补充备注", evidence_list=[])
    dlg = EvidenceCardDialog(DID)
    assert dlg._btn_accept.isEnabled()
    assert "暂无" in dlg._fb_label.text()
    dlg._submit_feedback(ae.DECISION_ACCEPT)
    assert ae.get_latest_feedback(DID)["decision"] == "accept"
    assert "采纳" in dlg._fb_label.text()
    dlg.deleteLater()


def test_timeline_dialog_footer_shows_counts(fb_env, qapp):
    from gui_pyside6.dialogs.deviation_timeline_dialog import DeviationTimelineDialog
    ae.write_audit(DID, verdict="需关注", confidence="中", needs_human=False,
                   suggestion="", evidence_list=[])
    ae.write_feedback(DID, ae.DECISION_ACCEPT)
    dlg = DeviationTimelineDialog(DID)
    assert "已采纳 1" in dlg._foot.text()
    dlg.deleteLater()


def test_audit_summary_shows_feedback_stats(fb_env, qapp):
    from gui_pyside6.dialogs.audit_summary_dialog import AuditSummaryDialog
    ae.write_audit(DID, verdict="需关注", confidence="中", needs_human=False,
                   suggestion="", evidence_list=[])
    ae.write_feedback(DID, ae.DECISION_ACCEPT)
    dlg = AuditSummaryDialog()
    text = dlg._body.toPlainText()
    assert "反馈总数：1" in text
    assert "人工采纳率：100.0%" in text
    dlg.deleteLater()
