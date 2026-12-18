# -*- coding: utf-8 -*-
"""跨月偏差月度总览弹窗（v44.59）。

从 monthly_archive.db 读归档，按业务月出一张全物料总览：本月峰值/期末 + 上月峰值
+ 环比方向（新增 / 扩大 / 收敛 / 持平 / 消失）。数据口径全在纯函数
core.monthly_archive.monthly_overview（可单测）。
"""
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton,
    QTableWidget, QTableWidgetItem, QAbstractItemView,
)

from core import monthly_archive as ma
from core import monthly_archive_store as store
from gui_pyside6.components import dialog_chrome

_COLS = ["工厂", "物料编码", "物料名称", "本月峰值", "本月期末",
         "上月峰值", "环比变化", "趋势", "被修正"]


def _fmt(v):
    if v is None:
        return "—"
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError):
        return str(v)


class MonthlyOverviewDialog(QDialog):
    """跨月偏差月度总览（全部物料 + 环比上月）。"""

    def __init__(self, parent=None, main_window=None, initial_month=None):
        super().__init__(parent)
        self.main_window = main_window
        self._initial_month = initial_month
        self._data = None
        self._rows = []
        dialog_chrome.apply(self, dialog_chrome.TIER_LARGE,
                            "跨月偏差月度总览", "全部物料 · 环比上月")
        self._build()
        self._reload_factories()

    # ------------------------------------------------------------------ UI
    def _build(self):
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("工厂"))
        self.fac_combo = QComboBox()
        self.fac_combo.currentTextChanged.connect(lambda _: self._reload_months())
        top.addWidget(self.fac_combo)
        top.addWidget(QLabel("业务月"))
        self.month_combo = QComboBox()
        self.month_combo.currentTextChanged.connect(lambda _: self._reload_table())
        top.addWidget(self.month_combo)
        top.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        top.addWidget(close_btn)
        layout.addLayout(top)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.table = QTableWidget(0, len(_COLS))
        self.table.setHorizontalHeaderLabels(_COLS)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self._on_double_click)
        layout.addWidget(self.table, 1)

    # ------------------------------------------------------------------ 数据
    def _reload_factories(self):
        try:
            facs = store.list_factories()
        except Exception:  # noqa: BLE001 — 空库/坏库按无数据处理
            facs = []
        self.fac_combo.blockSignals(True)
        self.fac_combo.clear()
        self.fac_combo.addItem("", "")
        for f in facs:
            self.fac_combo.addItem(f, f)
        self.fac_combo.blockSignals(False)
        self._reload_months()

    def _reload_months(self):
        fac = self.fac_combo.currentData() or ""
        try:
            rows = store.load_archive(factory=fac)
        except Exception:  # noqa: BLE001
            rows = []
        months = ma.overview_months(rows)
        self.month_combo.blockSignals(True)
        self.month_combo.clear()
        for m in months:
            self.month_combo.addItem(m, m)
        if months:
            want = self._initial_month if self._initial_month in months else months[-1]
            self.month_combo.setCurrentIndex(months.index(want))
        self.month_combo.blockSignals(False)
        self._reload_table()

    def _reload_table(self):
        fac = self.fac_combo.currentData() or ""
        month = self.month_combo.currentData() or self.month_combo.currentText()
        try:
            rows = store.load_archive(factory=fac)
        except Exception:  # noqa: BLE001
            rows = []
        if not month:
            self._data = None
            self._rows = []
            self.summary_label.setText(
                "暂无归档数据：请先在「跨月偏差趋势看板」点一次「回填归档」。")
            self._fill_table([])
            return
        self._data = ma.monthly_overview(rows, month, factory=fac)
        self._rows = self._data.get("items", [])
        s = self._data.get("summary", {})
        prev = self._data.get("prev_month")
        self.summary_label.setText(
            "%s 共 %d 个物料　·　扩大 %d ｜ 收敛 %d ｜ 新增 %d ｜ 持平 %d ｜ 消失 %d"
            "　·　对比上月：%s"
            % (month, s.get("count", 0), s.get("expanded", 0), s.get("converged", 0),
               s.get("new", 0), s.get("flat", 0), s.get("gone", 0), prev or "（无）"))
        self._fill_table(self._rows)

    def _fill_table(self, items):
        self.table.setRowCount(len(items))
        for i, it in enumerate(items):
            delta = it.get("delta_peak")
            vals = [
                it.get("factory", ""), it.get("material_code", ""),
                it.get("material_name", ""), _fmt(it.get("peak_dev")),
                _fmt(it.get("period_dev")), _fmt(it.get("prev_peak")),
                "—" if delta is None else ("%+g" % delta),
                it.get("trend", ""), "是" if it.get("corrected") else "",
            ]
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        self.table.resizeColumnsToContents()

    def _on_double_click(self, index):
        if self.main_window is None or index is None:
            return
        row = index.row()
        if row < 0 or row >= len(self._rows):
            return
        code = self._rows[row].get("material_code", "")
        try:
            from gui_pyside6.dialogs.trend_dialog import TrendDialog
            TrendDialog(owner=self.main_window, initial_material=code).exec()
        except Exception:  # noqa: BLE001 — 双击打不开趋势不影响总览
            pass
