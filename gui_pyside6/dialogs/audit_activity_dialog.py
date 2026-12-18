# -*- coding: utf-8 -*-
"""审核操作记录弹窗（v44.59）。

读 audit.db 三张已有表（read_status / quarantine_records / deviation_history），
按时间倒序列出最近的已读/未读、隔离/放回、数据变更操作，并在顶部给出审核进度
计数。只读，不改库。
"""
import csv
import io

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QAbstractItemView,
    QFileDialog, QMessageBox,
)

from core import audit_activity as aa
from gui_pyside6.components import dialog_chrome

_KIND_LABEL = {
    "read": "已读", "unread": "未读", "quarantine": "隔离",
    "restore": "放回", "change": "变更",
}


class AuditActivityDialog(QDialog):
    """审核操作记录 / 审核进度。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        dialog_chrome.apply(self, dialog_chrome.TIER_LARGE,
                            "审核操作记录", "最近操作 · 审核进度")
        self._rows = []
        self._shown = []
        self._build()
        self._reload()

    def _build(self):
        layout = QVBoxLayout(self)

        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        top = QHBoxLayout()
        top.addWidget(QLabel("类型"))
        self.kind_combo = QComboBox()
        for key, label in (("", "全部"), ("read", "已读"), ("unread", "未读"),
                           ("quarantine", "隔离"), ("restore", "放回"),
                           ("change", "变更")):
            self.kind_combo.addItem(label, key)
        self.kind_combo.currentIndexChanged.connect(lambda _: self._reload())
        top.addWidget(self.kind_combo)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜 data_id / 内容")
        self.search.textChanged.connect(lambda _: self._filter())
        top.addWidget(self.search, 1)
        export_btn = QPushButton("导出 CSV")
        export_btn.clicked.connect(self._export)
        top.addWidget(export_btn)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        top.addWidget(close_btn)
        layout.addLayout(top)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["时间", "类型", "data_id", "内容"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

    # ------------------------------------------------------------------ 数据
    def _reload(self):
        prog = aa.progress_summary()
        self.summary.setText(
            "已读 %d · 未读 %d · 隔离中 %d · 已放回 %d · 变更 %d 笔"
            % (prog.get("read", 0), prog.get("unread", 0), prog.get("quarantine", 0),
               prog.get("restored", 0), prog.get("changes", 0)))
        kind = self.kind_combo.currentData() or ""
        self._rows = aa.recent_activity(limit=1000, kind=kind)
        self._filter()

    def _filter(self):
        kw = self.search.text().strip().lower()
        rows = self._rows
        if kw:
            rows = [r for r in rows
                    if kw in str(r.get("data_id", "")).lower()
                    or kw in str(r.get("detail", "")).lower()]
        self._shown = list(rows)
        self._fill_table(self._shown)

    def _fill_table(self, rows):
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [
                r.get("time", ""),
                _KIND_LABEL.get(r.get("kind", ""), r.get("kind", "")),
                r.get("data_id", ""),
                r.get("detail", ""),
            ]
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        self.table.resizeColumnsToContents()

    def _export(self):
        if not self._shown:
            QMessageBox.information(self, "导出 CSV", "当前没有可导出的操作记录。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出审核操作记录", "审核操作记录.csv", "CSV 文件 (*.csv)")
        if not path:
            return
        try:
            with io.open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["时间", "类型", "data_id", "内容"])
                for r in self._shown:
                    w.writerow([
                        r.get("time", ""),
                        _KIND_LABEL.get(r.get("kind", ""), r.get("kind", "")),
                        r.get("data_id", ""),
                        r.get("detail", ""),
                    ])
            QMessageBox.information(self, "导出 CSV", f"已导出到：\n{path}")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "导出失败", f"导出出错：{e}")
