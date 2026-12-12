# -*- coding: utf-8 -*-
"""v44.33 回归：按工厂缓存与主表不分叉——切工厂不再把数据打回分析时的旧快照。

报障（裴哥 2026-12-12）：添加为替代料后不会重算。
取证：12:31:58 配对落盘且主表已算出净偏差（212.46 / 是）；12:33:38 切了一次工厂
（config/ui_state.json 被改写）；随后两行被打回添加前的 -1043.21 / 1255.67 / 否。

根因：analysis_controller.factory_data 是「分析完成那一刻」按工厂切好的快照，
替代料重算只改主表当前这一片、不回写缓存；切工厂时 data_controller._on_factory_changed
又从缓存回填主表 → 刚算好的结果被旧快照覆盖。同一根因还连带两处：
  · 看着单厂视图加配对，其他厂订单里的同一组料根本没重算；
  · 分析收尾的快照切在自动已读之前，之后落在主表上的已读标记切一次工厂即丢失。

修复口径：主表这一份数据永远是它所显示范围的最新状态——切工厂前先写回缓存；
替代料重算一律按全量算，算完按工厂重新切分缓存。切工厂本身仍不做任何规则重算
（v44.05 口径不变，见 test_factory_switch_no_rerun.py）。
"""
import inspect
import os

import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import core.read_status as rsc  # noqa: E402

pytest.importorskip("PySide6")


# ---------------------------------------------------------------------------
# fixtures：真实 MainWindow，但配对持久化 / 已读库 / 「上次看的厂」全部指到临时目录
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_db(monkeypatch, tmp_path):
    """core.read_status 指临时库，绝不碰真实 ~/.zpp011_audit/audit.db。"""
    db = str(tmp_path / "audit.db")
    monkeypatch.setattr(rsc, "DB_PATH", db)
    monkeypatch.setattr(rsc, "_CONN", None)
    monkeypatch.setattr(rsc, "_DDL_DONE", False)
    return db


@pytest.fixture
def win(qapp, tmp_db, tmp_path, monkeypatch):
    import core.alert_monitor as am
    import core.factory_context as factory_context
    from PySide6.QtWidgets import QMessageBox
    from domain.alt_material import alt_manager

    # 配对增删会写 %APPDATA%\ZPP011\config\alt_pairs.json——指到临时文件
    monkeypatch.setattr(alt_manager, "_get_config_path", lambda: str(tmp_path / "alt_pairs.json"))
    # 切工厂会写「上次看的厂」config/ui_state.json——测试里一律不落盘
    monkeypatch.setattr(factory_context, "_write_ui_state", lambda name: None)
    monkeypatch.setattr(am.AlertMonitor, "start", lambda self: None)
    for _n in ("warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, _n, staticmethod(lambda *a, **k: QMessageBox.Ok))

    from gui_pyside6.main_window import MainWindow
    mw = MainWindow()
    mw.alt_controller.alt_pairs = []
    yield mw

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
    mw.deleteLater()


PAIR = (("F1", "A", "甲"), ("F1", "B", "乙"))


def _build_df():
    """两个厂各一个订单；A/B 每单同时出现（配对后同单抵消），X/Y 是无关物料。"""
    rows = [
        ("F1", "2026-12-01", "PO1", "A", "甲", 100.0),
        ("F1", "2026-12-01", "PO1", "B", "乙", -100.0),
        ("F1", "2026-12-01", "PO1", "X", "丙", 5.0),
        ("F2", "2026-12-01", "PO2", "A", "甲", 50.0),
        ("F2", "2026-12-01", "PO2", "B", "乙", -20.0),
        ("F2", "2026-12-01", "PO2", "Y", "丁", 1.0),
    ]
    df = pd.DataFrame(rows, columns=["工厂", "订单日期", "流程订单", "物料编码", "物料名称", "偏差数量"])
    df["数量-定额"] = 1000.0
    df["数量-实际"] = df["数量-定额"] + df["偏差数量"]
    df["偏差金额"] = df["偏差数量"] * 10
    df["偏差率(%)"] = (df["偏差数量"] / df["数量-定额"] * 100).round(2)
    df["净偏差数量"] = df["偏差数量"]
    df["净偏差金额"] = df["偏差金额"]
    df["净偏差率(%)"] = df["偏差率(%)"]
    df["是否替代料"] = "否"
    df["_替代料组"] = None
    df["车间"] = "一车间"
    df["data_id"] = ["%s|%s|%s|%s" % r[:4] for r in rows]
    df["_read"] = 0
    df["_read_source"] = ""
    df["_post_audit_changed"] = 0
    df["_quarantined"] = 0
    return df


# 添加前 / 添加后 各行应有的 (净偏差数量, 是否替代料)
RAW = {("F1", "A"): (100.0, "否"), ("F1", "B"): (-100.0, "否"), ("F1", "X"): (5.0, "否"),
       ("F2", "A"): (50.0, "否"), ("F2", "B"): (-20.0, "否"), ("F2", "Y"): (1.0, "否")}
NETTED = {("F1", "A"): (0.0, "是"), ("F1", "B"): (0.0, "是"), ("F1", "X"): (5.0, "否"),
          ("F2", "A"): (30.0, "是"), ("F2", "B"): (30.0, "是"), ("F2", "Y"): (1.0, "否")}


def _load_like_analysis(mw, df, startup="全部"):
    """复刻分析收尾的顺序：先按工厂切快照（_on_finished）→ 整份铺到主表 → 切到启动工厂。"""
    mw.analysis_controller._update_factory_data(df)
    mw.source_model.setDataFrame(df)
    mw.view_model.df = df
    mw._view_factory = None
    mw._on_factory_changed(startup)


def _shown(mw):
    """主表实际显示的那一份：{(工厂, 物料编码): (净偏差数量, 是否替代料)}。"""
    df = mw.source_model.getDataFrame()
    return {(str(r.工厂), str(r.物料编码)): (float(r.净偏差数量), str(r.是否替代料))
            for r in df.itertuples()}


def _expected(table, fac):
    """某个视图里应看到的行：单厂视图只有该厂的行，「全部」= 整表。"""
    return {k: v for k, v in table.items() if fac == "全部" or k[0] == fac}


def _reads(mw, code):
    df = mw.source_model.getDataFrame()
    return df.loc[df["物料编码"] == code, "_read"].astype(int).tolist()


# ---------------------------------------------------------------------------
# 报障本体：加完配对切工厂，结果不能被打回去
# ---------------------------------------------------------------------------

def test_add_pair_survives_factory_switch(win):
    _load_like_analysis(win, _build_df(), startup="全部")
    assert _shown(win) == RAW
    assert win.alt_controller.add_pair(PAIR[0], PAIR[1])
    assert _shown(win) == NETTED, "添加后主表应立即算出净偏差"

    for fac in ("F1", "F2", "全部", "F1"):
        win._on_factory_changed(fac)
        got = _shown(win)
        # 修复前：切一次工厂即从分析时的快照回填，被打回 (100.0, '否')
        assert got.get(("F1", "A")) in (None, (0.0, "是")), "切到 %s 后 F1 的 A 被打回添加前" % fac
        assert got == _expected(NETTED, fac), fac


def test_recalc_in_single_factory_view_covers_other_factories(win):
    """看着单厂视图加配对：其他厂订单里的同一组料也必须重算。"""
    _load_like_analysis(win, _build_df(), startup="F1")
    assert win._view_factory == "F1"
    win.alt_controller.add_pair(PAIR[0], PAIR[1])
    assert _shown(win)[("F1", "A")] == (0.0, "是")

    win._on_factory_changed("F2")
    got = _shown(win)
    # 修复前：重算的输入只是主表当前这一片（F1），F2 的订单从没算过
    assert got[("F2", "A")] == (30.0, "是"), "F2 订单未随配对重算"
    assert got[("F2", "B")] == (30.0, "是")
    assert got[("F2", "Y")] == (1.0, "否")


def test_delete_pair_reverts_in_every_factory_view(win):
    """删配对走「没有配对」分支，同样必须按全量回退并在各厂视图里一致。"""
    _load_like_analysis(win, _build_df(), startup="F2")
    win.alt_controller.add_pair(PAIR[0], PAIR[1])
    assert _shown(win)[("F2", "A")] == (30.0, "是")
    assert win.alt_controller.delete_pair(0)

    for fac in ("F2", "F1", "全部", "F2"):
        win._on_factory_changed(fac)
        assert _shown(win) == _expected(RAW, fac), fac


# ---------------------------------------------------------------------------
# 同一根因的连带问题：切工厂不能丢掉主表上的就地改动
# ---------------------------------------------------------------------------

def test_in_place_read_mark_survives_factory_switch(win):
    _load_like_analysis(win, _build_df(), startup="全部")
    src = win.source_model.getDataFrame()
    src.loc[src["物料编码"] == "X", "_read"] = 1      # 手动标已读：只落在主表这一份

    win._on_factory_changed("F1")
    assert _reads(win, "X") == [1], "切到单厂后已读标记丢失"
    win._on_factory_changed("全部")
    assert _reads(win, "X") == [1], "切回全部后已读标记丢失"


def test_rows_removed_in_full_view_are_not_resurrected_by_switching(win):
    """「全部」视图里删光了某个厂的行 → 切到该厂不能把旧切片里的行翻出来。"""
    _load_like_analysis(win, _build_df(), startup="全部")
    live = win.source_model.getDataFrame()
    kept = live[live["工厂"] != "F2"].copy()        # 相当于把 F2 的行全部删除
    win.source_model.setDataFrame(kept)
    win.view_model.df = kept

    win._on_factory_changed("F2")                   # F2 已无数据：主表保持不动，不复活旧行
    assert set(_shown(win)) == {("F1", "A"), ("F1", "B"), ("F1", "X")}
    assert win._view_factory == "全部"
    win._on_factory_changed("全部")
    assert set(_shown(win)) == {("F1", "A"), ("F1", "B"), ("F1", "X")}


def test_rule_marks_applied_after_snapshot_reach_single_factory_view(win):
    """分析收尾：快照切在自动已读之前。上次看的是单厂时，规则刚打的已读一进主表就没了。"""
    df = _build_df()
    win.analysis_controller._update_factory_data(df)          # _on_finished：此时尚未跑规则
    marked = df.copy()
    marked.loc[marked["物料编码"].isin(["A", "B"]), "_read"] = 1   # 收尾阶段规则作用在整份 df
    win.source_model.setDataFrame(marked)
    win.view_model.df = marked
    win._view_factory = None
    win._on_factory_changed("F1")                              # 启动工厂 = 上次看的单厂

    assert _reads(win, "A") == [1], "规则标的已读没进单厂视图（仍是从旧快照回填）"
    assert _reads(win, "B") == [1]
    assert _reads(win, "X") == [0], "规则没标的行不能被误标"


# ---------------------------------------------------------------------------
# 契约：重算不再拿「主表当前这一片」当输入
# ---------------------------------------------------------------------------

def test_recalc_reads_full_data_and_commits_to_cache():
    from gui_pyside6.controllers.export_controller import ExportController

    src = inspect.getsource(ExportController.recalculate_net_offset)
    assert "_recalc_base_df(parent)" in src
    assert src.count("_commit_recalc_df(parent,") == 2, "空配对 / 有配对 两个分支都要回写缓存"
    assert "apply_net_offset(df," not in src, "旧写法：只算主表当前显示的那一片"


def test_live_full_df_and_commit_contract(tmp_path):
    """不依赖 MainWindow：全量拼接的行序 = 各厂切片先后；提交后回到当前厂的那一片。"""
    from gui_pyside6.controllers.data_controller import DataController
    from gui_pyside6.services.data_service import DataService
    from gui_pyside6.services.data_grouping import get_combined_factory_data

    class _AC:
        pass

    class _MW:
        def __init__(self, view_df, cache, viewed):
            self._view = view_df
            self.analysis_controller = _AC()
            self.analysis_controller.factory_data = cache
            self._view_factory = viewed
            self.data_service = DataService()

        def _get_master_df(self):
            return self._view

        def log(self, *a, **k):
            pass

    factories, full = get_combined_factory_data(_build_df(), "工厂")
    assert list(factories) == ["F1", "F2"]

    live_f2 = factories["F2"].copy()
    live_f2.loc[live_f2["物料编码"] == "A", "_read"] = 1          # 只改了 F2 这一片的就地状态
    mw = _MW(live_f2, dict(factories), "F2")

    dc = DataController(mw)
    assembled = dc.live_full_df()
    assert len(assembled) == 6
    assert assembled["工厂"].tolist() == ["F1"] * 3 + ["F2"] * 3, "行序须与切「全部」时的拼接一致"
    assert assembled.loc[assembled["物料编码"] == "A", "_read"].tolist() == [0, 1]

    view = dc.commit_full_df(assembled)
    assert view["工厂"].tolist() == ["F2"] * 3, "显示单厂时提交后应回到该厂的切片"
    assert list(mw.analysis_controller.factory_data) == ["F1", "F2"]
    assert "全部" not in mw.analysis_controller.factory_data, "「全部」留给切厂时现场拼接"
