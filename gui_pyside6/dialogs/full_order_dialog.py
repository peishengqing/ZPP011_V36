# -*- coding: utf-8 -*-
"""完整订单弹窗（v44.18）。

由主表行右键「📜 查看完整订单」打开。

业务场景（裴哥 2026-12-01）：某订单+物料没有耗用数据时，分不清是
"漏投"还是"本来就不用投"。SAP 导入的是订单全组件行，所以本弹窗
直接按「流程订单」从主表拉出该订单全部物料行，对照即可判断：
右键那行的物料在清单里但无耗用 → 漏投嫌疑；不在清单里 → 不用投。

纯查看，不改任何数据。口径边界：只覆盖本次 SAP 导入范围内
（订单全组件）的物料行；导入范围外的行不显示。
"""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QHBoxLayout,
                               QTableWidget, QTableWidgetItem,
                               QHeaderView, QPushButton, QAbstractItemView)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont

from gui_pyside6.components import dialog_chrome


# 展示列 → 主表候选列名（按序取第一个存在的；与 data_frame_model 既有兜底口径一致）
_DISPLAY_COLS = [
    ("物料编码", ("物料编码", "物料号", "组件物料号", "code")),
    ("物料名称", ("物料名称", "物料描述", "物料")),
    ("单位", ("基本单位", "单位")),
    ("定额数量", ("数量-定额", "定额", "定额数量")),
    ("实际数量", ("数量-实际", "实际", "实际数量")),
    ("净偏差数量", ("净偏差数量", "偏差数量")),
    ("偏差原因", ("备注原因", "备注")),
]


def _pick(columns, candidates):
    """返回 candidates 中第一个存在于 columns 的列名；都不存在返回 None。"""
    return next((c for c in candidates if c in columns), None)


def _fmt(v):
    """数值列展示：None/NaN → 空；整数去掉 .0。"""
    if v is None:
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        s = str(v).strip()
        return s if s.lower() not in ("nan", "none", "") else ""
    if f != f:  # NaN
        return ""
    return str(int(f)) if f == int(f) else f"{f:g}"


class FullOrderDialog(QDialog):
    """完整订单视图：该流程订单下全部物料行 + 右键行高亮 + 在清单判定。"""

    def __init__(self, order_key, target_material, df, target_name="", parent=None):
        """
        order_key: 流程订单号（str）。
        target_material: 右键行物料标识（物料编码，用于高亮与在清单判定）。
        target_name: 右键行物料名称（仅横幅展示用，有值时显示「名称（编码）」；
                     判定口径不变，仍按物料编码匹配）。
        df: 主表全量 DataFrame（source_model）。
        """
        super().__init__(parent)
        self._df = df
        self._target = str(target_material or "").strip()
        self._target_name = str(target_name or "").strip()
        dialog_chrome.apply(self, dialog_chrome.TIER_LARGE, "完整订单", str(order_key))
        self._build(str(order_key))

    # ---------------------------------------------------------- #
    @property
    def _target_disp(self):
        """横幅目标物料展示：有名称时「名称（编码）」，否则纯编码。"""
        if self._target_name and self._target:
            return f"{self._target_name}（{self._target}）"
        return self._target_name or self._target

    def _order_rows(self, order_key):
        """按「流程订单」列过滤同订单全部行；列缺失时回退 data_id 4 段式。"""
        df = self._df
        if df is None or getattr(df, "empty", True):
            return []
        cols = list(df.columns)
        po_col = next((c for c in ("流程订单", "process_order") if c in cols), None)
        if po_col is not None:
            mask = df[po_col].astype(str).str.strip() == order_key.strip()
            return df[mask].to_dict("records")
        # 回退：data_id 4 段（工厂|日期|流程订单|物料编码）取第 3 段
        if "data_id" in cols:
            part = order_key.strip()
            return [r for r in df.to_dict("records")
                    if len(str(r.get("data_id", "")).split("|")) == 4
                    and str(r["data_id"]).split("|")[2] == part]
        return []

    def _build(self, order_key):
        rows = self._order_rows(order_key)
        cols = list(self._df.columns) if self._df is not None else []
        picked = {label: _pick(cols, cands) for label, cands in _DISPLAY_COLS}
        headers = [label for label, _ in _DISPLAY_COLS if picked[label]]

        layout = QVBoxLayout(self)

        # 顶部结论横幅：右键物料是否在本订单清单里 + 定额判定
        code_col = picked.get("物料编码")
        std_col = picked.get("定额数量")
        target_rows = ([r for r in rows
                        if str(r.get(code_col, "")).strip() == self._target]
                       if (self._target and code_col) else [])
        if self._target and code_col and not target_rows:
            # 目标物料行确实不在本订单物料里（右键来源异常或主表无物料编码列）
            banner_text = (f"ℹ️ 物料「{self._target_disp}」未在本订单清单中"
                           f"（共 {len(rows)} 个组件）—— 该订单本来不用投此料")
            b_bg, b_fg = "rgba(52,152,219,.12)", "rgb(41,128,185)"
        elif self._target and code_col:
            # 目标物料在清单内：看定额 → 定额>0 且无耗用 = 漏投嫌疑（绿色）；定额=0 = 不用投（蓝色）
            std_val = target_rows[0].get(std_col) if std_col else None
            try:
                has_std = std_val is not None and float(std_val) > 0
            except (TypeError, ValueError):
                has_std = False
            verdict = "定额 > 0，无耗用即漏投嫌疑" if has_std else "定额 = 0，属于不用投"
            banner_text = (f"✅ 物料「{self._target_disp}」在本订单清单中"
                           f"（共 {len(rows)} 个组件）—— {verdict}")
            b_bg, b_fg = ("rgba(46,204,113,.12)", "rgb(39,174,96)") if has_std \
                else ("rgba(52,152,219,.12)", "rgb(41,128,185)")
        else:
            banner_text = f"本订单共 {len(rows)} 个组件物料行（全组件口径）"
            b_bg, b_fg = "rgba(120,120,120,.10)", "rgb(90,90,90)"
        self._banner = QLabel(banner_text)
        self._banner.setWordWrap(True)
        self._banner.setStyleSheet(
            f"QLabel{{padding:8px;font-weight:bold;font-size:12px;"
            f"border-radius:4px;background:{b_bg};color:{b_fg}}}")
        layout.addWidget(self._banner)

        # 主体表格
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(table, 1)

        hit_bg = QColor(255, 243, 205)
        hit_font = QFont("Microsoft YaHei", 9, QFont.Bold)
        for r in rows:
            i = table.rowCount()
            table.insertRow(i)
            is_hit = picked.get("物料编码") and \
                str(r.get(picked["物料编码"], "")).strip() == self._target
            for j, label in enumerate(headers):
                txt = _fmt(r.get(picked[label]))
                item = QTableWidgetItem(txt)
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter
                                       if label in ("物料名称", "偏差原因")
                                       else Qt.AlignRight | Qt.AlignVCenter)
                if is_hit:
                    item.setBackground(hit_bg)
                    item.setFont(hit_font)
                table.setItem(i, j, item)
        if not rows:
            self._banner.setText(
                f"⚠️ 本次导入范围内未找到流程订单 {order_key} 的物料行"
                f"（口径=本次 SAP 导入范围；若源数据确含该订单请检查导入筛选条件）")

        # 底部口径标注
        note = QLabel(
            f"本视图 = 本次 SAP 导入范围内流程订单 {order_key} 的全部物料行"
            f"（共 {len(rows)} 行，全组件口径）；导入范围外的物料行不显示。")
        note.setStyleSheet("QLabel{color:rgb(120,120,120);padding:2px;}")
        note.setWordWrap(True)
        layout.addWidget(note)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close_btn)
        layout.addLayout(row)
