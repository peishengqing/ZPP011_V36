# -*- coding: utf-8 -*-
"""
auto_package_deviation_dialog.py — 自动包偏差看板

口径（2026-12-13 裴哥确认）：自动包是散货食物类物料（物料名称含「自动包」），
本视图看**自动包物料自身的偏差数量（kg）超过阈值**——跟翻箱守恒看板无关：
翻箱看的是「投入产出」净含量守恒差额KG，本视图看物料自身偏差数量，两处口径不混淆。

数据来源：主表 dev_df（mw._get_master_df()），行级筛选：
    物料名称含「自动包」且「偏差数量」 > AUTO_PKG_DEVIATION_LIMIT_KG（默认 10kg）。
偏差数量 / 偏差率(%) / 偏差金额(含税) 由主表 bias_calculator 统一算出，本模块不重复计算。

与同族翻箱守恒看板（flip_check_dashboard_dialog）的纪律一致：
- 只做筛选，不自己算偏差（偏差数量来自主表，口径单一来源）；
- 不引入翻箱的守恒函数，避免与翻箱口径混用（历史口径事故 v43.183 / v43.323 要求任何改动都走单一来源）；
- 空数据、缺必要列都要明确告诉用户，不静默返回空。
"""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHeaderView,
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from gui_pyside6.utils.board_empty_hint import NO_DATA_TEXT, set_empty_hint
from gui_pyside6.utils.row_number_gutter import enable_row_numbers
from gui_pyside6.utils.board_layouts import BoardLayoutManager, open_board_column_order
from gui_pyside6.widgets.toast import toast
from gui_pyside6.components import dialog_chrome
from utils.theme_manager import Thm

# 看板统一美化（v43.299 方案C）
try:
    from gui_pyside6.widgets.board_visual import apply_board_visual
except Exception:
    apply_board_visual = None

# 自动包偏差阈值（kg）：用户口径「偏差大于 10kg」，按**绝对值**判定（正负偏差都算）。
# 默认固定；以后要可调就加配置项，界面提示与筛选都读这一处，避免口径漂移。
AUTO_PKG_DEVIATION_LIMIT_KG = 10.0


def _is_deviation_over_limit(dev_qty):
    """偏差数量绝对值是否超过阈值（逐元素判定，返回同形状布尔 Series）。

    None / NaN / 非数值 → False（不判为超过）；口径是绝对值 > 阈值，正负偏差都算。
    （pandas 3.0 的 astype 要求显式 errors 参数，用 ignore 让非数值转成 NaN 再判。）
    """
    num = dev_qty.astype(float, errors="ignore")
    return (num.abs() > AUTO_PKG_DEVIATION_LIMIT_KG) & num.notna()


def _records_of(rows):
    """行容器 → dict 列表：本环境 pandas 迭代 DataFrame 会 yield 列名而不是行，
    必须显式转记录（与现有看板同款做法）。"""
    if hasattr(rows, "to_dict"):
        return rows.to_dict("records")
    return list(rows)


# 表头名与主表列名对齐：主表列是「偏差数量」，表头显示为「偏差数量(kg)」。
_HEADER_ALIAS = {"偏差数量(kg)": "偏差数量"}

# 自动包识别：物料名称含「自动包」（散货食物类物料）。
_AUTO_PKG_KEYWORD = "自动包"

# 主表列候选：set_data 时只保留存在的列；「偏差数量」缺失则无数据（无偏差无从判断）。
_COL_CANDIDATES = [
    "订单日期", "流程订单", "工厂", "工厂名称", "车间",
    "产品物料描述", "物料编码", "物料名称", "单位",
    "定额", "实际", "偏差数量", "偏差率(%)", "偏差金额(含税)", "备注",
]

# 表头：物料自身偏差视角，自动包标识列放表尾（与翻箱看板同款：新列只追加在表尾）
_HEADERS = ["订单日期", "流程订单", "工厂", "车间", "产品物料描述", "物料编码",
            "物料名称", "单位", "定额", "实际", "偏差数量(kg)", "偏差率(%)",
            "偏差金额(含税)", "备注", "是否自动包"]

_TABLE_WIDTHS = [90, 100, 90, 70, 240, 120, 200, 60, 90, 90, 130, 110, 160, 200, 110]

# 视图列顺序长久记忆（与翻箱/偏差率预警等看板同款 board_layouts.json 机制）
BOARD_KEY = "auto_package_deviation"
BOARD_TITLE = "自动包偏差看板"


def compute_auto_package_deviation_rows(df):
    """主表 → 自动包偏差超过阈值的行（行级，一物料一行），供看板渲染与计数共用。

    口径：物料名称含「自动包」且「偏差数量」绝对值 > AUTO_PKG_DEVIATION_LIMIT_KG
    （正负偏差都算）；缺「偏差数量」列时返回空表（由调用方给出空态提示），不做其它换算。
    """
    if df is None or df.empty:
        return df.iloc[0:0].copy()
    miss = [c for c in ("物料名称", "偏差数量") if c not in df.columns]
    if miss:
        return df.iloc[0:0].copy()
    sub = df.copy()
    name_mask = sub["物料名称"].astype(str).str.contains(_AUTO_PKG_KEYWORD, na=False)
    dev_mask = _is_deviation_over_limit(sub["偏差数量"])
    selected = name_mask & dev_mask
    rows = sub.loc[selected].copy()
    rows["是否自动包"] = "是" if name_mask[selected].any() else "否"
    return rows


class AutoPackageDeviationDialog(QDialog):
    """自动包偏差看板：自动包类物料（物料名称含「自动包」）的偏差数量绝对值 > 阈值（kg）。"""

    BOARD_KEY = BOARD_KEY
    BOARD_TITLE = BOARD_TITLE

    def __init__(self, df, main_window, parent=None):
        super().__init__(parent)
        dialog_chrome.apply(self, dialog_chrome.TIER_BOARD, BOARD_TITLE,
                            "偏差数量绝对值 > %gkg" % AUTO_PKG_DEVIATION_LIMIT_KG)
        self.main_window = main_window
        self.original_df = df.copy() if df is not None else None
        self._workshop_filter = "全部"
        self._workshop_col = None
        self._rows = []        # 筛选后的行（含「是否自动包」列）
        self._all_rows = []    # 全量筛选行（用于车间下拉）
        self._build_ui()
        self._load(df)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # 顶部口径说明（f-string：文本里有「偏差率(%)」这类 % 字面量，不能与 % 格式化混用）
        _lim = AUTO_PKG_DEVIATION_LIMIT_KG
        tip = QLabel(
            f"自动包（物料名称含「自动包」的散货食物类物料）的偏差数量绝对值超过 <b>{_lim:g}kg</b>"
            " 的记录。"
            "<br>"
            f"偏差数量 / 偏差率(%) / 偏差金额(含税) 由主表统一算出；本视图只按「自动包 + 偏差数量绝对值 > "
            f"{_lim:g}kg」筛行，与翻箱守恒看板（投入产出净含量KG）口径无关。"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color:%s; font-size:12px;" % Thm.color("textMuted"))
        layout.addWidget(tip)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)

        top.addWidget(QLabel("车间:"))
        self.cmb_workshop = QComboBox()
        self.cmb_workshop.setMinimumWidth(120)
        self.cmb_workshop.currentTextChanged.connect(self._on_workshop_changed)
        top.addWidget(self.cmb_workshop)

        self.lbl_count = QLabel("")
        self.lbl_count.setStyleSheet("color:%s; font-weight:bold;" % Thm.color("text"))
        top.addSpacing(12)
        top.addWidget(self.lbl_count)

        self.btn_export = QPushButton("导出当前视图")
        self.btn_export.clicked.connect(self._on_export)
        top.addWidget(self.btn_export)

        self.btn_col_order = QPushButton("☰ 列顺序")
        self.btn_col_order.setToolTip("调整当前视图表的列显示顺序并长久保存（也可以直接拖动表头改变）")
        self.btn_col_order.clicked.connect(self._open_column_order)
        top.addWidget(self.btn_col_order)

        layout.addLayout(top)

        # 主表
        self.table_view = self._make_table(_HEADERS, _TABLE_WIDTHS)
        self._restore_saved_column_order()
        layout.addWidget(self.table_view, 1)

    def _restore_saved_column_order(self):
        """把保存的列顺序恢复一次（幂等；QTableWidget 行重建不挪列，刷新后补做保险）。"""
        try:
            saved = BoardLayoutManager.load_board_order(BOARD_KEY)
            if saved:
                BoardLayoutManager.restore_column_order(self.table_view, saved)
        except Exception:
            import traceback
            traceback.print_exc()

    def _open_column_order(self):
        if open_board_column_order(self, self.table_view, BOARD_KEY, BOARD_TITLE, None):
            toast("列顺序已更新并保存", parent=self)

    def _make_table(self, headers, widths):
        t = QTableWidget()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        enable_row_numbers(t)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setAlternatingRowColors(True)
        t.setSortingEnabled(True)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setSectionsMovable(True)   # v44.26 同款：表头可拖动（拖动即落盘）
        hh.setStretchLastSection(True)
        for j, w in enumerate(widths):
            t.setColumnWidth(j, w)
        return t

    # ------------------------------------------------------------------ 数据
    def _load(self, df):
        if df is None or df.empty:
            # 与同族翻箱看板一致：先明确提示，再给出空表空态。
            QMessageBox.information(self, "提示", "暂无数据，请先分析")
            self._rows = []
            self._all_rows = []
            set_empty_hint(self.table_view, NO_DATA_TEXT)
            return
        miss = [c for c in ("偏差数量", "物料名称") if c not in df.columns]
        if miss:
            self._rows = []
            self._all_rows = []
            set_empty_hint(self.table_view, "主表缺少必要列: %s，无法判断自动包偏差"
                           % ", ".join(miss))
            return

        sub = df.copy()
        name_mask = sub["物料名称"].astype(str).str.contains(_AUTO_PKG_KEYWORD, na=False)
        dev_mask = _is_deviation_over_limit(sub["偏差数量"])
        selected = name_mask & dev_mask
        rows = sub.loc[selected].copy()
        rows["是否自动包"] = "是" if name_mask[selected].any() else "否"
        self._all_rows = rows
        self._init_workshop_combo()
        self._apply_filter()

    def _init_workshop_combo(self):
        wss = sorted({r.get("车间", "") for r in _records_of(self._all_rows)
                      if not str(r.get("车间", "")).strip() in ("", "全部")})
        self.cmb_workshop.blockSignals(True)
        self.cmb_workshop.clear()
        self.cmb_workshop.addItem("全部")
        for w in wss:
            self.cmb_workshop.addItem(w)
        self.cmb_workshop.blockSignals(False)

    def _on_workshop_changed(self, *_):
        self._workshop_filter = self.cmb_workshop.currentText()
        self._apply_filter()

    def _apply_filter(self):
        records = _records_of(self._all_rows)
        if self._workshop_filter == "全部":
            self._rows = list(records)
        else:
            self._rows = [r for r in records
                          if str(r.get("车间", "")) == self._workshop_filter]
        self._refresh_tables()
        self._refresh_count_label()

    def _refresh_tables(self):
        self._fill_table(self._rows)
        total = len(self._all_rows)
        if self._rows:
            set_empty_hint(self.table_view, "")
        else:
            set_empty_hint(self.table_view, "" if total else NO_DATA_TEXT)
        # 空表写清为什么空（只有「筛没了」和「本来就没数据」两种）。
        if not self._rows and total:
            set_empty_hint(self.table_view,
                           "没有符合条件的记录（自动包且偏差数量绝对值 > %gkg）\n"
                           "请把上方的「车间」切回「全部」。"
                           % AUTO_PKG_DEVIATION_LIMIT_KG)
        # v44.26 同款：行重建不挪列序，每次刷新后补一次恢复做保险
        self._restore_saved_column_order()

    def _refresh_count_label(self):
        self.lbl_count.setText(
            "共 %d 条（自动包物料，偏差数量绝对值 > %gkg）"
            % (len(self._rows), AUTO_PKG_DEVIATION_LIMIT_KG))

    def _fill_table(self, rows):
        records = _records_of(rows)
        if not records:
            return
        table = self.table_view
        # 本环境 PySide6 下 setItem 不会自动增加行，须先 setRowCount（与翻箱看板同款）
        table.setRowCount(len(records))
        for i, r in enumerate(records):
            values = [r.get(_HEADER_ALIAS.get(col, col), "") for col in _HEADERS]
            values[-1] = r.get("是否自动包", "")
            for j, v in enumerate(values):
                item = QTableWidgetItem(str(v))
                if isinstance(v, float) and (v is not None and (v < 0 or v > 1e6)):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(i, j, item)

    # ------------------------------------------------------------------ 导出
    def _on_export(self):
        rows = self._rows
        if not rows:
            QMessageBox.information(self, "提示", "当前视图无数据")
            return
        try:
            import pandas as pd
            from PySide6.QtWidgets import QFileDialog
            default = os.path.join(os.path.expanduser("~"), "Desktop",
                                   "自动包偏差看板导出.xlsx")
            path, _ = QFileDialog.getSaveFileName(self, "导出当前视图", default,
                                                   "Excel (*.xlsx)")
            if not path:
                return
            pd.DataFrame(rows, columns=_HEADERS).to_excel(path, index=False)
            QMessageBox.information(self, "已导出", "已导出 %d 行到:\n%s" % (len(rows), path))
        except Exception as e:
            import traceback
            traceback.print_exc()
            QMessageBox.critical(self, "导出失败", str(e))

    def _record_for_tab(self):
        """单表视图的导出键，返回列列表（与表头一致）。"""
        return list(_HEADERS)
