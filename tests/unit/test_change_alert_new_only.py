# -*- coding: utf-8 -*-
"""v44.30 回归：变动提醒只报「新变动」，重复差异不再反复弹/反复留痕。

背景（取证 2026-12-11）：翻未读不落库、库里基线停在旧值，每次分析都会把
同一批差异重新算出来；旧去重实现又因 _chunked_load 按 data_id 折叠而失效，
deviation_history 50,555 条里 54% 是同一差异被反复写入的重复记录。

修复后口径：
- 同 (data_id, field) 上一条历史 old/new 完全相同 → 「已提醒未处理」：
  行仍翻未读、仍在变动提醒看板（_post_audit_changed=1），但不重复写历史、
  不计入提醒计数（_post_audit_new=0，无 alert emit）；
- old 或 new 任一不同 → 新变动，照常留痕并计入提醒。
"""
import os
import sqlite3
import sys

import pandas as pd
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import core.read_status as rsc  # noqa: E402


@pytest.fixture()
def tmp_db(monkeypatch, tmp_path):
    """把 core.read_status 的库指到临时文件，绝不碰真实 ~/.zpp011_audit。"""
    db = str(tmp_path / "audit.db")
    monkeypatch.setattr(rsc, "DB_PATH", db)
    monkeypatch.setattr(rsc, "_CONN", None)
    monkeypatch.setattr(rsc, "_DDL_DONE", False)
    yield db


def _hist_rows(db):
    con = sqlite3.connect(db)
    try:
        return con.execute("SELECT COUNT(*) FROM deviation_history").fetchone()[0]
    finally:
        con.close()


# ═══════════ core 层：落库去重 ═══════════

def test_batch_dedup_identical_pair(tmp_db):
    """同一批 (old,new) 记两遍 → 第二遍全部去重，历史只留一份。"""
    recs = [("d1", "实际数量", 100.0, 120.0), ("d1", "净偏差数量", 5.0, 8.0)]
    assert rsc.record_deviation_change_batch(recs) == [0, 1]
    assert rsc.record_deviation_change_batch(recs) == []
    assert _hist_rows(tmp_db) == 2


def test_batch_dedup_tracks_last_pair(tmp_db):
    """差异演进 100→120→130：每步都是新变动；原地重复 120→130 不再记。"""
    assert rsc.record_deviation_change_batch([("d1", "实际数量", 100.0, 120.0)]) == [0]
    assert rsc.record_deviation_change_batch([("d1", "实际数量", 120.0, 130.0)]) == [0]
    assert rsc.record_deviation_change_batch([("d1", "实际数量", 120.0, 130.0)]) == []
    assert _hist_rows(tmp_db) == 2


def test_dedup_key_includes_old_value(tmp_db):
    """old 不同、new 相同也是新变动（基线前进过：上一条是 a→b，本次 c→b）。"""
    assert rsc.record_deviation_change_batch([("d1", "实际数量", 100.0, 120.0)]) == [0]
    assert rsc.record_deviation_change_batch([("d1", "实际数量", 110.0, 120.0)]) == [0]
    assert _hist_rows(tmp_db) == 2


def test_single_record_dedup(tmp_db):
    """record_deviation_change 单条口径一致：True/False/True。"""
    assert rsc.record_deviation_change("d2", "产量", 5.0, 9.0) is True
    assert rsc.record_deviation_change("d2", "产量", 5.0, 9.0) is False
    assert rsc.record_deviation_change("d2", "产量", 6.0, 9.0) is True


def test_dedup_normalizes_none_and_nan(tmp_db):
    """None/NaN 统一归一为 ''，两侧形态不同值相同不误判为新。"""
    assert rsc.record_deviation_change("d3", "净偏差数量", None, 5.0) is True
    assert rsc.record_deviation_change("d3", "净偏差数量", None, 5.0) is False
    assert rsc.record_deviation_change("d3", "净偏差数量", float("nan"), 5.0) is False


def test_history_batch_returns_per_field(tmp_db):
    """回归旧 bug：历史查询必须按 (data_id, field) 各留最新一条，不得按 data_id 折叠。"""
    rsc.record_deviation_change("d1", "实际数量", 1.0, 2.0)
    rsc.record_deviation_change("d1", "净偏差数量", 3.0, 4.0)
    hist = rsc.get_deviation_history_batch(["d1"])
    assert ("d1", "实际数量") in hist and ("d1", "净偏差数量") in hist
    assert hist[("d1", "实际数量")] == ("1.0", "2.0")
    assert hist[("d1", "净偏差数量")] == ("3.0", "4.0")


# ═══════════ 服务层：第二次恢复同一数据不再计入提醒 ═══════════

def _mkdf(qty=250.0, net=20.0):
    """一行已读记录：基线(210, 计量误差, 0, 13.37)，当前值由参数给。"""
    return pd.DataFrame({
        "data_id": ["svc|2026-12-01|300001|MAT001"],
        "实际数量": [qty],
        "备注原因": ["计量误差"],
        "净偏差数量": [net],
    })


@pytest.fixture()
def svc(monkeypatch, tmp_db):
    """restore_read_status 走真实 core（临时库），只打桩读写状态的周边 IO。"""
    from gui_pyside6.services import read_status_service as rss

    def fake_load(data_ids):
        # (_hist_read, _hist_fp, _hist_snap, _hist_note, _hist_yield,
        #  _hist_source, _hist_net) —— 基线停在旧值（未重新标已读的常态）
        return {did: (1, "oldfp", 210.0, "计量误差", 0.0, "manual", 13.37)
                for did in data_ids}

    monkeypatch.setattr(rss, "load_read_status", fake_load)
    monkeypatch.setattr(rss, "save_snapshot_batch", lambda recs: None)
    monkeypatch.setattr(rss, "backfill_net_baseline", lambda recs: None)
    s = rss.ReadStatusService()
    emits = []
    s.log_signal.connect(lambda msg, level: emits.append((level, msg)))
    s.emits = emits
    return s


def test_first_restore_reports_new_change(svc):
    out = svc.restore_read_status(_mkdf())
    assert out.loc[0, "_read"] == 0
    assert out.loc[0, "_post_audit_changed"] == 1
    assert out.loc[0, "_post_audit_new"] == 1
    assert any(m == "变动提醒|1" and lv == "alert" for lv, m in svc.emits)
    assert any(c["field"] == "实际数量" for c in svc.last_audit_changes)
    assert _hist_rows(tmp_db_name(svc)) == 2  # 实际数量 + 净偏差数量 各一条


def tmp_db_name(svc):
    import core.read_status as rsc
    return rsc.DB_PATH


def test_second_restore_same_data_is_not_new(svc):
    """核心回归：行未重新标已读时再次导入同一数据 → 仍翻未读、仍在看板，
    但不再重复留痕、不再计入提醒（无 alert emit）。"""
    svc.restore_read_status(_mkdf())
    n_emits = len(svc.emits)
    n_hist = _hist_rows(tmp_db_name(svc))

    out2 = svc.restore_read_status(_mkdf())
    assert out2.loc[0, "_read"] == 0, "未处理前保持未读（待办语义不变）"
    assert out2.loc[0, "_post_audit_changed"] == 1, "仍在变动提醒看板"
    assert out2.loc[0, "_post_audit_new"] == 0, "但不再是新变动"
    assert _hist_rows(tmp_db_name(svc)) == n_hist, "不重复写历史"
    assert not any(m.startswith("变动提醒|") and lv == "alert"
                   for lv, m in svc.emits[n_emits:]), "不再重复弹提醒"
    assert svc.get_audit_changes(out2)[0]["is_new"] is False


def test_third_restore_with_further_change_is_new_again(svc):
    """数据继续变（净偏差 20→30）→ 相对上一条历史是新变动，重新计入提醒。"""
    svc.restore_read_status(_mkdf())
    out3 = svc.restore_read_status(_mkdf(net=30.0))
    assert out3.loc[0, "_post_audit_new"] == 1
    assert any(m == "变动提醒|1" and lv == "alert" for lv, m in svc.emits)
    assert _hist_rows(tmp_db_name(svc)) == 3
