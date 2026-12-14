# -*- coding: utf-8 -*-
"""
替代料看板对话框 - 仅显示替代料预警，支持标记已读、导出、双击跳转
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QTableView, QHeaderView,
    QPushButton, QAbstractItemView, QMenu, QFileDialog, QLabel, QCheckBox,
    QGroupBox, QWidget, QTableWidget, QTableWidgetItem, QLineEdit, QComboBox,
)
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtGui import QDoubleValidator
import re
import pandas as pd
from gui_pyside6.models.data_frame_model import DataFrameModel, classify_row_color_keys
from gui_pyside6.dialogs.col_filter_ui import (
    make_col_filter_button, make_col_filter_hint_label, set_col_filter_button_on,
)
from gui_pyside6.utils.semi_class import (
    SEMI_CLASS_FOOD, SEMI_CLASS_DRINK, merge_semi_class_values, ensure_semi_class_column,
)
from core.read_status import save_read_status, save_read_status_batch
from gui_pyside6.services.data_service import snapshot_qty_for, snapshot_note_for, snapshot_net_for, build_data_id
from gui_pyside6.widgets.toast import toast
from gui_pyside6.utils.locate import locate_row, drill_to_workshop, link_stash_accept, compute_mom_badge
from gui_pyside6.widgets.filter_panel import _color_icon
from gui_pyside6.utils.table_sort import enable_click_sort
from gui_pyside6.utils.excel_autofit import to_excel_autofit
from gui_pyside6.widgets.sort_badge_header import SortBadgeHeader
from gui_pyside6.utils.column_filter import ColumnFilterController
from gui_pyside6.utils.board_layouts import BoardLayoutManager, open_board_column_order
from gui_pyside6.utils.board_empty_hint import empty_hint_text, set_empty_hint
from gui_pyside6.utils.row_number_gutter import enable_row_numbers
from gui_pyside6.utils.icons import add_icon_action, make_button
from gui_pyside6.widgets.board_visual import apply_board_visual  # v43.299 方案C
from gui_pyside6.utils.snapshot_action import attach_snapshot_bar
from utils.theme_manager import Thm


from gui_pyside6.components import dialog_chrome

class AlertDialog(QDialog):
    """替代料看板对话框 - 替代料偏差预警，支持标记已读"""

    # v44.26：列顺序长久记忆（与负损/正损/半成品/预警同款 board_layouts.json 机制）
    BOARD_KEY = "alt"
    BOARD_TITLE = "替代料看板"

    def __init__(self, alerts_df, main_window, parent=None):
        super().__init__(parent)
        dialog_chrome.apply(self, dialog_chrome.TIER_BOARD, "实时替代料看板", "替代料偏差预警")
        self.main_window = main_window
        self.original_df = alerts_df.copy()
        self.filter_mode = "unread"   # v43.364：开箱默认只看未读，与各看板同一口径
        self.color_filters = set()
        self._semi_class_filter = set()  # 半成品重分类筛选：空集合=全部 / 集合内为选中分类（虚拟项模糊匹配）
        self._semi_class_col = None
        self._keyword = ""           # v43.396：关键字搜索（跨列，与已读/颜色等条件叠加）
        self._initializing = False  # 初始化守卫
        self.setup_ui()
        # set_data 末尾的 _apply_default_filter 负责把默认口径定成「未读」，
        # 它走 _set_filter，三颗按钮的勾选态和生效条件是一起落定的，不用再补一次
        self.set_data(alerts_df)
        # v43.299 方案C：统一看板美化 + 悬浮「📊 可视化看板」入口
        apply_board_visual(self, main_window, board_label="替代料看板")
        # v43.341：最后包统一外壳（必须在 apply_board_visual 之后以合并其 QSS）；
        # 原窗口逻辑（closeEvent / 最大化 / 批量已读 / 筛选 / 导出）零改动
        from gui_pyside6.components.dialog_shell_bridge import install_dialog_shell
        install_dialog_shell(
            self, self._shell_host, "实时替代料看板 · 替代料偏差预警",
            "已加载 %d 条预警记录" % len(self.original_df))
        # v43.394：筛选行全部常显（对齐偏差率预警看板 v43.382 改造），
        # 不再交外壳「筛选/收起筛选」按钮折叠，set_filter_drawer_target 移除。
        # v43.396：对齐隔离区——去掉外壳常驻筛选条（「筛选 (0)」按钮 / 重置 /
        # 共 X 条命中）。隔离区看板没有这层；筛选控件全部常显在看板自身筛选区，
        # 抽屉（btn_filter_drawer 展开的 drawer_container）随按钮一起不可达。
        self.dashboard_shell.filter_bar.setVisible(False)

    def setup_ui(self):
        # v43.341：内容先装在 host 上，__init__ 末尾再包 DashboardShell；
        # 后面几百行 layout.addWidget(...) 全部零改动。
        self._shell_host = QWidget()
        layout = QVBoxLayout(self._shell_host)
        attach_snapshot_bar(self, layout)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # ---- 顶部筛选栏（v43.394：垂直布局，筛选行全部常显）----
        # v43.396：对齐隔离区——搜索行打头，筛选行拆薄（已读状态 / 批量与放大各占一行）
        self._main_filter_vlayout = QVBoxLayout()
        self._main_filter_vlayout.setSpacing(4)
        self._main_filter_vlayout.setContentsMargins(0, 0, 0, 0)

        # 关键字搜索防抖（300ms，隔离区同款）
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(self._on_search_changed)

        # 第1行：关键字搜索（隔离区同款：搜索 + ✕清空 + 列头筛选按钮/提示 +
        # 已读未读下拉——占据隔离区「是否备注」下拉的位置，v43.397）
        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("搜索:"))
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText(
            "输入关键字过滤（物料编码/名称/车间/流程订单/备注…），留空显示全部")
        self.edit_search.textChanged.connect(lambda _t: self._search_timer.start())
        search_row.addWidget(self.edit_search)
        self.btn_search_clear = make_button("✕ 清空")
        self.btn_search_clear.setFixedWidth(60)
        self.btn_search_clear.clicked.connect(self.edit_search.clear)
        search_row.addWidget(self.btn_search_clear)
        # 列头筛选按钮/提示从表格下方挪到搜索行（与隔离区同位）
        self.btn_col_filter = make_col_filter_button(self, self._on_toggle_col_filter)
        search_row.addWidget(self.btn_col_filter)
        self._col_filter_hint_label = make_col_filter_hint_label()
        search_row.addWidget(self._col_filter_hint_label)
        search_row.addSpacing(12)
        # v43.397：隔离区该位置原是「是否备注」下拉；替代料看板改为「已读未读」，
        # 接管原「全部/未读/已读」三按钮的筛选语义，默认未读（与看板开箱口径一致）。
        search_row.addWidget(QLabel("已读未读:"))
        self.combo_read = QComboBox()
        self.combo_read.addItems(["未读", "已读", "全部"])
        self.combo_read.setCurrentText("未读")
        self.combo_read.setMinimumWidth(70)
        self.combo_read.setMaximumWidth(100)
        self.combo_read.currentTextChanged.connect(self._on_read_combo_changed)
        search_row.addWidget(self.combo_read)
        search_row.addStretch()
        self._main_filter_vlayout.addLayout(search_row)

        # 第2行：已读状态 + 环比角标
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("筛选:"))

        self.btn_all = QPushButton("全部")
        self.btn_all.setCheckable(True)
        self.btn_all.setMinimumWidth(70)
        self.btn_all.clicked.connect(lambda: self._set_filter("all"))
        row1.addWidget(self.btn_all)

        self.btn_unread = QPushButton("未读")
        self.btn_unread.setCheckable(True)
        self.btn_unread.setMinimumWidth(70)
        self.btn_unread.clicked.connect(lambda: self._set_filter("unread"))
        row1.addWidget(self.btn_unread)

        self.btn_read = QPushButton("已读")
        self.btn_read.setCheckable(True)
        self.btn_read.setMinimumWidth(70)
        self.btn_read.clicked.connect(lambda: self._set_filter("read"))
        row1.addWidget(self.btn_read)

        row1.addStretch()

        # ---- B.2 环比角标（v43.301）----
        self._mom_label = QLabel()
        row1.addWidget(self._mom_label)
        # v43.397：对齐隔离区——筛选区只留「搜索行 + 净偏差数量区间行」两行。
        # 本行及以下「批量操作 / 颜色 / 半成品分类」行的控件照常创建（对象与信号
        # 保留，_set_filter / _apply_filter 等引用不崩），但不加入可见布局。
        # self._main_filter_vlayout.addLayout(row1)
        op_row = QHBoxLayout()

        self.btn_batch_read = QPushButton("批量标记已读")
        self.btn_batch_read.setMinimumWidth(100)
        self.btn_batch_read.clicked.connect(self.batch_mark_read)
        op_row.addWidget(self.btn_batch_read)

        self.btn_batch_unread = QPushButton("批量标记未读")
        self.btn_batch_unread.setMinimumWidth(100)
        self.btn_batch_unread.clicked.connect(self.batch_mark_unread)
        op_row.addWidget(self.btn_batch_unread)

        # 查看替代料组：列出当前选中行所在替代料组的全部成员（含已读，绕开当前筛选），
        # 解决"误把同组某行标已读后，看不出这一组里到底是谁和谁互为替代料"。
        self.btn_view_group = QPushButton("⇄ 查看替代料组")
        self.btn_view_group.setMinimumWidth(120)
        self.btn_view_group.setToolTip(
            "列出当前选中行所在替代料组的全部成员（含已读，不受当前未读/颜色筛选影响）。"
            "先看清这一组里谁和谁互为替代料，再决定要不要改已读。")
        self.btn_view_group.clicked.connect(lambda: self._view_alt_group())
        op_row.addWidget(self.btn_view_group)

        # 放大按钮
        self.btn_fullscreen = make_button("⛶ 放大")
        self.btn_fullscreen.setMinimumWidth(80)
        self.btn_fullscreen.clicked.connect(self.toggle_fullscreen)
        op_row.addWidget(self.btn_fullscreen)

        # v44.26：列顺序按钮（与负损/正损/半成品/预警看板同款入口，持久化到 board_layouts.json）
        self.btn_col_order = QPushButton("☰ 列顺序")
        self.btn_col_order.setMinimumWidth(80)
        self.btn_col_order.setToolTip("调整列显示顺序并长久保存（也可以直接拖动表头改变）")
        self.btn_col_order.clicked.connect(self._open_column_order)
        op_row.addWidget(self.btn_col_order)

        op_row.addStretch()
        # v43.397：不进可见布局（同上）
        # self._main_filter_vlayout.addLayout(op_row)

        layout.addLayout(self._main_filter_vlayout)
        # 表格默认占满剩余宽度；放大/还原后由 _fit_table_columns 重新按可见宽度分配列宽

        # ---- 颜色标记筛选栏（与主表颜色标记逻辑一致）----
        # v43.394：原收进 _filter_extra 交外壳「筛选/收起筛选」按钮折叠，现改为
        # 常显直接加入 _main_filter_vlayout（对齐偏差率预警看板 v43.382 改造）。
        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("颜色:"))
        self.color_checks = {}
        _color_items = [
            ("_changed_only", "审核后变更", (255, 205, 205)),
            ("_quarantined_only", "隔离区", (255, 248, 200)),
            ("_substitute_only", "替代料", (205, 230, 255)),
            ("_unused_only", "未投料", (200, 240, 210)),
            ("_alert_only", "偏差率预警", (255, 198, 142)),
            ("_plain_only", "无标记", (235, 235, 235)),
        ]
        for key, label, rgb in _color_items:
            cb = QCheckBox(label)
            cb.setIcon(_color_icon(rgb))
            cb.stateChanged.connect(self._on_color_toggled)
            self.color_checks[key] = cb
            color_row.addWidget(cb)
        self.color_clear_btn = QPushButton("清空颜色")
        self.color_clear_btn.setMaximumWidth(80)
        self.color_clear_btn.clicked.connect(self._clear_color_checks)
        color_row.addWidget(self.color_clear_btn)
        color_row.addStretch()
        # v43.397：不进可见布局（同上）
        # self._main_filter_vlayout.addLayout(color_row)

        # ---- 半成品重分类筛选（v43.147：QGridLayout 两行，食品一行 / 饮料一行）----
        # 原为 QVBoxLayout + setFixedWidth(180) 竖排，7 项会撑到 ~130px 高；
        # 改两行后只需 ~55px，与半成品看板排版一致。
        semi_class_row = QHBoxLayout()
        semi_class_row.addWidget(QLabel("半成品分类:"))
        self.grp_semi_class = QGroupBox()
        self.grp_semi_class.setFlat(True)
        self.grp_semi_class.setMinimumWidth(300)
        self._semi_class_vlayout = QGridLayout(self.grp_semi_class)
        self._semi_class_vlayout.setContentsMargins(4, 2, 4, 2)
        self._semi_class_vlayout.setSpacing(1)
        self._semi_class_vlayout.setHorizontalSpacing(8)
        self._semi_class_checkboxes = {}  # 名称 -> QCheckBox（含特殊键 "__all__"）
        semi_class_row.addWidget(self.grp_semi_class)
        semi_class_row.addStretch()
        # v43.397：不进可见布局（同上）
        # self._main_filter_vlayout.addLayout(semi_class_row)

        # ---- 净偏差数量区间（v43.395：对齐隔离区看板——全角冒号标签 + QLineEdit 短框 +
        # placeholder「不限」+ 300ms 防抖；留空一端=不限、双端留空=不筛选）----
        ndq_row = QHBoxLayout()
        ndq_row.setContentsMargins(0, 0, 0, 0)
        ndq_row.setSpacing(6)
        self.lbl_net_dev_qty = QLabel("净偏差数量区间：")
        ndq_row.addWidget(self.lbl_net_dev_qty)
        self.net_dev_qty_min_edit = QLineEdit()
        self.net_dev_qty_min_edit.setPlaceholderText("不限")
        self.net_dev_qty_min_edit.setFixedWidth(90)
        self.net_dev_qty_min_edit.setValidator(QDoubleValidator(self.net_dev_qty_min_edit))
        self.net_dev_qty_min_edit.setToolTip("净偏差数量下限（留空=不限）")
        ndq_row.addWidget(self.net_dev_qty_min_edit)

        ndq_row.addWidget(QLabel("~"))
        self.net_dev_qty_max_edit = QLineEdit()
        self.net_dev_qty_max_edit.setPlaceholderText("不限")
        self.net_dev_qty_max_edit.setFixedWidth(90)
        self.net_dev_qty_max_edit.setValidator(QDoubleValidator(self.net_dev_qty_max_edit))
        self.net_dev_qty_max_edit.setToolTip("净偏差数量上限（留空=不限）")
        ndq_row.addWidget(self.net_dev_qty_max_edit)

        # 输入走 300ms 防抖（隔离区同款），不再每敲一个字符就全量重筛
        self._ndq_timer = QTimer(self)
        self._ndq_timer.setSingleShot(True)
        self._ndq_timer.setInterval(300)
        self._ndq_timer.timeout.connect(self._on_net_dev_qty_changed)
        self.net_dev_qty_min_edit.textChanged.connect(lambda _t: self._ndq_timer.start())
        self.net_dev_qty_max_edit.textChanged.connect(lambda _t: self._ndq_timer.start())

        ndq_row.addStretch()
        self._main_filter_vlayout.addLayout(ndq_row)

        # ---- 表格 ----
        self.table_view = QTableView()
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.table_view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table_view.customContextMenuRequested.connect(self.show_context_menu)
        self.table_view.doubleClicked.connect(self.on_double_click)
        self.table_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        # 自定义表头：SortBadgeHeader 画 Excel 式取值过滤漏斗标（橙色三角）
        self.header = SortBadgeHeader(Qt.Horizontal, self.table_view)
        self.table_view.setHorizontalHeader(self.header)
        # 点击列头排序（显式连接，规避 Qt6 下 setSortingEnabled 内部连接失效）。
        # 第0列 _read 为内部列，不参与排序。
        self._sort_ctrl = enable_click_sort(
            self.table_view, lambda: getattr(self, "source_model", None), skip_cols=(0,))
        # Excel 式列头取值筛选控制器：筛选模式→弹层；否则委托排序
        self.col_filter_ctrl = ColumnFilterController(
            self.table_view, self.header, self._sort_ctrl,
            lambda: getattr(self, "source_model", None),
            self._apply_filter, skip_cols=(0,))
        self.header.set_sort_columns_getter(lambda: [])
        self.header.set_filtered_columns_getter(lambda: self.col_filter_ctrl.filtered_col_set)
        try:
            self.header.sectionClicked.disconnect(self._sort_ctrl._on_click)
        except Exception:
            pass
        self.header.sectionClicked.connect(self.col_filter_ctrl.on_header_clicked)
        # v44.26：表头可拖动（拖动即落盘 board_layouts.json）
        self.header.setSectionsMovable(True)
        # v44.26：拖动表头即时保存列顺序（与预警看板同款落盘 board_layouts.json）；
        # restore_column_order 内部已 blockSignals，恢复中间态不会反向写盘。
        self.header.sectionMoved.connect(
            lambda _li, _o, _n: BoardLayoutManager.save_board_order(
                self.BOARD_KEY, BoardLayoutManager.current_column_order(self.table_view)))
        self.header.setStretchLastSection(False)
        enable_row_numbers(self.table_view)
        self.table_view.verticalHeader().setDefaultSectionSize(28)
        # 安装 Ctrl+C 复制事件过滤器
        self.table_view.installEventFilter(self)
        layout.addWidget(self.table_view)

        # ---- 列头筛选接线（v43.396：按钮/提示已挪到顶部搜索行，这里只留接线）----
        self.col_filter_ctrl.filtered_cols_changed.connect(self._update_col_filter_hint)
        # v43.143：提示标签右键 → 清除菜单（逐列 / 全部）。
        # 此前是纯 QLabel，用户只能开浮层重勾一遍才能取消，观感=「无法取消」。
        self.col_filter_ctrl.attach_clear_menu(self._col_filter_hint_label)
        self._update_col_filter_hint()

        # ---- 底部按钮 ----
        btn_layout = QHBoxLayout()
        export_btn = make_button("📎 导出 Excel")
        export_btn.clicked.connect(self.export_excel)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(export_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

    def _on_read_combo_changed(self, text):
        """已读未读下拉（v43.397）：中文项 → 内部 mode，复用 _set_filter 全套逻辑。"""
        mode = {"未读": "unread", "已读": "read", "全部": "all"}.get(text, "unread")
        self._set_filter(mode)

    def _set_filter(self, mode):
        self.filter_mode = mode
        self.btn_all.setChecked(mode == "all")
        self.btn_unread.setChecked(mode == "unread")
        self.btn_read.setChecked(mode == "read")
        # v43.397：下拉与三按钮双向同步（三按钮虽不在可见布局，业务逻辑仍会调 _set_filter）
        if hasattr(self, "combo_read"):
            want = {"all": "全部", "unread": "未读", "read": "已读"}.get(mode, "未读")
            if self.combo_read.currentText() != want:
                self.combo_read.blockSignals(True)
                self.combo_read.setCurrentText(want)
                self.combo_read.blockSignals(False)
        self._apply_filter()

    def _on_search_changed(self):
        """关键字搜索防抖回调：更新关键字并重新筛选（v43.396，隔离区同款）。"""
        self._keyword = self.edit_search.text().strip()
        self._apply_filter()

    def _keyword_mask(self, df):
        """跨列关键字掩码：逗号/、分隔多值 OR；任一（非内部）列包含即命中；空=全 True。"""
        if not self._keyword:
            return pd.Series(True, index=df.index)
        kws = [k.strip().lower() for k in re.split("[,，、]", self._keyword) if k.strip()]
        if not kws:
            return pd.Series(True, index=df.index)
        mask = pd.Series(False, index=df.index)
        for col in df.columns:
            if col in ('_read', '_post_audit_changed', '状态', 'data_id'):
                continue
            s = df[col].astype(str).str.lower()
            for kw in kws:
                mask = mask | s.str.contains(kw, na=False, regex=False)
        return mask

    def _on_color_toggled(self):
        """颜色复选框变化：更新已勾选集合并刷新（与已读状态 AND）"""
        self.color_filters = {k for k, cb in self.color_checks.items() if cb.isChecked()}
        self._apply_filter()

    def _clear_color_checks(self):
        """清空所有颜色勾选"""
        for cb in self.color_checks.values():
            cb.setChecked(False)
        self.color_filters = set()
        self._apply_filter()

    def _on_toggle_col_filter(self):
        """列头筛选按钮：切换 Excel 式取值筛选模式。"""
        on = self.col_filter_ctrl.toggle_mode()
        self.btn_col_filter.setChecked(on)
        set_col_filter_button_on(self.btn_col_filter, on)

    def _update_col_filter_hint(self):
        """刷新「列头筛选提示」：显示已设取值过滤的列（N 列 / 列名）。"""
        col_set = self.col_filter_ctrl.filtered_col_set
        sm = getattr(self, "source_model", None)
        display_cols = getattr(sm, "_display_columns", []) if sm is not None else []
        if not col_set:
            self._col_filter_hint_label.setText("列头筛选：0 列")
            return
        names = []
        for c in sorted(col_set):
            if 0 <= c < len(display_cols):
                names.append(str(display_cols[c]))
            else:
                names.append(f"列{c}")
        shown = names[:4]
        more = len(names) - len(shown)
        text = "列头筛选：%d 列（%s" % (len(names), "、".join(shown))
        if more > 0:
            text += " …+%d" % more
        text += "）"
        self._col_filter_hint_label.setText(text)

    def _apply_filter(self):
        """从 original_df 重新过滤并刷新模型"""
        if not hasattr(self, "original_df") or self.original_df is None:
            return
        if getattr(self, '_initializing', False):
            return
        # 级联刷新：在 mask 计算**之前**调用，确保用户操作时下拉选项先刷新
        if hasattr(self, '_semi_class_checkboxes'):
            self._refresh_cascade_combos()
        df = self.original_df.copy()
        if df.empty:
            return

        if "_read" not in df.columns:
            df["_read"] = 0

        if self.filter_mode == "unread":
            filtered = df[df["_read"] == 0].copy()
        elif self.filter_mode == "read":
            filtered = df[df["_read"] == 1].copy()
        else:
            filtered = df.copy()

        # 颜色标记筛选（与已读状态 AND）：复用主表 classify_row_color_keys
        if self.color_filters:
            # 阈值不在这儿传：classify_row_color_keys 自己读 core.threshold_config，
            # 与主表橙色高亮同一个数（改造前这里是第八处写死 10.0 的地方，还要绕
            # 道 AlertMonitor 去猜，monitor 一缺省就退回 10，两边能不一致）。
            mask = filtered.apply(
                lambda r: bool(classify_row_color_keys(r, filtered) & self.color_filters),
                axis=1)
            filtered = filtered[mask]

        # 半成品重分类筛选（与已读状态 AND）
        filtered = filtered[self._semi_class_mask(filtered)]

        # 净偏差数量范围筛选（缺列则无约束，与已读状态 AND）
        filtered = filtered[self._net_dev_qty_mask(filtered)]

        # 关键字搜索（v43.396，与已读/颜色/半成品分类/净偏差数量叠加）
        filtered = filtered[self._keyword_mask(filtered)]

        filtered = filtered.reset_index(drop=True)
        # 叠加 Excel 式列头取值过滤（就地过滤，视图行号不变，选中/双击/导出零回归）
        if hasattr(self, "col_filter_ctrl"):
            filtered = self.col_filter_ctrl.mask_dataframe(filtered)
        # AI建议功能已停用：不再按 AI建议 列筛选；有旧列则强制清空，避免继续显示 mock 文案
        if "AI建议" in filtered.columns:
            filtered["AI建议"] = ""
        self.source_model.setDataFrame(filtered)
        self._sort_ctrl.reapply()  # 恢复排序态
        self._restore_saved_column_order()  # v44.26：setDataFrame 重置表头后恢复用户列顺序
        set_empty_hint(self.table_view,
                       empty_hint_text(len(filtered), df, self.filter_mode))

    def _on_semi_class_changed(self):
        """半成品重分类复选框变化回调：收集勾选项（空=全部），全部与其他互斥。"""
        all_cb = self._semi_class_checkboxes.get("__all__")
        others = [cb for name, cb in self._semi_class_checkboxes.items() if name != "__all__"]
        sender = self.sender()
        if sender is all_cb:
            if all_cb.isChecked():
                for cb in others:
                    cb.setChecked(False)
                self._semi_class_filter = set()
        else:
            if any(cb.isChecked() for cb in others):
                if all_cb:
                    all_cb.setChecked(False)
                self._semi_class_filter = {
                    name for name, cb in self._semi_class_checkboxes.items()
                    if name != "__all__" and cb.isChecked()
                }
            else:
                if all_cb:
                    all_cb.setChecked(True)
                self._semi_class_filter = set()
        self._apply_filter()

    def _semi_class_visible_options(self, unique_vals):
        """返回在当前数据下**真正能筛出行**的半成品分类清单（保持固定清单顺序 + 额外值追加）。

        该函数必须在级联刷新时调用，确保只显示活选项（能筛出至少一行的分类）。
        """
        candidates = merge_semi_class_values(unique_vals)
        col = getattr(self, '_semi_class_col', None)
        df = self.original_df
        if not col or df is None or getattr(df, 'empty', True) or col not in df.columns:
            # 无数据/无该列时无从判定，保持固定清单（交由掩码全 True 语义兜底）
            return candidates

        visible = []
        saved = self._semi_class_filter
        try:
            for name in candidates:
                self._semi_class_filter = {name}
                try:
                    hit = int(self._semi_class_mask(df).sum()) > 0
                except Exception:
                    hit = True  # 判据异常 → 保守保留，不误删
                if hit:
                    visible.append(name)
        finally:
            self._semi_class_filter = saved
        return visible

    def _refresh_cascade_combos(self):
        """级联刷新半成品分类复选框：根据当前筛选条件动态调整可见选项。"""
        if getattr(self, '_initializing', False):
            return
        df = getattr(self, 'original_df', None)
        if df is None or df.empty:
            return

        # 重建前记下仍有效的已勾选项：数据变了但分类还在时不丢用户选择
        kept = {k for k, cb in self._semi_class_checkboxes.items()
                if k != "__all__" and cb.isChecked()}

        # 获取唯一值
        unique_vals = sorted(df["半成品重分类"].dropna().astype(str).str.strip().unique())
        unique_vals = [v for v in unique_vals if v]  # 清理空值

        # 计算当前有效选项
        visible = self._semi_class_visible_options(unique_vals)
        visible_set = set(visible)

        # 清理旧控件，重建新控件
        while self._semi_class_vlayout.count():
            it = self._semi_class_vlayout.takeAt(0)
            w = it.widget()
            if w:
                w.setParent(None)
                # v44.22：setParent(None) 会立刻让 w 变成独立顶层窗口（带「ZPP011」
                # 标题、进任务栏），deleteLater 要等下一拍事件循环才销毁，这一拍内
                # 可见的顶层小窗口就堆进任务栏（v44.17 同款修法，补 alert 两处）。
                # 先 hide() 掐掉可见性再排队销毁。
                w.hide()
                w.deleteLater()
        self._semi_class_checkboxes = {}

        # 保留有效的已勾选状态
        self._semi_class_filter = kept & visible_set

        # 重建复选框
        def _mk(text, checked, tip):
            cb = QCheckBox(text)
            cb.blockSignals(True)
            try:
                cb.setChecked(checked)
            finally:
                cb.blockSignals(False)
            cb.setToolTip(tip)
            cb.stateChanged.connect(self._on_semi_class_changed)
            return cb

        cb_all = _mk("全部", not self._semi_class_filter,
                     "不按半成品分类筛选（显示全部）")
        self._semi_class_vlayout.addWidget(cb_all, 0, 0)
        self._semi_class_checkboxes["__all__"] = cb_all

        row, col = 0, 1
        for names in (SEMI_CLASS_FOOD, SEMI_CLASS_DRINK):
            for v in names:
                if v not in visible_set:
                    continue
                cb = _mk(v, v in self._semi_class_filter, "按「%s」筛选" % v)
                self._semi_class_vlayout.addWidget(cb, row, col)
                self._semi_class_checkboxes[v] = cb
                col += 1
            row += 1
            col = 0

        for v in visible:
            if v in self._semi_class_checkboxes:
                continue
            cb = _mk(v, v in self._semi_class_filter, "按「%s」筛选" % v)
            self._semi_class_vlayout.addWidget(cb, row, col)
            self._semi_class_checkboxes[v] = cb
            col += 1

    def _semi_class_mask(self, df):
        """半成品重分类掩码：空集合=全True；虚拟项「食品/饮料成品半成品」精确匹配+空白
        （列值==分类名 或 列值为空 且 工厂含'食品'/'饮料'）；其他=列值精确==分类名。多值 OR。"""
        if not self._semi_class_filter or not getattr(self, '_semi_class_col', None):
            return pd.Series(True, index=df.index)
        col = self._semi_class_col
        if col not in df.columns:
            return pd.Series(True, index=df.index)
        vals = df[col].astype(str).str.strip()
        blank = df[col].fillna('').astype(str).str.strip() == ''
        fac = df['工厂'].astype(str) if '工厂' in df.columns else pd.Series('', index=df.index)
        mask = pd.Series(False, index=df.index)
        for m in self._semi_class_filter:
            if m == "食品成品半成品":
                mask = mask | ((vals == m) | blank) & fac.str.contains('食品', na=False)
            elif m == "饮料成品半成品":
                mask = mask | ((vals == m) | blank) & fac.str.contains('饮料', na=False)
            else:
                mask = mask | (vals == m)
        return mask

    # ── 净偏差数量范围筛选（min~max 双端不限，v43.394 改 QLineEdit 版）──
    @staticmethod
    def _parse_net_dev_qty(text):
        """解析净偏差数量输入框文本 → float 或 None（留空/非法=不限）。"""
        s = str(text or "").strip().replace(",", "")
        if not s:
            return None
        try:
            return float(s)
        except (TypeError, ValueError):
            return None

    def _read_net_dev_qty_range(self):
        """读两个输入框的（下界, 上界），任一边留空/非法返回 None（=不限）。"""
        if not hasattr(self, "net_dev_qty_min_edit"):
            return (None, None)
        return (self._parse_net_dev_qty(self.net_dev_qty_min_edit.text()),
                self._parse_net_dev_qty(self.net_dev_qty_max_edit.text()))

    def _on_net_dev_qty_changed(self, *_args):
        """净偏差数量输入框变化 → 触发筛选（留空=不限）。"""
        try:
            self._apply_filter()
        except Exception:
            import traceback
            traceback.print_exc()

    def _net_dev_qty_mask(self, df):
        """净偏差数量数值范围筛选（>=下界 且 <=上界）。

        - 缺「净偏差数量」列 → 全 True（无约束，兼容原始未分析数据）。
        - 双端均「不限」 → 全 True（过滤器未生效）。
        - 解析异常 → print_exc 后退回全 True，绝不拖累整体 apply。
        """
        col = "净偏差数量"
        if col not in df.columns:
            return pd.Series(True, index=df.index)
        try:
            lo, hi = self._read_net_dev_qty_range()
            if lo is None and hi is None:
                return pd.Series(True, index=df.index)
            series = pd.to_numeric(df[col], errors="coerce")
            m = pd.Series(True, index=df.index)
            if lo is not None:
                m &= (series >= lo)
            if hi is not None:
                m &= (series <= hi)
            return m
        except Exception:
            import traceback
            traceback.print_exc()
            return pd.Series(True, index=df.index)

    def _build_semi_checkboxes(self, unique_vals):
        """构建半成品分类复选框组：全部 + **当前数据真有行的**分类。

        v43.147 两条修复：
        ① 残影：原代码 takeAt(0) + deleteLater() 只把项摘出布局，旧控件在事件循环
           执行前仍是父容器子控件、visible 且占几何位置，与新控件叠一起 → 用户看到
           重复的「食品成品半成品」。改为先 setParent(None) 断开父子再 deleteLater。
        ② 重复来源：原先硬编码虚拟两项后再遍历 unique_vals（仅靠 `v in (...)` 去重），
           现统一走共用固定清单 merge_semi_class_values()，额外分类只追加不重复。
        ③ 排版：QVBoxLayout 竖排 → QGridLayout 两行（row0 食品 / row1 饮料），
           「全部」放 row0 col0，与半成品看板一致。

        v43.173：选项清单由 `merge_semi_class_values()` 全量铺满改为
        `_semi_class_visible_options()` 动态收窄 —— 剔除在当前数据下恒 0 行的
        结构性死选项（实测 6 → 3，死选项 3 → 0）。判定逻辑见该函数注释。
        """
        # 重建前记下仍有效的已勾选项：数据变了但分类还在时不丢用户选择
        kept = {k for k, cb in self._semi_class_checkboxes.items()
                if k != "__all__" and cb.isChecked()}

        while self._semi_class_vlayout.count():
            it = self._semi_class_vlayout.takeAt(0)
            w = it.widget()
            if w:
                # v43.147：必须先脱离父容器，否则 deleteLater 延迟期间旧控件仍可见
                w.setParent(None)
                # v44.22：setParent(None) 立刻变成独立顶层窗口（进任务栏），
                # 先 hide() 再排队销毁，防任务栏堆积（同 v44.17 修法）。
                w.hide()
                w.deleteLater()
        self._semi_class_checkboxes = {}
        visible = self._semi_class_visible_options(unique_vals)
        visible_set = set(visible)
        # 已勾选但本次被判定为不可见的分类必须从筛选状态里摘掉，
        # 否则 _semi_class_filter 里的死分类会让掩码恒 0 行（表直接空掉）
        self._semi_class_filter = kept & visible_set

        # 重建期间静默信号：下面 setChecked 虽在 connect 之前（本身不触发），
        # 但统一 blockSignals 更稳妥 —— 万一后续有人调整建控件/连接的顺序，
        # stateChanged → _on_semi_class_changed → _apply_filter 的回环就会被引爆

        def _mk(text, checked, tip):
            cb = QCheckBox(text)
            cb.blockSignals(True)
            try:
                cb.setChecked(checked)
            finally:
                cb.blockSignals(False)
            cb.setToolTip(tip)
            cb.stateChanged.connect(self._on_semi_class_changed)
            return cb

        cb_all = _mk("全部", not self._semi_class_filter,
                     "不按半成品分类筛选（显示全部）")
        self._semi_class_vlayout.addWidget(cb_all, 0, 0)
        self._semi_class_checkboxes["__all__"] = cb_all
        row, col = 0, 1
        for names in (SEMI_CLASS_FOOD, SEMI_CLASS_DRINK):
            for v in names:
                if v not in visible_set:
                    continue
                cb = _mk(v, v in self._semi_class_filter, "按「%s」筛选" % v)
                self._semi_class_vlayout.addWidget(cb, row, col)
                self._semi_class_checkboxes[v] = cb
                col += 1
            row += 1
            col = 0
        for v in visible:
            if v in self._semi_class_checkboxes:
                continue
            cb = _mk(v, v in self._semi_class_filter, "按「%s」筛选" % v)
            self._semi_class_vlayout.addWidget(cb, row, col)
            self._semi_class_checkboxes[v] = cb
            col += 1

    def _apply_default_filter(self):
        """开箱默认只看未读，一条都不退。

        v43.173 时这里是「未读空了就悄悄换成全部」，理由是替代料预警的已读比例会随
        日常标读单调升高（本批 93 条实测已读 93 / 未读 0），怕用户一打开什么都看不到。
        v43.364 把它退掉了：待办看板替你决定「未读看完了就把已读摊出来」是越界的，
        而且筛选按钮还写着「未读」、实际生效的是全部，显示与生效两套。现在保持未读不动，
        空了由表体中央那句「未读 0 条 · 已读 N 条」讲清楚，切不切「全部」由人决定。
        """
        self._set_filter("unread")

    def set_data(self, df):
        """设置表格数据 - 确保 _read 和 data_id 列存在"""
        df = df.copy()
        # v43.210：缺「半成品重分类」列时就地补齐（与半成品看板 v43.155 同一口径），
        # 否则主表经筛选/列过滤后丢列，本看板表格看不到这列却仍能筛（走 400/410 兜底），
        # 用户「筛了却不知道在筛哪类」。规则与 analyzer ②+③ 一致。
        if "半成品重分类" not in df.columns:
            try:
                df, _added = ensure_semi_class_column(df)
            except Exception:
                df["半成品重分类"] = ""
        if "_read" not in df.columns:
            df["_read"] = 0
        if "data_id" not in df.columns:
            if all(c in df.columns for c in ["订单日期", "流程订单", "物料编码"]):
                # 优先使用含工厂的 4 段格式，与主表 data_service.py 保持一致
                if '工厂' in df.columns:
                    df["data_id"] = (
                        df["工厂"].astype(str) + "|" +
                        df["订单日期"].astype(str) + "|" +
                        df["流程订单"].astype(str) + "|" +
                        df["物料编码"].astype(str)
                    )
                else:
                    df["data_id"] = (
                        df["订单日期"].astype(str) + "|" +
                        df["流程订单"].astype(str) + "|" +
                        df["物料编码"].astype(str)
                    )
        # 兼容旧数据：AI建议功能已停用（2026-10-01）——
        # 旧数据带「AI建议」列时强制清空（避免继续显示 mock/胡说八道文案），
        # 不再补空列；「审核结果」列仍需保留供筛选。
        if "AI建议" in df.columns:
            df["AI建议"] = ""
        if "审核结果" not in df.columns:
            df["审核结果"] = ""
        self.original_df = df.copy()

        # v43.210：半成品重分类列定位到「组件物料类型描述」之后（与半成品看板 v43.155 一致），
        # 让顶部筛选器在筛的列与表格可见列对齐，避免「筛了看不到列」。
        if "半成品重分类" in df.columns:
            _cols = list(df.columns)
            _cols.remove("半成品重分类")
            _anchor = next((c for c in ("组件物料类型描述", "组件物料类型", "物料类型") if c in _cols), None)
            _idx = _cols.index(_anchor) + 1 if _anchor else len(_cols)
            _cols.insert(_idx, "半成品重分类")
            df = df[_cols]

        self.source_model = DataFrameModel()
        self.source_model.setDataFrame(df)
        self.table_view.setModel(self.source_model)

        # v43.300：必须切回 Interactive —— ResizeToContents 模式下 setColumnWidth() 语义
        # 冲突（且 StretchLastSection 会让最后一列独吞余量）。列宽由 AdaptiveTable 控制器
        # 统一接管，控制器同样会幂等设成 Interactive + 补 min50/max420。
        self.table_view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table_view.verticalHeader().setDefaultSectionSize(28)

        if '_read' in df.columns:
            col_idx = df.columns.get_loc('_read')
            self.table_view.setColumnHidden(col_idx, True)
        if 'data_id' in df.columns:
            col_idx = df.columns.get_loc('data_id')
            self.table_view.setColumnHidden(col_idx, True)
        for _hc in ('_post_audit_changed', '_quarantined', '是否替代料'):
            if _hc in df.columns:
                self.table_view.setColumnHidden(df.columns.get_loc(_hc), True)

        # v44.26：setModel + 藏列后先恢复一次已存列顺序（后续 _apply_default_filter
        # → _apply_filter 里 setDataFrame 会再触发一次恢复，二者幂等不冲突）。
        self._restore_saved_column_order()

        # 先建半成品分类筛选器，再定默认视图 —— 让复选框状态（_semi_class_filter）
        # 先落定，避免后续 _apply_default_filter 的行数判定被残留筛选影响
        if "半成品重分类" in df.columns:
            self._semi_class_col = "半成品重分类"
            unique_vals = df["半成品重分类"].dropna().astype(str).str.strip().unique()
            unique_vals = sorted(v for v in unique_vals if v)
            self._build_semi_checkboxes(unique_vals)
            # 级联刷新：构建后首次级联，确保复选框状态正确
            self._refresh_cascade_combos()
        # 默认视图：未读优先，未读空则回退「全部」（v43.173，不能无条件用未读）
        # 必须在 source_model.setDataFrame() 之后 —— 见 _apply_default_filter 注释
        self._apply_default_filter()

        # ---- B.2 环比角标（v43.301）----
        if hasattr(self, "_mom_label"):
            _period, _badge, _has = compute_mom_badge(
                self.source_model.getDataFrame() if hasattr(self, "source_model") else None)
            self._mom_label.setText(
                "期段 %s ｜ %s" % (_period, _badge) if _period else _badge)
            if _has and _badge.startswith("环比 ↑"):
                self._mom_label.setStyleSheet(
                    f"color:{Thm.color('danger')};font-weight:bold;")
            else:
                self._mom_label.setStyleSheet("")

    def export_excel(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出预警列表", "替代料预警.xlsx", "Excel files (*.xlsx)")
        if path:
            from gui_pyside6.save_guard import safe_save
            export_df = self.original_df.drop(columns=['_read', 'data_id', '_post_audit_changed', '_quarantined', '是否替代料'], errors='ignore')
            saved = safe_save(self, path,
                              lambda p: to_excel_autofit(export_df, p),
                              what="预警列表")
            if saved:
                toast(f"已导出 {len(export_df)} 条记录到 {saved}", parent=self)

    def show_context_menu(self, pos: QPoint):
        index = self.table_view.indexAt(pos)
        if not index.isValid():
            return
        row = index.row()

        # 兼容 SelectItems 模式：从所有选中索引提取唯一行号
        selection_model = self.table_view.selectionModel()
        selected_indexes = selection_model.selectedIndexes()
        selected_rows = list(set(idx.row() for idx in selected_indexes))
        # 如果右键的行不在选中范围内，清空选择只选这一行
        if row not in selected_rows:
            self.table_view.clearSelection()
            self.table_view.selectRow(row)
            selected_rows = [row]

        menu = QMenu()
        mark_read_action = add_icon_action(menu, "✅ 标记为已读（选中行）")
        mark_read_action.triggered.connect(
            lambda: self._mark_selected_rows_read(selected_rows)
        )
        mark_unread_action = add_icon_action(menu, "⭕ 标记为未读（选中行）")
        mark_unread_action.triggered.connect(
            lambda: self._mark_selected_rows_unread(selected_rows)
        )
        view_group_action = add_icon_action(menu, "⇄ 查看替代料组（本行）")
        view_group_action.triggered.connect(
            lambda: self._view_alt_group(selected_rows[0] if selected_rows else row))
        menu.addSeparator()
        _df_drill = self.source_model.getDataFrame()
        if _df_drill is not None and selected_rows:
            try:
                _rec = _df_drill.iloc[selected_rows[0]]
                _drill = add_icon_action(menu, "🔍 下钻该车间（主表筛选）")
                _drill.triggered.connect(
                    lambda: link_stash_accept(self, self.main_window)
                    if drill_to_workshop(self.main_window, _rec, "替代料看板") else None)
            except Exception:
                pass
        menu.exec_(self.table_view.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ 替代料组
    @staticmethod
    def _find_alt_group_col(df):
        """定位替代料组列：先 `_替代料组`，再 `替代料组`（与 threshold_config 口径一致）。"""
        if df is None:
            return None
        for c in ('_替代料组', '替代料组'):
            if c in df.columns:
                return c
        return None

    def _view_alt_group(self, view_row=None):
        """查看某行所属替代料组的全部成员（含已读，绕开当前未读/颜色筛选）。

        目的：误把同组某行标已读后，看板默认只看未读会把它藏起来，看不出这一组
        里到底是谁和谁互为替代料。这里从全量数据集按组拉出所有成员，连已读状态一起给。
        """
        df_view = self.source_model.getDataFrame()
        if df_view is None or len(df_view) == 0:
            toast("当前看板无数据", 'info', parent=self)
            return
        if view_row is None:
            sel = self.table_view.selectionModel()
            rows = sorted(set(ix.row() for ix in sel.selectedIndexes())) if sel else []
            view_row = rows[0] if rows else self.table_view.currentIndex().row()
        if not isinstance(view_row, int) or view_row < 0 or view_row >= len(df_view):
            toast("请先选中一行", 'info', parent=self)
            return
        rec = df_view.iloc[view_row]
        grpcol_view = self._find_alt_group_col(df_view)
        if grpcol_view is None:
            toast("数据里没有替代料组列，无法归组", 'info', parent=self)
            return
        group = str(rec.get(grpcol_view, '') or '').strip()
        if not group:
            toast("该行不属于任何替代料组", 'info', parent=self)
            return
        # 全量数据集（不受当前筛选影响），据此找齐同组所有成员
        full_df = getattr(getattr(self.main_window, 'view_model', None), 'df', None)
        if full_df is None:
            full_df = self.original_df
        gcol = grpcol_view if grpcol_view in full_df.columns else self._find_alt_group_col(full_df)
        if gcol is None:
            toast("全量数据里没有替代料组列", 'info', parent=self)
            return
        members = full_df[full_df[gcol].astype(str).str.strip() == group]
        if members.empty and len(df_view) > 0:
            members = df_view[df_view[grpcol_view].astype(str).str.strip() == group]
        if members.empty:
            toast("没找到同组的其他记录", 'info', parent=self)
            return
        self._show_alt_group_popup(group, members)

    def _show_alt_group_popup(self, group, members):
        """把某替代料组的全部成员铺成一张小表弹窗（含已读状态），只读、即看即走。"""
        want_cols = ['物料编码', '物料名称', '订单日期', '订单单号', '流程订单', '备注',
                     '审核结果', '车间', '定额', '实际', '偏差数量', '偏差率(%)',
                     '净偏差数量', '半成品重分类']
        base_cols = [c for c in want_cols if c in members.columns]
        out = members[base_cols].copy()
        if '_read' in members.columns:
            out['已读'] = members['_read'].map(
                lambda x: '已读' if (pd.notna(x) and str(x) not in ('0', '0.0', '')) else '未读')
            # 已读/未读 放第一列，一眼看清同组里哪些还没处理
            out = out[['已读'] + [c for c in out.columns if c != '已读']]
        unread_n = int((out['已读'] == '未读').sum()) if '已读' in out else None

        header = list(out.columns)
        n_rows, n_cols = out.shape
        tbl = QTableWidget(n_rows, n_cols)
        tbl.setHorizontalHeaderLabels(header)
        tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        for i in range(n_rows):
            for j in range(n_cols):
                v = out.iat[i, j]
                txt = '' if (v is None or (isinstance(v, float) and pd.isna(v))) else str(v)
                tbl.setItem(i, j, QTableWidgetItem(txt))
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        tbl.verticalHeader().setDefaultSectionSize(28)

        dlg = QDialog(self)
        dlg.setWindowTitle("替代料组 · 互为替代料")
        v = QVBoxLayout(dlg)
        v.setContentsMargins(8, 8, 8, 8)
        sub = "共 %d 条" % n_rows
        if unread_n is not None:
            sub += " · 未读 %d 条" % unread_n
        lbl = QLabel("替代料组 <b>%s</b>：%s" % (group, sub))
        lbl.setTextFormat(Qt.RichText)
        v.addWidget(lbl)
        v.addWidget(tbl)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dlg.accept)
        v.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.resize(960, 420)
        dlg.show()

    def _mark_selected_rows_read(self, rows):
        """标记所有选中行为已读（右键菜单）"""
        df = self.source_model.getDataFrame()
        if df is None:
            return
        records = []
        changed_ids = set()
        count = 0
        for r in rows:
            if r >= len(df):
                continue
            data_id = df.iloc[r].get('data_id')
            if not data_id:
                rs = df.iloc[r]
                data_id = build_data_id(rs, df)
            if not data_id:
                continue
            ok, already, fingerprint = self._sync_main_df(data_id, 1)
            if ok and not already:
                qty = snapshot_qty_for(df, data_id)
                note = snapshot_note_for(df, data_id)
                net = snapshot_net_for(df, data_id)
                records.append((data_id, 1, fingerprint, qty, note, None, 'manual', net))
                changed_ids.add(data_id)
                count += 1
        if records:
            save_read_status_batch(records)
        self._refresh_main_table_once()
        if changed_ids and hasattr(self, 'original_df') and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'].isin(changed_ids)
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 1
                if '状态' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '状态'] = '✓ 已读'
        self._apply_filter()
        toast(f"✅ 已标记 {count} 条为已读", parent=self)

    def _mark_selected_rows_unread(self, rows):
        """标记所有选中行为未读（右键菜单）"""
        df = self.source_model.getDataFrame()
        if df is None:
            return
        records = []
        changed_ids = set()
        count = 0
        for r in rows:
            if r >= len(df):
                continue
            data_id = df.iloc[r].get('data_id')
            if not data_id:
                rs = df.iloc[r]
                data_id = build_data_id(rs, df)
            if not data_id:
                continue
            ok, already, fingerprint = self._sync_main_df(data_id, 0)
            if ok and not already:
                qty = snapshot_qty_for(df, data_id)
                note = snapshot_note_for(df, data_id)
                net = snapshot_net_for(df, data_id)
                records.append((data_id, 0, fingerprint, qty, note, None, 'manual', net))
                changed_ids.add(data_id)
                count += 1
        if records:
            save_read_status_batch(records)
        self._refresh_main_table_once()
        if changed_ids and hasattr(self, 'original_df') and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'].isin(changed_ids)
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 0
                if '状态' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '状态'] = '○ 未读'
        self._apply_filter()
        toast(f"⭕ 已标记 {count} 条为未读", parent=self)

    def _sync_main_df(self, data_id, read_value):
        """同步主表内存中的已读状态（仅改内存，不做落盘和 UI 重建）

        在循环内调用，避免逐行重建主表模型（setDataFrame 会重建全量缓存，开销大）。
        落盘与 UI 重建由调用方在循环外统一做一次。
        返回 (success, already_status, fingerprint)
        """
        # v44.31：读唯一权威副本（source_model 优先）。旧实现读 view_model.df——
        # 它在其他标记路径（mark_rows_read_by_ids / _sync_main_read_status）之后可能
        # 是旧副本，_refresh_main_table_once 把它整表推回 source_model 时会把
        # 别处刚打的已读冲掉，未读概览数字随之回跳/不实时。
        main_df = self.main_window._get_master_df()
        if main_df is None:
            return False, False, ''

        # 确保主表有 data_id（不覆盖已有的 data_id，避免和 data_service 格式不一致）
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
            # setDataFrame 会重排列（_read 移到第0列），按列名恢复显隐，避免列错位丢失
            if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                self.main_window._apply_column_visibility_by_name()

    def mark_row_read(self, view_row):
        """标记当前行为已读"""
        df = self.source_model.getDataFrame()
        if df is None or view_row >= len(df):
            toast("无法定位记录，标记失败", 'error', parent=self)
            return

        data_id = df.iloc[view_row].get('data_id')
        if not data_id:
            rs = df.iloc[view_row]
            data_id = build_data_id(rs, df)
        if not data_id:
            toast("无法定位记录，标记失败", 'error', parent=self)
            return

        ok, already, fingerprint = self._sync_main_df(data_id, 1)
        if already:
            toast("该记录已是已读状态", parent=self)
        elif ok:
            # 单行标记：落盘一次 + 重建主表一次
            save_read_status(data_id, 1, fingerprint, snapshot_qty=snapshot_qty_for(df, data_id), snapshot_note=snapshot_note_for(df, data_id), snapshot_net_qty=snapshot_net_for(df, data_id))
            self._refresh_main_table_once()
            pass  # 不弹 toast，避免刷屏

        # 更新 original_df
        if hasattr(self, 'original_df') and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'] == data_id
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 1
                if '状态' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '状态'] = '✓ 已读'

        self._apply_filter()
        if not already:
            toast("✅ 已标记为已读", parent=self)

    def mark_row_unread(self, view_row):
        """标记当前行为未读"""
        df = self.source_model.getDataFrame()
        if df is None or view_row >= len(df):
            toast("无法定位记录，标记失败", 'error', parent=self)
            return

        data_id = df.iloc[view_row].get('data_id')
        if not data_id:
            rs = df.iloc[view_row]
            data_id = build_data_id(rs, df)
        if not data_id:
            toast("无法定位记录，标记失败", 'error', parent=self)
            return

        ok, already, fingerprint = self._sync_main_df(data_id, 0)
        if already:
            toast("该记录已是未读状态", parent=self)
        elif ok:
            save_read_status(data_id, 0, fingerprint, snapshot_qty=snapshot_qty_for(df, data_id), snapshot_note=snapshot_note_for(df, data_id), snapshot_net_qty=snapshot_net_for(df, data_id))
            self._refresh_main_table_once()

        if hasattr(self, 'original_df') and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'] == data_id
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 0
                if '状态' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '状态'] = '○ 未读'

        self._apply_filter()
        if not already:
            toast("⭕ 已标记为未读", parent=self)

    def batch_mark_read(self):
        """批量标记选中行为已读"""
        selection_model = self.table_view.selectionModel()
        if not selection_model:
            toast("选择模型不可用", 'error', parent=self)
            return
        if not selection_model.hasSelection():
            toast("请先选中要标记的行", 'info', parent=self)
            return

        # 兼容 SelectItems 模式：从所有选中索引提取唯一行号
        selected_indexes = selection_model.selectedIndexes()
        selected_rows = sorted(set(idx.row() for idx in selected_indexes))
        if not selected_rows:
            toast("请先选中要标记的行", 'info', parent=self)
            return

        df = self.source_model.getDataFrame()
        if df is None or df.empty:
            toast("没有可标记的记录", 'info', parent=self)
            return

        records = []          # [(data_id, is_read, fingerprint), ...] 待落盘
        changed_ids = set()   # 实际发生状态变化的 data_id（用于 original_df 向量化更新）
        count = 0

        for row in selected_rows:
            if row >= len(df):
                continue
            data_id = df.iloc[row].get('data_id')
            if not data_id:
                rs = df.iloc[row]
                data_id = build_data_id(rs, df)
            if not data_id:
                continue

            # 循环内：只改主表内存，不落盘、不重建
            ok, already, fingerprint = self._sync_main_df(data_id, 1)
            if ok and not already:
                qty = snapshot_qty_for(df, data_id)
                note = snapshot_note_for(df, data_id)
                net = snapshot_net_for(df, data_id)
                records.append((data_id, 1, fingerprint, qty, note, None, 'manual', net))
                changed_ids.add(data_id)
                count += 1

        # 循环外统一：批量落盘一次 + 重建主表一次（关键性能优化）
        if records:
            save_read_status_batch(records)
        self._refresh_main_table_once()

        # original_df 向量化更新（一次到位，避免逐行）
        if changed_ids and hasattr(self, 'original_df') and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'].isin(changed_ids)
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 1
                if '状态' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '状态'] = '✓ 已读'

        self._apply_filter()
        toast(f"✅ 已批量标记 {count} 条为已读", parent=self)
        if count and hasattr(self, 'main_window') and self.main_window:
            self.main_window._on_manual_marked(count)

    def batch_mark_unread(self):
        """批量标记选中行为未读"""
        selection_model = self.table_view.selectionModel()
        if not selection_model:
            toast("选择模型不可用", 'error', parent=self)
            return
        if not selection_model.hasSelection():
            toast("请先选中要标记的行", 'info', parent=self)
            return

        # 兼容 SelectItems 模式：从所有选中索引提取唯一行号
        selected_indexes = selection_model.selectedIndexes()
        selected_rows = sorted(set(idx.row() for idx in selected_indexes))
        if not selected_rows:
            toast("请先选中要标记的行", 'info', parent=self)
            return

        df = self.source_model.getDataFrame()
        if df is None or df.empty:
            toast("没有可标记的记录", 'info', parent=self)
            return

        records = []
        changed_ids = set()
        count = 0

        for row in selected_rows:
            if row >= len(df):
                continue
            data_id = df.iloc[row].get('data_id')
            if not data_id:
                rs = df.iloc[row]
                data_id = build_data_id(rs, df)
            if not data_id:
                continue

            ok, already, fingerprint = self._sync_main_df(data_id, 0)
            if ok and not already:
                qty = snapshot_qty_for(df, data_id)
                note = snapshot_note_for(df, data_id)
                net = snapshot_net_for(df, data_id)
                records.append((data_id, 0, fingerprint, qty, note, None, 'manual', net))
                changed_ids.add(data_id)
                count += 1

        if records:
            save_read_status_batch(records)
        self._refresh_main_table_once()

        if changed_ids and hasattr(self, 'original_df') and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'].isin(changed_ids)
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 0
                if '状态' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '状态'] = '○ 未读'

        self._apply_filter()
        toast(f"⭕ 已批量标记 {count} 条为未读", parent=self)

    def _fit_table_columns(self):
        """按当前表格可见宽度重新分配列宽（v43.300：优先转交 AdaptiveTable 控制器）。

        历史（2026-10-01）：原来 setSectionResizeMode(ResizeToContents) + StretchLastSection，
        窗口放大后多出来的宽度全部堆到最后一列，业务列（物料名称、备注、审核结果等）不变宽，
        表现为「放大后右边大片空白、左侧列显示不完整」，故曾用「按 viewport 均摊列宽」兜底。
        v43.300 起统一收编到 utils/table_autofit.py：控制器按列名限量采样估宽、再按列名
        权重把视口余量分给可见列，并尊重用户手动拖拽过的列宽。此处保留为薄封装：
        控制器已装 → request_refit(0) 后立即返回；未装（异常降级）→ 保留原均摊算法兜底。
        """
        # ---- 优先路径：列宽自适应已由统一控制器接管 ----
        try:
            from gui_pyside6.utils.table_autofit import get_adaptive
            ctrl = get_adaptive(self.table_view)
            if ctrl is not None:
                ctrl.request_refit(0)
                return
        except Exception:
            import traceback
            traceback.print_exc()
        # ---- 兜底：控制器未安装时保留历史「按 viewport 均摊列宽」算法 ----
        header = self.table_view.horizontalHeader()
        model = self.source_model
        if model is None:
            return
        col_count = model.columnCount()
        if col_count <= 0:
            return

        # 当前表格宽度（viewport 宽），作为列宽分配预算
        total_w = max(self.table_view.viewport().width(), 400)
        # 隐藏列不占宽度
        visible_cols = [c for c in range(col_count) if not self.table_view.isColumnHidden(c)]
        if not visible_cols:
            return
        n = len(visible_cols)
        # 按内容最小宽度（ResizeToContents 的 sizeHint 等价实现）
        content_widths = [header.sectionSizeHint(c) for c in visible_cols]
        min_sum = sum(content_widths)
        remaining = max(0, total_w - min_sum)
        # 剩余宽度均摊给可见列；至少给每个可见列 120px（避免过窄）
        per = remaining // n if n else 0
        for col, cw in zip(visible_cols, content_widths):
            self.table_view.setColumnWidth(col, max(120, cw + per))

    def _restore_saved_column_order(self):
        """v44.26：把 board_layouts.json 里保存的列顺序恢复到当前表头（幂等）。

        任何一次 model.setDataFrame（set_data / _apply_filter）都会把表头视觉序
        重置回逻辑序，所以每次刷新后都要再恢复一次，用户自定义顺序才「长久」。
        restore_column_order 内部已 blockSignals，不会把中间态反向写盘。"""
        import traceback
        try:
            _saved_order = BoardLayoutManager.load_board_order(self.BOARD_KEY)
            if _saved_order:
                BoardLayoutManager.restore_column_order(self.table_view, _saved_order)
        except Exception:
            traceback.print_exc()

    def _open_column_order(self):
        """v44.26：「列顺序」按钮 — 弹列顺序设置对话框，确定后应用并长久保存。"""
        model = self.table_view.model()
        if model is None or model.columnCount() == 0:
            toast("当前没有数据，无法调整列顺序", parent=self)
            return
        # 默认顺序 = 当前逻辑列序（set_data 重排后的顺序），供对话框「恢复默认」用
        default_order = [
            str(model.headerData(c, Qt.Horizontal)).replace('\n', '')
            for c in range(model.columnCount())
            if model.headerData(c, Qt.Horizontal)
        ]
        if open_board_column_order(self, self.table_view, self.BOARD_KEY,
                                   self.BOARD_TITLE, default_order):
            toast("列顺序已更新并保存", parent=self)

    def toggle_fullscreen(self):
        # 修复（2026-10-01）：改用 showMaximized() 而非 showFullScreen()。
        # showFullScreen 是「真全屏」，会把整个屏幕（含任务栏）盖住，
        # 放大后任务栏不可见、想切窗口只能靠 Alt+Tab，用户体验差。
        # showMaximized 是「窗口最大化」，保留任务栏可见，与主窗口行为一致。
        from PySide6.QtCore import QTimer
        if self.isMaximized():
            self.showNormal()
            self.btn_fullscreen.setText("放大")
        else:
            self.showMaximized()
            self.btn_fullscreen.setText("还原")
        # 修复：放大/还原后表格列宽未随新窗口宽度重排，导致右侧留白、列显示不全。
        # v43.300：延迟到布局更新后调用 _fit_table_columns（薄封装，已转交 AdaptiveTable
        # 控制器防抖重算）；控制器本身也会监听 window Resize/Show 自动重算，二者合并。
        QTimer.singleShot(0, self._fit_table_columns)

    def on_double_click(self, index):
        if not index.isValid():
            return
        row = index.row()
        df = self.source_model.getDataFrame()
        if row < len(df):
            # v44.48：登记召回目标（link_stash_accept 内部 accept），清除联动横幅才弹得回
            link_stash_accept(self, self.main_window) if locate_row(
                self.main_window, df.iloc[row], parent=self, link_source="替代料看板") else None

    # -----------------------------------------------------------
    # 复制选中单元格
    # -----------------------------------------------------------
    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeySequence
        if obj is self.table_view and event.type() == QEvent.KeyPress:
            if event.matches(QKeySequence.Copy):
                self._copy_selected_cells()
                return True
        return super().eventFilter(obj, event)

    def _copy_selected_cells(self):
        from gui_pyside6.utils.table_copy import copy_table_cells
        copy_table_cells(self.table_view)
