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
import traceback

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHeaderView,
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QMenu,
)

from gui_pyside6.utils.board_empty_hint import NO_DATA_TEXT, set_empty_hint
from gui_pyside6.utils.row_number_gutter import enable_row_numbers
from gui_pyside6.utils.board_layouts import BoardLayoutManager, open_board_column_order
from gui_pyside6.widgets.toast import toast
from gui_pyside6.components import dialog_chrome
from utils.theme_manager import Thm
from core.read_status import save_read_status_batch
from gui_pyside6.services.data_service import build_data_id, snapshot_qty_for, snapshot_note_for, snapshot_net_for
from gui_pyside6.utils.locate import locate_row, drill_to_workshop, link_stash_accept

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


# 表头名与主表列名对齐：主表列是「偏差数量」，表头显示为「偏差数量(kg)」；
# 「净偏差数量」主表列名不带单位，表头显示「净偏差数量(kg)」，同样须映射
# （v44.50，v44.44 偏差数量整列空白同款坑：不映射则 r.get 取不到键、整列空）；
# 「净偏差率(%)」表头与主表列名一致，无需映射。
# 「已读」列键是内部列 _read（0/1），显示与导出统一转成 已读/未读 中文（v44.46）。
_HEADER_ALIAS = {"偏差数量(kg)": "偏差数量", "净偏差数量(kg)": "净偏差数量",
                 "已读": "_read"}

# 自动包识别：物料名称含「自动包」（散货食物类物料）。
_AUTO_PKG_KEYWORD = "自动包"

# 主表列候选：set_data 时只保留存在的列；「偏差数量」缺失则无数据（无偏差无从判断）。
# v44.50：「净偏差数量」「净偏差率(%)」是主表 analyzer 净偏差抵消算好的列
#（替代料抵扣后的净值，未配对时 = 偏差数量本身）——看板只展示不重算，
# 缺列时显示空白、不影响筛选口径。
_COL_CANDIDATES = [
    "订单日期", "流程订单", "工厂", "工厂名称", "车间",
    "产品物料描述", "物料编码", "物料名称", "单位",
    "定额", "实际", "偏差数量", "净偏差数量", "偏差率(%)", "净偏差率(%)",
    "偏差金额(含税)", "备注",
]

# 表头：物料自身偏差视角，自动包标识列放表尾（与翻箱看板同款：新列只追加在表尾）
# v44.46：「已读」列插在「是否自动包」之前，显示 已读/未读 状态（数据键是内部列 _read 的 0/1）。
# v44.50：「净偏差数量(kg)」「净偏差率(%)」紧跟「偏差数量(kg)」之后（v44.10 列位惯例：
# 净口径列贴毛口径列），看替代料抵扣后的净影响，不用手算。
_HEADERS = ["订单日期", "流程订单", "工厂", "车间", "产品物料描述", "物料编码",
            "物料名称", "单位", "定额", "实际", "偏差数量(kg)", "净偏差数量(kg)",
            "净偏差率(%)", "偏差率(%)",
            "偏差金额(含税)", "备注", "已读", "是否自动包"]

_TABLE_WIDTHS = [90, 100, 90, 70, 240, 120, 200, 60, 90, 90, 130, 130, 110, 110, 160, 200, 50, 110]


def _is_read(r):
    """记录 dict → 是否已读（_read 的 0/1；NaN/缺失/非数值都算未读）。"""
    try:
        return int(r.get("_read")) == 1
    except (TypeError, ValueError):
        return False


def _read_display(r):
    """记录 dict → 「已读」列显示值 已读/未读（与筛选 _is_read 同一判断）。"""
    return "已读" if _is_read(r) else "未读"


def _header_row(r):
    """记录（主表列名）→ 按表头名取值的一行（显示/导出同源，保证导出不丢列）。

    - 「偏差数量(kg)」是显示表头，记录键是主表列名「偏差数量」（_HEADER_ALIAS:
      表头名 → 记录键）；导出若按表头名直接取值会取不到键、整列 NaN
      （用户实测导出文件该列整列空白），必须走映射。
    - 「已读」列（v44.46）由内部列 _read 的 0/1 转中文 已读/未读（_is_read 判定，
      缺失/非数值按未读）；显示与导出共用同一判断，口径不漂移。
    """
    out = {}
    for col in _HEADERS:
        if col == "已读":
            out[col] = "已读" if _is_read(r) else "未读"
        else:
            out[col] = r.get(_HEADER_ALIAS.get(col, col), "")
    return out


def build_export_rows(rows):
    return [_header_row(r) for r in rows]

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
        self._read_filter = "未读"   # v44.46：全部/已读/未读，默认未读——看板就是看还没看的
        self._sort_mode = 0    # 0=|偏差数量|降序 1=升序 2=订单日期新→旧（v44.45 数据层排序）
        self._rows = []        # 筛选+排序后的行（含「是否自动包」列）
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

        # 已读/未读筛选（v44.46）：默认「未读」——看板就是看还没看的；
        # 标记完已读后记录被筛走，再切「已读/全部」可回看。缺 _read 列时按未读处理。
        top.addWidget(QLabel("状态:"))
        self.cmb_read = QComboBox()
        self.cmb_read.setMinimumWidth(80)
        self.cmb_read.addItems(["未读", "已读", "全部"])
        self.cmb_read.currentTextChanged.connect(self._on_read_changed)
        top.addWidget(self.cmb_read)

        # 排序（数据层预排，v44.45）：点列头排序已关（Qt 物理行重排与数据源脱钩，
        # 标记/双击/下钻全作用到错行——用户实测"点了排序之后就乱套"）；排序改在
        # Python 层排完再填表，行号映射永远正确。默认按 |偏差数量| 降序——最超标的排最前。
        top.addWidget(QLabel("排序:"))
        self.cmb_sort = QComboBox()
        self.cmb_sort.setMinimumWidth(120)
        self.cmb_sort.addItem("偏差量 大→小")
        self.cmb_sort.addItem("偏差量 小→大")
        self.cmb_sort.addItem("订单日期 新→旧")
        self.cmb_sort.currentIndexChanged.connect(self._on_sort_changed)
        top.addWidget(self.cmb_sort)

        self.lbl_count = QLabel("")
        self.lbl_count.setStyleSheet("color:%s; font-weight:bold;" % Thm.color("text"))
        top.addSpacing(12)
        top.addWidget(self.lbl_count)

        self.btn_batch_read = QPushButton("批量标记已读")
        self.btn_batch_read.setMinimumWidth(100)
        self.btn_batch_read.clicked.connect(self.batch_mark_read)
        top.addWidget(self.btn_batch_read)

        self.btn_batch_unread = QPushButton("批量标记未读")
        self.btn_batch_unread.setMinimumWidth(100)
        self.btn_batch_unread.clicked.connect(self.batch_mark_unread)
        top.addWidget(self.btn_batch_unread)

        top.addSpacing(16)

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
        self.table_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table_view.customContextMenuRequested.connect(self.show_context_menu)
        self.table_view.doubleClicked.connect(self.on_double_click)
        self._restore_saved_column_order()
        layout.addWidget(self.table_view, 1)

    def _restore_saved_column_order(self):
        """把保存的列顺序恢复一次（幂等；QTableWidget 行重建不挪列，刷新后补做保险）。"""
        try:
            saved = BoardLayoutManager.load_board_order(BOARD_KEY)
            if saved:
                BoardLayoutManager.restore_column_order(self.table_view, saved)
        except Exception:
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
        t.setSelectionMode(QAbstractItemView.ExtendedSelection)  # v44.45: Ctrl/Shift 多选，批量标记才能作用多行
        t.setAlternatingRowColors(True)
        # v44.45：关闭点列头排序——Qt 只会把物理行重排，数据源 self._rows 不动，
        # 之后标记/双击/下钻全按错行（用户实测"点了排序之后就乱套"）。
        # 排序改在数据层做（_apply_sort），行号映射永远正确。
        t.setSortingEnabled(False)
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

    def _on_sort_changed(self, *_):
        self._sort_mode = self.cmb_sort.currentIndex()
        self._apply_filter()

    def _on_read_changed(self, *_):
        self._read_filter = self.cmb_read.currentText()
        self._apply_filter()

    @staticmethod
    def _read_mask(records, read_filter):
        """按已读状态筛行（v44.46）：_is_read 与「已读」列同一判断，口径不漂移。"""
        if read_filter == "全部":
            return records
        if read_filter == "已读":
            return [r for r in records if _is_read(r)]
        return [r for r in records if not _is_read(r)]   # 默认 未读

    @staticmethod
    def _dev_abs(r):
        """|偏差数量|，非数值 → -1（永远沉底，不影响正常行排序）。"""
        try:
            v = float(r.get("偏差数量"))
        except (TypeError, ValueError):
            return -1.0
        return abs(v) if v == v else -1.0  # NaN 检查（v != v）

    @staticmethod
    def _date_str(r):
        """订单日期 → 可比较字符串（字典序=时间序，ISO 格式天然成立）。"""
        return str(r.get("订单日期", ""))

    def _apply_sort(self, records):
        """数据层排序（v44.45）：排完再填表，物理行号与记录顺序永远一致。
        替代点列头排序——Qt 物理行重排不通知数据源，行号映射必坏。"""
        if self._sort_mode == 1:
            return sorted(records, key=self._dev_abs)
        if self._sort_mode == 2:
            return sorted(records, key=self._date_str, reverse=True)
        return sorted(records, key=self._dev_abs, reverse=True)  # 默认 0

    def _apply_filter(self):
        records = self._read_mask(_records_of(self._all_rows), self._read_filter)
        if self._workshop_filter == "全部":
            rows = list(records)
        else:
            rows = [r for r in records
                   if str(r.get("车间", "")) == self._workshop_filter]
        self._rows = self._apply_sort(rows)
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
                           "请把上方的「车间」/「状态」切回「全部」。\n"
                           "（状态默认「未读」，标记已读的行会从这里筛走，切「已读/全部」可回看。）"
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
            # v44.46：筛空了要把行清掉（不重置的话上一版的行还残留在表里，
            # 切「未读/已读」状态筛选时会看到旧数据）
            self.table_view.setRowCount(0)
            return
        table = self.table_view
        # 本环境 PySide6 下 setItem 不会自动增加行，须先 setRowCount（与翻箱看板同款）
        table.setRowCount(len(records))
        for i, r in enumerate(records):
            hr = _header_row(r)          # 表头名 → 值（已读/未读 已转好）
            values = [hr[col] for col in _HEADERS]
            for j, v in enumerate(values):
                item = QTableWidgetItem(str(v))
                if isinstance(v, float) and (v is not None and (v < 0 or v > 1e6)):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(i, j, item)

    # ------------------------------------------------------------------ 右键菜单与交互
    def show_context_menu(self, pos):
        """右键菜单：标记已读/未读、下钻该车间（主表联动筛选）"""
        row = self.table_view.rowAt(pos.y())
        if row < 0:
            return

        # v44.45：右键点中的行在选区里 → 标记**全部**选中行（原 `idx.row() == row`
        # 过滤只留点击那一行，多选也白选，用户实测"选中多行只能已读一行"）。
        selected_rows = sorted(idx.row() for idx in self.table_view.selectionModel().selectedRows())
        if not selected_rows or row not in selected_rows:
            # 点击未选中区域：只选并标记这一行
            self.table_view.clearSelection()
            self.table_view.selectRow(row)
            selected_rows = [row]

        menu = QMenu()
        mark_read_action = menu.addAction("✅ 标记为已读（选中行）")
        mark_read_action.triggered.connect(
            lambda: self._mark_selected_rows_read(selected_rows)
        )
        mark_unread_action = menu.addAction("⭕ 标记为未读（选中行）")
        mark_unread_action.triggered.connect(
            lambda: self._mark_selected_rows_unread(selected_rows)
        )

        # 联动：下钻该车间到主表（与偏差率预警看板同款，成功后关窗让主表可见，
        # 清除联动横幅时再弹回本看板）
        menu.addSeparator()
        if 0 <= row < len(self._rows):
            _rec = self._rows[row]
            drill_action = menu.addAction("🔍 下钻该车间（主表筛选）")
            drill_action.triggered.connect(
                lambda: self._accept_with_recall() if drill_to_workshop(
                    self.main_window, _rec, "自动包偏差") else None)

        menu.exec_(self.table_view.viewport().mapToGlobal(pos))

    def on_double_click(self, index):
        """双击看板行 → 定位主表对应行 + 联动钻取（原表行号/data_id 优先）。

        与偏差率预警看板 on_double_click 同款：先 locate_row 选中主表行并挂联动横幅，
        再 accept() 关窗——看板是模态窗，不关会挡住主表，用户以为"没反应"。
        """
        if not index.isValid():
            return
        row = index.row()
        if row < len(self._rows):
            if locate_row(self.main_window, self._rows[row], parent=self,
                          link_source="自动包偏差"):
                self._accept_with_recall()

    def _accept_with_recall(self):
        """联动成功关窗前的统一登记（v44.48 改调共用 link_stash_accept）。

        双击定位 / 右键下钻都走这里：把 self 登记到
        main_window._link_return_board 再 accept()，主表点「清除」联动横幅时
        _clear_link_drilldown → _recall_stashed_board 会 show() 本看板弹回，
        筛选 / 排序 / 已读状态都在。登记逻辑收敛到 locate.link_stash_accept
        （全部模态看板共用，新看板一行接入不遗漏）。
        """
        link_stash_accept(self, self.main_window)

    def _rows_as_df(self):
        """当前筛选行 → DataFrame。

        快照工具函数（build_data_id / snapshot_qty_for / snapshot_note_for /
        snapshot_net_for）内部一律按 df.columns 取列，必须传 DataFrame；
        而 self._rows 是 _records_of() 留下的 list[dict]，直接传会抛
        'list' object has no attribute 'columns'。这里统一转换一次。
        """
        return pd.DataFrame(self._rows) if self._rows else None

    def _mark_selected_rows_read(self, rows):
        """标记所有选中行为已读（右键菜单）"""
        rows_df = self._rows_as_df()
        if rows_df is None or rows_df.empty:
            return
        records = []
        changed_ids = set()
        count = 0
        for r in rows:
            if r >= len(rows_df):
                continue
            rs = rows_df.iloc[r]
            data_id = rs.get('data_id')
            if not data_id or (isinstance(data_id, float) and pd.isna(data_id)):
                data_id = build_data_id(rs, rows_df)
            if not data_id:
                continue
            ok, already, fingerprint = self._sync_main_df(data_id, 1)
            if ok and not already:
                qty = snapshot_qty_for(rows_df, data_id)
                note = snapshot_note_for(rows_df, data_id)
                net = snapshot_net_for(rows_df, data_id)
                records.append((data_id, 1, fingerprint, qty, note, None, 'manual', net))
                changed_ids.add(data_id)
                count += 1
        if records:
            save_read_status_batch(records)
        self._refresh_main_table_once()
        if changed_ids and self.original_df is not None and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'].isin(changed_ids)
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 1
        self._sync_read_to_all_rows(changed_ids, 1)
        self._apply_filter()
        toast(f"✅ 已标记 {count} 条为已读", parent=self)

    def _mark_selected_rows_unread(self, rows):
        """标记所有选中行为未读（右键菜单）"""
        rows_df = self._rows_as_df()
        if rows_df is None or rows_df.empty:
            return
        records = []
        changed_ids = set()
        count = 0
        for r in rows:
            if r >= len(rows_df):
                continue
            rs = rows_df.iloc[r]
            data_id = rs.get('data_id')
            if not data_id or (isinstance(data_id, float) and pd.isna(data_id)):
                data_id = build_data_id(rs, rows_df)
            if not data_id:
                continue
            ok, already, fingerprint = self._sync_main_df(data_id, 0)
            if ok and not already:
                qty = snapshot_qty_for(rows_df, data_id)
                note = snapshot_note_for(rows_df, data_id)
                net = snapshot_net_for(rows_df, data_id)
                records.append((data_id, 0, fingerprint, qty, note, None, 'manual', net))
                changed_ids.add(data_id)
                count += 1
        if records:
            save_read_status_batch(records)
        self._refresh_main_table_once()
        if changed_ids and self.original_df is not None and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'].isin(changed_ids)
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 0
        self._sync_read_to_all_rows(changed_ids, 0)
        self._apply_filter()
        toast(f"⭕ 已标记 {count} 条为未读", parent=self)

    def _sync_read_to_all_rows(self, changed_ids, read_value):
        """把刚改的已读状态同步进 self._all_rows（v44.46「已读」列与状态筛选的数据源）。

        _all_rows 是 _load 时从入参 df 筛行出来的独立副本，主表改 _read 不会自动
        跟过来；不同步的话「已读」列与「状态」筛选在标记后仍是旧值。缺 data_id 列
        （纯离线演示等场景）时跳过，列显示自然退回未读，不崩。
        """
        all_df = self._all_rows
        if all_df is None or all_df.empty or 'data_id' not in all_df.columns:
            return
        mask = all_df['data_id'].isin(changed_ids)
        if mask.any():
            all_df.loc[mask, '_read'] = read_value

    def _sync_main_df(self, data_id, read_value):
        """同步主表内存中的已读状态（仅改内存，不做落盘和 UI 重建）"""
        main_df = self.main_window._get_master_df()
        if main_df is None:
            return False, False, ''

        if 'data_id' not in main_df.columns:
            if '工厂' in main_df.columns:
                main_df['data_id'] = (
                    main_df['工厂'].astype(str) + '|' +
                    main_df['订单日期'].astype(str) + '|' +
                    main_df['流程订单'].astype(str) + '|' +
                    main_df['物料编码'].astype(str)
                )
            elif all(c in main_df.columns for c in ['订单日期', '流程订单', '物料编码']):
                main_df['data_id'] = (
                    main_df['订单日期'].astype(str) + "|" +
                    main_df['流程订单'].astype(str) + "|" +
                    main_df['物料编码'].astype(str)
                )
            else:
                return False, False, ''
            self.main_window.view_model.df = main_df

        if 'data_id' not in main_df.columns:
            return False, False, ''

        if '_read' not in main_df.columns:
            main_df['_read'] = 0
            self.main_window.view_model.df = main_df

        mask = main_df['data_id'] == data_id
        if not mask.any():
            return False, False, ''
        idx = main_df[mask].index[0]
        current_val = main_df.at[idx, '_read']
        if current_val == read_value:
            return True, True, ''  # 已经是目标状态
        main_df.at[idx, '_read'] = read_value
        fingerprint = main_df.at[idx, 'fingerprint'] if 'fingerprint' in main_df.columns else ''
        self.main_window.view_model.df = main_df
        return True, False, fingerprint

    def _refresh_main_table_once(self):
        """循环外统一重建主表（只调用一次，避免逐行重建，大幅提升连续标记性能）"""
        main_df = self.main_window.view_model.df
        if main_df is None:
            return
        if hasattr(self.main_window, 'source_model') and self.main_window.source_model:
            self.main_window.source_model.setDataFrame(main_df)
            if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                self.main_window._apply_column_visibility_by_name()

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
            # 与显示共用 _HEADER_ALIAS 映射：记录键「偏差数量」→ 表头「偏差数量(kg)」，
            # 否则 pd.DataFrame 按表头名取不到键，该列整列 NaN（用户实测导出文件发生）。
            pd.DataFrame(build_export_rows(rows), columns=_HEADERS).to_excel(path, index=False)
            QMessageBox.information(self, "已导出", "已导出 %d 行到:\n%s" % (len(rows), path))
        except Exception as e:
            traceback.print_exc()
            QMessageBox.critical(self, "导出失败", str(e))

    def _record_for_tab(self):
        """单表视图的导出键，返回列列表（与表头一致）。"""
        return list(_HEADERS)

    def batch_mark_read(self):
        """批量标记已读"""
        selected_rows = [idx.row() for idx in self.table_view.selectionModel().selectedRows()]
        self._mark_selected_rows_read(selected_rows)

    def batch_mark_unread(self):
        """批量标记未读"""
        selected_rows = [idx.row() for idx in self.table_view.selectionModel().selectedRows()]
        self._mark_selected_rows_unread(selected_rows)

