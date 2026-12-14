# -*- coding: utf-8 -*-
"""未读概览第 7 行「自动包偏差」未读口径回归（v44.49）。

裴哥 2026-12-14 报障「未读概览的数据没有变」：未读概览弹窗 7 行里前 6 行全是
未读口径（_read==0），唯独自动包偏差这行原来数**全部**偏差>10kg 的行数——
把看板里的行全标已读后数字纹丝不动，与其它行行为不一致。

v44.49 修法：_auto_package_deviation_stats 计数改未读口径（_read==0 的自动包
偏差行数），缺 _read 列的旧数据路径退回总数；合计仍按全部入选行算（口径
说明用的量，不随已读变动）。本文件钉死这三件事 + 标注文案「未读·偏差超10kg」。
"""
import os
import sys

import pandas as pd

ROOT = os.path.abspath(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)

from gui_pyside6.controllers.dashboard_controller import (  # noqa: E402
    DashboardController,
)


def _stats(df):
    """_auto_package_deviation_stats 是类方法，但不触碰 self.mw（纯取数），
    用 object() 做 mw 占位即可实例化。"""
    return DashboardController(object())._auto_package_deviation_stats(df)


def _rows():
    """5 行自动包偏差入选行（|偏差数量|>10kg），其中 2 行已读。"""
    return pd.DataFrame([
        {"物料名称": "自动包玉米粒", "偏差数量": 15.0, "_read": 0},
        {"物料名称": "自动包玉米粒", "偏差数量": -15.0, "_read": 1},
        {"物料名称": "自动包玉米粒", "偏差数量": 10.0001, "_read": 0},
        {"物料名称": "自动包玉米粒", "偏差数量": 20.0, "_read": 1},
        {"物料名称": "自动包玉米粒", "偏差数量": -12.0, "_read": 0},
    ])


def test_unread_count_only(qapp):
    """计数只数 _read==0 的行：5 入选行里 2 行已读 → 未读数 3。"""
    cnt, s = _stats(_rows())
    assert cnt == 3, "未读口径：_read==0 的 3 行（15 / 10.0001 / -12），已读 2 行不计"


def test_all_read_counts_zero(qapp):
    """全部标已读后未读数归零（用户实测的「数据没有变」必须能变到 0）。"""
    df = _rows()
    df["_read"] = 1
    cnt, _ = _stats(df)
    assert cnt == 0, "全已读 → 未读概览这行应归零，弹窗才能全清零"


def test_missing_read_col_falls_back_to_total(qapp):
    """缺 _read 列（旧数据路径未做已读体系）退回总数，行为不变。"""
    df = _rows().drop(columns=["_read"])
    cnt, s = _stats(df)
    assert cnt == 5, "缺 _read 列退回全部入选行数 5"
    assert s == 18.0001, "合计仍按全部入选行算（15-15+10.0001+20-12=18.0001）"


def test_sum_not_affected_by_read(qapp):
    """合计不随已读变动（口径说明量）：已读 2 行时合计仍是全部 5 行求和。"""
    cnt, s = _stats(_rows())
    assert s == 18.0001


def test_empty_returns_zero(qapp):
    assert _stats(pd.DataFrame()) == (0, 0.0)


def test_unread_label_suffix(qapp):
    """标注文案钉「未读·偏差超10kg」——数的是未读，不能只写「偏差超10kg」。"""
    src = open(os.path.join(ROOT, "gui_pyside6", "main_window.py"),
               encoding="utf-8").read()
    i = src.find('"label": "自动包偏差"')
    assert i != -1, "未读概览应含「自动包偏差」行"
    block = src[i:i + 200]
    assert '"suffix": "未读·偏差超10kg"' in block, \
        "第 7 行 suffix 必须是未读口径文案「未读·偏差超10kg」"
