# -*- coding: utf-8 -*-
"""自动包偏差看板（自动包物料偏差数量绝对值 > 10kg）回归。

口径（2026-12-13 裴哥确认，2026-12-13 更正为绝对值）：自动包 = 物料名称含「自动包」
的物料行；偏差数量由主表 bias_calculator 统一算出；本视图只筛「物料名称含自动包 且
偏差数量绝对值 > 10kg」的行（正负偏差都算）。与翻箱守恒看板无关——翻箱看的是
「投入产出」净含量守恒差额KG，本视图看物料自身偏差数量。阈值固定
AUTO_PKG_DEVIATION_LIMIT_KG（默认 10kg）。
"""
import os
import sys

import pandas as pd
import pytest
from PySide6.QtWidgets import QMessageBox

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from gui_pyside6.dialogs.auto_package_deviation_dialog import (  # noqa: E402
    AUTO_PKG_DEVIATION_LIMIT_KG, AutoPackageDeviationDialog,
    compute_auto_package_deviation_rows)

# 表头下标：0 订单日期 1 流程订单 2 工厂 3 车间 4 产品物料描述 5 物料编码
# 6 物料名称 7 单位 8 定额 9 实际 10 偏差数量(kg) 11 偏差率(%)
# 12 偏差金额(含税) 13 备注 14 是否自动包
_J, _dq, _ws, _flag = 6, 10, 3, 14


def _base():
    return {"订单日期": "2026-11-01", "流程订单": "1", "工厂": "食品厂",
            "工厂名称": "食品厂", "车间": "一车间", "物料名称": "", "偏差数量": None}


def _df():
    """自动包偏差用例（含边界与排除项）：
    - 自动包 偏差数量 15 (>10) 一车间          入选
    - 自动包 偏差数量 -15（绝对值>10）一车间    入选（绝对值口径）
    - 自动包 偏差数量 8（绝对值<10）一车间      不入选
    - 自动包 偏差数量 10.0（边界：绝对值=10）  不入选
    - 自动包 偏差数量 10.0001 (>10) 二车间      入选
    - 非自动包 偏差数量 30                    不入选
    - 自动包 偏差数量 NaN                     不入选（无偏差无判断）
    """
    return pd.DataFrame([
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=15.0),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=-15.0),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=8.0),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=10.0),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=10.0001),
        dict(_base(), 物料名称="普通原料", 偏差数量=30.0),
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=float("nan")),
        dict(_base(), 车间="二车间", 物料名称="自动包玉米粒", 偏差数量=20.0),
    ])


def _df_neg():
    """负偏差口径：绝对值超过阈值才入选。"""
    return pd.DataFrame([
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=-15.0),   # 入选（绝对值 15）
        dict(_base(), 物料名称="自动包玉米粒", 偏差数量=-8.0),     # 不入选（绝对值 8）
        dict(_base(), 车间="二车间", 物料名称="自动包玉米粒", 偏差数量=-20.0),  # 入选
    ])


@pytest.fixture
def board(qapp):
    dlg = AutoPackageDeviationDialog(_df(), None)
    yield dlg
    dlg.deleteLater()


def _col(table, j):
    return [table.item(i, j).text() for i in range(table.rowCount())]


# ---------------------------------------------------------------- 筛选口径
def test_shows_only_big_auto_package_rows(board):
    """只显示「自动包 + 偏差数量绝对值 > 10kg」的行：绝对值口径入选正负偏差，
    边界 10 不入选、非自动包不入选。"""
    names = _col(board.table_view, _J)
    flags = _col(board.table_view, _flag)
    assert names == ["自动包玉米粒"] * 4, \
        "应只显示 4 行（15 / -15 / 10.0001 / 二车间20），8 / 10 / 30 / NaN 行都不得入选"
    assert set(flags) == {"是"}
    devs = _col(board.table_view, _dq)
    assert all(abs(float(v)) > AUTO_PKG_DEVIATION_LIMIT_KG for v in devs), \
        "显示出来的偏差数量绝对值都必须大于 10kg"


def test_negative_deviation_included(qapp):
    """负偏差同样按绝对值判断：绝对值>10 的负偏差入选，绝对值<10 的负偏差不入选。"""
    d = AutoPackageDeviationDialog(_df_neg(), None)
    assert d.table_view.rowCount() == 2, "应只有 -15 与 -20 入选"
    devs = _col(d.table_view, _dq)
    assert abs(float(devs[0])) == 15.0, "入选的负偏差是绝对值 15 的那行"
    assert abs(float(devs[1])) == 20.0, "入选的负偏差是绝对值 20 的那行"
    d.deleteLater()


def test_boundary_not_included(qapp):
    """偏差数量绝对值恰好等于阈值（10kg）不入选（口径是严格大于）。"""
    d = AutoPackageDeviationDialog(_df(), None)
    assert d.table_view.rowCount() == 4, "偏差数量绝对值=10 的行不得入选"
    d.deleteLater()


def test_workshop_filter(qapp):
    """车间筛选：只显示所选车间的行。"""
    d = AutoPackageDeviationDialog(_df(), None)
    d.cmb_workshop.setCurrentText("二车间")
    d._on_workshop_changed()
    assert d.table_view.rowCount() == 1
    assert d.table_view.item(0, _ws).text() == "二车间"
    assert d.table_view.item(0, _flag).text() == "是"
    d.deleteLater()


def test_empty_source_marks(qapp, monkeypatch):
    """没有数据要明确告诉用户，不静默返回空。"""
    shown = []
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: shown.append(a[2])))
    d = AutoPackageDeviationDialog(pd.DataFrame(), None)
    assert shown and "暂无数据" in shown[0]
    assert d.table_view.rowCount() == 0
    d.deleteLater()


def test_missing_deviation_column_does_not_crash(qapp):
    """主表缺「偏差数量」列时不报错，直接给出空态提示。"""
    df = _df().drop(columns=["偏差数量"])
    d = AutoPackageDeviationDialog(df, None)
    assert d.table_view.rowCount() == 0
    d.deleteLater()


def test_rows_and_stats_consistent(qapp):
    """看板显示的行与纯函数口径一致（计数/合计同源，数与板对得上）。"""
    rows = compute_auto_package_deviation_rows(_df())
    assert len(rows) == 4
    assert list(rows["偏差数量"]) == [15.0, -15.0, 10.0001, 20.0]
    total = round(float(rows["偏差数量"].astype(float).sum()), 4)
    assert total == 30.0001, "偏差数量合计（15 + (-15) + 10.0001 + 20）"
    d = AutoPackageDeviationDialog(_df(), None)
    assert d.table_view.rowCount() == len(rows), \
        "看板行数必须与纯函数口径一致（避免数与板对不上）"
    d.deleteLater()
