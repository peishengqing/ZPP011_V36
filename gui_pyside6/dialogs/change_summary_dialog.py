# -*- coding: utf-8 -*-
"""月报关账 / 一键 PDF / 变更摘要弹窗（v44.58）。

D2 变更摘要 / D3 本地只读 PDF / D4 月报关账的核心一直在 core（change_summary /
report_pdf / closing），v43.319 把 5 个看板顶部的变更摘要占位面板拆掉后入口就没了。
这里做成「分析」菜单下的独立弹窗，复用 gui_pyside6.utils.change_summary_panel
的处理逻辑 —— 不挂回看板顶部（当时为把表格空间还给数据），入口另给。
"""
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextBrowser, QFrame, QComboBox, QWidget,
)
from PySide6.QtCore import Qt

from gui_pyside6.components import dialog_chrome
from gui_pyside6.utils import change_summary_panel as _panel


class ChangeSummaryDialog(QDialog):
    """月报关账 + 变更摘要 + 本地只读 PDF 导出。"""

    def __init__(self, main_window=None, parent=None):
        # parent 必须是 QWidget 才能传给 QDialog；测试里 main_window 可能是裸桩
        super().__init__(parent if isinstance(parent, QWidget) else None)
        self.main_window = main_window
        dialog_chrome.apply(self, dialog_chrome.TIER_LARGE,
                            "月报关账与变更摘要", "本地只读 · 不推送")
        self._build()
        _panel._populate_months(self, self.month_combo)
        # 打开即算一次摘要（按需渲染图表，不外发）
        try:
            _panel._on_refresh(self, self.info, self.chart_labels)
        except Exception:  # noqa: BLE001 — 摘要失败不该阻止窗口打开
            pass

    def _build(self):
        layout = QVBoxLayout(self)

        month_row = QHBoxLayout()
        month_row.addWidget(QLabel("月报月份:"))
        self.month_combo = QComboBox()
        month_row.addWidget(self.month_combo)
        month_row.addStretch(1)
        layout.addLayout(month_row)

        btn_row = QHBoxLayout()
        self.refresh_btn = QPushButton("刷新摘要（按需渲染图表）")
        self.pdf_btn = QPushButton("导出 PDF（本地只读）")
        self.pdf_btn.setToolTip("导出为本地只读 PDF，系统不推送、不外发")
        self.close_month_btn = QPushButton("关账")
        self.close_month_btn.setToolTip("未完结清零后生成本月定稿；关账后锁定，再导出走修订版")
        btn_row.addWidget(self.refresh_btn)
        btn_row.addWidget(self.pdf_btn)
        btn_row.addWidget(self.close_month_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        self.info = QTextBrowser()
        self.info.setMaximumHeight(170)
        self.info.setOpenExternalLinks(False)
        layout.addWidget(self.info)

        charts = QHBoxLayout()
        self.chart_labels = {}
        for key in ("staircase", "progress", "trend"):
            lab = QLabel("（点「刷新摘要」后显示）")
            lab.setAlignment(Qt.AlignCenter)
            lab.setFrameShape(QFrame.Box)
            lab.setMinimumSize(200, 130)
            self.chart_labels[key] = lab
            charts.addWidget(lab)
        layout.addLayout(charts)

        self.refresh_btn.clicked.connect(
            lambda: _panel._on_refresh(self, self.info, self.chart_labels))
        self.pdf_btn.clicked.connect(
            lambda: _panel._on_export(self, self.info, self.chart_labels, self.month_combo))
        self.close_month_btn.clicked.connect(
            lambda: _panel._on_close(self, self.info, self.month_combo))
