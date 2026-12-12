# -*- coding: utf-8 -*-
"""v44.31 回归：主表两份数据不分叉，未读概览实时刷新。

报障（裴哥 2026-12-12）：未读概览没有实时更新。

根因（offscreen 探针实测复现）：主表存在两份数据——source_model（实际显示）
与 view_model.df。标记已读的两类管道各改各的：
  A. mark_rows_read_by_ids / _sync_main_read_status / audit_controller
     → 只改 source_model，不回写 view_model.df；
  B. alert_dialog / deviation_warning_dialog 的 _sync_main_df
     → 读 view_model.df、改完整表 setDataFrame 推回 source_model。
B 一推，A 刚打的标记被旧副本整体冲掉 → 未读概览数字回跳/不实时。

修复后口径：A 类写完两份同步落；B 类读唯一权威副本（_get_master_df，
source_model 优先）。本测试用真实 MainWindow 复现 A→B 序列并断言：
  1. A 的标记同时出现在两份数据里；
  2. B 推回后 A 的标记仍在（不复活旧值）；
  3. 未读概览弹窗计数就地刷新到正确值。
"""
import os

import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import core.read_status as rsc  # noqa: E402

pytest.importorskip("PySide6")


# ---------------------------------------------------------------------------
# AlertMonitor 线程防泄漏（与 test_main_window_smoke 同款：线程启动前压 interval）
# ---------------------------------------------------------------------------

@pytest.fixture
def _short_alert_interval():
    import core.alert_monitor as am

    orig_start = am.AlertMonitor.start

    def patched_start(self):
        try:
            self.interval = 0.05
        except Exception:
            pass
        return orig_start(self)

    am.AlertMonitor.start = patched_start
    try:
        yield
    finally:
        am.AlertMonitor.start = orig_start


@pytest.fixture
def tmp_db(monkeypatch, tmp_path):
    """core.read_status 指临时库，绝不碰真实 ~/.zpp011_audit/audit.db。"""
    db = str(tmp_path / "audit.db")
    monkeypatch.setattr(rsc, "DB_PATH", db)
    monkeypatch.setattr(rsc, "_CONN", None)
    monkeypatch.setattr(rsc, "_DDL_DONE", False)
    yield db


@pytest.fixture
def win(qapp, _short_alert_interval, tmp_db):
    from gui_pyside6.main_window import MainWindow

    mw = MainWindow()
    yield mw

    # ---- 收尾（smoke 同款）：停 close() 漏掉的定时器/线程，避免拖死测试套 ----
    for attr in ("_monitor_timer", "_countdown_timer"):
        obj = getattr(mw, attr, None)
        if obj is not None:
            try:
                obj.stop()
            except RuntimeError:
                pass
    try:
        mw.close()
    except Exception:
        pass
    mon = getattr(mw, "alert_monitor", None)
    if mon is not None:
        try:
            if mon.isRunning():
                mon.stop()
        except RuntimeError:
            pass
    mw.deleteLater()


def _build_df(n=40):
    """构造能命中变动提醒/偏差率预警/隔离区掩码的小主表（全行 _post_audit_changed=1）。"""
    return pd.DataFrame({
        'data_id': ['t|%04d|PO%d|M%03d' % (i, i % 4, i) for i in range(n)],
        '车间': ['一车间' if i % 2 else '二车间' for i in range(n)],
        '流程订单': ['PO%d' % (i % 4) for i in range(n)],
        '物料编码': ['M%03d' % i for i in range(n)],
        '物料名称': ['物料%03d' % i for i in range(n)],
        '数量-定额': [100.0] * n,
        '数量-实际': [150.0] * n,
        '金额-定额(含税)': [1000.0] * n,
        '偏差金额': [500.0] * n,
        '偏差率(%)': [50.0] * n,
        '净偏差数量': [30.0] * n,
        '_read': [0] * n,
        '_read_source': [''] * n,
        '_post_audit_changed': [1] * n,
        '_quarantined': [1 if i % 4 == 0 else 0 for i in range(n)],
    })


def _counts(win):
    items = win._count_unread_items() or []
    return {it['label']: it['count'] for it in items}


def test_mark_survives_board_push_and_popup_refreshes(win, monkeypatch):
    df = _build_df()
    win.view_model.df = df
    win.source_model.setDataFrame(df)
    win.show_unread_summary(force=True)
    assert win._unread_popup is not None, "force=True 应弹出未读概览"

    # 落库服务打桩（管道其余部分走真实代码）
    monkeypatch.setattr(
        win.data_service, 'mark_changes_as_read',
        lambda changes, df_: (len(changes), [c.get('data_id') for c in changes]))

    dids = df['data_id'].tolist()

    # ---- A：未读看板管道标 5 行 ----
    assert win.mark_rows_read_by_ids(dids[:5]) == 5
    # v44.31 断言1：两份数据同步落（修复前 view_model.df 是旧副本）
    for store in (win.view_model.df, win._get_master_df()):
        assert (store.loc[store['data_id'].isin(dids[:5]), '_read'] == 1).all(), \
            "A 管道标记必须同时落 view_model.df 与 source_model"

    # ---- B：看板式标记再标 5 行（复刻 alert_dialog._sync_main_df + _refresh_main_table_once）----
    df2 = win.view_model.df
    df2.loc[df2['data_id'].isin(dids[5:10]), '_read'] = 1
    win.source_model.setDataFrame(df2)

    # v44.31 核心回归：A 的标记没有被 B 推回的副本冲掉
    src = win._get_master_df()
    assert (src.loc[src['data_id'].isin(dids[:10]), '_read'] == 1).all(), \
        "看板式标记推回后，此前管道打的已读被冲掉（两份主表分叉未根治）"

    # ---- 未读概览就地刷新到正确值 ----
    # 变动提醒掩码按 v44.06 口径排除隔离区行：40 行里 10 行 _quarantined，
    # 已读 10 行（含隔离区行 0/4/8）后，剩隔离区未读 7 行被排除 → 40−10−7=23
    counts = _counts(win)
    assert counts['隔离区'] == 7, "隔离区未读 = 隔离且未读: %s" % counts
    assert counts['变动提醒'] == 23, "40−10 已读−7 隔离未读 = 23: %s" % counts
    assert counts['偏差率预警'] == 30, "偏差率预警不排除隔离区: %s" % counts
    lbl = win._unread_popup._count_labels['变动提醒']
    assert lbl.text().startswith('23'), "弹窗计数未就地刷新: %r" % lbl.text()


def test_sync_main_read_status_also_syncs_view_model(win, monkeypatch):
    """变动提醒弹窗的 _sync_main_read_status 也要两份同步落（同一根因的第二处）。"""
    df = _build_df()
    win.view_model.df = df
    win.source_model.setDataFrame(df)

    # _sync_main_read_status 是 _show_audit_changes_dialog 内的闭包，无法直接调；
    # 用其同一管道 data_service.mark_changes_as_read + 手动复刻其同步逻辑以外，
    # 直接验证 mark_rows_read_by_ids 之外的路径：走 audit_controller（AI 审核同款）。
    monkeypatch.setattr(
        win.data_service, 'mark_changes_as_read',
        lambda changes, df_: (len(changes), [c.get('data_id') for c in changes]))
    win.audit_controller.batch_mark_read(
        rows=[0, 1, 2], source_model=win.source_model, is_read=1,
        status_bar_callback=lambda *a, **k: None)

    for store in (win.view_model.df, win._get_master_df()):
        assert (store.loc[:2, '_read'] == 1).all(), \
            "audit_controller 标记必须两份同步落（view_model.df 不得残留旧副本）"

    # 看板式推回后不复活
    df2 = win.view_model.df
    df2.loc[3, '_read'] = 1
    win.source_model.setDataFrame(df2)
    src = win._get_master_df()
    assert (src.loc[:3, '_read'] == 1).all()
