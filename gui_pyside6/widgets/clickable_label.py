# -*- coding: utf-8 -*-
"""可点击的标签（v44.39）。

状态栏常驻的「分析」标签既是信息，也是「分析耗时趋势」的入口：点它打开趋势看板。
只用 QLabel 原有的样式规则（QLabel#objectName），不换控件类型，主题 QSS 照旧生效。
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel


class ClickableLabel(QLabel):
    """鼠标左键在标签上按下并松开时发出 ``clicked``；悬停显示手型光标。"""

    clicked = Signal()

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._pressed = False
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        self._pressed = event.button() == Qt.LeftButton
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        inside = self.rect().contains(event.position().toPoint())
        if self._pressed and event.button() == Qt.LeftButton and inside:
            self._pressed = False
            self.clicked.emit()
        elif event.button() == Qt.LeftButton:
            self._pressed = False
        super().mouseReleaseEvent(event)
