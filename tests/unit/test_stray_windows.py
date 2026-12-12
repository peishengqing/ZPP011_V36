# -*- coding: utf-8 -*-
"""v44.37 回归：任务栏不再冒出「ZPP011」小窗口。

报障（裴哥 2026-12-12）：这个小窗口还是有——任务栏缩略图里除了主窗口，还有
车间分隔线（656×519 空窗带竖线）/「车间」标签 /「全部」下拉 /「组件物料类型」行 /
「半成品分类」行共 5 个标题为「ZPP011」的小窗。

根因：偏差率预警看板从 v43.397 起有一批筛选行「只创建、不进可见布局」，所以它们
根本没有父窗口；set_data 又按数据列存在性对它们调 setVisible(True)——对一个没有
父窗口的控件来说，这就是 show() 一个独立顶层窗口。

与 v44.17 / v44.22 / v44.32 修的 setParent(None) 不是同一条路径：那些是「把可见
控件摘离父窗口」，这里是「给从未有过父窗口的控件调 show」。

覆盖：① 偏差率预警看板按主窗口真实入口打开（列全 / 列缺两种形态、重复灌数据）；
② 主窗口每个看板 / 弹窗入口逐个打开；③ 主窗口启动本身。探针连「一闪就被收回
父窗口」的瞬时游离窗口也记（先 show 后入布局的同款隐患）。
"""
import os

import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QObject, Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QMainWindow, QMenu, QMessageBox, QWidget,
)


# ---------------------------------------------------------------------------
# 游离窗口探针
# ---------------------------------------------------------------------------

def _is_stray(w):
    """「游离窗口」：没有父窗口、带标题栏的普通控件窗口。

    弹窗（QDialog 系，含 QMessageBox / QFileDialog / QProgressDialog）、菜单、主窗口
    都不算；明确带 Popup / Tool 标志的浮层（toast、未读概览、列头筛选浮层）也不算。
    """
    try:
        return (w.isWindow() and w.parentWidget() is None and w.windowType() == Qt.Window
                and not isinstance(w, (QDialog, QMenu, QMainWindow)))
    except RuntimeError:
        return False


def _is_stray_on_screen(w):
    """此刻真的显示着的游离窗口（= 任务栏里看得见的那些小窗）。

    隐藏着的无父控件不算：重建按钮组时旧控件 setParent(None) 后先 hide 再排队销毁，
    下一轮事件循环才消失，期间它们在 topLevelWidgets() 里，但不上屏、不进任务栏。
    """
    try:
        return _is_stray(w) and w.isVisible()
    except RuntimeError:
        return False


def _describe(w):
    texts = []
    for c in [w] + w.findChildren(QWidget)[:12]:
        try:
            t = c.text() if hasattr(c, "text") else ""
        except RuntimeError:
            t = ""
        if t:
            texts.append(str(t))
    return "%s(%r%s)" % (type(w).__name__, w.objectName(),
                         (", " + "/".join(texts[:4])) if texts else "")


def stray_windows(app):
    """此刻还显示着的游离窗口（= 任务栏里看得见的那些小窗）。"""
    return [w for w in app.topLevelWidgets() if _is_stray_on_screen(w)]


class StraySpy(QObject):
    """记下测试期间每一次「控件变成游离窗口」，包括一闪就被收回父窗口的瞬时窗口。"""

    def __init__(self, app):
        super().__init__(app)
        self.events = []

    def eventFilter(self, obj, ev):
        if ev.type() != QEvent.Show or not isinstance(obj, QWidget):
            return False
        if _is_stray(obj):
            self.events.append(_describe(obj))
        return False


@pytest.fixture(autouse=True)
def _sweep_afterwards(qapp):
    """本文件每个用例结束后：关掉测试建出来的弹窗、收掉残留的游离窗口。

    不清理的话，前一个用例冒出的小窗会被后一个用例当成自己的，失败信息就失真了。"""
    yield
    for w in list(qapp.topLevelWidgets()):
        try:
            if _is_stray(w):
                w.hide()
                w.deleteLater()
            elif isinstance(w, QDialog):
                w.close()
                w.deleteLater()
        except RuntimeError:
            pass
    _pump(qapp)


@pytest.fixture
def stray_spy(qapp):
    spy = StraySpy(qapp)
    qapp.installEventFilter(spy)
    yield spy
    qapp.removeEventFilter(spy)


def _pump(app, n=4):
    for _ in range(n):
        app.processEvents()


def _isolate_main_window(monkeypatch, tmp_path):
    """真实 MainWindow 的外部副作用全部改道到临时目录。"""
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
    # 配对增删会写 %APPDATA%\ZPP011\config\alt_pairs.json——测试里一律不落盘
    monkeypatch.setattr(alt_manager, "_get_config_path", lambda: str(tmp_path / "alt_pairs.json"))
    monkeypatch.setattr(AlertMonitor, "start", lambda self: None)
    # 不扫真实 SAP 导出目录
    monkeypatch.setattr(mwmod.MainWindow, "_seed_monitor_baseline", lambda self: None)
    monkeypatch.setattr(mwmod.MainWindow, "_scan_monitor_dir", lambda self, *a, **k: None)
    for _n in ("warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, _n, staticmethod(lambda *a, **k: QMessageBox.Ok))
    return mwmod


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    """真实 MainWindow；已读库 / 配置 / 配对持久化 / SAP 目录扫描全部隔离。"""
    mwmod = _isolate_main_window(monkeypatch, tmp_path)
    w = mwmod.MainWindow()
    w.alt_controller.alt_pairs = []
    for attr in ("_monitor_timer", "_countdown_timer"):
        obj = getattr(w, attr, None)
        if obj is not None:
            obj.stop()
    yield w
    w._clear_link_drilldown()
    w.close()
    w.deleteLater()


def _board_df(full=True, n=40):
    """看板用得上的列尽量带全。

    ``full=False`` 去掉那些决定看板筛选行走哪个显隐分支的列（车间 / 半成品重分类 /
    组件物料类型 / 物料类型 / 产量 / 备注）——现有看板测试的数据都没有这几列，
    set_data 里「列存在就 setVisible(True)」那几行从来没被走到，所以门禁一直没拦住。
    """
    rows = []
    for i in range(n):
        quota = 1000.0
        actual = [900.0, 1100.0, 0.0, 1000.0, 1200.0][i % 5]
        dev = actual - quota
        rate = dev / quota * 100
        rows.append({
            "工厂": "食品厂" if i % 3 else "饮料厂", "工厂名称": "云南达利-食品厂",
            "订单日期": "2026-12-%02d" % (i % 28 + 1), "订单类型": "正常",
            "流程订单": "1003%05d" % i,
            # 400 开头的编码留给半成品看板（它只认 400/410 开头的物料）
            "物料编码": ("400%05d" % i) if i % 4 == 0 else ("2000%04d" % i),
            "物料名称": "物料%d" % i, "物料描述": "物料描述%d" % i,
            "车间": ["3车间", "5车间"][i % 2],
            "物料类型": ["30原料", "20包材"][i % 2],
            "组件物料类型": ["RAW", "PK"][i % 2], "组件物料类型描述": ["原料", "包材"][i % 2],
            "单位": ["KG", "箱"][i % 2],
            "定额": quota, "实际": actual, "数量-定额": quota, "数量-实际": actual,
            "产量": actual - 1.0,
            "偏差数量": dev, "偏差率(%)": rate, "偏差金额": dev * 2.5,
            "净偏差数量": dev, "净偏差金额": dev * 2.5, "净偏差率(%)": rate,
            "是否替代料": "是" if i % 7 == 0 else "否",
            "备注": "备注" if i % 5 == 0 else "", "备注原因": "原因" if i % 5 == 0 else "",
            "备注来源": "人工填写", "半成品重分类": ["食品成品半成品", "饮料成品半成品", ""][i % 3],
            "审核结果": "需关注", "_read": 1 if i % 4 else 0,
            "_post_audit_changed": 1 if i % 10 == 0 else 0,
            "_quarantined": 1 if i % 11 == 0 else 0,
        })
    df = pd.DataFrame(rows)
    df["data_id"] = df["工厂"] + "|" + df["订单日期"] + "|" + df["流程订单"] + "|" + df["物料编码"]
    if not full:
        df = df.drop(columns=[c for c in ("车间", "半成品重分类", "组件物料类型",
                                          "组件物料类型描述", "物料类型", "产量", "备注")
                              if c in df.columns])
    return df


def _load(w, df):
    """把数据灌进主表（同分析完成后的做法：屏蔽面板信号再归位）。"""
    app = QApplication.instance()
    w.source_model.setDataFrame(df)
    w.view_model.df = df
    w.proxy_model = w.table_view.model()
    w.filter_panel.blockSignals(True)
    try:
        w.filter_panel.reset_filters()
    finally:
        w.filter_panel.blockSignals(False)
    w.proxy_model.setCustomFilters({})
    w._link_snapshot = None
    _pump(app)


@pytest.fixture
def no_modal(monkeypatch):
    """弹窗一律不进模态循环（exec 立刻返回），由测试自己 show / close。"""
    monkeypatch.setattr(QDialog, "exec", lambda self: 0)
    monkeypatch.setattr(QDialog, "exec_", QDialog.exec)
    monkeypatch.setattr(QMessageBox, "exec", QDialog.exec)
    monkeypatch.setattr(QMenu, "exec", lambda self, *a, **k: None)
    monkeypatch.setattr(QMenu, "exec_", QMenu.exec)
    from PySide6.QtWidgets import QFileDialog, QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("", False)))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: ("", "")))


def _run_entry(spy, win, call, df):
    """打开一个入口：建出来的弹窗逐个 show、再用另一种列形态重灌一次，最后关掉。

    打开前先把主表数据重新装一遍——上一个入口（联动下钻、让位隐藏……）改掉的状态
    不该影响这一个，否则轮到后面的入口时主表已经被筛空、根本没打开。

    返回 (本步冒出的游离窗口事件, 关完弹窗后还显示着的游离窗口, 是否真的开出了东西)。
    入口本身因合成数据不合适而抛异常不算这里的事——抛之前冒出的窗口照样被记到。
    """
    app = QApplication.instance()
    _load(win, df)
    before = list(app.topLevelWidgets())
    mark = len(spy.events)
    try:
        call(win, df)
    except Exception:
        pass
    _pump(app)
    opened = [d for d in app.topLevelWidgets() if d not in before]
    for dlg in [d for d in opened if isinstance(d, QDialog)]:
        try:
            dlg.show()
            _pump(app)
            setter = getattr(dlg, "set_data", None)
            if callable(setter):
                setter(_board_df(full=False))
                _pump(app)
        except Exception:
            pass
    events = spy.events[mark:]
    stuck = [s for s in stray_windows(app) if s not in before]
    for d in [d for d in app.topLevelWidgets() if d not in before]:
        try:
            d.close()
            d.deleteLater()
        except RuntimeError:
            pass
    for s in stuck:
        s.hide()
    _pump(app)
    return events, [s for s in stuck if _is_stray_on_screen(s)], bool(opened)


# ---------------------------------------------------------------------------
# ① 偏差率预警看板（报障现场）
# ---------------------------------------------------------------------------

def test_deviation_board_opens_without_stray_windows(win, no_modal, stray_spy):
    """带「车间 / 半成品重分类 / 组件物料类型描述」列打开偏差率预警看板。

    修复前冒 5 个小窗：车间分隔线 / 车间标签 / 车间下拉 / 组件物料类型行 / 半成品分类行。
    """
    app = QApplication.instance()
    before = list(app.topLevelWidgets())
    _load(win, _board_df())
    win._show_deviation_warning_dialog()
    _pump(app)
    # 只看「这次新冒出来的」：全量跑时其它测试文件可能留着窗口，不该算到本用例头上
    stuck = [_describe(w) for w in stray_windows(app) if w not in before]
    assert stuck == [], "偏差率预警看板冒出了游离窗口: %s" % stuck
    assert stray_spy.events == []


def test_deviation_board_stays_clean_without_optional_columns(win, no_modal, stray_spy):
    """列缺的形态走的是「隐藏」分支，同样不许冒窗口；再切回列全的形态重灌一遍。"""
    _load(win, _board_df(full=False))
    win._show_deviation_warning_dialog()
    assert stray_spy.events == []
    _load(win, _board_df())
    win._show_deviation_warning_dialog()
    assert stray_spy.events == []


def test_unplaced_filter_rows_have_a_hidden_ancestor(win, no_modal):
    """看板里「只创建、不进可见布局」的筛选行都挂在隐藏容器下：
    它们怎么 show 都只在容器里面，不可能再漏成独立窗口。"""
    _load(win, _board_df())
    win._show_deviation_warning_dialog()
    dlg = next(d for d in QApplication.instance().topLevelWidgets()
               if type(d).__name__ == "DeviationWarningDialog")
    park = dlg._unplaced
    assert park.parentWidget() is dlg
    assert park.isHidden()
    for name in ("_row_mat_widget", "_row_semi_widget", "_row3_widget", "_row4_widget"):
        assert getattr(dlg, name).parentWidget() is park
    for w in (dlg.combo_workshop, dlg.lbl_workshop, dlg.workshop_sep, dlg.combo_factory,
              dlg.btn_all, dlg._mom_label):
        assert w.window() is dlg, "%s 不在看板里" % type(w).__name__
    # set_data 刚按数据列把它们 setVisible(True) 过：仍不可见（祖先隐藏）
    dlg.combo_workshop.setVisible(True)
    dlg._row_mat_widget.setVisible(True)
    assert not dlg.combo_workshop.isVisible()
    assert not dlg._row_mat_widget.isVisible()
    assert not dlg._unplaced.isVisible()
    dlg.show()
    _pump(QApplication.instance())
    assert dlg.isVisible() and not dlg._unplaced.isVisible()
    assert not dlg.combo_workshop.isVisible()


# ---------------------------------------------------------------------------
# ② 主窗口每个看板 / 弹窗入口
# ---------------------------------------------------------------------------

def _row(w, name):
    return lambda df: getattr(w, name)(df.iloc[0].to_dict())


_ENTRY_POINTS = [
    ("未读概览", lambda w, df: w._show_unread_summary(force=True)),
    ("未读看板", lambda w, df: w._show_unread_dashboard()),
    ("负损看板", lambda w, df: w._show_neg_loss_dashboard()),
    ("正损看板", lambda w, df: w._show_pos_loss_dashboard()),
    ("半成品看板", lambda w, df: w._show_semi_dashboard()),
    ("未投料看板", lambda w, df: w._show_unfed_dashboard()),
    ("翻箱看板", lambda w, df: w._show_flip_check_dashboard()),
    ("替代料看板", lambda w, df: w._show_alert_dashboard()),
    ("偏差率预警", lambda w, df: w._show_deviation_warning_dialog()),
    ("隔离区复核", lambda w, df: w._show_quarantine_review_dashboard()),
    ("替代料链", lambda w, df: w._show_alt_chain_dashboard()),
    ("数据稳定性", lambda w, df: w._show_data_stability_dashboard()),
    ("变动提醒", lambda w, df: w._show_audit_changes_dialog()),
    ("审核小结", lambda w, df: w._show_audit_summary()),
    ("归因清单", lambda w, df: w._show_attribution_list()),
    ("单位汇总", lambda w, df: w._show_unit_summary()),
    ("筛选解释器", lambda w, df: w._open_filter_explainer()),
    ("隔离区", lambda w, df: w._open_quarantine_dialog()),
    ("AI 审核结果", lambda w, df: w._open_ai_audit_result_dialog()),
    ("自动隔离规则", lambda w, df: w._open_auto_quarantine_rule_dialog()),
    ("规则中心", lambda w, df: w._open_rule_center(0)),
    ("列顺序", lambda w, df: w._open_column_order_dialog()),
    ("列显隐", lambda w, df: w._show_column_hide_dialog()),
    ("物料画像", lambda w, df: w._show_material_profile(
        code=str(df.at[0, "物料编码"]), name=str(df.at[0, "物料名称"]))),
    ("凭据卡", lambda w, df: w._show_evidence_card(data_id=str(df.at[0, "data_id"]))),
    ("偏差时间线", lambda w, df: w._show_deviation_timeline(data_id=str(df.at[0, "data_id"]))),
    ("完整订单", lambda w, df: w._show_full_order(df.iloc[0].to_dict())),
    ("行详情", lambda w, df: w._show_row_detail(df.iloc[0].to_dict())),
    ("半成品明细", lambda w, df: w._show_semi_detail_window("食品成品半成品")),
    ("导出模板", lambda w, df: w._show_export_template()),
]

# 必须真的开出窗口的入口（核心看板 / 弹窗）；开不出来 = 这条用例对它空转，直接判失败
_MUST_OPEN = {
    "未读概览", "未读看板", "负损看板", "正损看板", "半成品看板", "未投料看板", "翻箱看板",
    "替代料看板", "偏差率预警", "隔离区复核", "变动提醒", "筛选解释器", "隔离区",
    "完整订单", "半成品明细",
}


def test_every_entry_point_leaves_no_stray_window(win, no_modal, stray_spy):
    """主窗口每个看板 / 弹窗入口逐个打开（含弹窗 show、换一种列形态重灌），
    任何一个都不许冒出游离窗口、不许留下游离窗口。

    必须真的开出东西的入口列在 _MUST_OPEN 里：它们要是因数据不合适静默没打开，
    这条用例就空转了，所以没打开也算失败。
    """
    df = _board_df()
    _load(win, df)
    assert stray_spy.events == [], "装载分析结果时冒出游离窗口: %s" % stray_spy.events
    bad, silent = {}, []
    for name, call in _ENTRY_POINTS:
        events, stuck, opened = _run_entry(stray_spy, win, call, df)
        if events or stuck:
            bad[name] = {"冒出": events, "残留": [_describe(s) for s in stuck]}
        if not opened and name in _MUST_OPEN:
            silent.append(name)
    assert bad == {}, "这些入口冒出了游离窗口：\n%s" % "\n".join(
        "  %s → %s" % (k, v) for k, v in bad.items())
    assert silent == [], "这些入口没真的打开，用例对它们是空转: %s" % silent


# ---------------------------------------------------------------------------
# ③ 主窗口启动本身
# ---------------------------------------------------------------------------

def test_main_window_startup_creates_no_stray_window(qapp, tmp_path, monkeypatch, stray_spy):
    """主窗口构造期间不许有控件先当一下独立窗口
    （状态栏「列头筛选」标签曾是先 show、下一行才入状态栏）。"""
    before = list(qapp.topLevelWidgets())
    mwmod = _isolate_main_window(monkeypatch, tmp_path)
    w = mwmod.MainWindow()
    try:
        w.resize(1400, 900)
        w.show()
        _pump(qapp)
        assert stray_spy.events == []
        # 同前：只算本次启动新冒出来的，别把其它测试文件留下的窗口算进来
        assert [_describe(x) for x in stray_windows(qapp) if x not in before] == []
        # 标签照常显示在状态栏里（把 show 挪到入状态栏之后不能把它弄丢）
        assert w._col_filter_hint_label.parentWidget() is w.statusBar()
        assert w._col_filter_hint_label.isVisible()
    finally:
        w.close()
        w.deleteLater()


def test_verdict_banner_sub_label_never_becomes_a_window(qapp, stray_spy):
    """结论条带副标题时，副标题标签先入布局再显示（布局还没归属控件时不许先 show）。"""
    from gui_pyside6.components import dialog_chrome
    banner = dialog_chrome.VerdictBanner("结论：可以放行", "置信度：高", "ok")
    try:
        assert stray_spy.events == []
        assert banner.lbl_sub.parentWidget() is banner
        assert not banner.lbl_sub.isHidden()
        assert banner.lbl_main.parentWidget() is banner
    finally:
        banner.deleteLater()
