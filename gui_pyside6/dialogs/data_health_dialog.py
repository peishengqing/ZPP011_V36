# -*- coding: utf-8 -*-
"""导入前数据体检弹窗（v44.58）。

把 analysis/data_health.py 的只读体检能力接到界面：选一张源 Excel → 体检 →
看体检分与逐项问题；可把 HTML 体检单另存。只读：不改源文件、不改数据、不触发分析。
"""
from __future__ import annotations

import datetime
import html as _html
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTextBrowser,
    QFileDialog, QMessageBox, QApplication,
)

from gui_pyside6.components import dialog_chrome

_LEVEL_TEXT = {"error": "阻断", "warn": "警告", "info": "提示"}


def _report_to_html(report):
    """把 check_file/check_dataframe 的报告渲染成 QTextBrowser 好读的 HTML。"""
    esc = _html.escape
    rows = []
    for c in report.get("checks", []):
        lv = _LEVEL_TEXT.get(c.get("level"), c.get("level", ""))
        rows.append(
            "<tr><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (esc(lv), esc(c.get("title", "")), esc(c.get("detail", "")))
        )
    if not rows:
        rows.append("<tr><td colspan='3'>未发现异常项。</td></tr>")
    verdict = "不建议直接分析" if report.get("blocking") else "可以继续分析"
    summary = report.get("summary") or {}
    return (
        "<p><b>%s</b>　（%s）</p>"
        "<p>体检分 <b>%s</b> / 100　·　数据行 %s　·　列数 %s　·　阻断 %s　·　警告 %s</p>"
        "<table border='1' cellspacing='0' cellpadding='4'>"
        "<tr><th>级别</th><th>检查项</th><th>说明</th></tr>%s</table>"
        "<p>体检只读：不修改源文件、不改数据、不触发分析。</p>"
        % (esc(verdict), esc(str(report.get("source", ""))),
           report.get("score", 0), f"{report.get('rows', 0):,}",
           report.get("columns", 0),
           summary.get("error", 0), summary.get("warn", 0),
           "".join(rows))
    )


class DataHealthDialog(QDialog):
    """导入前数据体检弹窗。"""

    def __init__(self, parent=None, main_window=None, file_path=None):
        super().__init__(parent)
        self.main_window = main_window
        self._report = None
        self._file = ""
        dialog_chrome.apply(self, dialog_chrome.TIER_LARGE,
                            "导入前数据体检", "只读 · 不触发分析")
        self._build()
        if file_path:
            self.run_check(file_path)

    # ------------------------------------------------------------------ UI
    def _build(self):
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.path_label = QLabel("尚未选择文件")
        self.path_label.setWordWrap(True)
        top.addWidget(self.path_label, 1)
        pick_btn = QPushButton("选择 Excel…")
        pick_btn.clicked.connect(self._pick)
        top.addWidget(pick_btn)
        self.current_btn = QPushButton("体检当前文件")
        self.current_btn.clicked.connect(self._check_current)
        self.current_btn.setEnabled(bool(self._current_file()))
        top.addWidget(self.current_btn)
        layout.addLayout(top)

        self.body = QTextBrowser()
        self.body.setOpenExternalLinks(False)
        self.body.setHtml(
            "<p>选一张 SAP 导出的耗用明细 Excel，点「体检」查看体检分与逐项问题。</p>")
        layout.addWidget(self.body, 1)

        btn_row = QHBoxLayout()
        self.export_btn = QPushButton("导出 HTML 体检单…")
        self.export_btn.clicked.connect(self._export_html)
        self.export_btn.setEnabled(False)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.export_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    # ------------------------------------------------------------------ 数据
    def _current_file(self):
        mw = self.main_window
        f = getattr(mw, "current_input_file", None) if mw is not None else None
        return f if f and os.path.isfile(f) else ""

    def _pick(self):
        start = os.path.dirname(self._current_file()) if self._current_file() else ""
        if not start:
            try:
                from config.paths import get_data_dir
                start = get_data_dir()
            except Exception:  # noqa: BLE001
                start = ""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择要体检的 Excel", start, "Excel 文件 (*.xlsx *.xls)")
        if path:
            self.run_check(path)

    def _check_current(self):
        f = self._current_file()
        if f:
            self.run_check(f)

    def run_check(self, path):
        """对 path 跑一次只读体检并刷新界面。返回 report（失败返回 None）。"""
        if not path:
            return None
        path = os.path.normpath(str(path))
        self._file = path
        self.path_label.setText(path)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            from analysis.data_health import check_file
            report = check_file(path)
        except Exception as e:  # noqa: BLE001 — 用户可见链路必须暴露错误
            self._report = None
            self.export_btn.setEnabled(False)
            self.body.setHtml(
                "<p>体检失败：%s</p>" % _html.escape(f"{type(e).__name__}: {e}"))
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self._report = report
        self.export_btn.setEnabled(True)
        self.body.setHtml(_report_to_html(report))
        return report

    # ------------------------------------------------------------------ 导出
    def _export_html(self):
        if not self._report:
            QMessageBox.information(self, "导出 HTML 体检单", "请先运行一次体检。")
            return
        from analysis.data_health import render_html
        stem = os.path.splitext(os.path.basename(self._file or "体检单"))[0]
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        default = f"体检单_{stem}_{ts}.html"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出 HTML 体检单", default, "HTML 文件 (*.html)")
        if not path:
            return
        report = self._report

        def _write(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write(render_html(report))

        try:
            from gui_pyside6.save_guard import safe_save
            saved = safe_save(self, path, _write, what="体检单")
            if saved:
                QMessageBox.information(self, "已导出", f"体检单已保存到：\n{saved}")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "导出失败", str(e))
