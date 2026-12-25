# -*- coding: utf-8 -*-
"""
隔离区对话框 - 列出已隔离的疑难数据，支持取消隔离、查看明细、双击定位主表
v42.37 新增：Tab2「失效复核」——监控隔离区旧数据改动（如负损→补投相符），
可手动扫描并一键移出已失效记录。
v43.358 新增：Tab3「豁免台账」——列出所有已豁免记录并提供「取消豁免并放回隔离区」。
自动隔离不再抓回已豁免记录之后，这些行永远不会回到 Tab1，没有这一页就再也点不到
「取消豁免」。
"""
import functools

import pandas as pd
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableView, QTabWidget,
    QPushButton, QAbstractItemView, QMenu, QFileDialog, QLabel, QWidget,
    QLineEdit, QComboBox, QInputDialog, QHeaderView,
)
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtGui import QDoubleValidator
from gui_pyside6.utils.table_autofit import install_adaptive, get_adaptive
from gui_pyside6.utils.excel_autofit import to_excel_autofit
from gui_pyside6.models.data_frame_model import DataFrameModel
from gui_pyside6.dialogs.col_filter_ui import (
    make_col_filter_button, make_col_filter_hint_label, set_col_filter_button_on,
)
from core.quarantine_manager import (
    remove_quarantine, remove_quarantine_batch, get_quarantine_records, scan_expired_quarantine,
    update_quarantine_reason, set_exempted, is_exempted,
    add_quarantine_batch, get_exempted_records,
)
from core.auto_quarantine import load_auto_quarantine_config
from core.read_status import save_read_status_batch
from gui_pyside6.services.data_service import snapshot_qty_for, snapshot_note_for, snapshot_net_for
from gui_pyside6.widgets.toast import toast
from gui_pyside6.utils.locate import locate_row, link_stash_accept
from gui_pyside6.utils.table_sort import enable_click_sort
from gui_pyside6.widgets.sort_badge_header import SortBadgeHeader
from gui_pyside6.utils.column_filter import ColumnFilterController
from gui_pyside6.utils.board_empty_hint import set_empty_hint
from gui_pyside6.utils.board_layouts import BoardLayoutManager
from gui_pyside6.utils.row_number_gutter import enable_row_numbers
from gui_pyside6.utils.icons import add_icon_action, make_button

_HIDDEN_INTERNAL = ['_read', 'data_id', '_quarantined', '_post_audit_changed', 'fingerprint']
# 注意：'exempt' 不在隐藏列表中，因为我们需要在表格中显示它
# 这两个只藏不删：模型第 0/1 列已经画了已读图标和「手动/自动」（数据源就是 _read /
# _read_source），这两列是同一份信息的文本副本，留着导出才有字可写，摆在表里就重复。
_VIEW_DUP_COLS = ['状态', '已读来源']


from gui_pyside6.components import dialog_chrome

class QuarantineDialog(QDialog):
    """隔离区对话框 - 疑难数据暂存区，支持取消隔离 / 双击定位 / 失效复核"""

    def __init__(self, quarantine_df, main_window, parent=None):
        super().__init__(parent)
        dialog_chrome.apply(self, dialog_chrome.TIER_BOARD, "隔离区", "疑难数据暂存")
        # 允许最大化/最小化（Windows 上最大化按钮需与最小化成对才稳定显示）
        self.main_window = main_window
        self._current_reason_filter = "全部"
        self._current_keyword = ""
        # P2-10 修复：防抖定时器，避免搜索框每次按键都重建模型
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(self._apply_expired_search)
        # Tab1 列表关键字搜索防抖定时器
        self._list_search_timer = QTimer(self)
        self._list_search_timer.setSingleShot(True)
        self._list_search_timer.setInterval(300)
        self._list_search_timer.timeout.connect(self._apply_list_filters)
        self.setup_ui()
        self.set_data(quarantine_df)

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        info = QLabel("以下数据被标记为「疑难待处理」。修改主表后重新导入，隔离区记录会同步更新（引用模式，仅按 data_id 关联，不存副本）。开启「列头筛选」后点任意列头弹取值勾选浮层（Excel式筛选，含隔离原因可按原因多选）；Ctrl+点列头仍可排序。")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.tabs = QTabWidget()
        # ── Tab1：隔离区列表 ──
        self.tab_list = QWidget()
        self._build_list_tab(self.tab_list)
        self.tabs.addTab(self.tab_list, "隔离区列表")
        # ── Tab2：失效复核 ──
        self.tab_expired = QWidget()
        self._build_expired_tab(self.tab_expired)
        self.tabs.addTab(self.tab_expired, "失效复核")
        # ── Tab3：豁免台账 ──
        self.tab_exempt = QWidget()
        self._build_exempt_tab(self.tab_exempt)
        self.tabs.addTab(self.tab_exempt, "豁免台账")
        layout.addWidget(self.tabs)

        btn_layout = QHBoxLayout()
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        btn_layout.addStretch()
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

    # ------------------------------------------------------------------ Tab1
    def _build_list_tab(self, tab):
        v = QVBoxLayout(tab)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        # 关键字搜索行（与失效复核一致：跨列模糊过滤隔离区列表）
        sl = QHBoxLayout()
        sl.addWidget(QLabel("搜索："))
        self.edit_list_search = QLineEdit()
        self.edit_list_search.setPlaceholderText("输入关键字过滤（物料编码/名称/车间/流程订单/状态/隔离原因…），留空显示全部")
        self.edit_list_search.textChanged.connect(self._on_list_search_text_changed)
        sl.addWidget(self.edit_list_search)
        clear_btn = make_button("✕ 清空")
        clear_btn.setFixedWidth(60)
        clear_btn.clicked.connect(self.edit_list_search.clear)
        sl.addWidget(clear_btn)
        # v43.264：列头筛选按钮/提示收敛到共用组件 col_filter_ui
        self.btn_col_filter = make_col_filter_button(self, self._on_toggle_col_filter)
        sl.addWidget(self.btn_col_filter)
        self._col_filter_hint_label = make_col_filter_hint_label()
        sl.addWidget(self._col_filter_hint_label)
        sl.addSpacing(12)
        sl.addWidget(QLabel("是否备注:"))
        self.combo_remark = QComboBox()
        self.combo_remark.setMinimumWidth(70)
        self.combo_remark.setMaximumWidth(100)
        self.combo_remark.addItems(["全部", "有", "无"])
        self.combo_remark.setCurrentText("全部")
        self.combo_remark.currentTextChanged.connect(self._on_remark_filter_changed)
        sl.addWidget(self.combo_remark)
        v.addLayout(sl)

        # 净偏差数量区间筛选（min~max）。该列在隔离区列表里通常不存在（源自主表），
        # 此处仅加控件；真正生效需数据帧含「净偏差数量」列，否则惰性（见 _apply_list_filters）。
        # v43.379：旧的 ±1e9 哨兵 + setSpecialValueText("不限") 显示成超长「1000000000.00」，
        # 改 QLineEdit 短框、默认留空、placeholder「不限」：留空一端=不限、双端留空=不筛选。
        nl = QHBoxLayout()
        nl.addWidget(QLabel("净偏差数量区间："))
        self.edit_net_dev_min = QLineEdit()
        self.edit_net_dev_min.setPlaceholderText("不限")
        self.edit_net_dev_min.setFixedWidth(90)
        self.edit_net_dev_min.setValidator(QDoubleValidator(self.edit_net_dev_min))
        self.edit_net_dev_min.setToolTip("净偏差数量下限（留空=不限）")
        nl.addWidget(self.edit_net_dev_min)
        nl.addWidget(QLabel("~"))
        self.edit_net_dev_max = QLineEdit()
        self.edit_net_dev_max.setPlaceholderText("不限")
        self.edit_net_dev_max.setFixedWidth(90)
        self.edit_net_dev_max.setValidator(QDoubleValidator(self.edit_net_dev_max))
        self.edit_net_dev_max.setToolTip("净偏差数量上限（留空=不限）")
        nl.addWidget(self.edit_net_dev_max)
        # 接入 Tab1 既有关键字防抖定时器（300ms），避免每次输入都重建模型
        self.edit_net_dev_min.textChanged.connect(lambda _v: self._list_search_timer.start())
        self.edit_net_dev_max.textChanged.connect(lambda _v: self._list_search_timer.start())
        nl.addStretch()
        v.addLayout(nl)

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
        # v43.393：启用列头拖拽重排（顺序变化经 sectionMoved 落盘 board_layouts.json；
        # 能力在 QHeaderView 上，必须设在最终生效的 header 对象上）
        self.header.setSectionsMovable(True)
        # 点击列头排序（显式连接，规避 Qt6 下 setSortingEnabled 内部连接失效）。
        # 第0列 _read 为内部列，不参与排序。
        self._sort_ctrl = enable_click_sort(
            self.table_view, lambda: getattr(self, "source_model", None), skip_cols=(0,))
        # Excel 式列头取值筛选控制器：筛选模式→弹层；否则委托排序
        self.col_filter_ctrl = ColumnFilterController(
            self.table_view, self.header, self._sort_ctrl,
            lambda: getattr(self, "source_model", None),
            self._apply_list_filters, skip_cols=(0,))
        self.header.set_sort_columns_getter(lambda: [])
        self.header.set_filtered_columns_getter(lambda: self.col_filter_ctrl.filtered_col_set)
        try:
            self.header.sectionClicked.disconnect(self._sort_ctrl._on_click)
        except Exception:
            pass
        self.header.sectionClicked.connect(self.col_filter_ctrl.on_header_clicked)
        # v43.300：取消末列独吞余量，由自适应控制器接管列宽
        self.table_view.horizontalHeader().setStretchLastSection(False)
        # v43.393：拖动列头后即时保存列顺序（key=quarantine）
        self.table_view.horizontalHeader().sectionMoved.connect(
            lambda _li, _o, _n: BoardLayoutManager.save_board_order(
                'quarantine', BoardLayoutManager.current_column_order(self.table_view)))
        enable_row_numbers(self.table_view)
        self.table_view.verticalHeader().setDefaultSectionSize(28)
        self.col_filter_ctrl.filtered_cols_changed.connect(
            functools.partial(
                self._update_col_filter_hint, self.col_filter_ctrl,
                self._col_filter_hint_label, getattr(self, "source_model", None)
            )
        )

        # v43.143：提示标签右键 → 清除菜单（逐列 / 全部），此前纯 QLabel 无任何取消入口
        self.col_filter_ctrl.attach_clear_menu(self._col_filter_hint_label)
        self._update_col_filter_hint(self.col_filter_ctrl, self._col_filter_hint_label, getattr(self, "source_model", None))

        # v43.149：本行原本缺失。table_view 被创建后从未 addWidget 进 v 布局，
        # 父控件为 None、isVisible()=False → 隔离区列表表格完全不显示，Qt 只能把
        # 剩余竖向空间在搜索行与按钮行之间均分，视觉上「搜索栏跑到窗口中间」。
        # Tab2 的 expired_view 一直有 addWidget（_build_expired_tab 内），故只影响 Tab1。
        v.addWidget(self.table_view)

        bl = QHBoxLayout()
        self.btn_restore = make_button("↩ 取消隔离（选中行）")
        self.btn_restore.clicked.connect(self.batch_restore)
        bl.addWidget(self.btn_restore)
        export_btn = make_button("📎 导出 Excel")
        export_btn.clicked.connect(self.export_excel)
        bl.addWidget(export_btn)
        repair_btn = make_button("🔧 修复一致性")
        repair_btn.setToolTip("将界面中标记隔离、但 SQLite 库内缺失的行补写进库（救回内存孤儿）")
        repair_btn.clicked.connect(self._repair_consistency)
        bl.addWidget(repair_btn)
        bl.addStretch()
        v.addLayout(bl)

    # ------------------------------------------------------------------ Tab2
    def _build_expired_tab(self, tab):
        v = QVBoxLayout(tab)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        hint = QLabel("监控隔离区旧数据的改动：例如某行当初因「负损（实际<定额）」入区，"
                      "后来补投使实际≥定额（相符/多耗用），其入区原因即已失效。"
                      "点「扫描失效」实时比对主表，下方列出失效记录并自动全部选中，"
                      "可直接点「设为已读并移出隔离区（选中行）」或「移出隔离区（选中行）」，"
                      "不必手动框选；不想一起处理就用 Ctrl/Shift 点着改选。"
                      "扫描只会选中行，不会替你改状态——已读与移出仍要点按钮确认。"
                      "注意：超额投料（(实际-定额)/定额 > 10%）不算失效、不会自动已读，"
                      "必须保留在隔离区由人工复核，不会出现在下方列表。")
        hint.setWordWrap(True)
        v.addWidget(hint)

        # 关键字搜索行
        sl = QHBoxLayout()
        sl.addWidget(QLabel("搜索："))
        self.edit_expired_search = QLineEdit()
        self.edit_expired_search.setPlaceholderText("输入关键字过滤（物料编码/名称/车间/原因/说明…），留空显示全部")
        self.edit_expired_search.textChanged.connect(self._on_search_text_changed)
        sl.addWidget(self.edit_expired_search)
        clear_btn = make_button("✕ 清空")
        clear_btn.setFixedWidth(60)
        clear_btn.clicked.connect(self.edit_expired_search.clear)
        sl.addWidget(clear_btn)
        # v43.264：列头筛选按钮/提示收敛到共用组件 col_filter_ui
        self.btn_col_filter_expired = make_col_filter_button(self, self._on_toggle_expired_col_filter, "btn_col_filter_expired")
        sl.addWidget(self.btn_col_filter_expired)
        self._col_filter_hint_label_expired = make_col_filter_hint_label()
        sl.addWidget(self._col_filter_hint_label_expired)
        v.addLayout(sl)

        self.expired_view = QTableView()
        self.expired_view.setAlternatingRowColors(True)
        self.expired_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.expired_view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.expired_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        # 自定义表头：SortBadgeHeader 画 Excel 式取值过滤漏斗标（橙色三角）
        self.header_expired = SortBadgeHeader(Qt.Horizontal, self.expired_view)
        self.expired_view.setHorizontalHeader(self.header_expired)
        # 点击列头排序（失效复核表；data_id 等列均可排，skip_cols 留空）
        self._sort_ctrl_expired = enable_click_sort(
            self.expired_view, lambda: getattr(self, "expired_model", None))
        # Excel 式列头取值筛选控制器：筛选模式→弹层；否则委托排序
        self.col_filter_ctrl_expired = ColumnFilterController(
            self.expired_view, self.header_expired, self._sort_ctrl_expired,
            lambda: getattr(self, "expired_model", None),
            self._apply_expired_search, skip_cols=())
        self.header_expired.set_sort_columns_getter(lambda: [])
        self.header_expired.set_filtered_columns_getter(
            lambda: self.col_filter_ctrl_expired.filtered_col_set)
        try:
            self.header_expired.sectionClicked.disconnect(self._sort_ctrl_expired._on_click)
        except Exception:
            pass
        self.header_expired.sectionClicked.connect(self.col_filter_ctrl_expired.on_header_clicked)
        self.col_filter_ctrl_expired.filtered_cols_changed.connect(
            lambda: self._update_col_filter_hint(self.col_filter_ctrl_expired, self._col_filter_hint_label_expired, getattr(self, "expired_model", None)))
        # v43.143：同款清除菜单（过期区表格），此前纯 QLabel 无任何取消入口
        self.col_filter_ctrl_expired.attach_clear_menu(self._col_filter_hint_label_expired)
        self._update_col_filter_hint(self.col_filter_ctrl_expired, self._col_filter_hint_label_expired, getattr(self, "expired_model", None))
        enable_row_numbers(self.expired_view)
        self.expired_view.verticalHeader().setDefaultSectionSize(28)
        v.addWidget(self.expired_view)

        bl = QHBoxLayout()
        self.btn_scan_expired = make_button("🔄 扫描失效")
        self.btn_scan_expired.setToolTip("实时比对主表，列出的失效记录会自动全部选中")
        self.btn_scan_expired.clicked.connect(self._run_expired_scan)
        bl.addWidget(self.btn_scan_expired)
        self.btn_mark_read_expired = make_button("✓ 设为已读并移出隔离区（选中行）")
        self.btn_mark_read_expired.setToolTip(
            "扫描失效后这里的行已自动全选，直接点即可；想只处理一部分就先用 "
            "Ctrl/Shift 点行改选")
        self.btn_mark_read_expired.clicked.connect(self._mark_expired_read_selected)
        bl.addWidget(self.btn_mark_read_expired)
        self.btn_remove_expired = make_button("↩ 移出隔离区（选中行）")
        self.btn_remove_expired.clicked.connect(self._remove_expired_selected)
        bl.addWidget(self.btn_remove_expired)
        bl.addStretch()
        self.expired_count_label = QLabel("失效记录：0 条")
        bl.addWidget(self.expired_count_label)
        v.addLayout(bl)

        # 初始渲染（复用主窗口已算好的缓存，若没有则实时算）
        self._render_expired(self._load_expired_from_main())

    # ------------------------------------------------------------------ Tab3
    def _build_exempt_tab(self, tab):
        v = QVBoxLayout(tab)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        hint = QLabel("这里列出所有被「标记为已豁免」的记录（含已经不在隔离区里的）。\n"
                      "豁免 = 人工已经判过：自动隔离规则不再把它抓回隔离区，失效复核与「未完结」统计也不再算它。\n"
                      "「✅ 移出隔离区（保留豁免）」把还在区里的行移出、但豁免继续生效；"
                      "「↩ 取消豁免并放回隔离区」则反悔作废、交回人工处理。\n"
                      "两条会让它作废的情况：①这条记录在审核后又被改动（实际数量/备注原因/产量）——豁免自动作废并提示；"
                      "②你在下面选中行点「取消豁免并放回隔离区」——反悔，交回人工处理。")
        hint.setWordWrap(True)
        v.addWidget(hint)

        self.exempt_view = QTableView()
        self.exempt_view.setAlternatingRowColors(True)
        self.exempt_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.exempt_view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.exempt_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        enable_row_numbers(self.exempt_view)
        self.exempt_view.verticalHeader().setDefaultSectionSize(28)
        v.addWidget(self.exempt_view)

        bl = QHBoxLayout()
        self.btn_move_out_keep_exempt = make_button("✅ 移出隔离区（保留豁免，选中行）")
        self.btn_move_out_keep_exempt.setToolTip(
            "把这些行移出隔离区，但豁免标记不动：自动隔离规则仍不抓回，"
            "失效复核与「未完结」统计仍不算它。与「取消豁免」相反。")
        self.btn_move_out_keep_exempt.clicked.connect(self._move_out_keep_exempt_selected)
        bl.addWidget(self.btn_move_out_keep_exempt)
        self.btn_cancel_exempt = make_button("↩ 取消豁免并放回隔离区（选中行）")
        self.btn_cancel_exempt.setToolTip(
            "豁免标记作废，这条重新按现行规则处理（命中就回到隔离区）")
        self.btn_cancel_exempt.clicked.connect(self._cancel_exempt_selected)
        bl.addWidget(self.btn_cancel_exempt)
        refresh_btn = make_button("🔄 刷新台账")
        refresh_btn.clicked.connect(self._render_exempt)
        bl.addWidget(refresh_btn)
        bl.addStretch()
        self.exempt_count_label = QLabel("已豁免：0 条")
        bl.addWidget(self.exempt_count_label)
        v.addLayout(bl)

        self._render_exempt()

    def _render_exempt(self):
        """渲染豁免台账：库里所有 exempted=1 的记录（restored_at 只说明它此刻在不在区里）。"""
        try:
            recs = get_exempted_records()
        except Exception:
            recs = []
        mat_lookup = self._main_material_lookup()
        rows = []
        for r in recs:
            uid = str(r.get('uid', ''))
            info = mat_lookup.get(self._norm_id(uid), {})
            rows.append({
                '物料编码': info.get('物料编码', ''),
                '物料名称': info.get('物料名称', ''),
                '车间': info.get('车间', ''),
                '隔离原因': r.get('reason') or '（未填写原因）',
                '入区时间': (r.get('quarantined_at') or '')[:19].replace('T', ' '),
                '当前状态': '在隔离区' if not r.get('restored_at') else '已移出（豁免生效中）',
                'data_id': uid,
            })
        cols = ['物料编码', '物料名称', '车间', '隔离原因', '入区时间', '当前状态', 'data_id']
        edf = pd.DataFrame(rows, columns=cols)
        self._exempt_records = recs
        self.exempt_model = DataFrameModel()
        self.exempt_model.setDataFrame(edf)
        self.exempt_view.setModel(self.exempt_model)
        self._hide_read_cols(self.exempt_view, self.exempt_model.getDataFrame())
        _ctrl = get_adaptive(self.exempt_view)
        if _ctrl is None:
            install_adaptive(self.exempt_view, mode='content', key='quarantine_exempt')
            get_adaptive(self.exempt_view).schedule_initial()
        else:
            _ctrl.request_refit(0)
        self.exempt_count_label.setText("已豁免：%d 条" % len(edf))
        idx = self.tabs.indexOf(self.tab_exempt)
        self.tabs.setTabText(idx, "豁免台账 (%d)" % len(edf) if edf.shape[0] else "豁免台账")

    def _move_out_keep_exempt_selected(self):
        """把选中行移出隔离区，但豁免标记保持不动。

        与「取消豁免并放回隔离区」相反：restored_at 落定（软删除出区）、exempted 仍是 1，
        自动隔离规则不抓回、失效复核与未完结统计继续跳过它。
        只对此刻「在隔离区」(restored_at 为空) 的行生效，已移出的行不重复写时间戳。
        """
        sel = self.exempt_view.selectionModel()
        if not sel or not sel.hasSelection():
            toast("请先选中要移出隔离区的行", 'info', parent=self)
            return
        df = self.exempt_model.getDataFrame()
        rows = sorted(set(idx.row() for idx in sel.selectedIndexes()))
        ids = []
        for r in rows:
            if r < len(df):
                uid = df.iloc[r].get('data_id')
                if uid and str(uid) not in ids:
                    ids.append(str(uid))
        if not ids:
            return
        still_in = set()
        for x in self._exempt_records:
            u = str(x.get('uid'))
            if u in ids and not x.get('restored_at'):
                still_in.add(u)
        if not still_in:
            toast("选中的行已不在隔离区（豁免生效中），无需移出", 'info', parent=self)
            return
        remove_quarantine_batch(sorted(still_in))
        # 回写主表内存：这些行不再在隔离区（_quarantined=0），豁免标记不动
        main_df = getattr(getattr(self.main_window, 'view_model', None), 'df', None)
        if main_df is not None and 'data_id' in main_df.columns:
            mask = main_df['data_id'].astype(str).isin(still_in)
            if '_quarantined' in main_df.columns:
                main_df.loc[mask, '_quarantined'] = 0
            self.main_window.view_model.df = main_df
            sm = getattr(self.main_window, 'source_model', None)
            if sm is not None:
                sm.setDataFrame(main_df)
                if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                    self.main_window._apply_column_visibility_by_name()
        if getattr(self.main_window, 'stats_cards', None) is not None:
            self.main_window.stats_cards.refresh(main_df)
        self._refresh_self()
        toast(f"✅ 已移出隔离区 {len(still_in)} 条（豁免继续生效）", parent=self)

    def _cancel_exempt_selected(self):
        """取消选中行的豁免，并把它放回隔离区交回人工处理。"""
        sel = self.exempt_view.selectionModel()
        if not sel or not sel.hasSelection():
            toast("请先选中要取消豁免的行", 'info', parent=self)
            return
        df = self.exempt_model.getDataFrame()
        rows = sorted(set(idx.row() for idx in sel.selectedIndexes()))
        ids = []
        for r in rows:
            if r < len(df):
                uid = df.iloc[r].get('data_id')
                if uid and str(uid) not in ids:
                    ids.append(str(uid))
        if not ids:
            return
        basis_map = {str(x.get('uid')): (x.get('reason_basis') or '') for x in self._exempt_records}
        reason_map = {str(x.get('uid')): (x.get('reason') or '') for x in self._exempt_records}
        for uid in ids:
            set_exempted(uid, False)
        add_quarantine_batch(
            [(uid, reason_map.get(uid, ''), basis_map.get(uid) or "手动:取消豁免") for uid in ids])
        main_df = getattr(getattr(self.main_window, 'view_model', None), 'df', None)
        if main_df is not None and 'data_id' in main_df.columns:
            mask = main_df['data_id'].astype(str).isin(set(ids))
            if '_quarantined' in main_df.columns:
                main_df.loc[mask, '_quarantined'] = 1
            self.main_window.view_model.df = main_df
            sm = getattr(self.main_window, 'source_model', None)
            if sm is not None:
                if hasattr(sm, 'mark_quarantine'):
                    sm.mark_quarantine(set(ids), True)
                else:
                    sm.setDataFrame(main_df)
                if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                    self.main_window._apply_column_visibility_by_name()
        if getattr(self.main_window, 'stats_cards', None) is not None:
            self.main_window.stats_cards.refresh(main_df)
        self._refresh_self()
        toast(f"↩ 已取消豁免并放回隔离区 {len(ids)} 条", parent=self)

    # ------------------------------------------------------------------ 数据
    @staticmethod
    def _hide_read_cols(view, df):
        """子表隐藏 DataFrameModel.setDataFrame 自动补的 _read / _read_source 两列。

        这两列是主表已读渲染的内部字段，摆在失效复核/豁免台账里就是「一列 0 + 一列空白」。
        """
        for col in ('_read', '_read_source'):
            if col in df.columns:
                view.setColumnHidden(int(df.columns.get_loc(col)), True)

    @staticmethod
    def _norm_id(v):
        s = str(v).strip()
        return s[:-2] if s.endswith('.0') else s

    def _main_material_lookup(self):
        """主表按 data_id 反查 物料编码/物料名称/车间（防御式：列不存在则留空）。"""
        main_df = getattr(getattr(self.main_window, 'view_model', None), 'df', None)
        if main_df is None or 'data_id' not in main_df.columns:
            return {}
        avail = [c for c in ('物料编码', '物料名称', '车间') if c in main_df.columns]
        if not avail:
            return {}
        sub = main_df[['data_id'] + avail].copy()
        sub['data_id'] = sub['data_id'].apply(self._norm_id)
        # 2026-12-25：data_id 由 工厂|订单日期|流程订单|物料编码 拼成（build_data_id），
        # 同厂同单同物料多条组件行会重号——跨月汇总期（2 万+ 行）下不再唯一，
        # to_dict('index') 遇重号直接 ValueError 把隔离区弹窗整条 __init__ 炸掉
        # （裴哥 12-25 实测：打开隔离区报 "DataFrame index must be unique for orient='index'"）。
        # 反查的就是物料编码/物料名称/车间（物料编码=data_id 第 4 段），重号的行这几列
        # 同源一致，去重取首条语义不变、不再崩。
        sub = sub.drop_duplicates(subset=['data_id'], keep='first')
        return sub.set_index('data_id').to_dict('index')

    def set_data(self, df):
        df = df.copy()
        # v43.239：打开/刷新隔离区前，先对主表跑一次「隔离区已读对账」。
        # 作用：把"之前已解决被自动已读、现数据变动成仍负损"的记录翻回未读，
        # 并弹变动提醒（如"仍负损翻回未读 N 条"）。
        # 根因：对账原函数只在"重新分析"时触发，打开对话框不触发，
        # 导致陈旧 auto 标记残留——隔离区里"仍负损"记录却显示"自动已读"。
        try:
            mw = self.main_window
            if mw is not None and hasattr(mw, 'quarantine_manager_controller'):
                qmc = mw.quarantine_manager_controller
                vm = getattr(mw, 'view_model', None)
                main_df = getattr(vm, 'df', None) if vm is not None else None
                if main_df is not None and not main_df.empty and 'data_id' in main_df.columns:
                    # 传副本：只落库已读状态，不意外改动主表内存
                    qmc._reconcile_quarantine_read_status(main_df.copy())
        except Exception as _e:
            print(f"[WARN] 隔离区打开时已读对账失败(不影响展示): {_e}", flush=True)
        if "_read" not in df.columns:
            df["_read"] = 0
        # 回填隔离原因和豁免状态（存于 quarantine_manager 的 SQLite）
        try:
            recs = get_quarantine_records()
            reason_map = {str(r['uid']): (r.get('reason') or '') for r in recs}
            exempted_map = {str(r['uid']): r.get('exempted', False) for r in recs}
            df['隔离原因'] = df['data_id'].astype(str).map(reason_map)
            df['隔离原因'] = df['隔离原因'].fillna('').replace('', '（未填写原因）')
            # 简化：自动规则[第N条:完整描述] → 第N条
            def _shorten_reason(v):
                if not v or v == '（未填写原因）':
                    return v
                import re
                m = re.match(r'自动规则\[第(\d+)条[:\]]', str(v))
                if m:
                    return f'第{m.group(1)}条'
                return v
            df['隔离原因'] = df['隔离原因'].apply(_shorten_reason)
            # 添加豁免状态列：True->"是", False->""
            df['豁免'] = df['data_id'].astype(str).map(exempted_map).fillna(False).astype(bool)
            df['豁免'] = df['豁免'].apply(lambda v: "是" if v else "")
        except Exception:
            df['隔离原因'] = '（未填写原因）'
            df['豁免'] = False

        df = self._sync_read_from_main(df)

        # 从 SQLite 加载已读来源（仅已读的行才显示来源，未读留空）
        try:
            from core.read_status import load_read_status
            data_ids = [str(x) for x in df['data_id'].tolist()]
            status_map = load_read_status(data_ids)
            if status_map:
                source_map = {did: vals[5] if len(vals) > 5 and vals[5] else '' for did, vals in status_map.items()}
                df['_read_source'] = df['data_id'].astype(str).map(source_map).fillna('').astype(str)
                # 未读的行清空来源
                if '_read' in df.columns:
                    df.loc[df['_read'] != 1, '_read_source'] = ''
            else:
                df['_read_source'] = ''
        except Exception:
            df['_read_source'] = ''

        # 生成已读来源显示列（手动/自动；未读行显示空）
        def _fmt_source(v):
            if pd.isna(v) or v == '':
                return ''
            s = str(v).strip().lower()
            if s == 'auto':
                return '自动'
            elif s == 'manual':
                return '手动'
            return str(v)
        df['已读来源'] = df.get('_read_source', pd.Series('', index=df.index)).apply(_fmt_source)

        df['状态'] = df.get('_read', pd.Series(0, index=df.index)).apply(
            lambda v: '已读' if (pd.notna(v) and int(v)) else '未读'
        )
        df = self._reorder_reason_before_order_date(df)
        df = self._reorder_material_cols(df)

        self.full_df = df.copy()
        self._render_table(df)

    def _reorder_material_cols(self, df):
        """将「组件物料类型」和「组件物料类型描述」列移到「物料类型」列之后。"""
        target_col = '物料类型'
        if target_col not in df.columns:
            return df
        cols_to_move = ['组件物料类型', '组件物料类型描述']
        cols = list(df.columns)
        # 先移除要移动的列
        for c in cols_to_move:
            if c in cols:
                cols.remove(c)
        # 找到目标列的位置
        target_idx = cols.index(target_col)
        # 在目标列后面插入
        for c in cols_to_move:
            if c in df.columns:
                cols.insert(target_idx + 1, c)
                target_idx += 1
        return df[cols]

    def _reorder_reason_before_order_date(self, df):
        """将「隔离原因」列移到「订单日期」列之前；找不到订单日期列则降级到状态列之后。"""
        if '隔离原因' not in df.columns:
            return df
        cols = list(df.columns)
        cols.remove('隔离原因')
        if '订单日期' in cols:
            idx = cols.index('订单日期')
            cols.insert(idx, '隔离原因')
        else:
            status_col = next((c for c in ('审核状态', '状态') if c in cols), None)
            if status_col is None:
                cols.append('隔离原因')
            else:
                idx = cols.index(status_col)
                cols.insert(idx + 1, '隔离原因')
        return df[cols]

    def _sync_read_from_main(self, df):
        """用主表 view_model.df 的最新 _read 覆盖隔离区 df 的 _read。
        v43.101 修复：避免重新分析后数据指纹比对错误导致已读状态被清。
        策略：先尝试从 SQLite 读取真实已读状态，若失败则退回到主表映射。
        """
        try:
            from core.read_status import load_read_status
            if df is not None and 'data_id' in df.columns:
                data_ids = [str(x) for x in df['data_id'].tolist()]
                status_map = load_read_status(data_ids)
                if status_map:
                    # 从 SQLite 恢复真实已读状态
                    read_series = df['data_id'].astype(str).map(
                        lambda x: status_map.get(x, (0,))[0]
                    )
                    df['_read'] = read_series.fillna(0).astype(int)
                    return df
        except Exception:
            pass  # 降级到主表映射

        # 降级方案：使用主表映射（原逻辑）
        if self.main_window and hasattr(self.main_window, 'view_model'):
            main_df = self.main_window.view_model.df
            if main_df is not None and 'data_id' in main_df.columns and '_read' in main_df.columns:
                read_map = main_df.set_index('data_id')['_read'].to_dict()
                current = df.get('_read', pd.Series(0, index=df.index))
                df['_read'] = df['data_id'].astype(str).map(read_map).fillna(current).astype(int)
        return df

    def _render_table(self, df):
        """重建表格模型并应用内部列隐藏（不重查 reason），并叠加 Excel 式列头取值过滤（漏斗标由 SortBadgeHeader 绘制）"""
        if df is not None and not df.empty:
            df = df.copy()
            # v43.366：「序号」数据列删除，行号改由最左的垂直表头给（utils/row_number_gutter）。
            # 数据列那条有两个毛病：它是个真列，会跟着 DataFrameModel.sort 一起被重排，
            # 排完序「1 号」能跑到第 40 行去；原先还挤在首列只有 20 多 px，三位数就省略号。
            # 豁免列放在隔离原因之后，data_id 之前
            if '隔离原因' in df.columns and '豁免' in df.columns:
                cols = list(df.columns)
                # 先移除豁免列
                cols.remove('豁免')
                # 找到隔离原因的位置
                idx = cols.index('隔离原因')
                # 在隔离原因后面插入豁免列
                cols.insert(idx + 1, '豁免')
                df = df[cols]
        # 叠加 Excel 式列头取值过滤（就地过滤，视图行号不变，选中/双击/导出零回归）
        if hasattr(self, "col_filter_ctrl") and self.col_filter_ctrl.has_any():
            df = self.col_filter_ctrl.mask_dataframe(df)
        self.source_model = DataFrameModel()
        self.source_model.setDataFrame(df)
        self.table_view.setModel(self.source_model)
        # v43.393：按 board_layouts.json 恢复用户自定义列顺序
        BoardLayoutManager.restore_column_order(
            self.table_view, BoardLayoutManager.load_board_order('quarantine') or [])
        n_shown = 0 if df is None else len(df)
        n_total = 0 if getattr(self, "full_df", None) is None else len(self.full_df)
        set_empty_hint(self.table_view, "" if n_shown else (
            "隔离区当前为空\n可在主表勾选记录手动隔离，或到「规则中心」设置自动隔离。"
            if not n_total else
            "没有符合条件的记录（隔离区共 %d 条）\n"
            "请清空搜索框，或把「隔离原因 / 是否备注」切回「全部」。" % n_total))
        # v43.300：列宽自适应收编到统一控制器（替代 ResizeToContents + StretchLastSection）
        _ctrl = get_adaptive(self.table_view)
        if _ctrl is None:
            install_adaptive(self.table_view, mode='content', key='quarantine')
            get_adaptive(self.table_view).schedule_initial()
        else:
            _ctrl.request_refit(0)
        self.table_view.verticalHeader().setDefaultSectionSize(28)
        # 隐藏列的列号必须按**模型里**的列序算：DataFrameModel.setDataFrame 会把
        # _read/_read_source 挪到最前两列，其余列整体右移，拿外面那份 df 的列号去
        # hide 会错位（下面恢复默认排序那行早就用的是模型列号，两处该一致）。
        # 「状态 / 已读来源」一并藏掉：模型第 0/1 列本来就画已读图标和「手动/自动」，
        # 这两列只是给导出用的文本副本，留在界面上就是两个「已读来源」表头。
        model_df = self.source_model.getDataFrame()
        for col in _HIDDEN_INTERNAL + _VIEW_DUP_COLS:
            if col in model_df.columns:
                self.table_view.setColumnHidden(int(model_df.columns.get_loc(col)), True)

        # 重渲染后恢复排序态：用户点过列头则保持；否则默认按 data_id 升序
        if hasattr(self, "_sort_ctrl"):
            if self._sort_ctrl.active:
                self._sort_ctrl.reapply()
            else:
                df0 = self.source_model.getDataFrame()
                col = df0.columns.get_loc('data_id') if 'data_id' in df0.columns else 1
                self._sort_ctrl.apply_default(col, Qt.AscendingOrder)

    # ------------------------------------------------------------------ Tab2 逻辑
    def _load_expired_from_main(self):
        """优先用主窗口分析后缓存的失效结果，否则实时算。"""
        if self.main_window and hasattr(self.main_window, '_expired_q_cache'):
            cache = self.main_window._expired_q_cache
            if cache:
                return list(cache.values())
        df = self.main_window.view_model.df if (self.main_window and hasattr(self.main_window, 'view_model')) else None
        if df is None or 'data_id' not in df.columns:
            return []
        return scan_expired_quarantine(df, load_auto_quarantine_config())

    def _run_expired_scan(self):
        """手动触发失效扫描（实时比对主表）。"""
        df = self.main_window.view_model.df if (self.main_window and hasattr(self.main_window, 'view_model')) else None
        if df is None or 'data_id' not in df.columns:
            toast("暂无数据，无法扫描", 'info', parent=self)
            return
        expired = scan_expired_quarantine(df, load_auto_quarantine_config())
        # 写回主窗口缓存，保持角标/后续一致
        if self.main_window and hasattr(self.main_window, '_expired_q_cache'):
            self.main_window._expired_q_cache = {r['uid']: r for r in expired}
            self.main_window._update_quarantine_badge(expired)
        self._render_expired(expired, auto_select=True)
        if expired:
            toast("扫描完成：%d 条失效记录，已自动全选，可直接点「设为已读并移出隔离区（选中行）」"
                  % len(expired), parent=self)
        else:
            toast("扫描完成：没有失效记录", parent=self)

    def _render_expired(self, expired_list, auto_select=False):
        """渲染失效复核表格。列：物料编码/物料名称/车间（从主表反查）+ 隔离原因/失效说明/定额/实际/偏差数量 + data_id（置末）。

        auto_select=True（仅「扫描失效」按钮）：把列出的行整列选中，省掉一次手动框选。
        只动选中态——已读和移出仍由用户点按钮触发。
        """
        # 从主表按 data_id 反查物料编码/物料名称/车间（与豁免台账共用同一份查找）
        mat_lookup = self._main_material_lookup()
        rows = []
        for r in expired_list:
            actual = r.get('actual')
            quota = r.get('quota')
            dev = (actual - quota) if (actual is not None and quota is not None) else ''
            uid = r.get('uid', '')
            info = mat_lookup.get(self._norm_id(uid), {})
            rows.append({
                '物料编码': info.get('物料编码', ''),
                '物料名称': info.get('物料名称', ''),
                '车间': info.get('车间', ''),
                '隔离原因': r.get('reason', ''),
                '失效说明': r.get('detail', ''),
                '定额': quota if quota is not None else '',
                '实际': actual if actual is not None else '',
                '偏差数量': dev,
                'data_id': uid,
            })
        cols = ['物料编码', '物料名称', '车间', '隔离原因', '失效说明', '定额', '实际', '偏差数量', 'data_id']
        edf = pd.DataFrame(rows, columns=cols)
        if edf.empty:
            edf = pd.DataFrame(columns=cols)
        # 保存完整副本（关键字搜索基于此过滤）
        self._expired_full_df = edf
        # 叠 Excel 式列头取值过滤（就地过滤，视图行号不变，选中/双击/导出零回归）
        if hasattr(self, "col_filter_ctrl_expired") and self.col_filter_ctrl_expired.has_any():
            edf = self.col_filter_ctrl_expired.mask_dataframe(edf)
        self.expired_model = DataFrameModel()
        self.expired_model.setDataFrame(edf)
        self.expired_view.setModel(self.expired_model)
        self._hide_read_cols(self.expired_view, self.expired_model.getDataFrame())
        # v43.300：失效复核表同样收编到自适应控制器
        _ectrl = get_adaptive(self.expired_view)
        if _ectrl is None:
            install_adaptive(self.expired_view, mode='content', key='quarantine_expired')
            get_adaptive(self.expired_view).schedule_initial()
        else:
            _ectrl.request_refit(0)
        self.expired_count_label.setText("失效记录：%d 条" % len(edf))
        # 同步 Tab 标题角标
        idx = self.tabs.indexOf(self.tab_expired)
        self.tabs.setTabText(idx, "失效复核 (%d)" % len(edf) if edf.shape[0] else "失效复核")
        # 重渲染后恢复排序态：用户点过列头则保持；否则默认按偏差数量降序（偏差大的优先复核）
        if hasattr(self, "_sort_ctrl_expired"):
            if self._sort_ctrl_expired.active:
                self._sort_ctrl_expired.reapply()
            else:
                df0 = self.expired_model.getDataFrame()
                col = df0.columns.get_loc('偏差数量') if '偏差数量' in df0.columns else 1
                self._sort_ctrl_expired.apply_default(col, Qt.DescendingOrder)
        # 选中放在最后一步：上面 setModel 会把旧的 selectionModel 整个换掉
        if auto_select and not edf.empty:
            self.expired_view.selectAll()
            self.expired_count_label.setText(
                "失效记录：%d 条（已自动全选，可直接点右侧按钮）" % len(edf))

    def _on_search_text_changed(self, text):
        """P2-10 修复：防抖处理，避免每次按键都重建模型。"""
        self._search_timer.stop()
        self._search_timer.start()

    def _apply_expired_search(self, text=None):
        """根据关键字跨列模糊过滤失效复核表格（text 缺省时取搜索框当前内容）。"""
        if not hasattr(self, '_expired_full_df') or self._expired_full_df is None:
            return
        df = self._expired_full_df
        kw = (text if text is not None else self.edit_expired_search.text()).strip()
        if not kw:
            filtered = df
        else:
            kw_lower = kw.lower()
            mask = pd.Series(False, index=df.index)
            for c in df.columns:
                mask |= df[c].astype(str).str.lower().str.contains(kw_lower, na=False)
            filtered = df.loc[mask]
        # 叠 Excel 式列头取值过滤（就地过滤，视图行号不变，选中/双击/导出零回归）
        if hasattr(self, "col_filter_ctrl_expired") and self.col_filter_ctrl_expired.has_any():
            filtered = self.col_filter_ctrl_expired.mask_dataframe(filtered)
        self.expired_model = DataFrameModel()
        self.expired_model.setDataFrame(filtered)
        self.expired_view.setModel(self.expired_model)
        # v43.300：失效复核表列宽由自适应控制器接管（重复渲染时仅重算，不重置用户拖拽）
        _ectrl = get_adaptive(self.expired_view)
        if _ectrl is not None:
            _ectrl.request_refit(0)
        else:
            self.expired_view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
            install_adaptive(self.expired_view, mode='content', key='quarantine_expired')
            get_adaptive(self.expired_view).schedule_initial()
        # P2-9 修复：搜索后恢复用户排序状态
        if hasattr(self, "_sort_ctrl_expired"):
            if self._sort_ctrl_expired.active:
                self._sort_ctrl_expired.reapply()
            else:
                col = df.columns.get_loc('偏差数量') if '偏差数量' in df.columns else 1
                self._sort_ctrl_expired.apply_default(col, Qt.DescendingOrder)
        # 更新计数（显示"共 X 条 / 筛选命中 Y 条"）
        total = len(df)
        hit = len(filtered)
        if kw.strip():
            self.expired_count_label.setText(f"失效记录：{hit} 条（共 {total} 条）")
        else:
            self.expired_count_label.setText(f"失效记录：{total} 条")

    def _remove_expired_selected(self):
        """把失效复核中选中的记录移出隔离区。"""
        sel = self.expired_view.selectionModel()
        if not sel or not sel.hasSelection():
            toast("请先选中要移出的行", 'info', parent=self)
            return
        df = self.expired_model.getDataFrame()
        rows = sorted(set(idx.row() for idx in sel.selectedIndexes()))
        ids = set()
        for r in rows:
            if r < len(df):
                uid = df.iloc[r].get('data_id')
                if uid:
                    ids.add(str(uid))
        if not ids:
            return
        remove_quarantine_batch(list(ids))
        # 回写主表
        if self.main_window and hasattr(self.main_window, 'view_model'):
            main_df = self.main_window.view_model.df
            if main_df is not None and 'data_id' in main_df.columns and '_quarantined' in main_df.columns:
                mask = main_df['data_id'].isin(ids)
                main_df.loc[mask, '_quarantined'] = 0
                self.main_window.view_model.df = main_df
                if hasattr(self.main_window, 'source_model') and self.main_window.source_model:
                    self.main_window.source_model.setDataFrame(main_df)
                    if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                        self.main_window._apply_column_visibility_by_name()
        if self.main_window and hasattr(self.main_window, 'stats_cards'):
            self.main_window.stats_cards.refresh(self.main_window.view_model.df)
        # 刷新本弹窗：Tab1 + Tab2
        self._refresh_self()
        toast(f"↩ 已移出隔离区 {len(ids)} 条", parent=self)

    def _mark_expired_read_selected(self):
        """把失效复核中选中的记录设为已读（建立变更检测基线）并移出隔离区。"""
        sel = self.expired_view.selectionModel()
        if not sel or not sel.hasSelection():
            toast("请先选中要处理的行", 'info', parent=self)
            return
        df = self.expired_model.getDataFrame()
        rows = sorted(set(idx.row() for idx in sel.selectedIndexes()))
        ids = set()
        for r in rows:
            if r < len(df):
                uid = df.iloc[r].get('data_id')
                if uid:
                    ids.add(str(uid))
        if not ids:
            return
        main_df = self.main_window.view_model.df if (
            self.main_window and hasattr(self.main_window, 'view_model')) else None
        # P2-5 修复：批量标记已读 + 移出隔离区
        records = []
        for uid in ids:
            fp = ''
            qty = snapshot_qty_for(main_df, uid) if main_df is not None else None
            note = snapshot_note_for(main_df, uid) if main_df is not None else ''
            net = snapshot_net_for(main_df, uid) if main_df is not None else None
            records.append((uid, 1, fp, qty, note, None, 'manual', net))
        save_read_status_batch(records)
        remove_quarantine_batch(list(ids))
        if main_df is not None and 'data_id' in main_df.columns:
            mask = main_df['data_id'].astype(str).isin(ids)
            if '_read' in main_df.columns:
                main_df.loc[mask, '_read'] = 1
            if '_quarantined' in main_df.columns:
                main_df.loc[mask, '_quarantined'] = 0
            self.main_window.view_model.df = main_df
            if hasattr(self.main_window, 'source_model') and self.main_window.source_model:
                self.main_window.source_model.setDataFrame(main_df)
                if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                    self.main_window._apply_column_visibility_by_name()
        if self.main_window and hasattr(self.main_window, 'stats_cards'):
            self.main_window.stats_cards.refresh(self.main_window.view_model.df)
        self._refresh_self()
        toast(f"✓ 已设为已读并移出隔离区 {len(ids)} 条", parent=self)

    # ------------------------------------------------------------------ 原因筛选
    def _show_reason_filter_menu(self, col):
        """点击隔离原因列头 ▼ 三角：弹出该列 distinct 值菜单"""
        if not hasattr(self, 'full_df') or self.full_df is None:
            return
        if '隔离原因' not in self.full_df.columns:
            return
        values = self.full_df['隔离原因'].dropna().astype(str).tolist()
        seen = set()
        uniq = []
        for v in values:
            if v not in seen:
                seen.add(v)
                uniq.append(v)
        menu = QMenu(self)
        act_all = menu.addAction("全部（清除筛选）")
        menu.addSeparator()
        actions = {}
        for v in uniq:
            actions[menu.addAction(v)] = v
        header = self.table_view.horizontalHeader()
        pos = header.sectionViewportPosition(col)
        sz = header.sectionSize(col)
        global_pos = header.mapToGlobal(QPoint(int(pos + sz - 16), 0))
        chosen = menu.exec_(global_pos)
        if chosen is None:
            return
        if chosen == act_all:
            self._apply_reason_filter("全部")
        else:
            self._apply_reason_filter(actions[chosen])

    def _apply_reason_filter(self, value):
        """记住当前隔离原因筛选选择，并统一走 _apply_list_filters（与关键字搜索叠加）"""
        self._current_reason_filter = value
        self._apply_list_filters()

    def _on_list_search_text_changed(self, text):
        """Tab1 列表关键字搜索防抖：避免每次按键都重建模型"""
        self._current_keyword = text
        self._list_search_timer.stop()
        self._list_search_timer.start()

    def _on_remark_filter_changed(self, text):
        """是否备注下拉框变化：记住选择并走统一过滤"""
        self._current_remark_filter = text
        self._apply_list_filters()

    def _remark_col(self, df):
        """找备注列：精确「备注」优先，否则首个列名含「备注」的列"""
        if "备注" in df.columns:
            return "备注"
        for c in df.columns:
            if "备注" in str(c):
                return c
        return None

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

    def _apply_list_filters(self):
        """按「隔离原因 + 关键字」叠加过滤隔离区列表（全部/空 = 不过滤），
        并记住各自选择以便刷新后恢复；渲染前重建序号列与排序态。"""
        if not hasattr(self, 'full_df') or self.full_df is None:
            return
        df = self.full_df
        # 隔离原因筛选
        reason = getattr(self, '_current_reason_filter', '全部')
        if reason and reason != "全部":
            df = df[df['隔离原因'] == reason]
        # 关键字跨列模糊搜索
        kw = getattr(self, '_current_keyword', '').strip().lower()
        if kw:
            mask = pd.Series(False, index=df.index)
            for c in df.columns:
                mask |= df[c].astype(str).str.lower().str.contains(kw, na=False)
            df = df.loc[mask]
        # 是否备注筛选（全部/有/无），与隔离原因、关键字叠加
        remark = getattr(self, '_current_remark_filter', '全部')
        if remark != '全部':
            rcol = self._remark_col(df)
            if rcol:
                vals = df[rcol].apply(lambda x: "" if pd.isna(x) else str(x).strip())
                df = df[vals != "" if remark == '有' else vals == ""]
        # 净偏差数量区间筛选（惰性：该列通常不在隔离区列表，仅当数据帧含此列时生效）
        try:
            col = '净偏差数量'
            if col in df.columns:
                lo = self._parse_net_dev_qty(self.edit_net_dev_min.text())
                hi = self._parse_net_dev_qty(self.edit_net_dev_max.text())
                series = pd.to_numeric(df[col], errors='coerce')
                mask = pd.Series(True, index=df.index)
                if lo is not None:
                    mask &= (series >= lo)
                if hi is not None:
                    mask &= (series <= hi)
                df = df[mask]
        except Exception:
            import traceback
            traceback.print_exc()
        self._render_table(df.copy())

    def _update_col_filter_hint(self, ctrl, label, source_model):
        """刷新「列头筛选提示」：显示已设取值过滤的列（N 列 / 列名）。"""
        col_set = ctrl.filtered_col_set
        display_cols = getattr(source_model, "_display_columns", []) if source_model is not None else []
        if not col_set:
            label.setText("列头筛选：0 列")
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
        label.setText(text)

    def _on_toggle_col_filter(self):
        """切换隔离区列表（Tab1）的列头筛选模式；关闭模式仅停止弹层，取值过滤仍保留。"""
        on = self.col_filter_ctrl.toggle_mode()
        self.btn_col_filter.setChecked(on)
        set_col_filter_button_on(self.btn_col_filter, on)
        self._update_col_filter_hint(self.col_filter_ctrl, self._col_filter_hint_label, getattr(self, "source_model", None))

    def _on_toggle_expired_col_filter(self):
        """切换失效复核（Tab2）的列头筛选模式；关闭模式仅停止弹层，取值过滤仍保留。"""
        on = self.col_filter_ctrl_expired.toggle_mode()
        self.btn_col_filter_expired.setChecked(on)
        set_col_filter_button_on(self.btn_col_filter_expired, on)

    def show_context_menu(self, pos: QPoint):
        index = self.table_view.indexAt(pos)
        if not index.isValid():
            return
        selection_model = self.table_view.selectionModel()
        selected_rows = sorted(set(idx.row() for idx in selection_model.selectedIndexes()))
        if not selected_rows:
            selected_rows = [index.row()]
        menu = QMenu()
        # 动态判断当前选中行是否有未读/已读，分别提供对应操作
        df = self.source_model.getDataFrame()
        any_unread = False
        any_read = False
        if df is not None:
            for r in selected_rows:
                if r < len(df):
                    val = df.iloc[r].get('_read', 0)
                    try:
                        is_read = int(val) if pd.notna(val) else 0
                    except Exception:
                        is_read = 0
                    if is_read:
                        any_read = True
                    else:
                        any_unread = True
        if any_unread:
            mark_read_action = add_icon_action(menu, "✓ 标记为已读")
            mark_read_action.triggered.connect(lambda: self._mark_rows_read_state(selected_rows, 1))
        if any_read:
            mark_unread_action = add_icon_action(menu, "🔘 标记为未读")
            mark_unread_action.triggered.connect(lambda: self._mark_rows_read_state(selected_rows, 0))
        if any_unread or any_read:
            menu.addSeparator()
        mark_read_and_remove_action = add_icon_action(menu, "✓ 设为已读并移出隔离区")
        mark_read_and_remove_action.triggered.connect(lambda: self._mark_read_and_remove(selected_rows))
        menu.addSeparator()
        restore_action = add_icon_action(menu, "↩ 取消隔离（选中行）")
        restore_action.triggered.connect(lambda: self._restore_rows(selected_rows))
        menu.addSeparator()
        edit_reason_action = add_icon_action(menu, "✎ 修改隔离原因（选中行）")
        edit_reason_action.triggered.connect(lambda: self._edit_reason_for_rows(selected_rows))
        menu.addSeparator()
        # 豁免功能
        if len(selected_rows) == 1:
            r = selected_rows[0]
            if r < len(df):
                uid = df.iloc[r].get('data_id')
                if uid:
                    uid_str = str(uid)
                    is_ex = self._is_row_exempted(uid_str)
                    exe_action = add_icon_action(menu, "✅ 取消豁免" if is_ex else "🔒 标记为已豁免")
                    exe_action.triggered.connect(lambda: self._toggle_exempted(uid_str))
        menu.exec_(self.table_view.viewport().mapToGlobal(pos))

    def _toggle_exempted(self, uid: str):
        """切换单条隔离记录的豁免状态：标记为已豁免时自动移出隔离区"""
        is_ex = self._is_row_exempted(uid)
        # 设置豁免状态
        set_exempted(uid, not is_ex)
        if not is_ex:
            # === 标记为已豁免：自动移出隔离区 ===
            remove_quarantine(uid)
            msg = "✅ 已标记为已豁免 并移出隔离区"
        else:
            msg = "↩ 已取消豁免"
        # 更新内存中的数据，然后重新渲染表格
        if hasattr(self, 'full_df') and self.full_df is not None:
            # 如果已移除隔离区，该行应该从列表中消失
            if not is_ex:
                # 从 full_df 中删除该行
                self.full_df = self.full_df[self.full_df['data_id'].astype(str) != uid].copy()
                # 从主表移除标记
                if self.main_window and hasattr(self.main_window, 'view_model') and self.main_window.view_model is not None:
                    main_df = self.main_window.view_model.df
                    if main_df is not None and 'data_id' in main_df.columns:
                        main_df.loc[main_df['data_id'].astype(str) == uid, '_quarantined'] = 0
                        self.main_window.view_model.df = main_df
                        self.main_window.source_model.setDataFrame(main_df)
            else:
                # 取消豁免：内存里的「豁免」列要跟着清空。原先这里写死 "是"，
                # 于是点完「✅ 取消豁免」列表仍显示已豁免（v43.358 顺手改掉）。
                self.full_df.loc[self.full_df['data_id'].astype(str) == uid, '豁免'] = ""
                self._render_table(self.full_df.copy())
        else:
            self._apply_list_filters()
        self._render_exempt()
        toast(f"{msg} {uid}", parent=self)

    def _is_row_exempted(self, uid: str) -> bool:
        """检查单条隔离记录是否已被标记为豁免"""
        return is_exempted(uid)

    def _edit_reason_for_rows(self, rows):
        """隔离区右键：修改选中行的隔离原因（人工修正），仅写 reason 字段，
        同步内存 full_df 后重渲染（避开全局只读模型，不触发已读变更基线）。"""
        df = self.source_model.getDataFrame()
        if df is None:
            return
        ids = []
        old_reasons = {}
        for r in rows:
            if r >= len(df):
                continue
            uid = df.iloc[r].get('data_id')
            if not uid:
                continue
            uid = str(uid)
            ids.append(uid)
            raw = df.iloc[r].get('隔离原因') if '隔离原因' in df.columns else None
            old_reasons[uid] = ("" if pd.isna(raw) else str(raw).strip())
        if not ids:
            toast("未找到可修改的隔离记录", parent=self)
            return
        # 多行时以首个非空原因预填；占位符「（未填写原因）」还原为空
        prefill = next((v for v in old_reasons.values() if v), "")
        new_reason, ok = QInputDialog.getText(
            self, "修改隔离原因",
            f"将修改 {len(ids)} 条隔离记录的「隔离原因」：",
            text=prefill,
        )
        if not ok:
            return
        new_reason = new_reason.strip()
        for uid in ids:
            update_quarantine_reason(uid, new_reason)
        # 回写内存 full_df（隔离区列表数据源），保持与库一致
        if hasattr(self, 'full_df') and self.full_df is not None and '隔离原因' in self.full_df.columns and 'data_id' in self.full_df.columns:
            mask = self.full_df['data_id'].astype(str).isin(set(ids))
            self.full_df.loc[mask, '隔离原因'] = new_reason
        # 若主表内存也有「隔离原因」列（部分版本水合），一并回写
        if self.main_window and hasattr(self.main_window, 'view_model'):
            main_df = self.main_window.view_model.df
            if main_df is not None and '隔离原因' in main_df.columns and 'data_id' in main_df.columns:
                mmask = main_df['data_id'].astype(str).isin(set(ids))
                main_df.loc[mmask, '隔离原因'] = new_reason
                self.main_window.view_model.df = main_df
        self._apply_list_filters()
        toast(f"✎ 已修改 {len(ids)} 条隔离原因", parent=self)

    def _mark_rows_read_state(self, rows, is_read):
        """批量切换隔离区选中行的已读/未读状态，并同步回主表和 SQLite。"""
        df = self.source_model.getDataFrame()
        if df is None:
            return
        ids = set()
        for r in rows:
            if r >= len(df):
                continue
            uid = df.iloc[r].get('data_id')
            if uid:
                ids.add(str(uid))
        if not ids:
            return

        main_df = self.main_window.view_model.df if (self.main_window and hasattr(self.main_window, 'view_model')) else None
        records = []
        for uid in ids:
            fp = ''
            if 'fingerprint' in df.columns:
                sel = df.loc[df['data_id'].astype(str) == uid, 'fingerprint']
                if len(sel) > 0:
                    fp = sel.iloc[0]
            qty = snapshot_qty_for(main_df, uid) if main_df is not None else None
            note = snapshot_note_for(main_df, uid) if main_df is not None else ''
            net = snapshot_net_for(main_df, uid) if main_df is not None else None
            records.append((uid, int(is_read), str(fp), qty, note, None, 'manual', net))

        save_read_status_batch(records)

        if main_df is not None and 'data_id' in main_df.columns and '_read' in main_df.columns:
            main_df.loc[main_df['data_id'].astype(str).isin(ids), '_read'] = int(is_read)
            self.main_window.view_model.df = main_df
            self._refresh_main_table()

        # 更新本对话框内存的 _read_source
        if hasattr(self, 'full_df') and 'data_id' in self.full_df.columns:
            mask = self.full_df['data_id'].astype(str).isin(ids)
            if mask.any():
                self.full_df.loc[mask, '_read'] = int(is_read)
                self.full_df.loc[mask, '已读来源'] = '手动'
                self.full_df.loc[mask, '_read_source'] = 'manual'
        self._refresh_self()
        toast(f"已标记为{'已读' if is_read else '未读'} {len(ids)} 条", parent=self)

    def _refresh_main_table(self):
        """刷新主表显示和统计卡片。"""
        if self.main_window and hasattr(self.main_window, 'source_model') and self.main_window.source_model:
            self.main_window.source_model.setDataFrame(self.main_window.view_model.df)
            if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                self.main_window._apply_column_visibility_by_name()
        if self.main_window and hasattr(self.main_window, 'stats_cards') and self.main_window.stats_cards:
            self.main_window.stats_cards.refresh(self.main_window.view_model.df)

    def _restore_rows(self, rows):
        df = self.source_model.getDataFrame()
        if df is None:
            return
        ids = set()
        for r in rows:
            if r >= len(df):
                continue
            uid = df.iloc[r].get('data_id')
            if uid:
                ids.add(str(uid))
        if not ids:
            return
        remove_quarantine_batch(list(ids))
        count = len(ids)
        # 回写主表内存 + 重建模型 + 刷新卡片
        if self.main_window and hasattr(self.main_window, 'view_model'):
            main_df = self.main_window.view_model.df
            if main_df is not None and 'data_id' in main_df.columns and '_quarantined' in main_df.columns:
                mask = main_df['data_id'].isin(ids)
                main_df.loc[mask, '_quarantined'] = 0
                self.main_window.view_model.df = main_df
                if hasattr(self.main_window, 'source_model') and self.main_window.source_model:
                    self.main_window.source_model.setDataFrame(main_df)
                    if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                        self.main_window._apply_column_visibility_by_name()
        if self.main_window and hasattr(self.main_window, 'stats_cards'):
            self.main_window.stats_cards.refresh(self.main_window.view_model.df)
        self._refresh_self()
        toast(f"↩ 已取消隔离 {count} 条", parent=self)

    def _mark_read_and_remove(self, rows):
        """隔离区右键：设为已读 + 移出隔离区

        设为已读 = 标记已读并建立变更检测基线（实际数量 + 备注原因），
        与主表右键「标记为已读」保持同一套逻辑；同时移出隔离区。
        """
        df = self.source_model.getDataFrame()
        if df is None:
            return
        # 提前取主表引用：下方构造 records 时 snapshot_qty_for/note_for 依赖它
        main_df = self.main_window.view_model.df if (
            self.main_window and hasattr(self.main_window, 'view_model')) else None
        ids = set()
        fp_map = {}
        qty_map = {}
        note_map = {}
        net_map = {}
        for r in rows:
            if r >= len(df):
                continue
            uid = df.iloc[r].get('data_id')
            if not uid:
                continue
            uid = str(uid)
            ids.add(uid)
            fp_map[uid] = df.iloc[r].get('fingerprint', '') if 'fingerprint' in df.columns else ''
            qty_map[uid] = snapshot_qty_for(df, uid)
            note_map[uid] = snapshot_note_for(df, uid)
            net_map[uid] = snapshot_net_for(df, uid)
        if not ids:
            return
        # P2-5 修复：批量标记已读 + 移出隔离区
        records = []
        for uid in ids:
            fp = fp_map.get(uid, '')
            qty = qty_map.get(uid)
            note = note_map.get(uid, '')
            net = net_map.get(uid)
            records.append((uid, 1, str(fp), qty, note, None, 'manual', net))
        save_read_status_batch(records)
        remove_quarantine_batch(list(ids))
        count = len(ids)
        # 回写主表内存：已读 + 移出隔离区
        if main_df is not None and 'data_id' in main_df.columns:
                mask = main_df['data_id'].isin(ids)
                if '_read' in main_df.columns:
                    main_df.loc[mask, '_read'] = 1
                if '_quarantined' in main_df.columns:
                    main_df.loc[mask, '_quarantined'] = 0
                self.main_window.view_model.df = main_df
                if hasattr(self.main_window, 'source_model') and self.main_window.source_model:
                    self.main_window.source_model.setDataFrame(main_df)
                    if hasattr(self.main_window, '_apply_column_visibility_by_name'):
                        self.main_window._apply_column_visibility_by_name()
        if self.main_window and hasattr(self.main_window, 'stats_cards'):
            self.main_window.stats_cards.refresh(self.main_window.view_model.df)
        self._refresh_self()
        toast(f"✓ 已设为已读并移出隔离区 {count} 条", parent=self)

    def batch_restore(self):
        selection_model = self.table_view.selectionModel()
        if not selection_model or not selection_model.hasSelection():
            toast("请先选中要取消隔离的行", 'info', parent=self)
            return
        rows = sorted(set(idx.row() for idx in selection_model.selectedIndexes()))
        self._restore_rows(rows)

    def _refresh_self(self):
        if self.main_window and hasattr(self.main_window, 'view_model'):
            df = self.main_window.view_model.df
            if df is not None and '_quarantined' in df.columns:
                qdf = df[df['_quarantined'] == 1].copy().reset_index(drop=True)
                # 数据变化后重新应用用户当前的隔离原因 + 关键字筛选（保持选择）
                self.set_data(qdf)
                self._apply_list_filters()
        # 同步刷新失效复核页与豁免台账
        self._render_expired(self._load_expired_from_main())
        self._render_exempt()

    def _repair_consistency(self):
        """隔离区对话框内一键修复：调用主窗口的隔离区一致性修复，并刷新本列表。"""
        if self.main_window and hasattr(self.main_window, '_repair_quarantine_consistency'):
            self.main_window._repair_quarantine_consistency()
            self._refresh_self()

    def on_double_click(self, index):
        if not index.isValid():
            return
        df = self.source_model.getDataFrame()
        if index.row() >= len(df):
            return
        # v44.48：定位成功才登记召回目标再关窗（link_stash_accept 内部 accept），
        # 清除联动横幅时 _recall_stashed_board 才弹得回本看板；定位失败留在看板看提示。
        link_stash_accept(self, self.main_window) if locate_row(
            self.main_window, df.iloc[index.row()], parent=self, link_source="隔离区") else None

    def export_excel(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出隔离区列表", "隔离区数据.xlsx", "Excel files (*.xlsx)")
        if path:
            from gui_pyside6.save_guard import safe_save
            export_df = self.source_model.getDataFrame().drop(columns=_HIDDEN_INTERNAL, errors='ignore')
            saved = safe_save(self, path,
                              lambda p: to_excel_autofit(export_df, p),
                              what="隔离区列表")
            if saved:
                toast(f"已导出 {len(export_df)} 条记录到 {saved}", parent=self)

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
