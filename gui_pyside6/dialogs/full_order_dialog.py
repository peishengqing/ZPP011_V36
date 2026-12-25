# -*- coding: utf-8 -*-
"""完整订单弹窗（v44.18）。

由主表行右键「📜 查看完整订单」打开。

业务场景（裴哥 2026-12-01）：某订单+物料没有耗用数据时，分不清是
"漏投"还是"本来就不用投"。SAP 导入的是订单全组件行，所以本弹窗
直接按「流程订单」从主表拉出该订单全部物料行，对照即可判断：
右键那行的物料在清单里但无耗用 → 漏投嫌疑；不在清单里 → 不用投。

纯查看，不改任何数据（v44.20 起唯一例外：底部「添加为替代料配对」
走主表右键同一条 alt_controller 管道写 alt_pairs.json，需用户在
核对弹窗点「添加」才落库）。口径边界：只覆盖本次 SAP 导入范围内
（订单全组件）的物料行；导入范围外的行不显示。
"""
import json
import os

from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QHBoxLayout,
                               QTableWidget, QTableWidgetItem,
                               QHeaderView, QPushButton, QAbstractItemView,
                               QMessageBox)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont

from gui_pyside6.components import dialog_chrome
from gui_pyside6.widgets.toast import toast


# 展示列 → 主表候选列名（按序取第一个存在的；与 data_frame_model 既有兜底口径一致）
# v44.20：新增「订单类型」列（主表既有列名，source_guard 起即核心列；取值为
# ZPFX/ZPxx 等，翻箱守恒只认 ZPFX）。同订单内理论同一值，行上如实展示。
_DISPLAY_COLS = [
    # v44.51（裴哥 2026-12-25）：新增「产品物料号码/描述」两列，放在物料编码前面。
    # 候选列名与 data_frame_model 的 _product_code_cols 既有口径一致；主表缺列时
    # _pick 取不到 → 该列自动跳过，不影响既有 8 列。
    ("产品物料号码", ("产品物料号码", "产品物料号", "产品编码", "成品编码")),
    ("产品物料描述", ("产品物料描述", "产品物料名称")),
    ("产量", ("产量",)),
    ("物料编码", ("物料编码", "物料号", "组件物料号", "code")),
    ("物料名称", ("物料名称", "物料描述", "物料")),
    ("订单类型", ("订单类型",)),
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


def _alt_pairs_path():
    """替代料配置路径（与 alt_manager._get_config_path 同口径）。"""
    appdata = os.environ.get("APPDATA", os.path.expanduser("~"))
    return os.path.join(appdata, "ZPP011", "config", "alt_pairs.json")


def _alt_pair_exists(code_a, code_b):
    """alt_pairs.json 里是否已存在「两编码相同（A/B 任意顺序）」的配对。"""
    try:
        p = _alt_pairs_path()
        if not os.path.exists(p):
            return False
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False
    want = {str(code_a).strip(), str(code_b).strip()}
    for pair in data if isinstance(data, list) else []:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        try:
            ca = str(pair[0][1]).strip() if len(pair[0]) > 1 else str(pair[0]).strip()
            cb = str(pair[1][1]).strip() if len(pair[1]) > 1 else str(pair[1]).strip()
        except (IndexError, TypeError):
            continue
        if {ca, cb} == want and ca and cb:
            return True
    return False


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
        self._rows = rows  # v44.20：保留原始记录，供「添加为替代料配对」提取三元组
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
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)  # v44.20：支持框选多行
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._table = table  # v44.20：保留引用供「添加为替代料配对」读取选中行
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
                                       if label in ("产品物料描述", "物料名称", "订单类型", "偏差原因")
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
        alt_btn = QPushButton("➕ 添加为替代料配对（选中2行）")  # v44.20
        alt_btn.setToolTip("在本表选中恰好 2 行物料（编码不同）→ 提取 工厂/编码/名称 → 走核对弹窗写入替代料配对")
        alt_btn.clicked.connect(self._add_alt_pair_from_selection)
        row = QHBoxLayout()
        row.addWidget(alt_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        layout.addLayout(row)

    # ---------------------------------------------------------- #
    def _extract_triple(self, row_record):
        """从订单行记录提取 (工厂, 编码, 名称) 三元组，候选兜底与主表右键入口同口径。"""
        def get_col(*keys):
            for k in keys:
                v = row_record.get(k)
                if v is not None and str(v).strip():
                    return str(v).strip()
            return ""
        factory = get_col("工厂", "工厂名称", "plant", "factory")
        if factory == "云南达利-食品厂":
            factory = "1101"
        elif factory == "云南达利-饮料厂":
            factory = "1102"
        code = get_col("物料编码", "物料号", "code", "组件物料号")
        name = get_col("物料名称", "物料描述", "name", "物料")
        return (factory, code, name)

    def _add_alt_pair_from_selection(self):
        """v44.20：本弹窗选中恰好 2 行 → 提取三元组 → 走主表同一条核对管道写库。"""
        selected = sorted({i.row() for i in self._table.selectedIndexes()})
        if len(selected) != 2:
            QMessageBox.information(
                self, "添加替代料配对",
                "请在本表选中恰好 2 行（物料编码不同的两行）后再点添加。")
            return
        a_rec = self._rows[selected[0]]
        b_rec = self._rows[selected[1]]
        a = self._extract_triple(a_rec)
        b = self._extract_triple(b_rec)
        if not a[1] or not b[1]:
            QMessageBox.warning(self, "添加替代料配对", "选中两行中至少一行物料编码为空，无法配对。")
            return
        if a[1] == b[1]:
            QMessageBox.warning(self, "添加替代料配对", f"两行物料编码均为 {a[1]}，是同一物料，不能作为替代料配对。")
            return
        if _alt_pair_exists(a[1], b[1]):
            QMessageBox.information(
                self, "添加替代料配对",
                f"{a[1]} ↔ {b[1]} 已在替代料配对中，无需重复添加。")
            return
        mw = self.parent()  # 主窗口（有 alt_controller 与 data_changed 刷新链路）
        ctrl = getattr(mw, "alt_controller", None)
        if ctrl is None:
            QMessageBox.warning(self, "添加替代料配对", "替代料控制器未就绪，无法添加。")
            return
        if ctrl.show_add_from_rows_dialog(self, a, b):
            toast(f"已添加替代料配对：{a[1]} ↔ {b[1]}", "success", parent=self)
