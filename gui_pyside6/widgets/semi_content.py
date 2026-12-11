# -*- coding: utf-8 -*-
"""SemiContent - 半成品看板内容组件（v43.335 由对话框剥壳而来）。

口径代码 100% 沿用 `gui_pyside6/dialogs/semi_dashboard_dialog.py`：
400/410 成品半成品 × 投料状态四档、半成品重分类固定清单、级联筛选、
隔离区、已读联动、环比角标、导出，全部原样保留。

第二期起：筛选控件仍在这里创建，但一律不在此排版 —— attach_shell() 把它们
逐个交给 DashboardShell 的常驻筛选条（5 个）与筛选抽屉（物料 / 组织与状态两组），
原来 234~248px 的四行横向滚动筛选栏连同那条永远拖不到头的横向滚动条一起删除。

本文件其余部分是「外壳层」：
  - QDialog → QWidget，窗口标题/resize/flags 交给外层 QDialog；
  - 去掉 `apply_board_visual`（其 QSS 选择器锁死 QDialog#zppBoardDialog，
    正是设计稿诊断的「看板主题割裂」根源），改由 DashboardShell 亮暗 QSS 接管；
  - 保留 `attach_snapshot_bar`（只依赖 layout()/main_window，QWidget 兼容）；
  - 三处 self.accept() → close_requested 信号，由外层 QDialog 统一关闭；
  - 新增 shell 状态条实时联动、Enter/Alt+V/F5 快捷键、表格滚动优化。
"""

import re
import pandas as pd


from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QTableView, QHeaderView,
    QPushButton, QAbstractItemView, QMenu, QFileDialog, QLabel, QLineEdit,
    QCheckBox, QDialogButtonBox, QComboBox, QGroupBox, QWidget, QDoubleSpinBox,
)
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QShortcut, QKeySequence
from gui_pyside6.models.data_frame_model import DataFrameModel, classify_row_color_keys
from gui_pyside6.dialogs.col_filter_ui import (
    make_col_filter_button, make_col_filter_hint_label, set_col_filter_button_on,
)
from core.quarantine_manager import add_quarantine_batch, remove_quarantine, get_quarantined_ids
from core.read_status import save_read_status_batch
from gui_pyside6.services.data_service import snapshot_qty_for, snapshot_note_for, snapshot_net_for, build_data_id
from gui_pyside6.widgets.toast import toast
from gui_pyside6.utils.locate import locate_row, drill_to_workshop, compute_mom_badge
from gui_pyside6.utils.table_sort import enable_click_sort
from gui_pyside6.utils.excel_autofit import to_excel_autofit
from gui_pyside6.widgets.sort_badge_header import SortBadgeHeader
from gui_pyside6.utils.column_filter import ColumnFilterController
from gui_pyside6.widgets.filter_panel import _color_icon
# v43.174：下拉级联公共件（与负损看板/偏差率预警看板同源）
from gui_pyside6.utils.cascade_filter import replace_combo_items, cascade_options
from gui_pyside6.utils.board_empty_hint import empty_hint_text, set_empty_hint
from gui_pyside6.utils.board_layouts import BoardLayoutManager
from gui_pyside6.utils.row_number_gutter import enable_row_numbers

# 投料状态下拉：全部 + 四档
FEED_STATUS_ALL = "全部"
FEED_STATUS_ITEMS = ("未投料", "负损", "疑似投错", "正常/超投")
# v43.147：半成品分类固定清单移到 gui_pyside6/utils/semi_class.py（四个看板共用），
# 此处仅为向后兼容保留别名。
#   400/410 前缀兜底、无重分类列时用
from gui_pyside6.utils.semi_class import (  # noqa: F401
    SEMI_CLASS_FOOD, SEMI_CLASS_DRINK, SEMI_CLASS_DEFAULT,
    PREFIX_TO_SEMI_CLASS, merge_semi_class_values,
    ensure_semi_class_column,
)
from gui_pyside6.utils.icons import add_icon_action
from gui_pyside6.components.dashboard_shell import pack_row
from gui_pyside6.themes.tokens import SIZE_PX
from gui_pyside6.utils.snapshot_action import attach_snapshot_bar
from utils.theme_manager import Thm


class SemiContent(QWidget):
    """半成品看板内容组件：400/410 × 投料状态四档，口径与旧对话框完全一致。"""

    # 由外层 QDialog 连接，用于「关闭/下钻后关闭看板」
    close_requested = Signal()
    handoff_to_main = Signal()   # 已跳到主表 → 整窗「让位」（隐藏不销毁，清除联动时弹回原位）
    status_changed = Signal(str)
    title_changed = Signal(str)

    # v43.174：物料类型下拉永久排除的成品类型（半成品子集永远筛不出它们，v43.81 既有口径）。
    # 模块级常量 _MTD_EXCLUDE 已上移到此处，供 set_data 首填与级联刷新共用同一份口径，
    # 避免两处各写一份、改一处忘另一处。
    _CASCADE_EXCLUDE_MTD = frozenset({"食品成品", "饮料成品"})

    # v44.17：列顺序持久化 key（BoardLayoutManager 落盘）与看板标题（对话框/文案用）
    BOARD_KEY = "semi"
    BOARD_TITLE = "半成品看板"

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.setObjectName("SemiContent")
        self.main_window = main_window
        self.shell = None  # 绑定到 DashboardShell 以更新状态条
        self._keywords = ""
        self._feed_status = FEED_STATUS_ALL  # 投料状态筛选：全部/未投料/负损/疑似投错/正常/超投
        self._semi_class_filter = {"食品成品半成品", "饮料成品半成品"}  # 半成品重分类筛选：空集合=全部（多选 OR）
        self._semi_class_col = None   # 半成品重分类列名（set_data 时探测）
        self._read_filter = "未读"    # 已读/未读筛选（全部/已读/未读），默认只显示未读
        self._mtd_filter = "all"      # 组件物料类型描述筛选（全部/具体类型）
        self._mtd_col = None          # 组件物料类型描述列名（set_data 时探测）
        self._workshop_filter = "all"  # 车间筛选（全部/车间名）
        self._workshop_col = None     # 车间列名（set_data 时探测）
        self._quar_filter = "no"      # 隔离区筛选（全部/是/否），默认排除隔离区
        self._has_note_filter = "all" # 是否有备注筛选（全部/是/否）
        self._unit_filter = set()     # 单位筛选（set_data 初始化前预置，避免 setCurrentText 触发 _apply_filter 时引用未初始化属性崩溃）
        self.color_filters = set()    # 颜色筛选
        self._hidden_filters = set()  # 数据缺列时要收起的条件 key（attach_shell 时回放）
        self._semi_unique = []        # 数据里出现过的半成品分类（「重置」重建复选框用）
        self.original_df = None
        self.source_model = None
        self._kw_timer = None
        self._initializing = True
        self.setup_ui()
        # 数据由控制器显式 set_data(sub) 注入；旧视觉壳由 DashboardShell 接管

    # ------------------------------------------------------------------ UI
    def setup_ui(self):
        layout = QVBoxLayout(self)
        attach_snapshot_bar(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # 动作按钮与筛选控件都只创建、不排版（归位见 attach_shell）；动作按钮必须先建，
        # 下面装配表格时要用它携带的「列头筛选」提示标签
        self._build_action_widgets()
        self._build_filter_widgets()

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
        # v44.26：表头可拖动（拖动即落盘 board_layouts.json）
        self.header.setSectionsMovable(True)
        # v44.17：拖动表头即时保存列顺序（与 quarantine/unfed 同款落盘）；
        # 「列顺序」按钮（对话框）改的顺序也写同一份 board_layouts.json。
        self.header.sectionMoved.connect(
            lambda _li, _o, _n: BoardLayoutManager.save_board_order(
                self.BOARD_KEY, BoardLayoutManager.current_column_order(self.table_view)))
        self._sort_ctrl = enable_click_sort(
            self.table_view, lambda: getattr(self, "source_model", None), skip_cols=())
        # Excel 式列头取值筛选控制器：筛选模式→弹层；否则委托排序
        self.col_filter_ctrl = ColumnFilterController(
            self.table_view, self.header, self._sort_ctrl,
            lambda: getattr(self, "source_model", None),
            self._apply_filter, skip_cols=())
        self.header.set_sort_columns_getter(lambda: [])
        self.header.set_filtered_columns_getter(lambda: self.col_filter_ctrl.filtered_col_set)
        try:
            self.header.sectionClicked.disconnect(self._sort_ctrl._on_click)
        except Exception:
            pass
        self.header.sectionClicked.connect(self.col_filter_ctrl.on_header_clicked)
        self.col_filter_ctrl.filtered_cols_changed.connect(self._update_col_filter_hint)
        # v43.143：提示标签右键 → 清除菜单（逐列 / 全部）。
        # 此前是纯 QLabel，用户只能开浮层重勾一遍才能取消，观感=「无法取消」。
        self.col_filter_ctrl.attach_clear_menu(self._col_filter_hint_label)
        self._update_col_filter_hint()
        enable_row_numbers(self.table_view)
        # 行高跟设计稿（v43.333 数据密度规格 36px），不再用 28px 的旧密度
        self.table_view.verticalHeader().setDefaultSectionSize(SIZE_PX["tableRow"])
        self.header.setSectionResizeMode(QHeaderView.Interactive)
        self.header.setMinimumSectionSize(50)
        self.header.setMaximumSectionSize(420)
        self.header.setStretchLastSection(False)
        self.table_view.installEventFilter(self)
        # 优化滚动：减少残影
        self.table_view.setAttribute(Qt.WA_QuitOnClose, False)
        self.table_view.viewport().setAttribute(Qt.WA_OpaquePaintEvent, False)
        layout.addWidget(self.table_view)

        # 键盘快捷键（与负损/正损看板一致）
        self._sc_export = QShortcut(QKeySequence("Alt+V"), self)
        self._sc_export.activated.connect(self.export_excel)
        self._sc_refresh = QShortcut(QKeySequence("F5"), self)
        self._sc_refresh.activated.connect(self._apply_filter)

    # 常驻筛选条（含外壳的抽屉按钮/重置/总命中，合计 7 个：
    # 用户明确要求看板控件上限 5→6 且一个常驻都不撤，原设计稿红线 6 个已上调）
    BAR_FILTERS = (("keywords", "关键字", "edit_keywords"),
                   ("feed_status", "投料状态", "cmb_feed_status"),
                   ("read", "已读", "combo_read"),
                   ("net_dev_qty", "净偏差数量", "net_dev_qty_widget"),
                   ("quar", "隔离区", "quar_bar"))
    # 抽屉：(分组, key, 标签, 属性名)。投料状态是本看板主轴，留在常驻条不进抽屉。
    DRAWER_FILTERS = ()

    def _build_filter_widgets(self):
        """创建筛选控件与联动，但不进任何布局 —— 布局由 attach_shell 交给外壳。"""
        self.edit_keywords = QLineEdit(self._keywords)
        self.edit_keywords.setToolTip(
            "全列关键字搜索：匹配任意文本列(名称/编码/车间/备注/原因等)，逗号或顿号分隔多值OR")
        self.edit_keywords.setMinimumWidth(160)
        self.edit_keywords.setMaximumWidth(240)
        self.edit_keywords.textChanged.connect(self._on_keywords_changed)
        self.edit_keywords.returnPressed.connect(self._apply_filter)

        # ---- 投料状态四档（本看板主轴：未投料 / 负损 / 疑似投错 / 正常超投）----
        self.cmb_feed_status = QComboBox()
        self.cmb_feed_status.setMinimumWidth(120)
        self.cmb_feed_status.setMaximumWidth(160)
        self.cmb_feed_status.addItem(FEED_STATUS_ALL)
        self.cmb_feed_status.addItems(list(FEED_STATUS_ITEMS))
        self.cmb_feed_status.setToolTip(
            "未投料=定额>0且实际=0；负损=0<实际<定额；疑似投错=定额=0且实际>0；正常/超投=其余")
        self.cmb_feed_status.currentTextChanged.connect(self._on_feed_status_changed)

        self.grp_unit = QComboBox()
        self.grp_unit.setMinimumWidth(130)
        self.grp_unit.setMaximumWidth(180)
        self.grp_unit.addItem("全部")
        self.grp_unit.currentTextChanged.connect(self._on_unit_changed)

        self.combo_mtd = QComboBox()
        self.combo_mtd.setMinimumWidth(130)
        self.combo_mtd.setMaximumWidth(180)
        self.combo_mtd.addItem("全部")
        self.combo_mtd.currentTextChanged.connect(self._on_mtd_changed)

        self.combo_workshop = QComboBox()
        self.combo_workshop.setMinimumWidth(130)
        self.combo_workshop.setMaximumWidth(180)
        self.combo_workshop.addItem("全部")
        self.combo_workshop.currentTextChanged.connect(self._on_workshop_changed)

        self.combo_read = QComboBox()
        self.combo_read.setMinimumWidth(100)
        self.combo_read.setMaximumWidth(140)
        self.combo_read.addItems(["全部", "已读", "未读"])
        self.combo_read.currentTextChanged.connect(self._on_read_changed)

        # ---- 半成品分类复选框组（固定清单两行，勾「全部」=不筛选）----
        self.grp_semi_class = QGroupBox()
        self.grp_semi_class.setFlat(True)
        self.grp_semi_class.setMinimumWidth(300)
        self._semi_class_layout = QGridLayout(self.grp_semi_class)
        self._semi_class_layout.setContentsMargins(6, 4, 6, 4)
        self._semi_class_layout.setSpacing(4)
        self._semi_class_layout.setHorizontalSpacing(10)
        self._semi_class_checkboxes = {}

        # ---- 三态档位按钮（互斥由 _set_*_filter 统一管，按钮自身不做 autoExclusive）----
        self.btn_quar_all = QPushButton("全部")
        self.btn_quar_all.setCheckable(True)
        self.btn_quar_all.clicked.connect(lambda: self._set_quar_filter("all"))
        self.btn_quar_yes = QPushButton("是")
        self.btn_quar_yes.setCheckable(True)
        self.btn_quar_yes.clicked.connect(lambda: self._set_quar_filter("yes"))
        self.btn_quar_no = QPushButton("否")
        self.btn_quar_no.setCheckable(True)
        self.btn_quar_no.setChecked(True)
        self.btn_quar_no.clicked.connect(lambda: self._set_quar_filter("no"))
        self.quar_bar = pack_row([self.btn_quar_all, self.btn_quar_yes, self.btn_quar_no])

        self.btn_note_all = QPushButton("全部")
        self.btn_note_all.setCheckable(True)
        self.btn_note_all.clicked.connect(lambda: self._set_note_filter("all"))
        self.btn_note_yes = QPushButton("有")
        self.btn_note_yes.setCheckable(True)
        self.btn_note_yes.clicked.connect(lambda: self._set_note_filter("yes"))
        self.btn_note_no = QPushButton("无")
        self.btn_note_no.setCheckable(True)
        self.btn_note_no.clicked.connect(lambda: self._set_note_filter("no"))
        self.note_bar = pack_row([self.btn_note_all, self.btn_note_yes, self.btn_note_no])

        # ---- 颜色标记 ----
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
            # v43.143 教训：不给 sizeHint 就会被等分压缩，6 个中文标签全截成笔画
            cb.setMinimumWidth(cb.sizeHint().width())
            self.color_checks[key] = cb
        self.color_bar = pack_row(list(self.color_checks.values()))

        # ---- 净偏差数量 数值范围筛选（min~max，不限=±1e9 哨兵）----
        # 镜像 unread_dashboard / quarantine_dialog 的「净偏差数量」范围控件口径。
        self.net_dev_qty_min_spin = QDoubleSpinBox()
        self.net_dev_qty_min_spin.setRange(-1e9, 1e9)
        self.net_dev_qty_min_spin.setDecimals(2)
        self.net_dev_qty_min_spin.setSpecialValueText("不限")
        self.net_dev_qty_min_spin.setValue(-1e9)
        self.net_dev_qty_min_spin.valueChanged.connect(self._apply_filter)
        self.net_dev_qty_max_spin = QDoubleSpinBox()
        self.net_dev_qty_max_spin.setRange(-1e9, 1e9)
        self.net_dev_qty_max_spin.setDecimals(2)
        self.net_dev_qty_max_spin.setSpecialValueText("不限")
        self.net_dev_qty_max_spin.setValue(1e9)
        self.net_dev_qty_max_spin.valueChanged.connect(self._apply_filter)
        _net_qty_layout = QHBoxLayout()
        _net_qty_layout.setContentsMargins(0, 0, 0, 0)
        _net_qty_layout.setSpacing(4)
        _net_qty_layout.addWidget(QLabel("净偏差数量:"))
        _net_qty_layout.addWidget(self.net_dev_qty_min_spin)
        _net_qty_layout.addWidget(QLabel("~"))
        _net_qty_layout.addWidget(self.net_dev_qty_max_spin)
        self.net_dev_qty_widget = QWidget()
        self.net_dev_qty_widget.setLayout(_net_qty_layout)

        # ---- B.2 环比角标（v43.301）：随 set_data 刷新，挂外壳操作条 ----
        self._mom_label = QLabel()

    def _build_action_widgets(self):
        """动作按钮同样只创建；外壳操作条摆放见 attach_shell。"""
        self.btn_add_quar = QPushButton("加入隔离区(选中行)")
        self.btn_add_quar.clicked.connect(self._add_selected_to_quarantine)
        self.btn_export = QPushButton("导出 Excel (Alt+V)")
        self.btn_export.clicked.connect(self.export_excel)
        self.btn_refresh = QPushButton("重新筛选 (F5)")
        self.btn_refresh.clicked.connect(self._apply_filter)
        # v43.264：列头筛选按钮/提示收敛到共用组件 col_filter_ui
        self.btn_col_filter = make_col_filter_button(self, self._on_toggle_col_filter)
        self._col_filter_hint_label = make_col_filter_hint_label()
        self.btn_col_order = QPushButton("列顺序")
        self.btn_col_order.setToolTip("调整列显示顺序并保存（也可以直接拖动表头改变）")
        self.btn_col_order.clicked.connect(self._open_column_order)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.close_requested.emit)

    def attach_shell(self, shell):
        """把筛选控件与动作按钮交给看板外壳归位，并把命中数/激活数回灌给它。

        控件的创建与口径联动仍留在看板，外壳只管「放哪、怎么显示命中数」：反向让
        外壳来问每个看板要控件，就得为 11 个看板各写一套抽屉，正是改造前的病根。
        """
        if shell is None or self.shell is shell:
            return
        self.shell = shell
        for key, label, attr in self.BAR_FILTERS:
            shell.add_filter(key, label, getattr(self, attr))
        for group, key, label, attr in self.DRAWER_FILTERS:
            shell.add_filter(key, label, getattr(self, attr), zone="drawer", group=group)
        for key in sorted(self._hidden_filters):
            shell.set_filter_visible(key, False)
        for w in (self.btn_add_quar, self.btn_export, self.btn_refresh,
                  self.btn_col_filter, self.btn_col_order,
                  self._col_filter_hint_label,
                  self._mom_label, self.btn_close):
            shell.set_action_widget(w)
        shell.set_reset_callback(self._reset_filters)
        selection = self.table_view.selectionModel()
        if selection is not None:
            selection.selectionChanged.connect(self._report_selection)
        self._apply_filter()

    def _reset_filters(self):
        """外壳「重置」= 回到开箱口径（默认两档半成品分类 + 未读 + 排除隔离区），
        不是取消过滤 —— 取消半成品分类筛选会一下子放出全部 400/410 记录。"""
        self._initializing = True          # 逐个回位期间压掉连锁重算
        try:
            self.edit_keywords.setText("")
            self.cmb_feed_status.setCurrentText(FEED_STATUS_ALL)
            for attr in ("grp_unit", "combo_mtd", "combo_workshop"):
                getattr(self, attr).setCurrentIndex(0)
            self._build_semi_checkboxes(self._semi_unique)   # 恢复到默认勾选的两档
            for cb in self.color_checks.values():
                cb.setChecked(False)
            self._set_quar_filter("no")
            self._set_note_filter("all")
            self.combo_read.setCurrentText("未读")
            # 净偏差数量范围退回「不限」哨兵
            self.net_dev_qty_min_spin.setValue(-1e9)
            self.net_dev_qty_max_spin.setValue(1e9)
        finally:
            self._initializing = False
        # 掩码读的是这些状态位而不是控件本身，控件回位后必须同步归零
        self._keywords = ""
        self._feed_status = FEED_STATUS_ALL
        self._unit_filter = set()
        self._mtd_filter = "all"
        self._workshop_filter = "all"
        self._read_filter = "未读"
        self.color_filters = set()
        self._apply_filter()

    def _active_filter_keys(self):
        """用户主动收紧过的条件（抽屉按钮上的「筛选 (3)」就数这个）。

        开箱口径（默认勾着的两档半成品分类、未读、排除隔离区）不计入 —— 那不是我
        收紧的，是这块看板本身的定义。
        """
        keys = []
        if self._keywords.strip():
            keys.append("keywords")
        if self._feed_status != FEED_STATUS_ALL:
            keys.append("feed_status")
        if self._unit_filter:
            keys.append("unit")
        if self._workshop_filter != "all":
            keys.append("workshop")
        if self._read_filter != "未读":
            keys.append("read")
        if self._mtd_filter != "all":
            keys.append("mtd")
        if self._semi_class_filter and self._semi_class_filter != set(SEMI_CLASS_DEFAULT):
            keys.append("semi_class")
        if self.color_filters:
            keys.append("color")
        if self._quar_filter != "no":
            keys.append("quar")
        if self._has_note_filter != "all":
            keys.append("note")
        # 净偏差数量范围：任一边非「不限」即视为已收紧
        _nq_mn = self.net_dev_qty_min_spin.value()
        _nq_mx = self.net_dev_qty_max_spin.value()
        if not (_nq_mn <= -1e9 + 0.001 and _nq_mx >= 1e9 - 0.001):
            keys.append("净偏差数量")
        return keys

    def _net_dev_qty_mask(self, df):
        """净偏差数量数值范围筛选（>=下界 且 <=上界），镜像 unread_dashboard 口径。

        - 缺「净偏差数量」列 → 全 True（无约束，兼容原始未分析数据）。
        - 双端均「不限」 → 全 True（过滤器未生效）。
        - 解析异常 → print_exc 后退回全 True，绝不拖累整体 apply。
        """
        col = "净偏差数量"
        if col not in df.columns:
            return pd.Series(True, index=df.index)
        try:
            mn = self.net_dev_qty_min_spin.value()
            mx = self.net_dev_qty_max_spin.value()
            lo = None if mn <= -1e9 + 0.001 else mn
            hi = None if mx >= 1e9 - 0.001 else mx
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

    def _hide_filter(self, key, hidden=True):
        """登记某条件要收起。

        set_data 早于 attach_shell，那时控件还没进外壳、hide 不动，所以先记账，
        挂上外壳时统一回放（数据里没有对应列的条件不该占一排空位）。
        """
        if hidden:
            self._hidden_filters.add(key)
        else:
            self._hidden_filters.discard(key)

    def _report_selection(self, *args):
        """选中行数写外壳状态条（表格里选中 428 行里的 12 行时，操作有落点）。"""
        if self.shell is None or self.source_model is None:
            return
        selection = self.table_view.selectionModel()
        rows = len(selection.selectedRows()) if selection is not None else 0
        self.shell.set_selected_count(rows, self.source_model.rowCount())

    # ------------------------------------------------------------------ 筛选逻辑
    def _on_keywords_changed(self, text):
        self._keywords = text
        if self._kw_timer is None:
            self._kw_timer = QTimer(self)
            self._kw_timer.setSingleShot(True)
            self._kw_timer.setInterval(300)
            self._kw_timer.timeout.connect(self._apply_filter)
        self._kw_timer.start()

    def _on_feed_status_changed(self, text):
        """投料状态下拉变化：'全部' 或四档之一。"""
        self._feed_status = text or FEED_STATUS_ALL
        self._apply_filter()

    def _on_semi_class_changed(self):
        """半成品分类复选框变化：勾「全部」=不筛选；否则取所有勾选项（多选 OR）。"""
        all_cb = self._semi_class_checkboxes.get("__all__")
        if all_cb is not None and all_cb.isChecked():
            self._semi_class_filter = set()
        else:
            self._semi_class_filter = {
                name for name, cb in self._semi_class_checkboxes.items()
                if name != "__all__" and cb.isChecked()
            }
        self._apply_filter()

    def _on_mtd_changed(self, text):
        self._mtd_filter = "all" if text == "全部" else text
        self._apply_filter()

    def _on_unit_changed(self, text):
        """单位下拉变化：文本='全部'则清空筛选，否则设为该值。"""
        self._unit_filter = set() if text == "全部" else {text}
        self._apply_filter()

    def _on_workshop_changed(self, text):
        self._workshop_filter = "all" if text == "全部" else text
        self._apply_filter()

    def _set_quar_filter(self, mode):
        """隔离区筛选（全部/是/否）"""
        self._quar_filter = mode
        self.btn_quar_all.setChecked(mode == "all")
        self.btn_quar_yes.setChecked(mode == "yes")
        self.btn_quar_no.setChecked(mode == "no")
        self._apply_filter()

    def _set_note_filter(self, mode):
        """是否有备注筛选（全部/是/否）"""
        self._has_note_filter = mode
        self.btn_note_all.setChecked(mode == "all")
        self.btn_note_yes.setChecked(mode == "yes")
        self.btn_note_no.setChecked(mode == "no")
        self._apply_filter()

    def _on_color_toggled(self):
        """颜色复选框变化：更新已勾选集合并刷新"""
        self.color_filters = {k for k, cb in self.color_checks.items() if cb.isChecked()}
        self._apply_filter()

    @staticmethod
    def _name_cols(df):
        """全列关键字搜索：排除内部维护列(data_id/隔离区/_read 等)后，所有文本/对象列均参与匹配。"""
        _internal = {"data_id", "隔离区", "_read", "_quarantined"}
        cols = [c for c in df.columns if c not in _internal]
        # 仅保留可转字符串搜索的列（跳过纯数值对象列也 OK，str() 同样能匹配，故全部纳入）
        return cols

    @staticmethod
    def _first_col(df, candidates):
        """按候选顺序取第一个存在的列名，全不存在返回 None。"""
        return next((c for c in candidates if c in df.columns), None)

    def _feed_status_buckets(self, df):
        """投料状态四档的**互斥**掩码字典；数量列缺失时返回 None。

        v43.174 抽出为独立方法：`_feed_status_mask`（真正筛选）与下拉级联
        （`_refresh_cascade_combos` 判断某档是否有行）**必须同源**——
        历史上「半成品分类」就出过兜底与主链不一致导致「筛选之后是空的」。
        """
        act_col = self._first_col(
            df, ["数量-实际", "实际", "实际数量", "数量 - 实际", "actual"])
        qty_col = self._first_col(
            df, ["数量-定额", "定额", "定额数量", "数量 - 定额", "quota"])
        if not act_col or not qty_col:
            return None
        a = pd.to_numeric(df[act_col], errors="coerce")
        q = pd.to_numeric(df[qty_col], errors="coerce")
        a_is_zero = a == 0
        a_pos = a > 0
        q_pos = q > 0
        q_is_zero = q == 0
        m_unfed = a_is_zero & q_pos                    # 未投料
        m_neg = a_pos & q_pos & (a < q)               # 负损
        m_wrong = q_is_zero & a_pos                   # 疑似投错
        m_normal = ~(m_unfed | m_neg | m_wrong)       # 正常/超投（NaN 也落此档）
        return {
            "未投料": m_unfed,
            "负损": m_neg,
            "疑似投错": m_wrong,
            "正常/超投": m_normal,
        }

    def _feed_status_mask(self, df):
        """投料状态掩码：四档互斥，缺列则全 False。

        未投料    : actual == 0 且 quota > 0
        负损      : actual > 0 且 quota > 0 且 actual < quota
        疑似投错  : quota == 0 且 actual > 0
        正常/超投 : 以上都不满足（含 quota/actual 为 NaN 的行）
        """
        buckets = self._feed_status_buckets(df)
        if buckets is None:
            return pd.Series(False, index=df.index)
        want = self._feed_status
        if not want or want == FEED_STATUS_ALL:
            return pd.Series(True, index=df.index)
        picked = buckets.get(want)
        if picked is None:
            return pd.Series(True, index=df.index)
        return picked

    def _semi_class_values(self, df):
        """取半成品分类取值序列：有「半成品重分类」列用列值，否则用 400/410 前缀推断。"""
        semi_col = self._semi_class_col or "半成品重分类"
        if semi_col in df.columns:
            return df[semi_col].astype(str).str.strip()
        # 兜底：无该列时按 物料编码/组件物料号 的 400/410 前缀判定，命中记对应分类，否则空串
        code_col = self._first_col(df, ["物料编码", "组件物料号"])
        if not code_col:
            return pd.Series("", index=df.index, dtype=object)
        codes = df[code_col].fillna("").astype(str).str.strip()
        vals = pd.Series("", index=df.index, dtype=object)
        for prefix, cls in PREFIX_TO_SEMI_CLASS:
            hit = codes.str.startswith(prefix)
            if hit.any():
                vals = vals.mask(hit, cls)
        return vals

    def _semi_class_mask(self, df):
        """半成品分类掩码：空集合=全True；否则按分类取值多选 OR。

        v43.145 修复（用户实测「只有点全部才出数据」）：
        原写法对虚拟项 `((vals == m) | blank) & fac.str.contains("食品")`——
        把「列值精确匹配」也 AND 上「工厂」列含食品/饮料。但本看板取数列白名单
        （main_window._show_semi_dashboard 的 candidates）里没有「工厂」列，
        fac 恒为空串 → str.contains 恒 False → 虚拟项掩码恒 0 → 默认勾选 0 条。

        现改为：列值精确匹配**恒生效**；空值行的「工厂名兜底」只在 df 确实含
        「工厂」列时才叠加，缺列则退化为纯精确匹配。
        无半成品重分类列时 _semi_class_values 走 400/410 前缀映射，结果同样是分类名。
        """
        if not self._semi_class_filter:
            return pd.Series(True, index=df.index)
        vals = self._semi_class_values(df)
        mask = pd.Series(False, index=df.index)
        has_fac = "工厂" in df.columns
        if has_fac:
            fac = df["工厂"].astype(str)
            blank = vals == ""
        for m in self._semi_class_filter:
            hit = vals == m                      # 精确匹配：任何情况下都生效
            if m == "食品成品半成品" and has_fac:
                hit = hit | (blank & fac.str.contains("食品", na=False))
            elif m == "饮料成品半成品" and has_fac:
                hit = hit | (blank & fac.str.contains("饮料", na=False))
            mask = mask | hit
        return mask

    def _mtd_mask(self, df):
        """组件物料类型描述掩码：all=全True / 具体值=列值==该值。"""
        if self._mtd_filter == "all" or not self._mtd_col:
            return pd.Series(True, index=df.index)
        if self._mtd_col not in df.columns:
            return pd.Series(True, index=df.index)
        vals = df[self._mtd_col].astype(str).str.strip()
        return vals == self._mtd_filter

    def _unit_mask(self, df):
        """单位掩码：空集合=全True / 非空=列值OR命中被勾选单位集合。列缺失则全True。"""
        if not self._unit_filter or not self._unit_col:
            return pd.Series(True, index=df.index)
        if self._unit_col not in df.columns:
            return pd.Series(True, index=df.index)
        vals = df[self._unit_col].astype(str).str.strip()
        return vals.isin(self._unit_filter)

    def _build_semi_checkboxes(self, unique_vals):
        """构建半成品分类复选框组：QGridLayout 两行（v43.146）。

        row0 = [全部, 食品成品半成品, 食品综合组半成品, 食品配料中心半成品, 食品辅原料]
        row1 = [饮料成品半成品, 饮料综合组半成品仓, (数据里出现的其他分类…)]

        分类名取自模块级固定清单 SEMI_CLASS_FOOD / SEMI_CLASS_DRINK，
        不再依赖 unique_vals 动态生成（裴哥 2026-10-04：「再加这 4 个，然后分 2 行，
        食品饮料分一行」）。原因：① 打开看板取的是主表 source_model 的 df，
        主表若被左侧筛选面板收窄，unique_vals 会缺项（曾只剩 2 项）；
        ② 动态列表每次打开顺序可能不同，勾选体验不稳定。
        数据里出现的固定清单之外的分类仍会追加到 row1 末尾，不会丢数据。
        默认勾选 SEMI_CLASS_DEFAULT（食品/饮料成品半成品）。
        """
        while self._semi_class_layout.count():
            it = self._semi_class_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                # v43.147：必须先 setParent(None) 脱离父容器，否则 deleteLater
                # 延迟执行期间旧控件仍 visible 且占几何位置 → 出现重复项残影
                w.setParent(None)
                # v44.17：但 setParent(None) 会让 w 立刻变成独立顶层窗口（带「ZPP011」
                # 标题栏、出任务栏）。半成品分类在筛选/数据刷新时高频重建，deleteLater
                # 是延迟到事件循环下一拍才销毁，这一拍内这批顶层窗口就堆满任务栏/桌面
                # （用户实测半成品分类按钮刷一整排）。立即 hide() 掐掉可见性再排队销毁：
                # 既保住 v43.147 防占几何残影的本意，又不会残留成可见顶层窗口堆积。
                w.hide()
                w.deleteLater()
        self._semi_class_checkboxes = {}
        all_cb = QCheckBox("全部")
        all_cb.setChecked(False)
        all_cb.setToolTip("不按半成品分类筛选（显示全部 400/410 记录）")
        all_cb.stateChanged.connect(self._on_semi_class_changed)
        self._semi_class_layout.addWidget(all_cb, 0, 0)
        self._semi_class_checkboxes["__all__"] = all_cb

        default_on = set(SEMI_CLASS_DEFAULT)
        row = 0
        col = 1
        for names in (SEMI_CLASS_FOOD, SEMI_CLASS_DRINK):
            for v in names:
                cb = QCheckBox(v)
                cb.setChecked(v in default_on)
                cb.setToolTip("按「%s」筛选" % v)
                cb.stateChanged.connect(self._on_semi_class_changed)
                self._semi_class_layout.addWidget(cb, row, col)
                self._semi_class_checkboxes[v] = cb
                col += 1
            row += 1
            col = 0
        # 数据里出现的固定清单之外的分类：补到 row1 末尾，避免漏项
        for v in merge_semi_class_values(unique_vals):
            if v in self._semi_class_checkboxes:
                continue
            cb = QCheckBox(v)
            cb.setChecked(False)
            cb.setToolTip("按「%s」筛选" % v)
            cb.stateChanged.connect(self._on_semi_class_changed)
            self._semi_class_layout.addWidget(cb, 1, col)
            self._semi_class_checkboxes[v] = cb
            col += 1
        self._semi_class_filter = set(default_on)

    def _build_unit_checkboxes(self, unique_vals):
        """构建单位下拉列表：全部 + 各值。"""
        self.grp_unit.blockSignals(True)
        kept = self.grp_unit.currentText()
        self.grp_unit.clear()
        self.grp_unit.addItem("全部")
        for v in unique_vals:
            self.grp_unit.addItem(v)
        if kept and kept != "全部" and kept in self.grp_unit.itemTexts():
            self.grp_unit.setCurrentText(kept)
        self.grp_unit.blockSignals(False)

    def _read_mask(self, df, mode):
        """已读/未读掩码：all=全True / 已读=_read==1 / 未读=_read!=1(含0或NaN)。"""
        if mode == "all" or "_read" not in df.columns:
            return pd.Series(True, index=df.index)
        _r = pd.to_numeric(df["_read"], errors="coerce").fillna(0)
        if mode == "已读":
            return _r == 1
        if mode == "未读":
            return _r != 1
        return pd.Series(True, index=df.index)

    def _on_read_changed(self, text):
        self._read_filter = text
        self._apply_filter()

    def _workshop_mask(self, df, mode):
        """车间掩码：all=全True / 车间名=车间列==该值。列缺失则全True。"""
        if mode == "all" or not self._workshop_col:
            return pd.Series(True, index=df.index)
        if self._workshop_col not in df.columns:
            return pd.Series(True, index=df.index)
        vals = df[self._workshop_col].astype(str).str.strip()
        return vals == mode

    def _quar_mask(self, df, mode):
        """隔离区掩码：all=全True / yes=隔离区列=='是' / no=隔离区列!='是'。列缺失则全True。"""
        if mode == "all" or "隔离区" not in df.columns:
            return pd.Series(True, index=df.index)
        vals = df["隔离区"].astype(str).str.strip()
        if mode == "yes":
            return vals == "是"
        return vals != "是"

    def _note_mask(self, df, mode):
        """是否有备注掩码：all=全True / yes=备注非空 / no=备注为空。列缺失则全True。"""
        if mode == "all" or "备注" not in df.columns:
            return pd.Series(True, index=df.index)
        vals = df["备注"].astype(str).str.strip()
        if mode == "yes":
            return vals != ""
        return vals == ""

    def _color_mask(self, df):
        """颜色筛选掩码：空集合=全True；否则按 classify_row_color_keys 判断命中颜色集合。"""
        if not self.color_filters:
            return pd.Series(True, index=df.index)
        # 阈值交给 classify_row_color_keys 自己读 core.threshold_config：改造前这里
        # 绕道 AlertMonitor 猜一个数、猜不到就退 10.0，会和主表橙色对不上。
        mask = df.apply(
            lambda r: bool(classify_row_color_keys(r, df) & self.color_filters),
            axis=1)
        return mask

    def _name_mask(self, df):
        """全列关键字掩码：逗号/、/，分隔多值 OR；无关键词=全 True；无候选列=全 True。"""
        kws = [k.strip() for k in re.split("[,，、]", self._keywords) if k.strip()]
        if not kws:
            return pd.Series(True, index=df.index)
        cols = self._name_cols(df)
        if not cols:
            return pd.Series(True, index=df.index)
        m = pd.Series(False, index=df.index)
        for c in cols:
            s = df[c].astype(str).fillna("")
            for kw in kws:
                m = m | s.str.contains(kw, regex=False)
        return m

    # ------------------------------------------------------------------ 数据装载
    def set_data(self, df):
        df = df.copy()
        # v43.155（用户反馈「半成品看板没有半成品重分类这一列」）：
        # 看板取的是主表 source_model 的 df，而该 df 可能已丢失「半成品重分类」列
        # （如主表经左侧筛选栏/列过滤收窄后），于是表格里看不到这一列，
        # 可顶部「半成品分类」复选框照常筛得出数据（它走固定清单+400/410 兜底，
        # 不依赖该列存在）——用户完全不知道自己在筛哪一类。
        # 这里缺列时就地补齐，规则与 analyzer ②+③ 一致（口径唯一）。
        if "半成品重分类" not in df.columns:
            try:
                df, _added = ensure_semi_class_column(df)
            except Exception:
                # 补列失败不阻断看板：_semi_class_values 另有 400/410 前缀兜底
                df["半成品重分类"] = ""
        # 初始化守卫：set_data 内多处 setCurrentText/setChecked 会触发信号→_apply_filter，
        # 但此时 _unit_col/_workshop_col 等尚未初始化，直接跑会 AttributeError 崩溃。
        # 置 _initializing 期间让 _apply_filter 直接 return，初始化完成后再统一跑一次。
        self._initializing = True
        # 确保 data_id 存在（隔离区同步用）
        if "data_id" not in df.columns:
            if all(c in df.columns for c in ["订单日期", "流程订单", "物料编码"]):
                df["data_id"] = (df["订单日期"].astype(str) + "|" +
                                 df["流程订单"].astype(str) + "|" +
                                 df["物料编码"].astype(str))
            elif "工厂" in df.columns:
                df["data_id"] = (df["工厂"].astype(str) + "|" +
                                 df["订单日期"].astype(str) + "|" +
                                 df["流程订单"].astype(str) + "|" +
                                 df["物料编码"].astype(str))
        # 隔离区列：比对当前隔离集合（兼容4段uid与历史3段uid）
        try:
            _qset = get_quarantined_ids()
        except Exception:
            _qset = set()
        if "data_id" in df.columns:
            _did = df["data_id"].astype(str)
            _m = _did.isin(_qset)  # 直接匹配主表4段 data_id
            # 兼容历史3段 uid：隔离集合中取"后3段"(订单日期|流程订单|物料编码)与主表 data_id 后3段比对
            if _qset:
                _qset_tail3 = {u if len(u.split("|")) < 4 else "|".join(u.split("|")[-3:])
                               for u in _qset}
                _tail3 = _did.str.split("|").str[-3:].str.join("|")
                _m = _m | _tail3.isin(_qset_tail3)
            df["隔离区"] = _m.map({True: "是", False: ""})
        else:
            df["隔离区"] = ""
        # 备注列移到 data_id 前面，便于一眼看到疑难原因
        if "备注" in df.columns and "data_id" in df.columns:
            cols = list(df.columns)
            cols.remove("备注")
            cols.insert(cols.index("data_id"), "备注")
            df = df[cols]

        # 将隔离区列移到订单日期前（让用户一眼可见）
        if "隔离区" in df.columns and "订单日期" in df.columns:
            cols = list(df.columns)
            cols.remove("隔离区")
            idx = cols.index("订单日期")
            cols.insert(idx, "隔离区")
            df = df[cols]

        # v43.155：半成品重分类列移到「组件物料类型描述」之后。
        # 该列是本看板的核心视角（顶部整个筛选器都在筛它），原先常落在第 30+ 位，
        # 36 列的表格不横向拖到底根本看不到，等于「筛了却不知道在筛什么」。
        # 放在组件物料类型描述旁边，语义相邻且位置靠前。
        if "半成品重分类" in df.columns:
            cols = list(df.columns)
            cols.remove("半成品重分类")
            _anchor = next((c for c in ("组件物料类型描述", "组件物料类型", "物料类型")
                            if c in cols), None)
            _idx = cols.index(_anchor) + 1 if _anchor else len(cols)
            cols.insert(_idx, "半成品重分类")
            df = df[cols]

        self.original_df = df.copy()

        # 从 SQLite 加载已读来源（仅已读行保留来源，未读留空）
        if "data_id" in self.original_df.columns:
            try:
                from core.read_status import load_read_status
                data_ids = [str(x) for x in self.original_df["data_id"].tolist()]
                status_map = load_read_status(data_ids)
                if status_map:
                    source_map = {did: vals[5] if len(vals) > 5 and vals[5] else ''
                                  for did, vals in status_map.items()}
                    self.original_df["_read_source"] = self.original_df["data_id"].astype(str).map(source_map).fillna('').astype(str)
                    # 只有已读的行才保留来源；未读行清空
                    if "_read" in self.original_df.columns:
                        self.original_df.loc[self.original_df["_read"] != 1, "_read_source"] = ''
                else:
                    self.original_df["_read_source"] = ''
            except Exception:
                self.original_df["_read_source"] = ''

        # 生成已读来源显示列（手动/自动；未读行显示为空）
        def _fmt_source(v):
            if pd.isna(v) or v == '':
                return ''
            s = str(v).strip().lower()
            if s == 'auto':
                return '自动'
            elif s == 'manual':
                return '手动'
            return str(v)
        if "_read_source" in self.original_df.columns:
            self.original_df["已读来源"] = self.original_df["_read_source"].apply(_fmt_source)
        else:
            self.original_df["已读来源"] = ''

        self.source_model = DataFrameModel()
        self.source_model.setDataFrame(df)
        self.table_view.setModel(self.source_model)
        # v43.300：列宽自适应统一交给 AdaptiveTable 控制器（不再同步 resizeColumnsToContents，
        # 历史「同步逐行测宽卡死主线程」）。v43.335：旧 apply_board_visual 已移除，
        # 改由本组件 set_data 末尾自行 install_adaptive + schedule_initial() 延迟首帧重算。
        # 控制器按列名识别、尊重用户手动拖拽过的列宽。
        try:
            from gui_pyside6.utils.table_autofit import get_adaptive
            _ctrl = get_adaptive(self.table_view)
            if _ctrl is not None:
                _ctrl.request_refit(0)
        except Exception:
            import traceback
            traceback.print_exc()
        # 行高统一走设计稿规格（36px）；setup_ui 里设过一次，这里曾把它压回 28
        self.table_view.verticalHeader().setDefaultSectionSize(SIZE_PX["tableRow"])
        if "data_id" in df.columns:
            self.table_view.setColumnHidden(df.columns.get_loc("data_id"), True)
        # 初始化投料状态筛选器（默认「全部」；四档互斥）
        self._feed_status = FEED_STATUS_ALL
        self.cmb_feed_status.blockSignals(True)
        self.cmb_feed_status.setCurrentText(FEED_STATUS_ALL)
        self.cmb_feed_status.blockSignals(False)
        # 初始化半成品分类筛选器：默认只勾「食品成品半成品」「饮料成品半成品」
        # 无半成品重分类列时仍可用（_semi_class_values 走 400/410 前缀兜底）
        self._semi_class_col = "半成品重分类" if "半成品重分类" in df.columns else None
        if self._semi_class_col:
            unique_vals = df["半成品重分类"].dropna().astype(str).str.strip().unique()
            unique_vals = sorted(v for v in unique_vals if v)
        else:
            unique_vals = []
        self._semi_unique = list(unique_vals)   # 「重置」时按同一份清单重建复选框
        self._build_semi_checkboxes(unique_vals)
        # 初始化 已读/未读 筛选器（默认只显示未读；set_data 里 setCurrentText 会覆盖 __init__ 默认值，需显式重置）
        self._read_filter = "未读"
        self._read_col = "_read" if "_read" in df.columns else None
        if self._read_col:
            self.combo_read.setCurrentText("未读")
        self._hide_filter("read", not self._read_col)
        # 初始化组件物料类型描述筛选器
        self._mtd_col = "组件物料类型描述" if "组件物料类型描述" in df.columns else None
        if self._mtd_col:
            # v43.174：首填也走公共件 replace_combo_items，与级联刷新同一套逻辑
            #（含「食品成品/饮料成品」排除，半成品子集永远筛不出成品类型，v43.81 既有口径）
            unique_vals = sorted(
                v for v in df[self._mtd_col].dropna().astype(str).str.strip().unique()
                if v and v not in self._CASCADE_EXCLUDE_MTD)
            self._mtd_filter, _ = replace_combo_items(
                self.combo_mtd, unique_vals, "all", '_mtd_filter')
        else:
            self._hide_filter("mtd", True)
        # 初始化车间筛选器
        self._workshop_col = "车间" if "车间" in df.columns else None
        if self._workshop_col:
            unique_vals = sorted(
                v for v in df["车间"].dropna().astype(str).str.strip().unique() if v)
            self._workshop_filter, _ = replace_combo_items(
                self.combo_workshop, unique_vals, "all", '_workshop_filter')
        else:
            self._hide_filter("workshop", True)
        # 初始化单位筛选器
        self._unit_col = "单位" if "单位" in df.columns else None
        if self._unit_col:
            unique_vals = df["单位"].dropna().astype(str).str.strip().unique()
            unique_vals = sorted(v for v in unique_vals if v)
            self._build_unit_checkboxes(unique_vals)
        else:
            self._hide_filter("unit", True)
        self._unit_filter = set()
        # 初始化隔离区筛选器（始终可见，因为隔离区列由本对话框计算）
        self._quar_filter = "no"
        self.btn_quar_no.setChecked(True)
        # 初始化备注筛选器
        self._has_note_filter = "all"
        self.btn_note_all.setChecked(True)
        self._initializing = False
        self._apply_filter()
        # v43.335：旧 apply_board_visual 末尾负责 install_adaptive + schedule_initial，
        # 剥壳后必须自行安装，否则 get_adaptive() 恒 None、列宽退化成 Qt 等宽。
        # 幂等：重复 set_data 不重装，避免两套控制器打架。
        try:
            from gui_pyside6.utils.table_autofit import install_adaptive, get_adaptive
            if get_adaptive(self.table_view) is None:
                _auto = install_adaptive(self.table_view, mode='content', key='半成品看板')
                _auto.schedule_initial()
        except Exception:
            import traceback
            traceback.print_exc()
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
        # v44.17：恢复用户自定义列顺序（「列顺序设置」对话框 / 拖动表头保存的顺序）。
        # 放在 setModel 之后、列宽自适应与环比角标落定后；restore_column_order 内部
        # 已屏蔽 sectionMoved 信号，不会把恢复的中间态反向写盘。
        try:
            _saved_order = BoardLayoutManager.load_board_order(self.BOARD_KEY)
            if _saved_order:
                BoardLayoutManager.restore_column_order(self.table_view, _saved_order)
        except Exception:
            import traceback
            traceback.print_exc()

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

    def _on_toggle_col_filter(self):
        """列头筛选按钮：切换 Excel 式取值筛选模式。"""
        on = self.col_filter_ctrl.toggle_mode()
        self.btn_col_filter.setChecked(on)
        set_col_filter_button_on(self.btn_col_filter, on)

    def _logical_column_order(self):
        """表格当前逻辑列顺序（原始列序），供「恢复默认」按钮用。"""
        model = self.table_view.model()
        if model is None:
            return []
        return [str(model.headerData(c, Qt.Horizontal)).replace('\n', '')
                for c in range(model.columnCount())
                if model.headerData(c, Qt.Horizontal)]

    def _open_column_order(self):
        """「列顺序」按钮：弹列顺序设置对话框，确定后应用并保存（方案B，不靠拖动）。"""
        from gui_pyside6.utils.board_layouts import open_board_column_order
        model = self.table_view.model()
        if model is None or model.columnCount() == 0:
            toast("当前没有数据，无法调整列顺序", parent=self)
            return
        if open_board_column_order(self, self.table_view, self.BOARD_KEY,
                                   self.BOARD_TITLE, self._logical_column_order()):
            toast("列顺序已更新并保存", parent=self)

    # ==================================================================
    # 投料状态 / 物料类型 / 车间 / 单位 四个下拉的「动态级联」（v43.174）
    # ==================================================================
    # 问题（实测2026-10-10 数据 ZPP011_20261001-20261008，offscreen逐选项真点）：
    #   · combo_mtd（物料类型）**完全没有级联**：只在 set_data 填一次，此后永不刷新。
    #     选「车间=1车间」后车间下拉收窄到 2 项，物料类型仍是全量 3 项，
    #     此时选「饮料半成品」→ 0 行（上下文死选项）。
    #     全量逐组合真点：16 个「车间×物料类型」组合里 7 个死选项（43.8%）。
    #   · 车间/单位原先用 **filtered（已含自己过滤的最终结果）** 重算选项 → **单向收缩不可逆**：
    #     初始 8 项选「1车间」后车间下拉**只剩 ['全部','1车间'] 2 项**，
    #     用户想换别的车间**必须先选回「全部」**。
    #   · 且两个刷新块都带 `not filtered.empty` 守卫 → 筛到 0 行时整个刷新被跳过，
    #     下拉保留上一次的陈旧选项，而那个选项在当前条件下必然 0 行。
    #   · cmb_feed_status（投料状态）5 项硬编码永不收窄，其中「疑似投错」
    #     （=定额=0 且 实际>0）在整个 400/410 子集里**恒 0 行** → 结构性死选项。
    #
    # 修法（与负损看板 v43.170 / 偏差率预警看板 v43.172 同源）：
    #   ① exclude-self（双向）：重算某下拉时用「除自己以外的所有条件」筛数据，
    #      而不是已过滤结果 —— 后者把自己算进去，导致选了 A 后 B 只剩 A 的交集。
    #   ② blockSignals：重填选项会触发 currentTextChanged → _apply_filter → 再刷新，
    #      无 blockSignals 会无限递归（由公共件 replace_combo_items 负责）。
    #   ③ 空结果收成只剩「全部」，**不**用 `not filtered.empty` 守卫跳过。
    #   ④ 级联刷新放在 mask 计算**之前**（否则用户先看到 0 条才刷新）。
    # ==================================================================

    def _other_conditions_mask(self, df, exclude):
        """构造「除 exclude 维度外、所有其他筛选条件」的与掩码。

        exclude 取 'feed' / 'mtd' / 'workshop' / 'unit'，用于级联时排除自己那一维。
        ⚠ 必须用 `_apply_filter` 里**同一套**掩码函数，否则级联结果与实际过滤不一致
        （历史上「半成品分类」就出过兜底与主链不同导致的空结果）。
        """
        mask = self._name_mask(df)
        if exclude != 'feed':
            mask = mask & self._feed_status_mask(df)
        mask = mask & self._semi_class_mask(df)
        if exclude != 'mtd':
            mask = mask & self._mtd_mask(df)
        if exclude != 'unit':
            mask = mask & self._unit_mask(df)
        if exclude != 'workshop':
            mask = mask & self._workshop_mask(df, self._workshop_filter)
        mask = (mask & self._quar_mask(df, self._quar_filter)
                & self._note_mask(df, self._has_note_filter)
                & self._color_mask(df)
                & self._read_mask(df, self._read_filter))
        return mask

    def _refresh_cascade_combos(self):
        """按「除自己以外的所有条件」重算 投料状态/物料类型/车间/单位 四个下拉的选项。

        blockSignals 由公共件 replace_combo_items 负责（防「重填 → currentTextChanged
        → _apply_filter → 再刷新」无限递归）；已选值失效时公共件直接把回退后的值
        返回给调用方，由本方法赋回**真实状态属性**。
        ⚠ 绝不用 setattr 写状态：attr 名漏前导下划线会静默建出幽灵属性、真状态从不更新，
        且 pyflakes 抓不到（F821 只查读不查 setattr 字符串参数）。
        """
        if getattr(self, '_initializing', False):
            return
        df = getattr(self, 'original_df', None)
        if df is None or df.empty or not hasattr(self, 'source_model'):
            return

        # --- 物料类型：按「除自己外」的条件重算 ---
        mtd_vals = cascade_options(
            df, self._other_conditions_mask(df, exclude='mtd'),
            self._mtd_col, self._CASCADE_EXCLUDE_MTD)
        keep_mtd, _ = replace_combo_items(
            self.combo_mtd, mtd_vals, self._mtd_filter, '_mtd_filter')
        self._mtd_filter = keep_mtd

        # --- 车间：按「除自己外」的条件重算（双向可逆的关键） ---
        ws_vals = cascade_options(
            df, self._other_conditions_mask(df, exclude='workshop'),
            self._workshop_col)
        keep_ws, _ = replace_combo_items(
            self.combo_workshop, ws_vals, self._workshop_filter, '_workshop_filter')
        self._workshop_filter = keep_ws

        # --- 单位：同车间口径（grp_unit 虽是 QComboBox 而非复选框组，状态仍是 set） ---
        unit_vals = cascade_options(
            df, self._other_conditions_mask(df, exclude='unit'), self._unit_col)
        cur_unit = next(iter(self._unit_filter), 'all') if self._unit_filter else 'all'
        keep_unit, _ = replace_combo_items(
            self.grp_unit, unit_vals, cur_unit, '_unit_filter')
        self._unit_filter = set() if keep_unit == 'all' else {keep_unit}

        # --- 投料状态：四档按「除自己外」的条件动态收窄 ---
        #  ⚠ 业务语义不变：「疑似投错」（=定额=0 且 实际>0）仍是合法的一档，
        #    只是当前 400/410 子集恰好 0 行而不再列出；换数据集有行时会自动回来。
        #    判活必须复用 _feed_status_buckets（与 _feed_status_mask 同源），
        #    不可另写一份数量比较逻辑。
        buckets = self._feed_status_buckets(df)
        if buckets is None:
            feed_vals = []
        else:
            other_feed = self._other_conditions_mask(df, exclude='feed')
            feed_vals = [name for name in FEED_STATUS_ITEMS
                         if name in buckets and bool((buckets[name] & other_feed).any())]
        cur_feed = self._feed_status if self._feed_status != FEED_STATUS_ALL else 'all'
        keep_feed, _ = replace_combo_items(
            self.cmb_feed_status, feed_vals, cur_feed, '_feed_status')
        self._feed_status = FEED_STATUS_ALL if keep_feed == 'all' else keep_feed

    def _apply_filter(self):
        if getattr(self, "_initializing", False):
            return
        if self.original_df is None or not hasattr(self, "source_model"):
            return
        df = self.original_df
        if df.empty:
            self.source_model.setDataFrame(df)
            self._sort_ctrl.reapply()
            set_empty_hint(self.table_view, empty_hint_text(0, df, self._read_filter))
            if self.shell is not None:
                self.shell.set_status("0 条记录")
                self.shell.set_total_hits(0)
            return
        # v43.174：四个下拉的选项随其他筛选条件级联刷新。
        # 放在 mask 计算**之前** —— 放在之后会晚一步（用户先看到 0 条才刷新）。
        self._refresh_cascade_combos()
        # 逐项算出掩码而不是写成一条长表达式：AND 结果与原来完全一致，
        # 顺带得到每个条件单独的命中数（抽屉徽章就靠它，不用为徽章再算一遍）
        terms = {
            "keywords": self._name_mask(df),
            "feed_status": self._feed_status_mask(df),
            "semi_class": self._semi_class_mask(df),
            "mtd": self._mtd_mask(df),
            "unit": self._unit_mask(df),
            "workshop": self._workshop_mask(df, self._workshop_filter),
            "quar": self._quar_mask(df, self._quar_filter),
            "note": self._note_mask(df, self._has_note_filter),
            "color": self._color_mask(df),
            "read": self._read_mask(df, self._read_filter),
            "净偏差数量": self._net_dev_qty_mask(df),
        }
        mask = pd.Series(True, index=df.index)
        for _term in terms.values():
            mask &= _term
        filtered = df[mask].copy().reset_index(drop=True)
        # 叠加 Excel 式列头取值过滤（就地过滤，视图行号不变，选中/双击/导出零回归）
        if hasattr(self, "col_filter_ctrl"):
            filtered = self.col_filter_ctrl.mask_dataframe(filtered)
        self.source_model.setDataFrame(filtered)
        self._sort_ctrl.reapply()
        set_empty_hint(self.table_view,
                       empty_hint_text(len(filtered), df, self._read_filter))
        semi_tag = "、".join(sorted(self._semi_class_filter)) if self._semi_class_filter else "全部分类"
        note_tag = {"all": "全部", "yes": "有备注", "no": "无备注"}[self._has_note_filter]
        if self.shell is not None:
            # 状态条给完整口径文案，筛选条右侧只给数字（设计稿 4.3.1）
            self.shell.set_status("共 %d 条（%s · 投料状态「%s」· 关键字「%s」· %s）" % (
                len(filtered), semi_tag, self._feed_status, self._keywords, note_tag))
            self.shell.set_total_hits(len(filtered))
            self.shell.set_filter_active(self._active_filter_keys())
            for key, term in terms.items():
                self.shell.set_filter_hits(key, int(term.sum()))
            self._report_selection()
        # v43.174：原先挂在末尾的「车间/单位动态刷新」两块已删除 ——
        #   ① 它们用 filtered（含自己过滤的最终结果）重算 → 单向收缩不可逆；
        #   ② 且带 `not filtered.empty` 守卫 → 筛到 0 行时整块被跳过、下拉留陈旧选项。
        # 现统一由上方 _refresh_cascade_combos() 按 exclude-self 口径负责。

    # ------------------------------------------------------------------ 复制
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

    # ------------------------------------------------------------------ 右键菜单
    def show_context_menu(self, pos):
        index = self.table_view.indexAt(pos)
        if not index.isValid():
            return
        selection = self.table_view.selectionModel()
        selected_rows = sorted(set(idx.row() for idx in selection.selectedIndexes()))
        if index.row() not in selected_rows:
            self.table_view.clearSelection()
            self.table_view.selectRow(index.row())
            selected_rows = [index.row()]
        menu = QMenu()
        # 标记已读/未读
        mark_read_action = add_icon_action(menu, "✅ 标记为已读（选中行）")
        mark_read_action.triggered.connect(
            lambda: self._mark_selected_rows_read(selected_rows))
        mark_unread_action = add_icon_action(menu, "⭕ 标记为未读（选中行）")
        mark_unread_action.triggered.connect(
            lambda: self._mark_selected_rows_unread(selected_rows))
        menu.addSeparator()
        # 隔离区操作
        add_action = add_icon_action(menu, "⚠️ 加入隔离区(选中行)")
        add_action.triggered.connect(lambda: self._add_selected_to_quarantine())
        df = self.source_model.getDataFrame()
        if df is not None and selected_rows and "隔离区" in df.columns:
            try:
                all_q = all(str(df.iloc[r].get("隔离区", "")).strip() == "是"
                            for r in selected_rows if r < len(df))
            except Exception:
                all_q = False
            if all_q:
                cancel_action = add_icon_action(menu, "↩ 取消隔离(选中行)")
                cancel_action.triggered.connect(lambda: self._cancel_selected_quarantine())
        menu.addSeparator()
        _df_drill = self.source_model.getDataFrame()
        if _df_drill is not None and selected_rows:
            try:
                _rec = _df_drill.iloc[selected_rows[0]]
                _drill = add_icon_action(menu, "🔍 下钻该车间（主表筛选）")
                _drill.triggered.connect(
                    lambda: self.handoff_to_main.emit() if drill_to_workshop(self.main_window, _rec, "半成品看板") else None)
            except Exception:
                pass
        menu.exec_(self.table_view.viewport().mapToGlobal(pos))

    def _mark_selected_rows_read(self, rows):
        """标记所有选中行为已读（右键菜单）"""
        df = self.source_model.getDataFrame()
        if df is None:
            return
        # 收集要更新的 data_id 列表
        target_ids = []
        for r in rows:
            if r >= len(df):
                continue
            data_id = df.iloc[r].get('data_id')
            if not data_id:
                rs = df.iloc[r]
                data_id = build_data_id(rs, df)
            if data_id and data_id not in target_ids:
                target_ids.append(data_id)
        if not target_ids:
            return
        # 批量同步主表（循环外，向量化操作）
        count, records = self._sync_main_df_batch(target_ids, 1, df)
        if records:
            save_read_status_batch(records)
        self._refresh_main_table_once()
        if hasattr(self, 'original_df') and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'].isin(target_ids)
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 1
                self.original_df.loc[orig_mask, '_read_source'] = 'manual'
                if '状态' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '状态'] = '✓ 已读'
                if '已读来源' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '已读来源'] = '手动'
        self._apply_filter()
        toast(f"✅ 已标记 {count} 条为已读", parent=self)

    def _mark_selected_rows_unread(self, rows):
        """标记所有选中行为未读（右键菜单）"""
        df = self.source_model.getDataFrame()
        if df is None:
            return
        # 收集要更新的 data_id 列表
        target_ids = []
        for r in rows:
            if r >= len(df):
                continue
            data_id = df.iloc[r].get('data_id')
            if not data_id:
                rs = df.iloc[r]
                data_id = build_data_id(rs, df)
            if data_id and data_id not in target_ids:
                target_ids.append(data_id)
        if not target_ids:
            return
        # 批量同步主表（循环外，向量化操作）
        count, records = self._sync_main_df_batch(target_ids, 0, df)
        if records:
            save_read_status_batch(records)
        self._refresh_main_table_once()
        if hasattr(self, 'original_df') and 'data_id' in self.original_df.columns:
            orig_mask = self.original_df['data_id'].isin(target_ids)
            if orig_mask.any():
                self.original_df.loc[orig_mask, '_read'] = 0
                if '状态' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '状态'] = '未读'
                if '已读来源' in self.original_df.columns:
                    self.original_df.loc[orig_mask, '已读来源'] = ''
        self._apply_filter()
        toast(f"⭕ 已标记 {count} 条为未读", parent=self)

    def _sync_main_df(self, data_id, read_value):
        """同步主表内存中的已读状态（仅改内存，不做落盘和 UI 重建）

        在循环内调用，避免逐行重建主表模型（setDataFrame 会重建全量缓存，开销大）。
        落盘与 UI 重建由调用方在循环外统一做一次。
        返回 (success, already_status, fingerprint)
        """
        main_df = self.main_window.view_model.df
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

    def _sync_main_df_batch(self, target_ids, read_value, source_df):
        """批量同步主表内存中的已读状态（向量化操作，性能优化）

        相比 _sync_main_df 的逐行操作，此方法在循环外一次性完成所有更新。
        返回 (count, records) 其中 count 是实际更新的条数，records 是用于落盘的记录列表。
        """
        main_df = self.main_window.view_model.df
        if main_df is None or not target_ids:
            return 0, []

        # 确保主表有 data_id 列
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
                    main_df['订单日期'].astype(str) + '|' +
                    main_df['流程订单'].astype(str) + '|' +
                    main_df['物料编码'].astype(str)
                )

        # 确保 _read 列存在
        if '_read' not in main_df.columns:
            main_df['_read'] = 0

        # 向量化批量更新
        mask = main_df['data_id'].isin(target_ids)
        if not mask.any():
            return 0, []

        # 记录更新前的状态（用于判断是否需要落盘）
        current_vals = main_df.loc[mask, '_read']
        need_update = current_vals != read_value
        updated_ids = main_df.loc[mask, 'data_id'].tolist()

        # 批量赋值（向量化操作，比 at[] 快得多）
        main_df.loc[mask & need_update, '_read'] = read_value

        # 构建落盘记录
        records = []
        count = int(need_update.sum())
        if count > 0:
            # 获取 fingerprint
            fingerprints = {}
            if 'fingerprint' in main_df.columns:
                for did in updated_ids:
                    row_mask = main_df['data_id'] == did
                    if row_mask.any():
                        idx = main_df[row_mask].index[0]
                        fingerprints[did] = main_df.at[idx, 'fingerprint']
                    else:
                        fingerprints[did] = ''
            else:
                fingerprints = {did: '' for did in updated_ids}

            # 从 source_df 获取 qty 和 note（使用更新后的数据）
            for did in updated_ids:
                if did in fingerprints:
                    qty = snapshot_qty_for(source_df, did)
                    note = snapshot_note_for(source_df, did)
                    net = snapshot_net_for(source_df, did)
                    records.append((did, read_value, fingerprints[did], qty, note, None, 'manual', net))

        # 只赋值一次 view_model.df
        self.main_window.view_model.df = main_df
        return count, records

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

    def _selected_ids(self):
        df = self.source_model.getDataFrame() if hasattr(self, "source_model") else None
        if df is None:
            return set()
        selection = self.table_view.selectionModel()
        if not selection:
            return set()
        rows = sorted(set(idx.row() for idx in selection.selectedIndexes()))
        ids = set()
        for r in rows:
            if r >= len(df):
                continue
            did = df.iloc[r].get("data_id")
            if not did:
                rs = df.iloc[r]
                did = build_data_id(rs, df)
            if did:
                ids.add(str(did))
        return ids

    def _add_selected_to_quarantine(self):
        ids = self._selected_ids()
        if not ids:
            toast("请先选中要加入隔离区的行", parent=self)
            return
        reason = _ask_quarantine_reason(self, "加入隔离区")
        if reason is None:
            return
        basis = "手动:" + reason
        add_quarantine_batch([(uid, reason, basis) for uid in ids])
        self._sync_quarantine(ids, True)
        toast(f"⚠️ 已加入隔离区 {len(ids)} 条", parent=self)

    def _cancel_selected_quarantine(self):
        ids = self._selected_ids()
        if not ids:
            return
        for uid in ids:
            remove_quarantine(uid)
        self._sync_quarantine(ids, False)
        toast(f"↩ 已取消隔离 {len(ids)} 条", parent=self)

    def _sync_quarantine(self, ids, flag):
        """同步主表内存 _quarantined + source_model，并刷新本看板隔离区列（与隔离区对话框一致）。"""
        main_df = self.main_window.view_model.df if self.main_window else None
        if main_df is not None and "data_id" in main_df.columns and "_quarantined" in main_df.columns:
            main_df.loc[main_df["data_id"].isin(ids), "_quarantined"] = 1 if flag else 0
            self.main_window.view_model.df = main_df
            if self.main_window.source_model is not None:
                self.main_window.source_model.mark_quarantine(ids, flag)
                if hasattr(self.main_window, "_apply_column_visibility_by_name"):
                    self.main_window._apply_column_visibility_by_name()
            if hasattr(self.main_window, "stats_cards") and self.main_window.stats_cards is not None:
                self.main_window.stats_cards.refresh(main_df)
        # 同时更新本看板自己的 original_df（关键：否则 _color_mask 会读到旧值，导致加入隔离区后数据消失）
        if (hasattr(self, "original_df") and "data_id" in self.original_df.columns
                and "隔离区" in self.original_df.columns):
            self.original_df.loc[self.original_df["data_id"].isin(ids), "隔离区"] = "是" if flag else ""
        # 同时更新本看板 source_model 的 _quarantined 列，确保颜色筛选不丢失数据
        if (hasattr(self, "source_model") and self.source_model is not None
                and hasattr(self, "original_df") and self.original_df is not None
                and "data_id" in self.original_df.columns and "_quarantined" in self.original_df.columns):
            id_set = set(str(i) for i in ids)
            mask = self.original_df["data_id"].astype(str).isin(id_set)
            self.source_model._data.loc[mask, "_quarantined"] = 1 if flag else 0
            positions = {i for i, v in enumerate(mask) if v}
            if flag:
                self.source_model._quarantined_rows |= positions
            else:
                self.source_model._quarantined_rows -= positions
            last_col = max(self.source_model.columnCount() - 1, 0)
            for pos in positions:
                self.source_model.dataChanged.emit(self.source_model.index(pos, 0),
                                                   self.source_model.index(pos, last_col))
        self._apply_filter()

    def on_double_click(self, index):
        """双击看板行 → 定位主表对应行（原表行号优先，data_id 兜底）。"""
        if not index.isValid():
            return
        df = self.source_model.getDataFrame()
        if index.row() < len(df):
            locate_row(self.main_window, df.iloc[index.row()], parent=self, link_source="半成品看板")
            self.handoff_to_main.emit()

    # ------------------------------------------------------------------ 导出
    def export_excel(self):
        """导出当前筛选结果（投料状态口径，含四档分类）。"""
        cur_df = self.source_model.getDataFrame() if hasattr(self, "source_model") else None
        if cur_df is None or cur_df.empty:
            toast("当前筛选结果为空，无可导出的记录", parent=self)
            return
        from gui_pyside6.save_guard import safe_save
        default_name = "半成品看板.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, f"导出半成品看板（共 {len(cur_df)} 条）", default_name, "Excel files (*.xlsx)")
        if path:
            export_df = cur_df.drop(columns=['data_id', '原表行号'], errors='ignore')
            saved = safe_save(self, path, lambda p: to_excel_autofit(export_df, p), what="半成品看板")
            if saved:
                toast(f"已导出 {len(export_df)} 条记录到 {saved}", parent=self)


def _ask_quarantine_reason(parent, title: str) -> str | None:
    """弹出自定义「加入隔离区」对话框（显式确定/取消按钮，替代 QInputDialog.getText）。
    返回原因字符串，点取消/关闭返回 None。
    """
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setFixedWidth(420)
    layout = QVBoxLayout(dlg)

    hint = QLabel("填写疑难原因（可选）：")
    layout.addWidget(hint)

    edit = QLineEdit()
    edit.setPlaceholderText("留空则默认填入「手动隔离」")
    layout.addWidget(edit)

    btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    btn_box.accepted.connect(dlg.accept)
    btn_box.rejected.connect(dlg.reject)
    layout.addWidget(btn_box)

    edit.setFocus()
    if dlg.exec() == QDialog.Accepted:
        return edit.text().strip() or "手动隔离"
    return None


def _demo_dataframe():
    """构造含必要列的示例数据（覆盖投料状态四档 + 400/410 前缀 + 缺列兜底两种情形）。"""
    rows = [
        # 400 食品：未投料
        {"工厂": "1101食品", "订单日期": "2026-06-01", "流程订单": "SO001", "物料编码": "400111111",
         "名称": "薯片半成品A", "数量-定额": 100.0, "数量-实际": 0.0, "单位": "kg",
         "车间": "一车间", "组件物料类型描述": "食品半成品", "半成品重分类": "食品成品半成品",
         "备注": "", "状态": "未读", "_read": 0, "_quarantined": 0},
        # 400 食品：负损
        {"工厂": "1101食品", "订单日期": "2026-06-01", "流程订单": "SO002", "物料编码": "400222222",
         "名称": "薯片半成品B", "数量-定额": 100.0, "数量-实际": 60.0, "单位": "kg",
         "车间": "一车间", "组件物料类型描述": "食品半成品", "半成品重分类": "食品成品半成品",
         "备注": "缺料", "状态": "未读", "_read": 0, "_quarantined": 0},
        # 410 饮料：疑似投错（定额=0 实际>0）
        {"工厂": "1102饮料", "订单日期": "2026-06-02", "流程订单": "SO003", "物料编码": "410333333",
         "名称": "饮料半成品C", "数量-定额": 0.0, "数量-实际": 50.0, "单位": "L",
         "车间": "二车间", "组件物料类型描述": "饮料半成品", "半成品重分类": "饮料成品半成品",
         "备注": "", "状态": "未读", "_read": 0, "_quarantined": 0},
        # 410 饮料：正常/超投
        {"工厂": "1102饮料", "订单日期": "2026-06-02", "流程订单": "SO004", "物料编码": "410444444",
         "名称": "饮料半成品D", "数量-定额": 80.0, "数量-实际": 90.0, "单位": "L",
         "车间": "二车间", "组件物料类型描述": "饮料半成品", "半成品重分类": "饮料成品半成品",
         "备注": "", "状态": "未读", "_read": 0, "_quarantined": 0},
        # 食品辅原料：默认应被半成品分类筛选排除
        {"工厂": "1101食品", "订单日期": "2026-06-03", "流程订单": "SO005", "物料编码": "100555555",
         "名称": "食用油", "数量-定额": 50.0, "数量-实际": 0.0, "单位": "kg",
         "车间": "一车间", "组件物料类型描述": "食品辅原料", "半成品重分类": "食品辅原料",
         "备注": "", "状态": "未读", "_read": 0, "_quarantined": 0},
    ]
    return pd.DataFrame(rows)


_APP = None  # QApplication 引用，避免局部变量被 GC 导致 Qt 崩溃


def main():
    """独立运行入口：构造示例数据并打开看板（默认不进入事件循环，便于冒烟验证）。

    v43.335：改为 DashboardShell + SemiContent 组合，与生产路径完全一致。
    """
    global _APP
    import sys
    from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout
    from gui_pyside6.components.dashboard_shell import DashboardShell
    _APP = QApplication.instance() or QApplication(sys.argv)
    content = SemiContent(None)
    content.set_data(_demo_dataframe())
    shell = DashboardShell()
    shell.set_title("半成品看板")
    shell.set_content(content)
    shell.set_status("示例数据")
    content.shell = shell
    dlg = QDialog()
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(shell)
    dlg.resize(1400, 800)
    content.close_requested.connect(dlg.close)
    dlg.show()
    return dlg


if __name__ == '__main__':
    main()
