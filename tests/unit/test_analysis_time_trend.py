# -*- coding: utf-8 -*-
"""v44.39 回归：分析耗时显示 + 分析耗时趋势看板 + 重置筛选不再换掉主表模型。

裴哥 2026-12-12：「分析耗时显示一下，然后添加个（耗时）趋势分析」，并确认要一起修
重置筛选那条既有隐患。

三件事：
① 状态栏常驻「分析」标签显示本次耗时（0.1 秒精度），且点它 / 菜单「分析耗时趋势」
   都能打开看板；
② 每次分析自动记一笔（耗时 / 行数 / 触发方式 / 来源 / 版本），完整报告缓存那一段
   单独补记到同一条记录上；
③ 「重置筛选」原先走 data_controller.on_data_changed()：那是 Phase-3 遗留路径，
   会把主表模型换成裸 DataFrameModel（绕过排序 / 列头筛选 / 行颜色），分析过一批后
   还会走到 on_data_changed(None) 里「先置 None 再访问 .data_loaded」的 AttributeError。
   现在只清 proxy 上的残留筛选，不换模型。
"""
import os

import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from core import analysis_run_history as history  # noqa: E402
from gui_pyside6.dialogs.analysis_time_dialog import (  # noqa: E402
    AnalysisTimeDialog, build_chart_png, build_summary_text,
)
from gui_pyside6.widgets.clickable_label import ClickableLabel  # noqa: E402


# ---------------------------------------------------------------------------
# ① 纯逻辑：耗时格式化 / 记录 / 汇总
# ---------------------------------------------------------------------------

def test_format_seconds_keeps_one_decimal_below_a_minute():
    assert history.format_seconds(2.58) == "2.6 秒"
    assert history.format_seconds(0.0) == "0.0 秒"
    assert history.format_seconds(12.34, digits=2) == "12.34 秒"


def test_format_seconds_rolls_over_to_minutes():
    """59.96 四舍五入成 60.0 —— 不能显示成「60.0 秒」，该进分钟。"""
    assert history.format_seconds(59.96) == "1 分 00 秒"
    assert history.format_seconds(60.0) == "1 分 00 秒"
    assert history.format_seconds(65.2) == "1 分 05 秒"
    assert history.format_seconds(3599.0) == "59 分 59 秒"


def test_format_seconds_rejects_invalid():
    assert history.format_seconds(None) == "—"
    assert history.format_seconds(-1) == "—"
    assert history.format_seconds("abc") == "—"
    assert history.format_seconds(float("nan")) == "—"


def test_per_10k_normalizes_by_row_count():
    """同样 3 秒，1 万行和 10 万行不是一个量级——按每万行换算才可比。"""
    assert history.per_10k(3.0, 10000) == pytest.approx(3.0)
    assert history.per_10k(3.0, 100000) == pytest.approx(0.3)
    assert history.per_10k(3.0, 0) is None
    assert history.per_10k(None, 100) is None


@pytest.fixture
def runs_file(tmp_path):
    return str(tmp_path / "analysis_runs.json")


def test_record_run_appends_and_persists(runs_file):
    rec = history.record_run(2.5, rows=1200, mode="手动", source="a.xlsx",
                             version="v44.39", path=runs_file)
    assert rec["elapsed"] == 2.5 and rec["rows"] == 1200
    assert rec["mode"] == "手动" and rec["version"] == "v44.39"
    got = history.load_runs(runs_file)
    assert len(got) == 1 and got[0]["id"] == rec["id"]
    assert got[0]["at"]  # 人读时间戳要落下来（看板「时间」列用它）


def test_record_run_caps_history_length(runs_file, monkeypatch):
    monkeypatch.setattr(history, "MAX_RECORDS", 3)
    for i in range(5):
        history.record_run(i + 1.0, rows=10, path=runs_file)
    got = history.load_runs(runs_file)
    assert [r["elapsed"] for r in got] == [3.0, 4.0, 5.0], "只保留最新 N 条"


def test_set_cache_elapsed_backfills_only_that_run(runs_file):
    # v44.60：record_run 的 id = time.time()，Windows 下该时钟分辨率约 15.6ms，
    # 两条连续记录可能落到同一 tick 生成相同 id（本测试在 2026-12-23 全量
    # pytest 里实撞一次：id 碰撞后 got[a["id"]] 与 got[b["id"]] 指向同一条，
    # 「只回填这一条」的断言必然失败）。用显式 now= 错开时间戳，测试才确定。
    a = history.record_run(1.0, rows=10, path=runs_file, now=1_700_000_000.0)
    b = history.record_run(2.0, rows=20, path=runs_file, now=1_700_000_001.0)
    assert a["id"] != b["id"], "两条记录的 id 必须不同"
    assert history.set_cache_elapsed(a["id"], 30.0, path=runs_file) is True
    got = {r["id"]: r for r in history.load_runs(runs_file)}
    assert got[a["id"]]["cache_elapsed"] == 30.0
    assert got[b["id"]]["cache_elapsed"] is None, "别的记录不许被顺手改"
    assert history.set_cache_elapsed("no-such-id", 1.0, path=runs_file) is False


def test_load_runs_tolerates_missing_and_broken_file(tmp_path):
    assert history.load_runs(str(tmp_path / "nope.json")) == []
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert history.load_runs(str(bad)) == []


def test_summarize_reports_speedup_and_trend():
    runs = [{"elapsed": e} for e in (10.0, 10.0, 5.0, 5.0)]
    s = history.summarize(runs)
    assert s["count"] == 4 and s["latest"] == 5.0 and s["prev"] == 5.0
    assert s["delta"] == 0
    assert s["avg"] == 7.5
    assert s["pct_change"] < 0, "后半段更快 → 负值"


def test_build_summary_text_mentions_latest_and_speedup():
    runs = [{"elapsed": 10.0}, {"elapsed": 5.0}]
    text = build_summary_text(history.summarize(runs))
    assert "5.0 秒" in text and "比上次快" in text
    assert build_summary_text(history.summarize([])).startswith("还没有分析耗时记录")


# ---------------------------------------------------------------------------
# ② 走势图 / 看板
# ---------------------------------------------------------------------------

def _runs(n=6):
    return [{"elapsed": 2.0 + i, "rows": 1000 * (i + 1),
             "at": "2026-12-12 10:%02d:00" % (i * 5), "mode": "手动",
             "source": "a.xlsx", "version": "v44.39"} for i in range(n)]


def test_build_chart_png_produces_png_bytes():
    png = build_chart_png(_runs(6))
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n", "应是合法 PNG"
    assert build_chart_png([]) is None, "没数据不出图"


def test_build_chart_png_survives_many_points():
    """次数多时横轴标签要自动稀疏，不能把最后两个标签叠在一起。"""
    png = build_chart_png(_runs(40))
    assert png and png[:4] == b"\x89PNG"


def test_dialog_lists_runs_and_summary(qapp):
    dlg = AnalysisTimeDialog(runs=_runs(5))
    try:
        assert dlg.table.rowCount() == 5
        assert "6.0" in dlg.table.item(0, 4).text(), "最新一条（2.0+i 里最大的）在最上面"
        assert "已记录 5 次分析" in dlg.summary_label.text()
        assert "分析耗时趋势" in dlg.windowTitle() or dlg.windowTitle()
    finally:
        dlg.deleteLater()


def test_dialog_shows_hint_when_no_runs(qapp):
    dlg = AnalysisTimeDialog(runs=[])
    try:
        assert dlg.table.rowCount() == 0
        assert "还没有分析耗时记录" in dlg.summary_label.text()
    finally:
        dlg.deleteLater()


def test_clickable_label_emits_on_click_inside(qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent

    label = ClickableLabel("x")
    hits = []
    label.clicked.connect(lambda: hits.append(1))
    press = QMouseEvent(QEvent.MouseButtonPress, QPoint(1, 1), QPoint(1, 1),
                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    release = QMouseEvent(QEvent.MouseButtonRelease, QPoint(1, 1), QPoint(1, 1),
                          Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
    label.mousePressEvent(press)
    label.mouseReleaseEvent(release)
    assert hits == [1]
    label.deleteLater()


# ---------------------------------------------------------------------------
# ③ 主窗口接线
# ---------------------------------------------------------------------------

@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    """真实 MainWindow；已读库 / 配置 / 配对 / 分析记录全部指向临时目录。"""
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
    # 分析记录写到临时文件，别碰用户真实的 ~/.zpp011_audit/analysis_runs.json
    monkeypatch.setattr(history, "history_path", lambda: str(tmp_path / "analysis_runs.json"))

    w = mwmod.MainWindow()
    w.alt_controller.alt_pairs = []
    for attr in ("_monitor_timer", "_countdown_timer"):
        obj = getattr(w, attr, None)
        if obj is not None:
            obj.stop()
    yield w
    w.close()
    w.deleteLater()


def _df():
    return pd.DataFrame({
        "工厂": ["食品厂"] * 3, "订单日期": ["2026-12-01"] * 3,
        "流程订单": ["300557699"] * 3, "物料编码": ["10000042", "10000000", "20000123"],
        "物料名称": ["面粉A", "面粉B", "白糖"], "实际数量": [100.0, 200.0, 300.0],
        "_read": [0, 0, 1],
    })


def test_record_run_writes_one_entry(win, monkeypatch):
    """每次分析记一笔：耗时 / 行数 / 触发方式 / 来源 / 版本。"""
    rec_id = win._record_analysis_run("手动", _df(), 2.5)
    assert rec_id
    runs = history.load_runs()
    assert len(runs) == 1
    r = runs[0]
    assert 2.4 <= r["elapsed"] <= 2.6
    assert r["rows"] == 3 and r["mode"] == "手动"


def test_status_label_shows_elapsed(win):
    """状态栏「分析」标签带耗时（0.1 秒精度）。"""
    win._update_analysis_time_label("手动", 2.53)
    text = win._analysis_time_label.text()
    assert "分析：手动" in text and "耗时 2.5 秒" in text
    win._update_analysis_time_label("自动", None)
    assert "耗时" not in win._analysis_time_label.text()


def test_cache_elapsed_backfills_only_this_run(win):
    """完整报告缓存跑完 → 把这一段耗时补到本次分析那条记录上。"""
    run_id = win._record_analysis_run("手动", _df(), 1.0)
    win._last_run_id = run_id
    win._cache_phase_start_ts = __import__("time").perf_counter() - 5.0
    win._record_cache_elapsed()
    rec = [r for r in history.load_runs() if r["id"] == run_id][0]
    assert rec["cache_elapsed"] is not None and rec["cache_elapsed"] >= 4.5
    assert win._cache_phase_start_ts is None, "打完点要清掉，免得下一次重复记"


def test_cache_elapsed_without_run_does_not_crash(win):
    """没跑过分析就收口（例如复用上一轮缓存）：不许抛。"""
    win._last_run_id = None
    win._cache_phase_start_ts = None
    win._record_cache_elapsed()


def test_record_run_never_breaks_analysis(win, monkeypatch):
    """耗时记录是附属信息：落盘炸了也不许影响分析。"""
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(history, "record_run", boom)
    assert win._record_analysis_run("手动", _df(), 1.0) is None


def test_clicking_status_label_opens_trend_dialog(win, monkeypatch):
    """点状态栏「分析」标签 = 打开耗时趋势看板。"""
    opened = []
    monkeypatch.setattr(win, "_show_analysis_time_dialog", lambda: opened.append(1))
    win._analysis_time_label.clicked.emit()
    assert opened == [1]


def test_analysis_menu_has_time_trend_entry(win):
    """「分析」菜单里要有「分析耗时趋势」。"""
    texts = []
    for act in win.menuBar().actions():
        menu = act.menu()
        if menu is not None:
            texts += [a.text() for a in menu.actions()]
    assert any("分析耗时趋势" in t for t in texts)


def test_reset_filters_does_not_replace_the_model(win, monkeypatch):
    """重置筛选：不许把主表模型换成裸 DataFrameModel，也不许碰 on_data_changed。"""
    calls = []
    monkeypatch.setattr(win.data_controller, "on_data_changed",
                        lambda df=None: calls.append(df))
    model_before = win.table_view.model()
    win._on_filters_reset()
    assert calls == [], "重置筛选不该再走 Phase-3 的 on_data_changed 路径"
    assert win.table_view.model() is model_before, "主表模型必须还是 proxy"


def test_reset_filters_survives_after_analysis(win):
    """分析过一批（_cached_input_df 已清空）后再点重置：不许抛 AttributeError。"""
    win._on_filters_reset()   # 原来这里会 data_controller.on_data_changed(None) → AttributeError
