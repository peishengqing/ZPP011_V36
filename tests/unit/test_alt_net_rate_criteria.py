# -*- coding: utf-8 -*-
"""v44.34 回归：替代料按「净偏差率 + 10% 阈值」判预警（裴哥 2026-12-12 拍板）。

背景：替代料配对后一正一负互相顶替，单行原始偏差率不再反映订单的真实偏差——
真实报障数据里两种面粉 −52.87% / +127.29%，配对后组净偏差率只有 7.18%。旧判据
只看原始偏差率，于是：
  · 「偏差率预警」永远报这两行，哪怕抵消后净偏差率落在 10% 以内；
  · 「替代料看板」规则是「原始偏差率 > 阈值 或 净偏差数量非零」，配对后这些行反而
    新进看板（同一对料在 27 个订单里出现，一次多出 54 行）。
用户看到的就是「加了替代料也不重算」。

口径：替代料行按组净偏差率判，替代料看板同此阈值；其余行照旧看原始偏差率。
缺「净偏差率(%)」列（裁过列的子表 / 旧数据）时退回原始偏差率，所以
test_threshold_config_phase4e / test_filter_plan_consistency 钉住的旧行为不变。
"""
import os

import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import core.read_status as rsc  # noqa: E402
import core.threshold_config as tc  # noqa: E402

pytest.importorskip("PySide6")


@pytest.fixture(autouse=True)
def _default_thresholds(monkeypatch):
    """阈值一律取默认（10% / 30%，开两个排除），不受本机 threshold_config.json 影响。"""
    monkeypatch.setattr(tc, "_cache", dict(tc.DEFAULTS))


def _df():
    """前两行取材于订单 300557699 的真实报障数据；后四行逐条钉住各个边界。"""
    return pd.DataFrame({
        "是否替代料": ["是", "是", "否", "否", "是", "是", "是"],
        "物料编码": ["10000042", "10000000", "X", "Y", "P", "Q", "Z"],
        "数量-定额": [1972.79, 986.61, 1000.0, 1000.0, 1000.0, 1000.0, 1000.0],
        "数量-实际": [929.58, 2242.28, 1130.9, 1000.0, 2000.0, 1250.0, 1100.0],
        "偏差率(%)": [-52.87, 127.29, 13.09, 0.0, 100.0, 12.5, 10.0],
        "净偏差数量": [212.46, 212.46, 130.9, 0.0, 1000.0, 250.0, 100.0],
        "净偏差率(%)": [7.18, 7.18, 13.09, 0.0, 100.0, 12.5, 10.0],
        "_read": [0] * 7,
        "_post_audit_changed": [0] * 7,
        "_quarantined": [0] * 7,
    })


# ---------------------------------------------------------------------------
# 判据本体
# ---------------------------------------------------------------------------

def test_effective_rate_uses_net_for_alt_rows_and_raw_for_the_rest():
    eff = tc.effective_rate_series(_df())
    assert eff.round(2).tolist() == [7.18, 7.18, 13.09, 0.0, 100.0, 12.5, 10.0]
    assert tc.rate_series(_df()).round(2).tolist()[:2] == [-52.87, 127.29], "原始偏差率列本身不动"


def test_dev_alert_drops_netted_pair_but_keeps_real_deviation():
    """报障本体：配对后净偏差率 7.18% 的两行不再预警；其余行照旧。"""
    m = tc.dev_alert_mask(_df())
    assert m.tolist() == [False, False, True, False, True, True, True]
    assert tc.count_dev_alerts(_df()) == 4


def test_alt_board_lists_only_groups_at_or_over_threshold():
    from core.alert_monitor import filter_alt_alerts
    hits = filter_alt_alerts(_df(), 10.0)
    assert hits["物料编码"].tolist() == ["P", "Q", "Z"], "净偏差率 7.18% 的那对不进看板；恰好 10% 算命中（含等号）"


def test_alt_board_threshold_defaults_to_config():
    from core.alert_monitor import filter_alt_alerts
    assert filter_alt_alerts(_df())["物料编码"].tolist() == ["P", "Q", "Z"]
    assert filter_alt_alerts(_df(), threshold=12.0)["物料编码"].tolist() == ["P", "Q"]


def test_alt_board_only_keeps_alt_rows():
    from core.alert_monitor import filter_alt_alerts
    df = _df()
    df.loc[2, "净偏差率(%)"] = 99.0          # 非替代料行净偏差率再高也不进替代料看板
    assert "X" not in filter_alt_alerts(df)["物料编码"].tolist()


def test_alt_board_without_required_columns_is_empty():
    from core.alert_monitor import filter_alt_alerts
    assert filter_alt_alerts(_df().drop(columns=["是否替代料"])).empty
    assert filter_alt_alerts(_df().drop(columns=["偏差率(%)"])).empty
    assert filter_alt_alerts(None).empty


def test_net_rate_exactly_100_is_not_mistaken_for_sap_clamp():
    """除零钳位假值只可能出在原始偏差率上；替代料行用的是组净偏差率，恰好 100% 是真偏差。"""
    assert bool(tc.dev_alert_mask(_df()).iloc[4])
    raw = _df().drop(columns=["净偏差率(%)"])
    assert not bool(tc.dev_alert_mask(raw).iloc[4]), "退回原始偏差率时，+100% 仍按钳位假值排除"


def test_unfed_exclusion_still_applies_per_row():
    """未投料排除照旧按行生效：实际=0 的替代料行不计偏差率预警，但整组仍进替代料看板。"""
    from core.alert_monitor import filter_alt_alerts
    df = _df().iloc[[5, 6]].copy().reset_index(drop=True)
    df.loc[0, "数量-实际"] = 0.0            # Q 未投料（被替代料顶掉），组净偏差率 12.5% ≥ 10%
    m = tc.dev_alert_mask(df)
    assert m.tolist() == [False, True], "未投料的那行不计偏差率预警"
    assert filter_alt_alerts(df)["物料编码"].tolist() == ["Q", "Z"], "替代料看板整组列示"


def test_missing_net_rate_column_falls_back_to_raw_rate():
    """裁过列的子表 / 旧数据没有净偏差率列 → 全部按原始偏差率判（即 v44.34 之前的口径）。"""
    from core.alert_monitor import filter_alt_alerts
    raw = _df().drop(columns=["净偏差率(%)"])
    assert tc.effective_rate_series(raw).round(2).tolist()[:2] == [-52.87, 127.29]
    assert tc.dev_alert_mask(raw).tolist() == [True, True, True, False, False, True, True]
    assert filter_alt_alerts(raw)["物料编码"].tolist() == ["10000042", "10000000", "P", "Q", "Z"]


def test_missing_rate_columns_mean_we_cannot_tell():
    df = _df().drop(columns=["偏差率(%)"])
    assert tc.effective_rate_series(df) is None
    assert tc.dev_alert_mask(df) is None


def test_percent_string_net_rate_is_parsed():
    df = _df()
    df["净偏差率(%)"] = df["净偏差率(%)"].map(lambda v: "%.2f%%" % v)
    assert tc.dev_alert_mask(df).tolist() == [False, False, True, False, True, True, True]


def test_anomaly_still_excludes_every_alt_row():
    """「真异常」口径不变：替代料行一律排除，不看它是按哪个率判的。"""
    m = tc.anomaly_mask(_df())
    assert m.tolist() == [False, False, False, False, False, False, False]


# ---------------------------------------------------------------------------
# 主表颜色筛选：向量化计划 / 逐行版 / 判据函数 三者同口径
# ---------------------------------------------------------------------------

def test_proxy_color_filter_matches_dev_alert_mask(qapp):
    from gui_pyside6.models.data_frame_model import (DataFrameModel, AuditProxyModel,
                                                     classify_row_color_keys)

    df = _df()
    expected = tc.dev_alert_mask(df).tolist()
    sm = DataFrameModel()
    sm.setDataFrame(df)
    proxy = AuditProxyModel()
    proxy.setSourceModel(sm)
    proxy.setCustomFilters({"_alert_only": True})

    got_plan = [proxy.filterAcceptsRow(r, None) for r in range(len(df))]
    assert got_plan == expected, "颜色筛选「偏差率预警」必须与主表橙色 / 看板同一个判据"
    got_row = ["_alert_only" in classify_row_color_keys(df.iloc[r], df) for r in range(len(df))]
    assert got_row == expected, "逐行版（替代料看板颜色筛选在用）必须与向量化版一致"
    assert sorted(sm._alert_rows) == [i for i, v in enumerate(expected) if v], "主表橙色行"


# ---------------------------------------------------------------------------
# 端到端：真实 MainWindow 上加一对替代料，预警 / 看板 / 橙色行一起变
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_db(monkeypatch, tmp_path):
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

    monkeypatch.setattr(alt_manager, "_get_config_path", lambda: str(tmp_path / "alt_pairs.json"))
    monkeypatch.setattr(factory_context, "_write_ui_state", lambda name: None)
    monkeypatch.setattr(am.AlertMonitor, "start", lambda self: None)
    for _n in ("warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, _n, staticmethod(lambda *a, **k: QMessageBox.Ok))

    from gui_pyside6.main_window import MainWindow
    mw = MainWindow()
    mw.alt_controller.alt_pairs = []
    mw.alert_monitor.threshold = 10.0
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


def _pair_df():
    """同一订单里 A(+10%) / B(−15%)：配对后组净偏差 −50、净偏差率 −2.5%；X(+12%) 是普通物料。"""
    rows = [("F1", "2026-12-01", "PO1", "A", "甲", 100.0),
            ("F1", "2026-12-01", "PO1", "B", "乙", -150.0),
            ("F1", "2026-12-01", "PO1", "X", "丙", 120.0)]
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


def _alerted_codes(mw):
    from core.alert_monitor import filter_alt_alerts
    master = mw.source_model.getDataFrame()
    dev = tc.dev_alert_mask(master)
    masks = mw.dashboard_controller._unread_audit_masks(master)
    return {
        "偏差率预警": master.loc[dev, "物料编码"].tolist(),
        "替代料看板": filter_alt_alerts(master)["物料编码"].tolist(),
        "队列·偏差率预警未读": int(masks["偏差率预警"].sum()),
        "队列·替代料未读": int(masks["替代料"].sum()),
        "主表橙色行": sorted(mw.source_model._alert_rows),
    }


def test_adding_pair_clears_alerts_end_to_end(win):
    mw = win
    df = _pair_df()
    mw.analysis_controller._update_factory_data(df)
    mw.source_model.setDataFrame(df)
    mw.view_model.df = df
    mw._view_factory = None
    mw._on_factory_changed("全部")

    before = _alerted_codes(mw)
    assert before == {"偏差率预警": ["A", "B", "X"], "替代料看板": [],
                      "队列·偏差率预警未读": 3, "队列·替代料未读": 0, "主表橙色行": [0, 1, 2]}

    assert mw.alt_controller.add_pair(("F1", "A", "甲"), ("F1", "B", "乙"))

    after = _alerted_codes(mw)
    # 修复前：A/B 仍在偏差率预警里（看原始偏差率），同时又新进替代料看板
    assert after == {"偏差率预警": ["X"], "替代料看板": [],
                     "队列·偏差率预警未读": 1, "队列·替代料未读": 0, "主表橙色行": [2]}
    master = mw.source_model.getDataFrame()
    assert master.set_index("物料编码").loc["A", ["偏差率(%)", "净偏差率(%)"]].tolist() == [10.0, -2.5], \
        "原始偏差率是事实不动；判预警用的是抵消后的组净偏差率"
