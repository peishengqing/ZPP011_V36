# -*- coding: utf-8 -*-
"""v44.38 回归：启动后第一次分析不再把审核基线刷成当前值（变动提醒「无旧值」）。

报障（裴哥 2026-12-12）：变动提醒 39 行的「旧值」列全是「（无旧值）」，净偏差数量
「前 / 后」两列还一模一样。

根因是两段代码合起来造成的：
① init_db 每次启动都把「空备注」的基线统一改成 NULL（2026-07-30 的旧逻辑）；
② restore_read_status 里「老记录没基线就静默建基线」把「备注基线为 NULL」也算成
   没基线，于是用**当前值**把整条基线重写了一遍。

于是每次启动后的第一次分析：变动在内存里检测到了（历史表记着真实旧值），库里的
基线却同时被刷成新值；变动提醒显示时重新读库比对，已经比不出差异，旧值取不出来。
更糟的是这些没确认的变动再分析一次 / 重启一次就直接消失。

这里不打桩：走真实的临时库，按「上次审核 → 程序重启 → 新数据进来」的真实顺序走。
"""
import os
import sqlite3

import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

import core.read_status as rsc  # noqa: E402

DID = "云南达利-食品厂|2026-12-08|100391927|20001719"


@pytest.fixture()
def tmp_db(monkeypatch, tmp_path):
    """把 core.read_status 的库指到临时文件，绝不碰真实 ~/.zpp011_audit。"""
    db = str(tmp_path / "audit.db")
    monkeypatch.setattr(rsc, "DB_PATH", db)
    monkeypatch.setattr(rsc, "_CONN", None)
    monkeypatch.setattr(rsc, "_DDL_DONE", False)
    yield db
    rsc.close_db()


def _restart_app(monkeypatch):
    """模拟程序重启：连接重建，init_db 重跑（空备注基线被改成 NULL 就发生在这一步）。"""
    rsc.close_db()
    monkeypatch.setattr(rsc, "_CONN", None)
    monkeypatch.setattr(rsc, "_DDL_DONE", False)
    rsc._get_conn()


def _baseline(db, did=DID):
    """库里这一行的 (is_read, 数量, 备注, 产量, 净偏差) 基线。"""
    con = sqlite3.connect(db)
    try:
        return con.execute(
            "SELECT is_read, snapshot_qty, snapshot_note, snapshot_yield, snapshot_net_qty "
            "FROM read_status WHERE data_id = ?", (did,)).fetchone()
    finally:
        con.close()


def _row(qty, net, yld=84.0, note=""):
    return pd.DataFrame({
        "data_id": [DID], "实际数量": [qty], "备注原因": [note], "产量": [yld],
        "净偏差数量": [net], "车间": ["3车间"], "物料名称": ["袋膜150"], "是否替代料": ["否"],
    })


def _svc():
    from gui_pyside6.services.read_status_service import ReadStatusService
    return ReadStatusService()


def _audited(db, qty=84.0, net=0.0, yld=84.0, note=""):
    """上次审核：这一行被标了已读，基线 = 当时的值（没写备注）。"""
    rsc._get_conn()
    rsc.mark_read_batch([DID], {DID: (qty, note, yld, net)}, read_source="auto")


def test_first_analysis_after_launch_keeps_the_real_baseline(tmp_db, monkeypatch):
    """报障现场：上次审核时实际 400 / 净偏差 0；重启后新数据是 401 / 1。"""
    _audited(tmp_db, qty=400.0, net=0.0, yld=84.0)
    _restart_app(monkeypatch)
    assert _baseline(tmp_db)[2] is None, "前提：启动时空备注基线已被改成 NULL"

    svc = _svc()
    out = svc.restore_read_status(_row(401.0, 1.0))
    assert out.loc[0, "_post_audit_changed"] == 1 and out.loc[0, "_read"] == 0

    # 库里的基线必须还是审核时的旧值——这是「未确认」的唯一凭据
    assert _baseline(tmp_db) == (1, 400.0, "", 84.0, 0.0)

    # 变动提醒拿得到真实的旧值
    change = svc.get_audit_changes(out)[0]
    assert (change["field"], change["old_value"], change["new_value"]) == ("实际数量", 400.0, 401.0)
    assert (change["net_old"], change["net_new"]) == (0.0, 1.0)

    # 没确认的变动，再分析一次 / 重启后再分析，都还在
    assert svc.restore_read_status(_row(401.0, 1.0)).loc[0, "_post_audit_changed"] == 1
    _restart_app(monkeypatch)
    out3 = _svc().restore_read_status(_row(401.0, 1.0))
    assert out3.loc[0, "_post_audit_changed"] == 1 and out3.loc[0, "_read"] == 0
    assert _svc().get_audit_changes(out3)[0]["old_value"] == 400.0


def test_never_built_baseline_is_still_initialized_silently(tmp_db):
    """真正的「老记录没基线」（有已读状态、从没存过基线）：照旧用当前值静默建基线，不报警。"""
    rsc._get_conn()
    rsc.save_read_status(DID, 1, "")
    assert _baseline(tmp_db) == (1, None, "", None, None)

    out = _svc().restore_read_status(_row(401.0, 1.0, note="盘盈"))
    assert out.loc[0, "_post_audit_changed"] == 0
    assert out.loc[0, "_read"] == 1
    assert _baseline(tmp_db) == (1, 401.0, "盘盈", 84.0, 1.0)


def test_missing_yield_component_is_filled_without_touching_the_rest(tmp_db):
    """基线只缺产量一项：只补产量，数量 / 净偏差基线原样保留，变动照样检测得到。"""
    _audited(tmp_db, qty=84.0, net=0.0, yld=None)
    assert _baseline(tmp_db) == (1, 84.0, "", None, 0.0)

    out = _svc().restore_read_status(_row(85.0, 1.0, yld=90.0))
    assert _baseline(tmp_db) == (1, 84.0, "", 90.0, 0.0)
    assert out.loc[0, "_post_audit_changed"] == 1
    change = _svc().get_audit_changes(out)[0]
    assert (change["old_value"], change["net_old"]) == (84.0, 0.0)


def test_adding_a_note_is_detected_when_the_baseline_note_was_empty(tmp_db, monkeypatch):
    """基线备注为空（NULL）时用户新写了备注：要报成「备注原因」变动，旧值是空，
    不能因为「补基线」把这条备注变动吞掉。"""
    _audited(tmp_db, qty=85.0, net=1.0)
    _restart_app(monkeypatch)

    svc = _svc()
    out = svc.restore_read_status(_row(85.0, 1.0, note="计量误差"))
    assert out.loc[0, "_post_audit_changed"] == 1 and out.loc[0, "_read"] == 0
    note_changes = [c for c in svc.last_audit_changes if c["field"] == "备注原因"]
    assert [(c["old_value"], c["new_value"]) for c in note_changes] == [("", "计量误差")]
    # 库里的备注基线仍是「空」，没被当前备注顶掉
    assert _baseline(tmp_db)[1:4] == (85.0, "", 84.0)


def test_old_value_falls_back_to_history_when_baseline_was_already_wiped(tmp_db):
    """报障现场（修复前已被刷掉的存量行）：库里基线已经是新值，比不出差异，
    旧值从变动历史表只读取回，不再显示「（无旧值）」。"""
    _audited(tmp_db, qty=401.0, net=1.0, yld=84.0)   # 基线已经被刷成当前值
    rsc.record_deviation_change(DID, "实际数量", 400.0, 401.0, "审核后数据被修改")
    rsc.record_deviation_change(DID, "净偏差数量", 0.0, 1.0, "审核后数据被修改")

    # 报障现场：分析时这一行已经被标成「有变动、未读」（库里的基线却已是新值）
    svc = _svc()
    df = _row(401.0, 1.0).assign(_post_audit_changed=1, _read=0)
    changes = svc.get_audit_changes(df)
    assert len(changes) == 1
    assert changes[0]["field"] == "实际数量"
    assert changes[0]["old_value"] == 400.0
    assert (changes[0]["net_old"], changes[0]["net_new"]) == (0.0, 1.0)


def test_history_fallback_does_not_touch_the_baseline(tmp_db):
    """回落只读：查完历史后库里的基线一个字节都不变。"""
    _audited(tmp_db, qty=401.0, net=1.0)
    rsc.record_deviation_change(DID, "实际数量", 400.0, 401.0, "审核后数据被修改")
    before = _baseline(tmp_db)
    _svc().get_audit_changes(_row(401.0, 1.0).assign(_post_audit_changed=1, _read=0))
    assert _baseline(tmp_db) == before
