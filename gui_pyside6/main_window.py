# -*- coding: utf-8 -*-
"""
ZPP011 主窗口 (PySide6 迁移版)
布局：标题栏 + 操作栏 + 侧栏 + 数据表格 + 日志面板
暗色主题 v43.0 | 裴哥 2026-06-23
"""

import os
import time
import traceback
from datetime import datetime
import pandas as pd
import re

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QFileDialog,
    QHeaderView, QDialog, QDialogButtonBox,
    QComboBox, QAbstractItemView, QMessageBox, QTableWidgetItem, QTableWidget,
    QMenu, QProgressDialog,
    # v43.165 半成品分类树
)
from PySide6.QtCore import (
    Qt, QPoint, QTimer, QModelIndex, Signal, QItemSelectionModel,
)
from PySide6.QtGui import QFont, QFontMetrics, QShortcut, QKeySequence

# 导入组件
from gui_pyside6.components.menu_bar import MenuBarComponent
from gui_pyside6.components.title_bar import TitleBarWidget
from gui_pyside6.components.left_panel import LeftPanelComponent
from gui_pyside6.components.main_table import MainTableComponent
from gui_pyside6.components.bottom_bar import BottomBarComponent

# 导入自定义模块
from gui_pyside6.components import message_box
from gui_pyside6.models.data_frame_model import DataFrameModel, AuditProxyModel
from gui_pyside6.themes.tokens import SIZE_PX
from gui_pyside6.widgets.toast import toast
from gui_pyside6.workers.report_workers import (
    _FileReadWorker, _FullCacheWorker,
)
from gui_pyside6.widgets.filter_panel import FilterPanel
from gui_pyside6.widgets.stats_cards import StatsCardsWidget
from gui_pyside6.widgets.unread_summary_popup import UnreadSummaryPopup
from gui_pyside6.widgets.sort_badge_header import SortBadgeHeader
from gui_pyside6.dialogs.unit_summary_dialog import UnitSummaryDialog
from gui_pyside6.dialogs.alert_dialog import AlertDialog

from gui_pyside6.dialogs.quarantine_dialog import QuarantineDialog
from gui_pyside6.dialogs.material_profile_dialog import normalize_text
from core.auto_quarantine import (
    build_all_summary,
    load_auto_quarantine_config,
)
from gui_pyside6.dialogs.import_wizard_dialog import ImportWizard
from gui_pyside6.dialogs.health_check_dialog import HealthCheckDialog
from gui_pyside6.viewmodels.analysis_vm import AnalysisViewModel
from core.alert_monitor import AlertMonitor
from core import threshold_config as _thr
from core.config_manager import ConfigManager


from core.read_status import upsert_material_names
from gui_pyside6.services.data_service import DataService
from utils.version_history import VERSION_HISTORY

from gui_pyside6.controllers.analysis_controller import AnalysisController
from gui_pyside6.controllers.audit_controller import AuditController
from gui_pyside6.controllers.export_controller import ExportController
from gui_pyside6.controllers.alt_controller import AltController
from gui_pyside6.dialogs.filter_preset_manager_dialog import FilterPresetManagerDialog
from gui_pyside6.dialogs.filter_explainer_dialog import FilterExplainerDialog
from gui_pyside6.utils.icons import add_icon_action, get_icon
from gui_pyside6.utils.table_autofit import install_adaptive, get_adaptive
from gui_pyside6.utils.excel_autofit import to_excel_autofit
from gui_pyside6.utils.board_layouts import BoardLayoutManager
from gui_pyside6.controllers.column_controller import ColumnController
from gui_pyside6.controllers.filter_preset_controller import FilterPresetController
from gui_pyside6.controllers.dashboard_controller import DashboardController
from gui_pyside6.controllers.threshold_controller import ThresholdController
from gui_pyside6.controllers.semi_category_controller import SemiCategoryController
from gui_pyside6.controllers.interaction_controller import InteractionController
from gui_pyside6.controllers.quarantine_manager_controller import QuarantineManagerController
from gui_pyside6.controllers.data_controller import DataController
from gui_pyside6.controllers.uisettings_controller import UISettingsController
from gui_pyside6.controllers.ppt_controller import PptController
from gui_pyside6.controllers.file_monitor_controller import FileMonitorController
from gui_pyside6.controllers.filter_controller import FilterController
from gui_pyside6.file_loader import FileLoader
from gui_pyside6.view_manager import ViewManager
from utils.theme_manager import Thm



class _NumericSortItem(QTableWidgetItem):
    """数值列排序专用 item（v44.14）。

    QTableWidget 默认按 DisplayRole 字符串字典序排序，负数/小数会乱序
    （13.37 排在 -134.84 前、256.0 夹在 -25.47 与 -26.05 之间）。
    本类重写 __lt__：两边都能转 float 就按数值比，否则回退字符串比
    （备注变动场景下「旧值/新值」可能是文字，不能一刀切转数值）。
    显示文本原样保留，不会冒出浮点长尾。
    """

    def __lt__(self, other):
        try:
            a = float(str(self.text()).replace(',', ''))
            b = float(str(other.text()).replace(',', ''))
            return a < b
        except (ValueError, TypeError):
            return str(self.text()) < str(other.text())


class _PptViewShim:
    """适配 MainWindow.view_model.df 给 AuditPresenter.generate_ppt 使用。

    generate_ppt 依赖 view.get_audit_data() / get_output_path() / log()，
    而 MainWindow 用的是 view_model.df，这里做一层桥接。
    """

    def __init__(self, df, log_emit):
        self._df = df
        self._log_emit = log_emit  # callable(msg, level)，由 worker 转成跨线程信号

    def get_audit_data(self):
        return self._df

    def get_output_path(self):
        # generate_ppt 调用方已显式传入 output_path，这里返回 None 即可
        return None

    def log(self, msg, level='info'):
        """转交给 worker 的跨线程信号（v43.406：原实现在非窗口对象上调 statusBar()，
        必然 AttributeError 并被 except 吞掉，日志实际从未输出）。"""
        try:
            self._log_emit(msg, level)
        except Exception as _e:
            _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）


def _open_file(filepath):
    """跨平台打开文件（唯一实现在 gui_pyside6/utils/file_launcher.py，v43.257 收口 GUI-001）"""
    from gui_pyside6.utils.file_launcher import open_path

    return open_path(filepath)


def _log_swallow(exc, level="info"):
    """静默吞错整改（v44.51，按《静默吞错治理清单_20261115.md》纪律）：
    except 块只改 "pass -> _log_swallow(...)"，P1 warning / P2 debug，exc_info 带栈。"""
    try:
        from core.logger import get_logger
        get_logger("ZPP011").log(level, "%s 失败: %s" % (__name__, exc), exc_info=True)
    except Exception:
        pass


class MainWindow(QMainWindow):
    """ZPP011 主窗口 — 暗色主题"""

    # v44.35：closeEvent 走完且被接受时发出。主窗口关了 = 程序该退出，但替代料看板 /
    # 偏差率预警弹窗是无父窗口的独立窗口：它们还开着时关主窗口，Qt 不会当场退出，
    # 之后看板一关、未读概览又把自己显示回来，那次退出还会被取消——进程残留，占着
    # 单实例锁。退出进程由启动入口接到本信号后直接负责
    # （见 utils/app_lifecycle.begin_process_exit）。
    close_accepted = Signal()


    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"ZPP011 生产偏差分析器 {VERSION_HISTORY[0]['version']} (PySide6)")

        # 状态变量
        self._audit_df = None
        self.source_model = None
        self.proxy_model = None
        self.current_input_file = None
        self.analysis_output_path = None
        self.config_manager = ConfigManager()
        self._analysis_params = {}
        # v44.33：主表当前显示的是哪一片——'全部' / 某个工厂名 / None（刚分析完、
        # 整份 processed_df 铺在主表上，还没进过工厂视图）。切工厂前据此把主表这一份
        # 最新数据写回 analysis_controller.factory_data，避免从分析时的旧快照回填。
        self._view_factory = None
        self._full_analysis_cache_path = None
        self._cache_worker = None
        self._full_report_worker = None
        self._file_worker = None
        # v42.26: 这两个后台 worker 此前从未初始化。_ai_preprocess_worker 在
        # _on_ai_preprocess_error() 中被读取，未初始化时会直接 AttributeError；
        # _ppt_worker 在 closeEvent 里需要收尾，同样需要一个稳定的初始值。
        self._ppt_worker = None
        self._ai_preprocess_worker = None
        # 全局"重型操作进行中"标志：分析 / 缓存生成 / 完整报告导出共用，
        # 用于防止多个 do_analysis_v2 并发抢占 GIL 导致 UI 假死（"未响应"）。
        self._heavy_busy = False
        self.sort_columns = []
        # 列头筛选模式（Excel式）：开启后点列头=弹取值勾选浮层，Ctrl+点列头仍排序
        self._col_filter_mode = False
        self._filtered_col_set = set()  # 当前已设取值过滤的列号集合（供表头画漏斗标，与 SortBadgeHeader 对齐）
        self._col_filter_popup = None   # 当前打开的列头筛选浮层（避免被 GC）
        # Ctrl 状态由键盘事件流实时跟踪（最可靠），用于多级排序判定。
        # 原因：Qt 在 mousePressEvent/sectionClicked 时机读 Ctrl 修饰符极不可靠
        # （实测真实环境 event.modifiers() 常读不到 Ctrl，导致 Ctrl+多级排序永不生效）。
        # 故改为从 KeyPress/KeyRelease 自行维护 _ctrl_down，彻底绕开该坑。
        self._ctrl_down = False
        self._countdown_seconds = 0
        self._countdown_timer = None
        self._analysis_start_ts = 0.0
        # v44.39 分析耗时：本次主分析耗时 / 完整报告缓存起点 / 本次记录 id
        self._last_analysis_elapsed = None
        self._cache_phase_start_ts = None
        self._last_run_id = None
        # 按"列名"记录需要隐藏的列（避免 setDataFrame 重排列后索引错位导致列丢失）
        self._hidden_column_names = {
            '_post_audit_changed', 'data_id', 'fingerprint', '_quarantined',
            '验证列',  # 技术列：验证量差+价差=偏差金额，用户无需看到
        }  # 内部技术列默认隐藏（用户无需看到）

        # 控制器
        # ARC-003 第五刀：半成品分类管理职责已切出到 SemiCategoryController。
        # 必须先于 self._semi_categories = self._load_semi_categories() 装配——
        # 该初始化会经薄壳转发到本 controller（见下方半成品分类列表初始化）。
        self.semi_category_controller = SemiCategoryController(self)

        # 半成品分类列表（从 config/semi_user_categories.json 加载，运行时可追加）
        # 必须在 SemiCategoryController 装配之后：加载动作经薄壳转发到 controller。
        self._semi_categories = self._load_semi_categories()
        self.analysis_controller = AnalysisController(self)
        self.ui_manager = ViewManager(self)
        self.file_loader = FileLoader(self)
        self.audit_controller = AuditController(self)
        self.audit_controller.manual_marked.connect(self._on_manual_marked)
        # v43.349 第五期F：底部状态条就是主窗口唯一的 QStatusBar（设计稿 .status-bar 单行）。
        # 必须先建它、再挂下面四个常驻标签 —— 那些 addPermanentWidget 才会落到这根条的右端，
        # 而不是另开一条原生状态条（改造前两条叠在一起，多吃 30px 且两份字号）。
        self.bottom_bar = BottomBarComponent(self)
        self.setStatusBar(self.bottom_bar)
        # 状态栏常驻「分析时间」：最近一次分析的触发方式(自动/手动) + 完成时刻 + 耗时
        # （windowed exe 无控制台，自动读取/自动分析后用户无从知晓何时发生，故常驻显示）
        # v44.39：可点击 —— 点它打开「分析耗时趋势」（同「分析」菜单入口）。
        from gui_pyside6.widgets.clickable_label import ClickableLabel
        self._analysis_time_label = ClickableLabel("分析：—")
        self._analysis_time_label.setObjectName("analysisTimeLabel")
        self._analysis_time_label.setToolTip(
            "最近一次分析的触发方式、时刻与耗时：手动=点「分析」按钮/F5；自动=文件夹监控自动读取后自动分析。\n"
            "点这里查看「分析耗时趋势」（每次分析快慢与数据量走势）。"
        )
        self._analysis_time_label.clicked.connect(self._show_analysis_time_dialog)
        # 醒目样式（加粗琥珀色 + 左边框分隔）在 light/dark_theme.qss 的
        # QLabel#analysisTimeLabel 规则里，代码侧只保留 objectName
        self.statusBar().addPermanentWidget(self._analysis_time_label)

        # 状态栏常驻「已读计数」：自动 N / 手动 M（每批数据清零，见 _on_file_loaded）
        self._auto_read_count = 0
        self._manual_read_count = 0
        # v44.60：标记统计合并重算定时器（懒创建，见 _schedule_mark_stats）
        self._mark_stats_timer = None
        self._read_counter_label = QLabel("已读：自动 0 / 手动 0")
        self._read_counter_label.setObjectName("readCounterLabel")
        self._read_counter_label.setToolTip("本次数据中自动已读 / 手动标记已读的累计条数")
        # 醒目样式（加粗蓝字 + 左边框分隔）在两份主题 QSS 的 QLabel#readCounterLabel 里
        self.statusBar().addPermanentWidget(self._read_counter_label)

        # 状态栏常驻「列头筛选提示」：显示当前已设取值过滤的列名（N 列）
        # 修复（2026-10-01）：列头筛选后原本只有表头小漏斗标，无法判断哪些列被筛过；
        # 现常驻显示已筛选列名，_update_col_filter_hint() 在筛选增减/重置/重新分析时同步刷新。
        self._col_filter_hint_label = QLabel("列头筛选：0 列")
        self._col_filter_hint_label.setObjectName("colFilterHintLabel")
        self._col_filter_hint_label.setToolTip("当前已设列头取值过滤的列（橙色三角标记）；点「列头筛选」按钮后点任意列头弹取值勾选浮层")
        # 样式在两份主题 QSS 的 QLabel#colFilterHintLabel 里，代码侧只保留 objectName
        # v43.143：提示标签改为「可点即清除」入口。此前它只是纯 QLabel，用户想取消筛选
        # 只能开浮层重新勾选一遍，且关掉筛选模式也不清筛选（实测），观感=「无法取消」。
        # 现在左键/右键点它都弹菜单：逐列清除 + 清除全部。
        self._col_filter_hint_label.setContextMenuPolicy(Qt.CustomContextMenu)
        self._col_filter_hint_label.customContextMenuRequested.connect(
            lambda pos: self._show_col_filter_clear_menu(self._col_filter_hint_label, pos))
        self._col_filter_hint_label.setToolTip(
            "当前已设列头取值过滤的列（表头橙色三角标记）。\n"
            "点此标签 → 菜单里可「清除此列」或「清除全部列头筛选」。")
        self.statusBar().addPermanentWidget(self._col_filter_hint_label)
        # 无筛选时显示「0 列」，让用户知道哪些列被筛过。
        # v44.37：必须先挂进状态栏再 show——标签此时还没有父窗口，先 show 等于开一个
        # 标题为「ZPP011」的独立窗口（下一行才被收回主窗口）。
        self._col_filter_hint_label.show()

        # v43.349 第五期A：版本号从标题栏主标题里摘出来，放状态条最右（低频信息右置，
        # 设计稿 .status-right）。改造前它挤在「云南达利ZPP011生产偏差分析器 v43.348」
        # 中间，既拉长主标题又让人误以为版本号是产品名的一部分。
        self._version_label = QLabel(VERSION_HISTORY[0]["version"])
        self._version_label.setObjectName("versionLabel")
        self._version_label.setToolTip("当前版本号（完整改动记录见「帮助 → 版本历史」）")
        self.statusBar().addPermanentWidget(self._version_label)

        self.export_controller = ExportController(self)
        self.alt_controller = AltController(self)
        # ARC-003 拆分：列过滤/排序/宽度职责已切出到 ColumnController（纯 UI 逻辑）
        self.column_controller = ColumnController(self)
        # ARC-003 第三刀：筛选预设职责已切出到 FilterPresetController
        self.filter_preset_controller = FilterPresetController(self)
        # ARC-003 第四刀：11 个看板/弹窗展示职责已切出到 DashboardController
        self.dashboard_controller = DashboardController(self)
        # ARC-003 第十一刀：阈值应用职责已切出到 ThresholdController
        self.threshold_controller = ThresholdController(self)
        # v43.318 修复：DataController 此前是历史孤儿（文件在但从未实例化），
        # v43.316 把工厂切换真身迁入后第一次走到 data_controller 即 AttributeError 崩溃。
        # 补接线；同时修好下方 596/598/627/628/631/633 那几个一直潜伏的坏调用点。
        self.data_controller = DataController(self)
        # ARC-003 第六刀：交互职责（定位/选中/复制）已切出到 InteractionController
        self.interaction_controller = InteractionController(self)
        # ARC-003 第七刀：隔离区管理职责（自动已读/读写/失效复核/自动移入）已切出到 QuarantineManagerController
        self.quarantine_manager_controller = QuarantineManagerController(self)
        # ARC-003 第八刀：UI 状态更新职责已切出到 UISettingsController
        self.ui_settings_controller = UISettingsController(self)
        # ARC-003 第九刀：PPT 报告职责已切出到 PptController
        self.ppt_controller = PptController(self)
        # ARC-003 第十刀：文件监控职责已切出到 FileMonitorController
        self.file_monitor_controller = FileMonitorController(self)
        self.data_service = DataService(self.alt_controller)
        self.data_service.log_signal.connect(self._on_data_service_log)

        # 数据分析视图模型（单一数据源）
        self.view_model = AnalysisViewModel(self)
        self.view_model.data_changed.connect(self._on_view_model_data_changed)

        # 监控 & 缓存
        # AlertMonitor 需要 data_source_func 参数
        # 必须在 view_model 创建之后创建
        self.alert_monitor = AlertMonitor(
            data_source_func=lambda: self.view_model.df if self.view_model else None,
            threshold=_thr.get_thresholds()["alert_dev_rate_pct"],
            interval=60,
            only_alt=True
        )
        self.alert_monitor.alert_triggered.connect(self._on_new_alerts)
        self.alert_monitor.start()
        # 关闭自动弹窗（变动提醒表格 / 新替代料预警弹窗），避免阻塞主线程导致「未响应」。
        # 手动按钮（变动提醒 / 替代料看板 / 偏差率预警）仍可用。
        self._auto_pop_alerts = False
        # 未读汇总弹窗：分析/加载完成后自动弹（非模态、延迟渲染，安全不卡顿）
        self._pending_unread_summary = False
        self._unread_popup = None

        # 创建组件
        self.menu_bar = MenuBarComponent(self)
        self.title_bar = TitleBarWidget(VERSION_HISTORY[0]['version'], self)
        self.left_panel_component = LeftPanelComponent(self)
        self.main_table = MainTableComponent(self)
        self.stats_cards = StatsCardsWidget(self)  # 统计卡片（审核概览 + 变更感知）
        self.filter_panel = FilterPanel(self)

        # 初始化筛选控制器（Phase 3 新增）
        from gui_pyside6.models.store import AppState
        from gui_pyside6.models.event_bus import EventBus
        self.app_state = AppState(self)
        self.event_bus = EventBus.get()
        self.filter_controller = FilterController(self.app_state, self.event_bus, self.config_manager)
        self.filter_controller.connect_filtersChanged(self._on_filter_changed)
        self.filter_controller.connect_filtersApplied(self._on_filters_applied)
        self.filter_controller.connect_filtersReset(self._on_filters_reset)

        # 将 FilterPanel 的筛选事件转发给 FilterController
        self.filter_panel.filter_changed.connect(self._on_filter_panel_changed)
        self.filter_panel.reset_filters_requested.connect(self._on_filter_reset_requested)
        # 筛选预设（实现预留的 filter_history 配置）+ 看板联动横幅
        self.filter_panel.save_preset_requested.connect(self._prompt_save_preset)
        self.filter_panel.apply_preset_requested.connect(self._apply_filter_preset)
        self.filter_panel.apply_last_requested.connect(lambda: self._apply_filter_preset("___last___"))
        self.filter_panel.delete_preset_requested.connect(self._delete_filter_preset)
        # Phase 6 (v43.271)：筛选解释器
        self.filter_panel.explain_requested.connect(self._open_filter_explainer)

        # 文件夹监控自动加载（SAP 导出半自动：监控目录有新 Excel 则自动加载）
        # v44.55：监控状态统一由 file_monitor_controller 持有，MainWindow 不再留
        # 同名副本（旧副本导致消费方读到的「自动」标记/回滚集合与扫描逻辑不是
        # 同一份；菜单开关启停的也是没接 timeout 的死定时器）。见类尾属性代理。
        self._expired_q_cache = {}  # 隔离区失效复核缓存：uid -> 明细
        self._expired_q_notified = set()  # 本会话已弹窗告知过的失效 uid（避免重复打扰）
        # 默认开启：以「跨会话已加载记忆」为基线（上次处理过的文件不重复分析，
        # 有新导出则启动后自动加载）
        self._seed_monitor_baseline()
        self._toggle_folder_monitor(True)

        # UI 引用（必须在 _setup_connections 之前赋值）
        self.left_panel = self.left_panel_component.left_panel
        self._refresh_semi_list_ui()  # 初始化半成品列表显示
        self.filter_panel = self.filter_panel  # Already created above
        # input_file_edit / output_dir_edit / preview_label 由 LeftPanelComponent 创建
        # 标题栏是子控件，不是顶层窗口，不需要 setWindowFlags
        self.progress_bar = self.main_table.progress_bar
        self.progress_label = self.main_table.progress_label
        self.timer_lbl = self.main_table.timer_lbl
        # 无统计卡片相关变量
        # self.stat_total = ... 已删除
        # self.stat_high = ... 已删除
        # self.stat_need_note = ... 已删除
        # self.stat_ok = ... 已删除
        self.table_view = self.main_table.table_view
        # v43.351 第五期G2：右端悬浮操作道 + 它和表格共用的外壳（冒烟/全屏切换要按名取）
        self.row_action_lane = self.main_table.row_action_lane
        self.table_shell = self.main_table.table_shell
        # v43.281：底部合计标签（配额/实际/偏差金额/偏差量/净偏差率）已按用户要求
        # 移除，别名不再存在；若有代码误写这些属性会立刻 AttributeError 暴露。
        # self.start_btn 别名在工具栏创建后赋值（见下方 action_bar 构建末尾）
        # self.cancel_btn = self.main_table.cancel_btn  # 底部操作按钮已删除
        self.lock_btn = self.main_table.lock_btn
        self.fullscreen_btn = self.main_table.fullscreen_btn
        self.unit_summary_btn = self.main_table.unit_summary_btn
        self._is_fullscreen = False

        # 初始化表格模型
        self._init_table_model()

        # 组装布局（必须在 show 之前，且必须先于 _setup_connections，因为按钮由 LayoutComposer 创建）
        self._assemble_layout()

        # 连接按钮信号（必须在布局组装之后，因为按钮是由布局组件创建的）
        self._setup_connections()
        self._setup_shortcuts()

        # 初始化主题：亮色
        qss_path = os.path.join(os.path.dirname(__file__), "light_theme.qss")
        if os.path.exists(qss_path):
            with open(qss_path, "r", encoding="utf-8") as f:
                QApplication.instance().setStyleSheet(f.read())
        self.title_bar.set_theme_light()
        Thm.set_dark(False)

        # 所有组件初始化完成后才显示窗口
        self._refresh_alt_view()
        self.showMaximized()

        self.title_bar.theme_toggled.connect(self._toggle_theme)
        # v43.349 第五期A：标题栏「数据源」胶囊 = 选 Excel 的唯一入口（左栏改成纯
        # 导航后，文件选择从 left_panel 上移到标题栏；输出目录进「更多」菜单）。
        self.title_bar.source_requested.connect(self._select_input_file)
        # 标题栏「全部 / 食品 / 饮料」三段开关：点一下整屏切到该厂
        self.title_bar.factory_selected.connect(self._on_factory_picked)

    def _setup_shortcuts(self):
        QShortcut(QKeySequence("F5"), self).activated.connect(self._start_analysis)
        QShortcut(QKeySequence("F6"), self).activated.connect(
            lambda: self.export_controller.export_current_table(
                self.view_model.df, self
            )
        )
        QShortcut(QKeySequence("F7"), self).activated.connect(self._generate_ppt_report)
        QShortcut(QKeySequence("Ctrl+B"), self).activated.connect(
            lambda: self._batch_mark_selected_read(1)
        )
        QShortcut(QKeySequence("F11"), self).activated.connect(
            self._toggle_table_fullscreen
        )
        # 预设管理快捷键
        QShortcut(QKeySequence("Alt+M"), self).activated.connect(self._open_filter_preset_manager)
        # 快速切换预设快捷键 (Ctrl+1~9)
        for i in range(1, 10):
            QShortcut(QKeySequence(f"Ctrl+{i}"), self).activated.connect(
                lambda checked, idx=i: self._quick_apply_preset(idx)
            )
        # Phase 6 (v43.271)：筛选解释器快捷键
        QShortcut(QKeySequence("Ctrl+Shift+E"), self).activated.connect(self._open_filter_explainer)
        # v44.59：审核行级快捷键（仅主表聚焦时生效，不抢搜索框 / 输入框的按键）
        for _key, _slot in (
            ("Alt+J", lambda: self._keyboard_move_row(+1)),
            ("Alt+K", lambda: self._keyboard_move_row(-1)),
            ("Alt+R", self._keyboard_toggle_read),
            ("Alt+Q", self._keyboard_toggle_quarantine),
        ):
            _sc = QShortcut(QKeySequence(_key), self.table_view)
            _sc.setContext(Qt.WidgetWithChildrenShortcut)
            _sc.activated.connect(_slot)

    # ------------------------- 审核行级快捷键（v44.59） -------------------------
    @staticmethod
    def _selected_source_row_indices(table_view, proxy_model):
        """当前选中单元格 → 源 DataFrame 行号列表（去重升序）。"""
        try:
            sm = table_view.selectionModel()
            if sm is None or proxy_model is None:
                return []
            rows = set()
            for ix in sm.selectedIndexes():
                rows.add(proxy_model.mapToSource(ix).row())
            return sorted(rows)
        except Exception:  # noqa: BLE001
            return []

    def _keyboard_move_row(self, step):
        """Alt+J / Alt+K：在主表当前列上把当前行下移 / 上移一行。"""
        tv = self.table_view
        model = tv.model()
        if model is None or model.rowCount() == 0:
            return
        cur = tv.currentIndex()
        if cur.isValid():
            row = max(0, min(model.rowCount() - 1, cur.row() + int(step)))
            col = cur.column()
        else:
            row = 0 if step >= 0 else model.rowCount() - 1
            col = 0
        idx = model.index(row, col)
        if not idx.isValid():
            return
        sm = tv.selectionModel()
        if sm is not None:
            sm.setCurrentIndex(idx, QItemSelectionModel.ClearAndSelect)
        else:
            tv.setCurrentIndex(idx)
        tv.scrollTo(idx)

    def _keyboard_toggle_read(self):
        """Alt+R：当前选中行在「已读 / 未读」间切换（全已读→未读，否则→已读）。"""
        if self.source_model is None or self.proxy_model is None:
            return
        rows = self._selected_source_row_indices(self.table_view, self.proxy_model)
        if not rows:
            return
        df = self.source_model.getDataFrame()
        if df is None or df.empty:
            return
        if '_read' in df.columns:
            vals = pd.to_numeric(df.iloc[rows]['_read'], errors='coerce').fillna(0)
            target = 0 if bool((vals == 1).all()) else 1
        else:
            target = 1
        self.audit_controller.batch_mark_read(
            rows, self.source_model, target, self.statusBar().showMessage)

    def _keyboard_toggle_quarantine(self):
        """Alt+Q：当前选中行在「移入隔离区 / 取消隔离」间切换。"""
        if self.source_model is None or self.proxy_model is None:
            return
        rows = self._selected_source_row_indices(self.table_view, self.proxy_model)
        df = self.view_model.df
        if not rows or df is None or df.empty:
            return
        flag = True
        try:
            valid = [r for r in rows if r < len(df)]
            if '_quarantined' in df.columns and valid:
                vals = pd.to_numeric(df.iloc[valid]['_quarantined'], errors='coerce').fillna(0)
                flag = not bool((vals == 1).all())
        except Exception:  # noqa: BLE001
            flag = True
        self._set_quarantine(rows, flag)

    def _open_filter_preset_manager(self):
        """打开筛选预设管理对话框"""
        if not self.filter_controller:
            toast("FilterController 未初始化", level="error", parent=self)
            return

        dialog = FilterPresetManagerDialog(self, self.filter_controller)
        dialog.preset_loaded.connect(self._apply_filter_preset_by_name)
        dialog.preset_deleted.connect(lambda name: self._refresh_filter_preset_menu())
        dialog.exec_()

    def _open_filter_explainer(self):
        """Phase 6 (v43.271)：打开筛选解释器对话框"""
        if not self.filter_controller:
            toast("FilterController 未初始化", level="error", parent=self)
            return
        try:
            dialog = FilterExplainerDialog(self, self.filter_controller)
            dialog.exec_()
        except Exception:
            import traceback
            traceback.print_exc()
            toast("打开解释器失败，已记录堆栈", level="error", parent=self)

    def _apply_filter_preset_by_name(self, name):
        """从管理对话框应用预设"""
        self._apply_filter_preset(name)

    def _quick_apply_preset(self, idx):
        """快速应用预设 (Ctrl+1~9)"""
        fc = self.filter_controller
        if not fc:
            return

        presets = fc.list_presets()
        if idx <= len(presets):
            preset = presets[idx - 1]
            fc.apply_preset(preset)
            toast(f"已应用预设：{preset.name}", level="info", parent=self)
        else:
            toast(f"预设不足 {idx} 个", level="warning", parent=self)

    def _load_dark_theme(self):
        """加载暗色主题 QSS（app 级别）"""
        qss_path = os.path.join(os.path.dirname(__file__), "dark_theme.qss")
        if os.path.exists(qss_path):
            with open(qss_path, "r", encoding="utf-8") as f:
                QApplication.instance().setStyleSheet(f.read())

    def _assemble_layout(self):
        """组装新布局：标题栏 + 操作栏 + 统计卡片 + 侧栏 + 表格 + 日志"""
        # 使用 LayoutComposer 进行纯 UI 组装，逻辑下沉
        from gui_pyside6.layout_composer import LayoutComposer
        composer = LayoutComposer()
        central = composer.assemble(self)
        self.setCentralWidget(central)


    def _setup_connections(self):
        self.main_table.table_view.doubleClicked.connect(self._on_cell_double_clicked)
        self._install_table_copy_handler()

        self.analysis_controller.analysis_started.connect(self._on_analysis_ui_start)
        self.analysis_controller.progress_updated.connect(self._on_analysis_progress_ui)
        self.analysis_controller.log_message.connect(self.log)
        self.export_controller.log_message.connect(self.log)
        self.audit_controller.log_message.connect(self.log)
        self.analysis_controller.analysis_finished.connect(self._on_analysis_finished_ui)
        self.stats_cards.card_clicked.connect(self._on_stats_card_clicked)
        self.stats_cards.visibility_changed.connect(self._on_stats_visibility_changed)
        self.main_table.progress_visibility_changed.connect(self._on_progress_visibility_changed)
        self.analysis_controller.analysis_error.connect(self._on_analysis_error_ui)
        self.audit_controller.progress_started.connect(self._on_ai_ui_start)

        self.audit_controller.progress_updated.connect(self._on_ai_progress_ui)
        self.audit_controller.progress_finished.connect(self._on_ai_finished_ui)
        self.audit_controller.progress_error.connect(self._on_ai_error_ui)
        self.alt_controller.data_changed.connect(self._on_alt_pairs_changed)

        # 筛选面板信号 - 转发给 FilterController
        # 注：line 358 已把 filter_changed 连到 MainWindow._on_filter_panel_changed 处理。
        # 此处原有一行 filter_controller._filter_changed（不存在）已删除，属于 Phase 3
        # 重构遗留的死引用（filter_controller 从未真正实现过 _filter_changed 方法）。
        self.filter_panel.reset_filters_requested.connect(self.filter_controller.reset)  # 重置
        # 预设信号
        self.filter_panel.save_preset_requested.connect(self._prompt_save_preset)
        self.filter_panel.apply_preset_requested.connect(self._apply_filter_preset)
        self.filter_panel.apply_last_requested.connect(lambda: self._apply_filter_preset("___last___"))
        self.filter_panel.delete_preset_requested.connect(self._delete_filter_preset)
        self.main_table.link_banner_cleared.connect(self._clear_link_drilldown)
        self._link_snapshot = None  # 联动钻取前的筛选快照（清除时恢复）
        self._link_return = None    # 联动钻取前停在主表哪一行 + 流程订单框原值
        self._link_return_board = None  # 为这次联动「让位」隐藏起来的看板窗口
        self._refresh_filter_preset_menu()

        # 分析按钮点击连接（ARC-003 第八刀，必须创建）
        self.action_btn_analyze.clicked.connect(self._start_analysis)

        # 工具栏信号连接（解决按钮失效问题）
        self.action_btn_left_panel.clicked.connect(self._toggle_left_panel)
        self.action_btn_filter.clicked.connect(self._toggle_filter_panel)
        self.action_btn_col_filter.clicked.connect(self._toggle_col_filter_mode)
        # v43.405：看板按钮主体 clicked 曾直连 _show_dashboard（管理看板 14 图），
        # 点「看板」文字就开重型看板、真实环境崩溃，点倒三角才展开菜单。
        # 管理看板已改为菜单显式项（layout_composer.BOARD_MENU_ITEMS 末尾），
        # 按钮设 InstantPopup——文字与倒三角都只展开菜单，此处不再接 clicked。
        self.action_btn_export.clicked.connect(self._on_export_full_excel)
        # 原「维护」按钮退役（v43.349 第五期B：自动隔离规则/物料画像并入「更多」菜单），
        # 该入口现由 layout_composer 的 more_menu 项调用 _open_auto_quarantine_rule_dialog，
        # v43.356 第四期E 起该方法只是转发到规则中心 Tab①。
        self.action_btn_toggle_stats.clicked.connect(self._toggle_stats_from_toolbar)
        self.action_btn_toggle_progress.clicked.connect(self._toggle_progress_from_toolbar)
        # 「未读」按钮退役（v43.349 第五期B）：它和「审核」开的是同一个队列，
        # 队列入口现在只留操作栏主按钮 + 左栏导航项两处。
        self.action_btn_auto_q.clicked.connect(self._auto_move_to_quarantine)



    # Phase 3 数据驱动筛选桥接方法
    def _on_filter_panel_changed(self, filters: dict):
        """FilterPanel 筛选变化 → 应用到表格"""
        if self.proxy_model is None or self.view_model.df is None:
            return
        # 记录生效的筛选条件，方便排查"有数据但表格空白"等问题
        active = {k: v for k, v in filters.items() if v not in (None, '', [], {})}
        # v44.18：只在条件真正变化时打印，避免同一条件（如恒为 _read_status=未读）被
        # 反复触发时刷屏几十条 debug（用户实测一次筛选能刷出几十行）。
        if active != getattr(self, "_last_filter_log", None):
            self._last_filter_log = active
            self.log(f"[筛选] 当前条件: {active}" if active else "[筛选] 条件已清空", "debug")
        # 直接应用到 proxy model（setCustomFilters 内部会 invalidateFilter + layoutChanged）
        self.proxy_model.setCustomFilters(filters)
        self._update_summary()

    def _on_filter_changed(self):
        """FilterController 筛选变化事件 → 更新表格模型"""
        # 这是响应 FiltersChanged 信号，但不立即应用，等 filters_applied
        pass

    def _on_filters_applied(self):
        """FilterController 已应用筛选 → 更新视图（Phase 3 遗留，保留兜底）"""
        filtered_df = self.filter_controller.get_filtered_dataframe()
        if filtered_df is not None:
            self.data_controller.on_data_changed(filtered_df)
        # Phase 6 (v43.271)：刷新筛选解释摘要
        self._update_exclusion_summary()

    def _update_exclusion_summary(self):
        """刷新筛选面板底部的排除摘要标签（Phase 6）"""
        if not self.filter_controller or not getattr(self.filter_panel, 'update_exclusion_summary', None):
            return
        try:
            summary = self.filter_controller.summarize_exclusions()
            total = summary.get('total', 0)
            kept = summary.get('kept', 0)
            excluded = summary.get('excluded', 0)
            top = summary.get('top_reason') or ''
            if total == 0:
                text = "尚未加载数据"
            elif excluded == 0:
                text = f"✅ 已加载 {total} 行 · 全部保留"
            else:
                text = f"已过滤 {total} 行 → 保留 {kept} · 排除 {excluded}"
                if top:
                    text += f"\n主要因: {top}"
            self.filter_panel.update_exclusion_summary(text)
        except Exception:
            import traceback
            traceback.print_exc()

    def _on_filters_reset(self):
        """FilterController 重置筛选 → 主表恢复全量。

        v44.39 修复：原实现把 DataFrame 推给 data_controller.on_data_changed()，
        而那是 Phase-3 遗留路径——它会把 table_view 的模型换成裸 DataFrameModel，
        把 proxy（排序 / 列头筛选 / 行颜色）整个绕过去；分析过一批之后
        `_cached_input_df` 为 None，还会走到 on_data_changed(None) 里
        「先置 None 再访问 .data_loaded」的 AttributeError。
        主表实际由 source_model + proxy_model 驱动，「恢复原表」= 清掉 proxy 上的
        残留筛选，不需要换模型。
        """
        try:
            if self.proxy_model is not None:
                self.proxy_model.clearHeaderFilters()
            self._update_summary()
        except Exception as e:
            self.log(f"[重置筛选] 恢复主表失败: {e}", "warning")

    def _toggle_theme(self):
        """切换亮色/暗色主题（通过主题管理器统一状态）"""
        if Thm.is_dark:
            # 切换到亮色主题
            qss_path = os.path.join(os.path.dirname(__file__), "light_theme.qss")
            if os.path.exists(qss_path):
                with open(qss_path, "r", encoding="utf-8") as f:
                    QApplication.instance().setStyleSheet(f.read())
            else:
                QApplication.instance().setStyleSheet("")
            # 先切令牌再刷控件：set_theme_* 里要按主题取色（分段开关/图标），
            # 顺序反了就会把浅色描边写进暗色界面（v44.02 截图实测）。
            Thm.set_dark(False)
            self.title_bar.set_theme_light()
            toast("已切换至亮色主题", "info", parent=self)
        else:
            # 切换到暗色主题
            qss_path = os.path.join(os.path.dirname(__file__), "dark_theme.qss")
            if os.path.exists(qss_path):
                with open(qss_path, "r", encoding="utf-8") as f:
                    QApplication.instance().setStyleSheet(f.read())
            else:
                QApplication.instance().setStyleSheet("")
            Thm.set_dark(True)
            self.title_bar.set_theme_dark()
            toast("已切换至暗色主题", "info", parent=self)

    # -----------------------------------------------------------
    # 业务方法
    # -----------------------------------------------------------
    def _on_data_service_log(self, msg, level):
        if level == "alert" and msg.startswith("变动提醒|"):
            # 变动明细已记录在 data_service.last_audit_changes，工具栏「变动提醒」按钮可随时手动查看。
            # 自动弹窗已关闭（self._auto_pop_alerts=False），避免阻塞主线程 / 误触冻结。
            if getattr(self, "_auto_pop_alerts", False):
                # 关键修复：原实现在数据预处理（preprocess_audit_data）执行栈内
                # 同步弹出模态对话框——此时主表 setDataFrame 尚未执行、模型处于
                # 不一致状态，且弹窗阻塞会触发 Qt 层崩溃（无 Python 堆栈直接退出）。
                # 改为推迟到下一轮事件循环（当前分析→预处理→setDataFrame 全部结束后）
                # 再弹窗，此时主表已刷新、调用栈已展开，彻底规避死锁/崩溃。
                QTimer.singleShot(0, self._show_audit_changes_dialog)
            else:
                self.log(msg, level)
        else:
            self.log(msg, level)

    @staticmethod
    def _audit_change_record(change):
        """把一条变动记录（get_audit_changes 的返回项）还原成主表行的定位信息。

        data_id 就是主表那一行的 data_id：四段式「工厂|订单日期|流程订单|物料编码」
        （没有「工厂」列的老数据是三段式「订单日期|流程订单|物料编码」）。
        v44.36 之前弹窗双击是拿表格里的「日期|流程订单|物料编码」拼回去找主表，
        四段式下永远对不上 → 每次都提示「主表中未找到该记录」，跳转形同虚设。
        """
        change = change or {}
        did = str(change.get('data_id', '') or '')
        rec = {'data_id': did}
        parts = did.split('|')
        if len(parts) >= 3:
            rec['流程订单'] = parts[-2]
            rec['物料编码'] = parts[-1]
            if len(parts) >= 4:
                rec['工厂'] = parts[-4]
        name = str(change.get('material_name', '') or '').strip()
        if name and name.lower() not in ('nan', 'none'):
            rec['物料名称'] = name
        return rec

    def _jump_audit_change_to_main(self, change, parent=None):
        """变动提醒 → 主表：定位该行，联动钻取到「该订单的该物料」，并把这一行选中。

        与其它看板双击走同一条链路（locate_row + _apply_link_drilldown，横幅可清除）。
        多兜两处，保证跳过去一定看得见这一行：
        · 联动前挂着的「未读/已读」筛选会挡住它时，本次联动放开（同车间下钻的做法）；
        · 仍被别的条件挡住时，只按订单 + 工厂 + 物料重建筛选。
        联动会重筛主表、冲掉选区，所以筛选落定后再把这一行选中。
        """
        from gui_pyside6.utils.locate import locate_row
        record = self._audit_change_record(change)
        did = record.get('data_id', '')
        if not did:
            toast("该变动记录没有数据标识，无法定位到主表", level="warning", parent=parent)
            return False
        if not locate_row(self, record, parent=parent):
            return False
        try:
            cur = self.proxy_model.getCustomFilters() or {}
            drop = () if cur.get('_read_status') in (None, '', '全部') else ('_read_status',)
        except Exception:
            drop = ()
        self._apply_link_drilldown(record, "变动提醒", drop_keys=drop)
        if not self._main_row_visible_for_data_id(did):
            keys = {"_process_order": record.get('流程订单', '')}
            if record.get('工厂'):
                keys['工厂'] = record['工厂']
            mat_key, _mat_label = self._link_material_condition(record)
            if mat_key:
                keys.update(mat_key)
            self._apply_focus_filters(keys, "订单 %s · 变动提醒" % keys["_process_order"],
                                      replace=True, base={})
        if self._main_row_visible_for_data_id(did):
            self._locate_row_in_main_table(did, silent=True)
        return True

    def _show_full_order_for_audit_change(self, change, parent=None):
        """变动提醒 → 完整订单：该条记录所在流程订单的全部物料行。

        数据取全量主表里该工厂的那一片（data_controller.live_full_df），不受主表
        当前视图与筛选影响；变动提醒弹窗不关闭，看完还能接着处理下一条。
        """
        record = self._audit_change_record(change)
        order_key = str(record.get('流程订单', '') or '').strip()
        if not order_key:
            QMessageBox.information(parent or self, "完整订单",
                                    "该记录没有流程订单号，无法显示完整订单。")
            return False
        df = None
        try:
            df = self.data_controller.live_full_df()
        except Exception:
            df = None
        if df is None or getattr(df, 'empty', True):
            df = self.source_model.getDataFrame() if self.source_model else getattr(self.view_model, 'df', None)
        fac = record.get('工厂', '')
        if df is not None and fac and '工厂' in getattr(df, 'columns', []):
            df = df[df['工厂'].astype(str) == fac]
        from gui_pyside6.dialogs.full_order_dialog import FullOrderDialog
        FullOrderDialog(order_key, record.get('物料编码', ''), df,
                        target_name=record.get('物料名称', ''), parent=parent or self).exec()
        return True

    def _show_audit_changes_dialog(self):
        # 防重入：延迟触发期间若弹窗已开，跳过（避免堆叠多个模态框导致崩溃）
        if getattr(self, '_audit_changes_dialog_open', False):
            return
        # 顶部工具栏：显示已审核记录变更明细（alert 与手动点击均复用）。
        # 单一数据源：从主表 df 的 _post_audit_changed==1（且未读）行重算，
        # 与未读概览弹窗/标记统计共用同一真相，不再依赖易失的 last_audit_changes 列表。
        _adf = self.source_model.getDataFrame() if self.source_model else getattr(self.view_model, 'df', None)
        changes = self.data_service.get_audit_changes(_adf) if (_adf is not None and not getattr(_adf, 'empty', True)) else []
        if not changes:
            QMessageBox.information(self, "变动提醒", "暂无已审核记录变动。")
            return
        count = len(changes)
        MAX_DISPLAY = 3000
        display_len = min(count, MAX_DISPLAY)
        # 自定义对话框：表格展示变更明细 + 筛选/搜索/排序/复制/双击定位 + 手动导出
        # v43.152：原代码 self._audit_changes_dialog_open = False 只在 dlg.exec()
        # 正常返回后执行，没有 try/finally 保护。建 UI 或 exec 中途抛一次异常，
        # 该标志就永久卡在 True，此后所有点击都在开头的防重入判断处静默 return，
        # 表现为「变动提醒点不动」且零线索。此处用 try/finally 保证必重置。
        self._audit_changes_dialog_open = True
        try:
            dlg = QDialog(self)
            dlg.setWindowTitle(f"变动提醒（{count} 条）")
            dlg.resize(1100, 600)
            # 允许最大化/最小化（Windows 上最大化按钮需与最小化成对才稳定显示）
            dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowMinMaxButtonsHint)
            layout = QVBoxLayout(dlg)

            # 工具栏：字段筛选 + 关键字搜索
            tool_bar = QHBoxLayout()
            tool_bar.addWidget(QLabel("字段:"))
            field_combo = QComboBox()
            field_combo.addItems(["全部字段", "实际数量", "备注原因", "产量", "净偏差数量"])
            tool_bar.addWidget(field_combo)
            tool_bar.addSpacing(12)
            tool_bar.addWidget(QLabel("搜索:"))
            search_edit = QLineEdit()
            search_edit.setPlaceholderText("日期 / 车间 / 流程订单 / 物料编码 / 物料名称")
            tool_bar.addWidget(search_edit, 1)
            layout.addLayout(tool_bar)

            extra = f"（仅显示前 {display_len} 条，共 {count} 条；导出按钮可导出全部）" if count > display_len else ""
            tip = QLabel(f"发现 {count} 条已审核记录的实际数量/备注原因/产量/净偏差数量发生变动，已强制设为'未读'。\n（表格可排序/筛选/搜索；双击或右键「定位到主表对应行」跳到主表该行，「显示完整订单」查看该流程订单下全部物料；旧值列显示\"(无旧值)\"表示该记录无基线快照或为首次录入，属数据缺失而非故障）{extra}")
            tip.setWordWrap(True)
            layout.addWidget(tip)

            table = QTableWidget(dlg)
            cols = ["日期", "车间", "流程订单", "物料编码", "物料名称", "变更字段", "旧值", "新值",
                    "净偏差数量(前)", "净偏差数量(后)", "状态"]
            table.setColumnCount(len(cols))
            table.setHorizontalHeaderLabels(cols)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.setSelectionMode(QAbstractItemView.ExtendedSelection)  # 支持 Ctrl/Shift 多选，点击行即高亮选中
            table.verticalHeader().setVisible(False)
            layout.addWidget(table)
            # v43.399：变动提醒表列宽启用真正的内容自适应（裴哥要求）。
            # 改造前 mode='off' + 8 列 Fixed + 2 列 Stretch，只是形式收编、从不重算，
            # 长物料名/长备注会被 Fixed 列截断；现在全列交给 AdaptiveTable：
            # content 模式按表头 + 限量采样（≤120 行）估宽，再把视口余量分给可见列，
            # 窗口变宽自动消留白、变窄保留横向滚动（不硬压）。
            # 置于 _populate 外（只执行一次），避免表格刷新时重复安装控制器。
            install_adaptive(table, mode='content', respect_fixed=False,
                             key='audit_change_detail')
            # v44.26：拖动表头即时落盘（列顺序持久化，下次开窗恢复；
            # 工具栏太挤不加「列顺序」按钮，靠拖表头 + 自动恢复即可）
            table.horizontalHeader().setSectionsMovable(True)   # v44.26：表头可拖动
            table.horizontalHeader().sectionMoved.connect(
                lambda _li, _o, _n: BoardLayoutManager.save_board_order(
                    "audit_change_detail",
                    BoardLayoutManager.current_column_order(table)))

            # 待处理变动列表（标记已读后从此移除并刷新表格）；行内 UserRole 存 remaining 索引，排序/部分标记后仍可正确映射
            remaining = list(changes)
            # v44.13：列头排序状态（Qt6 下 setSortingEnabled 内部连接不可靠，显式自管）
            _sort_state = {"col": -1, "order": Qt.AscendingOrder}

            def _populate(show_list, with_progress=False):
                table.setSortingEnabled(False)
                table.setRowCount(len(show_list))
                prog = None
                if with_progress and len(show_list) > 0:
                    prog = QProgressDialog("正在加载变更明细...", None, 0, len(show_list), self)
                    prog.setWindowTitle("加载变动提醒")
                    prog.setWindowModality(Qt.WindowModal)
                    prog.setMinimumDuration(300)
                    prog.setValue(0)
                for i, c in enumerate(show_list):
                    did = str(c.get('data_id', ''))
                    parts = did.split('|')
                    # 兼容 4 段（工厂|日期|流程订单|物料编码）和 3 段（日期|流程订单|物料编码）格式
                    if len(parts) == 4:
                        date, order, mat = parts[1], parts[2], parts[3]
                    elif len(parts) >= 3:
                        date, order, mat = parts[0], parts[1], parts[2]
                    else:
                        date, order, mat = '', '', ''
                    wk = c.get('workshop', '') or ''
                    old_v = c.get('old_value', '')
                    new_v = c.get('new_value', '')
                    # v44.17：旧值缺失（该记录无基线快照 / 首次录入）显示占位符，
                    # 与"程序没取到值"的故障区分开；新值缺失保持空。
                    old_disp = '(无旧值)' if old_v is None else str(old_v)
                    it0 = QTableWidgetItem(date)
                    it0.setData(Qt.UserRole, i)  # 存 remaining 索引
                    table.setItem(i, 0, it0)
                    table.setItem(i, 1, QTableWidgetItem(str(wk)))
                    table.setItem(i, 2, QTableWidgetItem(order))
                    table.setItem(i, 3, QTableWidgetItem(mat))
                    table.setItem(i, 4, QTableWidgetItem(str(c.get('material_name', '') or '')))
                    table.setItem(i, 5, QTableWidgetItem(str(c.get('field', ''))))
                    # v44.14：4 个数值列用 _NumericSortItem，排序按数值而非字符串字典序
                    table.setItem(i, 6, _NumericSortItem(old_disp))
                    table.setItem(i, 7, _NumericSortItem('' if new_v is None else str(new_v)))
                    # v43.380：净偏差数量 修改前(基线)/修改后(当前)，无论哪个字段变动都附上
                    net_old = c.get('net_old', None)
                    net_new = c.get('net_new', None)
                    table.setItem(i, 8, _NumericSortItem('' if net_old is None else str(net_old)))
                    table.setItem(i, 9, _NumericSortItem('' if net_new is None else str(net_new)))
                    # v44.30：区分「新变动」与「已提醒未处理」——后者此前已提醒过、
                    # 尚未重新标已读（基线未更新），不再重复计入提醒计数
                    table.setItem(i, 10, QTableWidgetItem('新变动' if c.get('is_new', True) else '已提醒未处理'))
                    if prog and (i + 1) % 200 == 0:
                        prog.setValue(i + 1)
                        QApplication.processEvents()
                if prog:
                    prog.setValue(len(show_list))
                # v43.399：列宽改由 AdaptiveTable 统一自适应（不再手动 Fixed/Stretch，
                # 那会覆盖自适应结果）。表头设为 Interactive 让 setColumnWidth 生效；
                # 自适应在 populate 收尾用 schedule_initial() 延迟一拍触发，避免阻塞首帧。
                header = table.horizontalHeader()
                header.setSectionResizeMode(QHeaderView.Interactive)
                header.setStretchLastSection(False)
                name_col = 4
                name_max_w = 200
                # 仅在小数据量时做逐行字号缩放（大数据量跳过，避免逐行 QFontMetrics 卡顿）
                n = len(show_list)
                if n <= 2000:
                    base_font = table.font()
                    fm = QFontMetrics(base_font)
                    pad = 12
                    avail = name_max_w - pad
                    max_text_w = 0
                    for r in range(n):
                        it = table.item(r, name_col)
                        if it:
                            max_text_w = max(max_text_w, fm.horizontalAdvance(it.text()))
                    if max_text_w > avail:
                        ps = base_font.pointSizeF() or 9.0
                        new_size = max(7.0, ps * avail / max_text_w)
                        shrink_font = QFont(base_font)
                        shrink_font.setPointSizeF(new_size)
                        for r in range(n):
                            it = table.item(r, name_col)
                            if it:
                                it.setFont(shrink_font)
                table.setSortingEnabled(True)
                # v44.13：重填表后恢复已有排序（标记已读刷新 / 筛选后不丢排序）
                if _sort_state["col"] >= 0:
                    table.sortItems(_sort_state["col"], _sort_state["order"])
                    table.horizontalHeader().setSortIndicator(
                        _sort_state["col"], _sort_state["order"])
                # v43.399：数据刷新后触发列宽自适应（延迟一拍，避免逐行测宽卡首帧）
                _adaptive = getattr(table, '_adaptive_table', None)
                if _adaptive is not None:
                    _adaptive.schedule_initial()

            # v44.13：显式连接列头点击排序——本项目 PySide6/Qt6 下
            # setSortingEnabled(True) 的内部 sectionClicked→自动排序 连接不可靠，
            # 项目里其他表格（未读看板/替代料/偏差率预警等）均靠显式连接绕过，
            # 唯独本弹窗先前只调开关，点列头无反应。sortItems 整行移动，UserRole
            # 存的 remaining 索引跟随 item，双击定位/标记已读不错位。
            def _on_sort_click(col):
                if col < 0 or col >= table.columnCount():
                    return
                if col == _sort_state["col"]:
                    _sort_state["order"] = (Qt.DescendingOrder
                                            if _sort_state["order"] == Qt.AscendingOrder
                                            else Qt.AscendingOrder)
                else:
                    _sort_state["col"] = col
                    _sort_state["order"] = Qt.AscendingOrder
                table.sortItems(col, _sort_state["order"])
                table.horizontalHeader().setSortIndicator(col, _sort_state["order"])

            table.horizontalHeader().sectionClicked.connect(_on_sort_click)

            _populate(remaining[:MAX_DISPLAY], with_progress=True)
            # v44.26：恢复上次保存的列顺序（幂等；QTableWidget 行重建不挪列，
            # 首次填充后恢复一次即可，restore 内部已 blockSignals 不反向写盘）
            try:
                _saved_order = BoardLayoutManager.load_board_order("audit_change_detail")
                if _saved_order:
                    BoardLayoutManager.restore_column_order(table, _saved_order)
            except Exception:
                traceback.print_exc()

            # 右键：复制单元格 / 复制整行
            _ctx_index = [None]  # 记录右键所在的单元格，避免整行选中导致取错列

            def _copy_cell():
                idx = _ctx_index[0]
                if idx is None or not idx.isValid():
                    idxs = table.selectedIndexes()
                    idx = idxs[0] if idxs else None
                if idx is not None and idx.isValid():
                    QApplication.clipboard().setText(str(idx.data() or ''))
                    toast("已复制单元格", parent=dlg)

            def _copy_row():
                r = table.currentRow()
                if r < 0:
                    return
                vals = []
                for cc in range(table.columnCount()):
                    it = table.item(r, cc)
                    vals.append(it.text() if it else '')
                QApplication.clipboard().setText('\t'.join(vals))
                toast("已复制整行", parent=dlg)

            def _current_change(idx=None):
                """某一行对应的变动记录。idx 给了就用它（右键点的那一格），否则取当前行
                （点击 / 方向键移到的行）；当前行被搜索隐藏时退到首个可见行。"""
                r = idx.row() if (idx is not None and idx.isValid()) else table.currentRow()
                if r < 0 or table.isRowHidden(r):
                    r = next((i for i in range(table.rowCount()) if not table.isRowHidden(i)), -1)
                if r < 0:
                    return None
                ud = table.item(r, 0).data(Qt.UserRole)
                return remaining[ud] if isinstance(ud, int) and 0 <= ud < len(remaining) else None

            def _show_full_order(idx=None):
                c = _current_change(idx)
                if c is not None:
                    self._show_full_order_for_audit_change(c, parent=dlg)

            def _on_context(pos):
                _ctx_index[0] = table.indexAt(pos)
                menu = QMenu()
                a_full = menu.addAction("显示完整订单")
                a_jump = menu.addAction("定位到主表对应行")
                menu.addSeparator()
                a_cell = menu.addAction("复制单元格")
                a_row = menu.addAction("复制整行")
                menu.addSeparator()
                a_mark_read = menu.addAction("标记为已读（选中行）")
                act = menu.exec_(table.viewport().mapToGlobal(pos))
                if act == a_full:
                    _show_full_order(table.indexAt(pos))
                elif act == a_jump:
                    c = _current_change(table.indexAt(pos))
                    if c is not None and self._jump_audit_change_to_main(c, parent=dlg):
                        dlg.accept()
                elif act == a_cell:
                    _copy_cell()
                elif act == a_row:
                    _copy_row()
                elif act == a_mark_read:
                    _mark_selected_read()

            table.setContextMenuPolicy(Qt.CustomContextMenu)
            table.customContextMenuRequested.connect(_on_context)

            # 过滤（字段筛选 + 关键字搜索）
            def _apply_filter():
                kw = search_edit.text().strip().lower()
                fsel = field_combo.currentText()
                for r in range(table.rowCount()):
                    show = True
                    if fsel != "全部字段" and table.item(r, 5).text() != fsel:
                        show = False
                    if show and kw:
                        hay = ' '.join(table.item(r, cc).text().lower() for cc in (0, 1, 2, 3, 4))
                        if kw not in hay:
                            show = False
                    table.setRowHidden(r, not show)

            search_edit.textChanged.connect(_apply_filter)
            field_combo.currentTextChanged.connect(_apply_filter)

            # 双击 → 主表：定位该行并联动钻取到该订单（v44.36）。记录取 UserRole 存的
            # remaining 索引（排序 / 部分标记已读后仍对得上），里面的 data_id 是完整的四段式。
            def _on_double(idx):
                r = idx.row()
                if r < 0:
                    return
                ud = table.item(r, 0).data(Qt.UserRole)
                if not (isinstance(ud, int) and 0 <= ud < len(remaining)):
                    return
                if self._jump_audit_change_to_main(remaining[ud], parent=dlg):
                    dlg.accept()

            table.doubleClicked.connect(_on_double)

            btn_box = QDialogButtonBox(dlg)
            full_order_btn = QPushButton("显示完整订单")
            export_btn = QPushButton("导出Excel并打开")
            mark_sel_btn = QPushButton("选中标记为已读")
            mark_read_btn = QPushButton("全部标记为已读（不再提醒）")
            ok_btn = QPushButton("确定")
            btn_box.addButton(full_order_btn, QDialogButtonBox.ActionRole)
            btn_box.addButton(export_btn, QDialogButtonBox.ActionRole)
            btn_box.addButton(mark_sel_btn, QDialogButtonBox.ActionRole)
            btn_box.addButton(mark_read_btn, QDialogButtonBox.ActionRole)
            btn_box.addButton(ok_btn, QDialogButtonBox.AcceptRole)
            layout.addWidget(btn_box)

            def _export():
                try:
                    tmp_dir = os.path.join(os.path.expanduser("~"), "AppData", "Local", "Temp", "zpp011_audit_changes")
                    os.makedirs(tmp_dir, exist_ok=True)
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    path = os.path.join(tmp_dir, f"audit_changes_{ts}.xlsx")
                    rows = []
                    for c in changes:
                        did = str(c.get('data_id', ''))
                        parts = did.split('|')
                        # v44.06：与弹窗表格 _populate 同一套拆段逻辑——
                        # 4 段（工厂|日期|流程订单|物料编码）取后 3 段，
                        # 3 段（日期|流程订单|物料编码）取前 3 段。
                        # 旧代码无脑取前 3 段，4 段式下「日期」列是工厂名、
                        # 「物料编码」列是流程订单号，真正的物料编码丢失。
                        if len(parts) == 4:
                            date, order, mat = parts[1], parts[2], parts[3]
                        elif len(parts) >= 3:
                            date, order, mat = parts[0], parts[1], parts[2]
                        else:
                            date, order, mat = '', '', ''
                        rows.append({
                            '日期': date,
                            '车间': c.get('workshop', '') or '',
                            '流程订单': order,
                            '物料编码': mat,
                            '物料名称': c.get('material_name', '') or '',
                            '变更字段': c.get('field', ''),
                            # v44.17：旧值缺失写"(无旧值)"占位（无基线/首次录入），与弹窗占位符口径一致
                            '旧值': '(无旧值)' if c.get('old_value') is None else c.get('old_value'),
                            '新值': '' if c.get('new_value') is None else c.get('new_value'),
                            '净偏差数量(前)': '' if c.get('net_old') is None else c.get('net_old'),
                            '净偏差数量(后)': '' if c.get('net_new') is None else c.get('net_new'),
                        })
                    to_excel_autofit(pd.DataFrame(rows), path)
                    # v43.257：内联平台分发收敛到 _open_file（第五份重复实现）
                    _open_file(path)
                    toast(f"已导出并打开：{path}", parent=dlg)
                except Exception as e:
                    QMessageBox.warning(dlg, "导出失败", f"导出失败：{e}")

            def _get_df_for_mark():
                """构造用于标记已读的主表快照 df（优先 source_model，其次 view_model.df，最后最小 data_id df）。"""
                df = None
                if self.source_model:
                    df = self.source_model.getDataFrame()
                if df is None or (hasattr(df, 'empty') and df.empty):
                    df = getattr(self.view_model, 'df', None)
                    if df is not None and not (hasattr(df, 'empty') and df.empty):
                        self.log("source_model 为空，使用 view_model.df 作为已读快照", "warning")
                if df is None or (hasattr(df, 'empty') and df.empty):
                    data_ids = list(dict.fromkeys([str(c.get('data_id', '')) for c in remaining if c.get('data_id')]))
                    if not data_ids:
                        return None
                    df = pd.DataFrame({'data_id': data_ids})
                    self.log("主表数据为空，以最小 data_id 列标记变动已读（不保存当前值快照）", "warning")
                return df

            def _sync_main_read_status(dids):
                """把一组 data_id 对应的主表行 _read 设为 1 并触发界面刷新。"""
                if not dids or not self.source_model:
                    return
                df = self.source_model.getDataFrame()
                if df is None or (hasattr(df, 'empty') and df.empty):
                    return
                if 'data_id' not in df.columns or '_read' not in df.columns:
                    return
                mask = df['data_id'].astype(str).isin(dids)
                if mask.any():
                    df.loc[mask, '_read'] = 1
                    df.loc[mask, '_read_source'] = 'manual'
                    # v44.31：同步 view_model.df（两份主表不分叉，理由同 mark_rows_read_by_ids）
                    self.view_model.df = df
                    self.source_model.setDataFrame(df)

            def _mark_selected_read():
                """把当前选中的行（点击高亮即选中，Ctrl/Shift 可多选）标记为已读，并从列表移除。"""
                sel = table.selectedIndexes()
                if not sel:
                    QMessageBox.information(dlg, "提示", "请先选中要标记的行（点击行即高亮选中，Ctrl/Shift 可多选）。")
                    return
                rows = sorted({idx.row() for idx in sel})
                idxs = []
                for r in rows:
                    ud = table.item(r, 0).data(Qt.UserRole)
                    if isinstance(ud, int) and 0 <= ud < len(remaining):
                        idxs.append(ud)
                if not idxs:
                    return
                idxs = sorted(set(idxs))
                sub_changes = [remaining[i] for i in idxs]
                df = _get_df_for_mark()
                if df is None:
                    QMessageBox.warning(dlg, "提示", "主表数据为空且无有效 data_id，无法标记已读。")
                    return
                n, marked_dids = self.data_service.mark_changes_as_read(sub_changes, df)
                if n > 0:
                    _sync_main_read_status(marked_dids)
                    self._on_manual_marked(n)  # 变动提醒弹窗手动标已读 → 累加到状态栏计数
                    # 从 remaining 移除已标记行（按 data_id+变更字段 去重，避免误删未选中的同名行）
                    marked_keys = {(str(c.get('data_id', '')), str(c.get('field', ''))) for c in sub_changes}
                    new_remaining = [c for c in remaining if (str(c.get('data_id', '')), str(c.get('field', ''))) not in marked_keys]
                    remaining[:] = new_remaining
                    dlg.setWindowTitle(f"变动提醒（{len(remaining)} 条）")
                    _populate(remaining[:MAX_DISPLAY])
                    _apply_filter()
                    toast(f"已把 {n} 条标记为已读（剩余 {len(remaining)} 条）", parent=dlg)
                    if not remaining:
                        toast("已全部标记为已读", parent=dlg)
                        dlg.accept()
                else:
                    QMessageBox.warning(dlg, "标记失败", "未能标记所选行为已读，请检查数据。")

            def _mark_all_read():
                try:
                    df = _get_df_for_mark()
                    if df is None:
                        QMessageBox.warning(dlg, "提示", "主表数据为空且无有效 data_id，无法标记已读。")
                        return
                    marked_dids = {str(c.get('data_id', '')) for c in remaining if c.get('data_id')}
                    n, _ = self.data_service.mark_changes_as_read(remaining, df)
                    if n > 0:
                        _sync_main_read_status(marked_dids)
                        self._on_manual_marked(n)  # 「全部标记为已读」→ 累加到状态栏计数
                        toast(f"已把 {n} 条记录标记为已读，下次不再提醒", parent=dlg)
                    remaining[:] = []
                    dlg.setWindowTitle("变动提醒（0 条）")
                    _populate([])
                    dlg.accept()
                except Exception as e:
                    QMessageBox.warning(dlg, "标记失败", f"标记已读失败：{e}")

            # clicked 会带一个 checked 布尔进来，不能让它被当成右键那个 idx
            full_order_btn.clicked.connect(lambda _checked=False: _show_full_order())
            export_btn.clicked.connect(_export)
            mark_sel_btn.clicked.connect(_mark_selected_read)
            mark_read_btn.clicked.connect(_mark_all_read)
            ok_btn.clicked.connect(dlg.accept)
            dlg.exec()
        finally:
            self._audit_changes_dialog_open = False


    def _select_source_row(self, src_row):
        """选中主表某一行（源行位置 → 代理行映射），供各定位方法复用。"""
        return self.interaction_controller._select_source_row(src_row)

    def _locate_row_by_index(self, row_index):
        """按 DataFrame index 标签定位主表行（兼容旧调用方）"""
        return self.interaction_controller._locate_row_by_index(row_index)

    def _locate_row_by_excel_no(self, excel_row):
        """按「原表行号」列的取值定位主表行。

        与 _locate_row_by_index 的区别：后者按 DataFrame 索引标签匹配，而主表索引是
        RangeIndex，拿 Excel 行号去匹配会失配或错位（行号 5 → 第 6 行）；这里按列值
        精确匹配，是看板双击定位最可靠的一条路径。
        """
        return self.interaction_controller._locate_row_by_excel_no(excel_row)

    def _locate_row_in_main_table(self, data_id, silent=False):
        """变动提醒弹窗双击某行时，定位并选中主表对应行（经 proxy_model 映射）"""
        return self.interaction_controller._locate_row_in_main_table(data_id, silent)

    def _start_analysis(self):
        if not self.current_input_file:
            QMessageBox.warning(self, "提示", "请先选择输入文件")
            return
        if self._heavy_busy:
            QMessageBox.information(self, "提示", "分析/报告生成进行中，请稍候")
            return
        if self.analysis_controller.worker and self.analysis_controller.worker.isRunning():
            QMessageBox.information(self, "提示", "分析任务已在后台运行")
            return
        # 统一路径格式（正/反斜杠），避免与监控指纹对不上导致重复触发
        # 发起分析前记录当前筛选为「上次使用」预设（面板在分析完成后会重置）
        self._capture_last_used_filter()
        self.current_input_file = os.path.normpath(self.current_input_file)
        # v43.388：开始分析即登记文件指纹（含监控自动加载路径，重复登记无害），
        # 监控扫描对同一版本直接跳过，修复「已加载仍循环检测占用」的刷屏问题
        self.file_monitor_controller.mark_file_loaded(self.current_input_file)

        dev_threshold = getattr(self.filter_panel, 'dev_threshold_spin', None)
        dev_threshold_val = dev_threshold.value() if dev_threshold is not None else 0.0

        # 动态阈值（公司规定）：默认 10.0%，可被 filter_panel.dyn_thresh_spin 改
        dyn_threshold = getattr(self.filter_panel, 'dyn_thresh_spin', None)
        dyn_thresh_val = dyn_threshold.value() if dyn_threshold is not None else 10.0

        # 读取"分析参数"组里的分析日期范围（留空=全部）。修复：此前写死为空导致日期控制失效。
        def _qdate_or_empty(edit):
            try:
                if edit.date() == edit.minimumDate():
                    return ""
            except Exception:
                return ""
            return edit.date().toString("yyyy-MM-dd")

        fp = self.filter_panel
        if hasattr(fp, 'analysis_start_date_edit'):
            start_date = _qdate_or_empty(fp.analysis_start_date_edit)
            end_date = _qdate_or_empty(fp.analysis_end_date_edit)
        else:
            start_date, end_date = "", ""

        # v43.180：源文件被外部改过 → 先丢弃陈旧缓存，再**后台重新读取**，
        #   等读完再续跑分析（不能直接把缓存传 None 让analyzer 前台读文件，那会
        #   卡住主线程 20~30秒，表现为「点了分析没反应」）。
        if self._drop_stale_input_cache():
            if self._heavy_busy:
                QMessageBox.information(self, "提示", "分析/报告生成进行中，请稍候")
                return
            if hasattr(self, 'preview_label') and self.preview_label:
                self.preview_label.setText("源文件已修改，正在重新读取…")
            self._pending_analysis_after_reread = True
            self._file_worker = _FileReadWorker(self.current_input_file)
            self._file_worker.loaded.connect(self._on_reread_then_analyze)
            self._file_worker.failed.connect(self._on_file_failed)
            self._file_worker.start()
            return

        self.analysis_controller.start_analysis(
            self.current_input_file,
            self.alt_controller.get_pairs(),
            start_date,
            end_date,
            "",
            dev_threshold_val,
            self.data_service,
            self.analysis_controller.get_last_processed_df(),
            getattr(self, '_cached_input_df', None),  # 复用选文件时缓存的 DataFrame，跳过重复文件 IO
            dyn_thresh=dyn_thresh_val,
        )

    def _on_reread_then_analyze(self, df, file_path):
        """v43.180：源文件重读完成后，自动续跑刚才挂起的那次分析。"""
        self._on_file_loaded(df, file_path)          # 复用原有装载逻辑（会刷新缓存与预览）
        if getattr(self, '_pending_analysis_after_reread', False):
            self._pending_analysis_after_reread = False
            QTimer.singleShot(0, self._start_analysis)  # 等事件循环转一圈再跑，避开信号回调栈

    def _on_analysis_ui_start(self):
        self._heavy_busy = True
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.start_btn.setEnabled(False)
        self._countdown_seconds = 0
        self._analysis_start_ts = time.perf_counter()
        self._current_step = "准备中"
        self.main_table.reset_step_icons()
        self.main_table.set_progress_visible(True)  # 分析开始自动展开进度面板
        self.timer_lbl.setText("00:00")
        # 状态栏「分析时间」先显示进行中 + 触发方式（自动=监控触发 / 手动=点按钮）
        try:
            _mode = "自动" if getattr(self, "_monitor_auto_loading", False) else "手动"
            self._analysis_time_label.setText(f"分析中…（{_mode}）")
        except RuntimeError as _e:
            _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）

        if self._countdown_timer is None:
            self._countdown_timer = QTimer(self)
            self._countdown_timer.timeout.connect(self._update_countdown)
        self._countdown_timer.start(1000)

    def _on_analysis_progress_ui(self, percent, step_name):
        # 进度必须单调不减：低值通知（过滤/搜索类 percent=0）或任何乱序发射都
        # 不允许把进度条与 12 格步骤图标打回去（源端已做区间映射，这里是兜底防线）。
        current = self.progress_bar.value()
        if percent < current:
            # 通知类发射：只更新标签提示，进度条与图标停在当前位置
            self._current_step = step_name
            self.progress_label.setText(f"{step_name}  （进度 {current}%）")
            return
        self.progress_bar.setValue(percent)
        self._current_step = step_name
        self.main_table.update_step_icons(percent, step_name)
        elapsed = int(time.perf_counter() - getattr(self, "_analysis_start_ts", 0))
        m, s = divmod(elapsed, 60)
        self.timer_lbl.setText(f"{m:02d}:{s:02d}")
        self.progress_label.setText(f"{step_name}  {percent}%")

    def _on_analysis_finished_ui(self, df):
        import tempfile  # 下方生成完整报告缓存目录时使用
        # 抢在 _monitor_auto_loading 被重置前判定触发方式（自动=监控触发 / 手动=点按钮）
        _analysis_mode = "自动" if getattr(self, "_monitor_auto_loading", False) else "手动"
        # v44.39：主分析耗时先在这里定格（后面还有完整报告缓存，那段单独记）
        _elapsed = max(0.0, time.perf_counter() - getattr(self, "_analysis_start_ts", 0.0))
        self._last_analysis_elapsed = _elapsed
        self._cache_phase_start_ts = None
        self._last_run_id = self._record_analysis_run(_analysis_mode, df, _elapsed)
        self._monitor_auto_loading = False
        self._monitor_current_key = None
        # 计时器不停：完整报告缓存（Sheet6~10 + Excel，可能数分钟）还在后台跑，
        # 在这里停掉就是曾经的「后面的时间卡住」；改由 _finish_cache_phase 收口
        # 状态栏「分析时间」：标触发方式 + 完成时刻（Finish 时刻）+ 本次耗时
        self._update_analysis_time_label(_analysis_mode, _elapsed)
        # 落盘最近一次导入/分析（触发方式 + 时刻 + 数据源 + 行数），供网页版只读展示
        self._persist_last_import(_analysis_mode, df)
        self.progress_bar.setValue(100)
        self.main_table.complete_step_icons()
        # 分析完成 6 秒后自动收起进度面板（表格空间还给数据）；工具栏「进度」按钮可随时展开
        self.progress_bar.setVisible(False)
        self.start_btn.setEnabled(True)
        elapsed = self._format_elapsed()
        self.progress_label.setText(f"完成 ({elapsed})")
        toast(f"分析完成，共 {len(df)} 条记录 ({elapsed})", "success", parent=self)
        self.statusBar().showMessage("分析完成，正在加载结果...")
        QApplication.processEvents()

        # 修复「分析完成主表空白」：上一轮残留的筛选条件（proxy._filters/_custom_filters）
        # 会把新分析的整表过滤成 0 行（右下角显示 0/0）。每次分析完成时统一清空：
        # 1) proxy 两个筛选字典；2) 侧边栏面板 UI 同步复位（blockSignals 防止重复触发）。
        try:
            if self.proxy_model is not None:
                self.proxy_model.clearFilters()
            # 同步清掉列头筛选漏斗标（取值过滤已在 clearFilters 内清空，这里清列号集合并重绘）
            if self._filtered_col_set:
                self._filtered_col_set.clear()
                if hasattr(self, "_sort_header"):
                    # Qt6 QHeaderView 自绘画在表头本体上，必须 header.update() 才能重画
                    # （viewport().update() 只刷内部 viewport，漏斗/角标不会重画）
                    self._sort_header.update()
            self._update_col_filter_hint()
            if hasattr(self, 'filter_panel') and self.filter_panel is not None:
                self.filter_panel.blockSignals(True)
                try:
                    self.filter_panel.reset_filters()
                finally:
                    self.filter_panel.blockSignals(False)
        except Exception as _e:
            print(f"[WARN] 分析完成后清筛选失败(不影响主流程): {_e}", flush=True)
        self._on_factory_changed(self._startup_factory())
        QApplication.processEvents()

        try:
            processed_df = self.view_model.df
            if processed_df is None or processed_df.empty:
                # 首次分析：后台未预处理过（带 _read 列）则复用，否则主线程预处理
                if '_read' in df.columns:
                    processed_df = df
                else:
                    processed_df = self.data_service.preprocess_audit_data(df)
            else:
                # 重新分析：用本次新分析的 df 刷新主表，避免显示陈旧数据
                processed_df = df if '_read' in df.columns else self.data_service.preprocess_audit_data(df)
            # v43.406（审核整改 P0-3）：预处理降级必须显式告知，不得当成功继续。
            # data_service 失败时仍返回 df（避免白屏），但会把原因写进 last_preprocess_error。
            _p_err = getattr(self.data_service, 'last_preprocess_error', None)
            if _p_err:
                try:
                    self.log(f"⚠ 数据预处理降级（数据可能不完整）：{_p_err}", "error")
                    toast("数据预处理未完整完成，部分已读/审核状态可能丢失（详见日志）",
                          level="warning", parent=self)
                except Exception as _e:
                    _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
            # 新增：分析完成后按「自动已读规则中心」配置自动标已读，并逐规则报告命中数
            self._auto_read_by_rules(processed_df)
            # 新增：隔离区已读对账（仅管理隔离区记录的已读/未读，与规则中心互斥）
            self._reconcile_quarantine_read_status(processed_df)
            self.source_model.setDataFrame(processed_df)
            QApplication.processEvents()
            self._schedule_unread_summary()
            self.view_model.df = processed_df
            # v44.33：此刻铺在主表上的是整份 processed_df（已含自动已读/隔离对账），
            # 不是某个厂的切片。下方收尾的 _on_factory_changed 会以它为准重新切分
            # 按工厂缓存——旧实现直接用 _on_finished 里自动已读**之前**切的快照，
            # 上次看的是单厂时，规则刚打的已读标记一进主表就没了。
            self._view_factory = None
            # v43.281：已读计数改为「从主表实时统计」后，分析完成必须刷一次——
            # 旧实现只在本次新标记>0 时才刷，从数据库恢复的历史已读永远不上标签。
            # 必须在 view_model.df 赋值之后（统计读的就是它）。
            self._update_read_counter()
            # KPI「未读」卡片必须与主表同源：自动已读刚把一批 _read 翻成 1，未读数会掉，
            # 若 KPI 沿用分析前那次 refresh 的旧数（如 1785），就会和「主表只看未读=空」自相矛盾。
            # 这里用自动已读之后的 processed_df 再刷一次，保证 KPI/底部未读/主表口径一致。
            try:
                self.stats_cards.refresh(processed_df)
            except Exception as _e:
                _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
            # 主表空态提示（未读被清光时解释原因）：显式刷一次，不靠 layoutChanged 时序
            self._update_main_empty_hint()
            self._analysis_params = self.analysis_controller.get_analysis_params()

            # v43.349 第五期A：刷新标题栏数据上下文（设计稿 Tier 1「本次分析」+「数据源」胶囊）
            try:
                from datetime import datetime as _dt
                _src = os.path.basename(getattr(self, "current_input_file", "") or "")
                self.title_bar.set_data_context(
                    _src or "未知文件", _dt.now().strftime("%Y-%m-%d %H:%M"))
            except Exception as _e:
                _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

            # 注意：完整报告缓存由后台线程(_FullCacheWorker)生成，主线程绝不等待，
            # 否则分析完成后标题栏会显示「未响应」。导出完整报告时优先复制该缓存。

            cache_dir = os.path.join(tempfile.gettempdir(), "zpp011_analysis")
            os.makedirs(cache_dir, exist_ok=True)
            cache_path = os.path.join(cache_dir, f"full_analysis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
            self._full_analysis_cache_path = cache_path

            # 后台生成完整报告缓存：独立线程，主线程不等待（避免"未响应"）。
            # 用全局 _heavy_busy 标志防止与其他重型操作（再次分析/导出）并发抢占 GIL。
            params = self.analysis_controller.get_analysis_params()
            # v44.39：完整报告缓存这一段单独计时（主分析耗时已经定格）
            self._cache_phase_start_ts = time.perf_counter()
            if self._cache_worker is not None and self._cache_worker.isRunning():
                # 已有缓存在生成，复用其路径即可，不叠加第二个 do_analysis_v2
                self._cache_worker.finished.connect(self._finish_cache_phase)
                self.progress_label.setText("主分析完成 · 完整报告缓存生成中…")
            else:
                self._cache_worker = _FullCacheWorker(
                    params['input_file'], params['alt_pairs'],
                    params.get('start_date', ''), params.get('end_date', ''),
                    params.get('material_search', ''), cache_path,
                    dyn_thresh=params.get('dyn_thresh'),
                )
                _cw = self._cache_worker
                self._heavy_busy = True  # 缓存生成期间仍视为"重型操作进行中"
                def _on_cache_done():
                    # 仅在 finished 信号槽里清引用与标志，绝不调用 wait() 阻塞主线程
                    self._heavy_busy = False
                    if self._cache_worker is _cw:
                        self._cache_worker = None
                    self._finish_cache_phase()  # 计时器收口 + 6s 后自动收起进度面板
                self._cache_worker.finished.connect(_on_cache_done)
                self._cache_worker.progress.connect(self._on_cache_progress_ui)
                self._cache_worker.start()
                self.progress_label.setText("主分析完成 · 完整报告缓存生成中…")

            self._set_column_widths()
            QApplication.processEvents()
            self.statusBar().showMessage(f"分析完成，共加载 {len(processed_df)} 行 × {len(processed_df.columns)} 列")
            # 更新左侧"数据预览"（文字统计，使用与表格一致的预处理后 df）
            if hasattr(self, 'preview_label') and self.preview_label:
                self.preview_label.setText(self._format_preview_stats(processed_df))
            if self.left_panel_component:
                self.left_panel_component.open_data_preview()
            self.main_table.summary_container.setVisible(True)
            self._update_summary()
            QApplication.processEvents()
            self.main_table.summary_container.raise_()
            self.main_table.summary_container.repaint()
            QApplication.processEvents()
        except Exception as e:
            import traceback as _tb
            _tb.print_exc()
            self._stop_countdown()  # 兜底：加载失败也停表，避免计时器空转
            self._heavy_busy = False
            QMessageBox.critical(self, "错误", f"加载结果失败: {e}")

        if not self.alert_monitor.isRunning():
            self.alert_monitor.start()

        # 分析完成后：已豁免记录若发生「审核后变动」，先作废豁免（v43.358）——
        # 排在自动隔离之前，作废掉的行才会在这次就按现行规则重新判定。
        self._revoke_exemptions_on_post_audit_change()

        # 分析完成后自动把「疑难包材箱」记录移入隔离区（静默：仅当有新增时 toast）
        self._auto_move_to_quarantine(manual=False)

        # 分析完成后静默扫描「隔离区失效」：仅当有新增失效记录时弹窗/亮角标
        self._scan_expired_quarantine_after_analysis()

        # v44.59：分析完成后后台自动回填跨月归档（文件没变走增量，秒回；
        # 只有源文件就在数据目录下才跑 —— 回填本来就只扫那个目录）
        try:
            from gui_pyside6.utils.monthly_auto_backfill import kick_auto_backfill
            kick_auto_backfill(self, getattr(self, "current_input_file", None))
        except Exception as _e:
            _log_swallow(_e, level="debug")  # P2（后台回填失败不影响主流程）

    # ------------------------------------------------------------------ #
    # 顶部面板（概览 / 进度）显隐控制
    # ------------------------------------------------------------------ #
    def _toggle_stats_from_toolbar(self):
        self.ui_settings_controller.toggle_stats_from_toolbar(not self.stats_cards._user_hidden)

    def _toggle_progress_from_toolbar(self):
        self.ui_settings_controller.toggle_progress_from_toolbar(not self.main_table._progress_hidden)

    def _auto_collapse_progress_after_analysis(self):
        self.ui_settings_controller.auto_collapse_progress_after_analysis()

    def _on_cache_progress_ui(self, percent, step_name):
        """完整报告缓存阶段进度（worker 线程发射，跨线程排队到主线程）。

        只更新标签：进度条已停在 100%（主分析完成值），图标已全部点亮，
        计时器由 _countdown_timer 继续走（不再卡住）。
        """
        try:
            self.progress_label.setText(f"完整报告缓存：{step_name}（{percent}%）")
        except RuntimeError as _e:
            _log_swallow(_e, level="warning")  # 窗口已销毁（worker 可能比窗口活得久）

    def _finish_cache_phase(self):
        """完整报告缓存结束（新生成或复用已有缓存）：计时器收口，6s 后自动收起进度面板。"""
        _w = getattr(self.analysis_controller, "worker", None)
        if _w is not None and _w.isRunning():
            return  # 新一轮分析进行中：它的计时器不能动
        self._stop_countdown()
        self._record_cache_elapsed()          # v44.39：把这一段耗时补到本次分析记录上
        QTimer.singleShot(6000, self._auto_collapse_progress_after_analysis)
        try:
            self.statusBar().showMessage("完整报告缓存已生成（Sheet6~10 + Excel）", 4000)
        except RuntimeError as _e:
            _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）

    def _on_stats_visibility_changed(self, visible: bool):
        self.ui_settings_controller.on_stats_visibility_changed(visible)

    def _on_progress_visibility_changed(self, visible: bool):
        self.ui_settings_controller.on_progress_visibility_changed(visible)

    def _update_top_panel_visibility(self):
        self.ui_settings_controller.update_top_panel_visibility()

    def _auto_read_by_rules(self, df):
        """薄壳：自动已读规则中心（ARC-003 第七刀切出到 QuarantineManagerController）。"""
        return self.quarantine_manager_controller._auto_read_by_rules(df)

    def _reconcile_quarantine_read_status(self, df):
        """薄壳：隔离区已读对账（ARC-003 第七刀切出到 QuarantineManagerController）。"""
        return self.quarantine_manager_controller._reconcile_quarantine_read_status(df)

    def _update_read_counter(self):
        self.ui_settings_controller.update_read_counter()
        # v43.337：标记已读后立即刷新底部状态条未读数（避免延迟到下次数据变化才更新）
        try:
            df = self.view_model.df
            if df is not None and not getattr(df, "empty", True) and "_read" in df.columns:
                self.bottom_bar.set_unread(int((df["_read"] == 0).sum()))
            # 左栏「审核队列 / 隔离区」徽标与状态条同一时刻口径一致
            self.left_panel_component.refresh_counts(df)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

    def _update_analysis_time_label(self, mode, elapsed=None):
        self.ui_settings_controller.update_analysis_time_label(mode, elapsed)

    def _record_analysis_run(self, mode, df, elapsed):
        """记一笔本次分析耗时（v44.39），返回记录 id 供缓存阶段回填。

        只读附属信息：落盘失败、文件被占用都不许影响分析本身，一律吞掉。
        """
        try:
            from core import analysis_run_history as history
            src = getattr(self, "current_input_file", "") or ""
            rec = history.record_run(
                elapsed,
                rows=int(len(df)) if df is not None else 0,
                mode=mode,
                source=os.path.basename(src) if src else "",
                version=VERSION_HISTORY[0]["version"],
            )
            return rec.get("id")
        except Exception:
            return None

    def _show_analysis_time_dialog(self):
        """分析耗时趋势看板（v44.39）：每次分析快慢 + 与数据量的关系。"""
        from gui_pyside6.dialogs.analysis_time_dialog import AnalysisTimeDialog
        try:
            AnalysisTimeDialog(owner=self).exec()
        except Exception:
            import traceback
            traceback.print_exc()

    def _record_cache_elapsed(self):
        """完整报告缓存跑完：把这一段的耗时补到本次分析那条记录上（v44.39）。"""
        start = getattr(self, "_cache_phase_start_ts", None)
        run_id = getattr(self, "_last_run_id", None)
        self._cache_phase_start_ts = None
        if start is None or run_id is None:
            return
        try:
            from core import analysis_run_history as history
            history.set_cache_elapsed(run_id, max(0.0, time.perf_counter() - start))
        except Exception as _e:
            _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）

    def _persist_last_import(self, mode, df):
        """把最近一次导入/分析落盘（触发方式 + 时刻 + 数据源 + 行数），
        供网页版只读展示。纯新增，不影响审计表/分析器；失败静默吞掉。"""
        try:
            import json as _json, os as _os, time as _time
            _now = _time.time()
            _src = getattr(self, "current_input_file", "") or ""
            _rec = {
                "mode": mode,                                   # 自动 / 手动
                "at": _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_now)),
                "ts": int(_now),
                "source": _src,
                "source_name": _os.path.basename(_src) if _src else "",
                "rows": int(len(df)) if df is not None else 0,
            }
            _d = _os.path.join(_os.path.expanduser("~"), ".zpp011_audit")
            _os.makedirs(_d, exist_ok=True)
            with open(_os.path.join(_d, "last_import.json"), "w", encoding="utf-8") as _f:
                _json.dump(_rec, _f, ensure_ascii=False, indent=2)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

    def _on_manual_marked(self, n):
        """手动标记已读后累计计数并刷新标签（来自 audit_controller / 两个弹窗的回调）。"""
        if n:
            self._manual_read_count += int(n)
            self._update_read_counter()

    def _on_analysis_error_ui(self, error_msg):
        self._heavy_busy = False
        self._stop_countdown()
        self.progress_bar.setVisible(False)
        # 状态栏「分析时间」：标失败 + 触发方式 + 时刻
        try:
            _analysis_mode = "自动" if getattr(self, "_monitor_auto_loading", False) else "手动"
            self._analysis_time_label.setText(
                f"分析失败（{_analysis_mode}）{time.strftime('%m-%d %H:%M:%S')}"
            )
        except RuntimeError as _e:
            _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）
        # 若是监控文件夹自动加载失败，不弹模态错误框，避免"未响应"；改为 toast + 日志，并允许重试
        if getattr(self, "_monitor_auto_loading", False):
            self._monitor_auto_loading = False
            self.start_btn.setEnabled(True)
            self.progress_label.setText("监控加载失败")
            self.main_table.reset_step_icons()
            # 从已加载指纹中移除并落盘（v44.55），让监控下次扫描继续尝试；
            # 不落盘的话失败文件会被跨会话记忆当成「已处理」跳过
            if self._monitor_current_key:
                self.file_monitor_controller.forget_fingerprint(self._monitor_current_key)
                self._monitor_current_key = None
            _fn = os.path.basename(self.current_input_file or "新文件")
            if "被占用" in error_msg or "锁文件" in error_msg:
                toast(f"文件仍被占用，监控将自动重试：{_fn}", "warning", parent=self)
                self.log(f"监控自动加载失败（将重试）：{error_msg}", "warning")
            else:
                toast(f"监控自动加载失败：{error_msg}", "warning", parent=self)
                self.log(f"监控自动加载失败：{error_msg}", "error")
            return
        self.progress_label.setText("错误（可重试）")
        self.start_btn.setEnabled(True)
        self.main_table.reset_step_icons()
        QMessageBox.critical(self, "错误", error_msg)

    def _on_ai_ui_start(self):
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self._countdown_seconds = 0
        self._analysis_start_ts = time.perf_counter()
        self._current_step = "AI审核"
        self.timer_lbl.setText("00:00")
        if not hasattr(self, "_countdown_timer"):
            self._countdown_timer = QTimer(self)
            self._countdown_timer.timeout.connect(self._update_countdown)
        self._countdown_timer.start(1000)

    def _on_ai_progress_ui(self, current, total):
        percent = int(current / total * 100) if total else 0
        self.progress_bar.setValue(percent)
        elapsed = int(time.perf_counter() - getattr(self, "_analysis_start_ts", 0))
        m, s = divmod(elapsed, 60)
        self.timer_lbl.setText(f"{m:02d}:{s:02d}")
        self.progress_label.setText(f"AI审核: {current}/{total}")

    def _on_ai_finished_ui(self, updated_df):
        """AI审核（仅本地分类）完成回调。

        AI建议功能已停用（2026-10-01）：只刷新「审核结果/备注来源」，
        并强制把可能残留的「AI建议」列清空/隐藏，避免 mock 文案继续显示。
        """
        self._stop_countdown()
        elapsed = self._format_elapsed()

        # 预处理/重建主表在主线跑，大数据量会卡一小会儿——先亮一句「整理中」，
        # 免得进度条停在 100%、界面没反应，被当成卡死
        self.progress_bar.setValue(100)
        self.progress_bar.setVisible(True)
        self.progress_label.setText("正在整理结果…")

        # 预处理（恢复已读状态+审核结果）直接同步执行，DB 操作 ~0.2s 不卡
        try:
            updated_df = self.data_service.preprocess_audit_data(updated_df, self.view_model.df)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # 降级，用原始 updated_df

        # 强制清理 AI建议列：有则清空，确保主表不再出现 mock/胡说八道文案
        if "AI建议" in updated_df.columns:
            updated_df["AI建议"] = ""

        # 各审核类型分布：让「审核完了」能一眼看到 合格/需关注/需改进/需补备注/未完结 各多少条
        total = len(updated_df)
        if "审核结果" in updated_df.columns:
            _vc = updated_df["审核结果"].astype(str).str.strip().replace("", "未判定").value_counts()
            _cat_line = " ｜ ".join(f"{k} {v}条" for k, v in _vc.items())
        else:
            _cat_line = ""
        summary = f"共 {total} 条" + (f"（{_cat_line}）" if _cat_line else "")

        self.source_model.setDataFrame(updated_df)
        self._apply_column_visibility_by_name()
        self.view_model.df = updated_df
        self.progress_bar.setValue(100)
        self.progress_bar.setVisible(False)
        self.progress_label.setText(f"审核完成 ({elapsed})")
        # 数据加载完成后，应用默认筛选（默认未读）
        self.filter_panel._emit_filter()
        self.log(f"审核完成：{summary}（AI建议功能已停用）", "info")
        # 明细落地：按行列出各类型、可过滤，双击/「定位到主表」跳对应行（非模态，
        # 方便逐行跳转、主表还看得见）。替代原先挤成一行的完成弹窗。
        from gui_pyside6.dialogs.ai_audit_result_dialog import AiAuditResultDialog
        _prev = getattr(self, "_ai_audit_result_dlg", None)
        if _prev is not None:
            _prev.close()
        _dlg = AiAuditResultDialog(updated_df, self, parent=self)
        self._ai_audit_result_dlg = _dlg
        _dlg.show()

    def _on_ai_preprocess_error(self, error_msg, updated_df):
        self.log(f"AI审核后预处理失败，降级用原始结果: {error_msg}", "error")
        self.source_model.setDataFrame(updated_df)
        self._apply_column_visibility_by_name()
        self.view_model.df = updated_df
        self.progress_bar.setVisible(False)
        self.progress_label.setText("就绪")
        if getattr(self, "_ai_box_condition", True):
            QMessageBox.information(self, "完成", "AI审核已完成")
        if self._ai_preprocess_worker is not None:
            self._ai_preprocess_worker.deleteLater()
            self._ai_preprocess_worker = None

    def _on_ai_error_ui(self, error_msg):
        self.progress_bar.setVisible(False)
        self.progress_label.setText("错误")
        QMessageBox.critical(self, "错误", error_msg)

    def _on_new_alerts(self, alerts_df):
        # 自动弹窗已关闭（self._auto_pop_alerts=False），避免阻塞主线程导致「未响应」。
        # 手动打开「替代料看板」仍可见同样的预警明细。
        if not getattr(self, "_auto_pop_alerts", False):
            return
        count = len(alerts_df)
        # 先刷新一次事件队列，避免主线程因前面积压的 UI 更新被 Windows 标记为未响应
        QApplication.processEvents()
        # 设计稿：按钮写动作，不写「是 / 否」
        if not message_box.confirm(
            self, "发现 %d 条新替代料预警" % count,
            "含差异和超阈值的记录，要不要现在看明细？",
            yes="看明细", no="先不看"):
            return
        try:
            # 直接用 AlertMonitor 传过来的 alerts_df，已经过滤过替代料了
            all_alerts = alerts_df.copy()
            if all_alerts is None or all_alerts.empty:
                QMessageBox.information(self, "提示", "没有替代料预警记录")
                return
            # 只保留关键列（含"工厂"以便 dialog 生成正确的 data_id 与主表匹配）
            required_cols = [c for c in [
                "工厂", "订单日期", "流程订单", "物料编码", "物料名称", "物料描述",
                "备注", "备注来源",
                "车间", "定额", "实际", "偏差数量", "偏差率(%)",
                "净偏差数量", "净偏差金额", "净偏差率(%)",
                "_read"
            ] if c in all_alerts.columns]
            all_alerts = all_alerts[required_cols]
            if "_read" in all_alerts.columns:
                all_alerts["状态"] = all_alerts["_read"].map({0: "未读", 1: "已读"})
                all_alerts = all_alerts[["状态"] + [c for c in all_alerts.columns if c != "状态"]]
            dialog = AlertDialog(all_alerts, self)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self, "错误", f"显示预警失败: {e}")

    def _update_all_summary(self):
        """恢复整体合计"""
        self._update_summary()

    def _on_selection_changed(self, selected, deselected):
        """选中变化时，显示选中合计（薄壳：委托交互控制器；底部状态条选中数由控制器同步）"""
        return self.interaction_controller._on_selection_changed(selected, deselected)

    def _cancel_analysis(self):
        cancelled = False
        if self.analysis_controller.worker and self.analysis_controller.worker.isRunning():
            self.analysis_controller.cancel()
            cancelled = True
        if self.audit_controller.ai_worker and self.audit_controller.ai_worker.isRunning():
            self.audit_controller.cancel_ai_audit()
            cancelled = True
        if self._cache_worker is not None and self._cache_worker.isRunning():
            # v43.198：补上完整报告缓存生成线程的取消。此前这里只碰主分析与
            # AI 审核，_FullCacheWorker 没有任何取消入口，点「取消」后它仍算到底。
            self._cache_worker.request_cancel()
            cancelled = True
        if cancelled:
            self.progress_bar.setVisible(False)
            self.progress_label.setText("已取消")
            self.start_btn.setEnabled(True)
            self._heavy_busy = False
            self.log("操作已取消", "info")

    def _batch_mark_selected_read(self, is_read=1):
        selection = self.table_view.selectionModel().selectedRows()
        if not selection:
            self.statusBar().showMessage("请先选中要标记的行", 2000)
            return
        rows = set()
        for idx in selection:
            source_idx = self.proxy_model.mapToSource(idx)
            rows.add(source_idx.row())
        self.audit_controller.batch_mark_read(list(rows), self.source_model, is_read, self.statusBar().showMessage)

    # -----------------------------------------------------------
    # 文件与目录
    # -----------------------------------------------------------
    def _select_input_file(self):
        from config.paths import get_data_dir
        default_dir = get_data_dir()
        file_path, _ = QFileDialog.getOpenFileName(self, "选择 SAP Excel 文件", default_dir, "Excel files (*.xlsx *.xls)")
        if not file_path:
            return
        self.current_input_file = os.path.normpath(file_path)
        self.input_file_edit.setText(self.current_input_file)
        self.input_file_edit.setToolTip(file_path)
        # v43.388：手动选择的文件立即登记为「已加载」，监控不再对同一版本反复触发
        self.file_monitor_controller.mark_file_loaded(self.current_input_file)
        # 后台读取，避免大文件阻塞主线程导致"未响应"
        if hasattr(self, 'preview_label') and self.preview_label:
            self.preview_label.setText("正在读取文件…")
        self._file_worker = _FileReadWorker(file_path)
        self._file_worker.loaded.connect(self._on_file_loaded)
        self._file_worker.failed.connect(self._on_file_failed)
        self._file_worker.start()

    @staticmethod
    def _file_mtime_signature(path):
        """取源文件的「修改时间 + 大小」作为变更指纹（v43.180）。

        用于判断 `_cached_input_df` 是否已过期：
        只看 mtime 不够——同一秒内改两次、或某些工具会重写 mtime 而内容变化，
        故叠加文件大小一起比。任一不同即视为「源文件已变」。
        读不到（文件被移动/删除/无权限）返回 None，调用方按「已变」处理（重读失败会报错，
        比静默用陈旧数据更安全）。
        """
        if not path:
            return None
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except (OSError, ValueError):
            return None

    def _drop_stale_input_cache(self):
        """源文件已被外部修改 → 丢弃内存缓存，返回 True（调用方需重新读盘）。

        没有这一步的话：用户改完 Excel 直接点「分析」，程序拿的还是选文件那一刻
        读进来的旧 DataFrame（`main_window.py:1113` 直接复用缓存、跳过文件 IO），
        于是「改了数据必须关软件重开」才生效 —— v43.180 修掉。
        """
        cached = getattr(self, '_cached_input_df', None)
        if cached is None:
            return False
        cur = self._file_mtime_signature(self.current_input_file)
        old = getattr(self, '_cached_input_mtime', None)
        if old is not None and cur is not None and cur == old:
            return False                      # 没变，沿用缓存（保留秒开优势）
        # 变了 / 指纹拿不到 → 缓存作废
        self._cached_input_df = None
        self._cached_input_mtime = None
        try:
            self.log("[分析] 源文件已修改，丢弃旧缓存并重新读取", "info")
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
        return True

    def _on_file_loaded(self, df, file_path):
        try:
            # 新一批数据：清零已读计数（每批数据清零口径）
            self._auto_read_count = 0
            self._manual_read_count = 0
            self._update_read_counter()
            # 新一批数据：分析时间标签重置（上一批的分析结果不再适用）
            if hasattr(self, "_analysis_time_label"):
                self._analysis_time_label.setText("分析：—")
            # v43.349 第五期A：标题栏数据上下文同步换文件、分析时刻归零 ——
            # 与上一行同一口径（自动读取和手动选文件都走这里，胶囊不会滞后于表格）。
            self.title_bar.set_data_context(os.path.basename(file_path or ""))
            # 缓存 Data sheet DataFrame，点击分析时直接复用，跳过 ~20-30s 重复文件 IO
            self._cached_input_df = df
            # v43.180：连同源文件的修改时间/大小一起记下，供分析前比对
            #   （发现问题：改了源文件后点分析仍显示旧数据，必须关软件重开才生效 ——
            #    因为 _start_analysis 直接复用这份缓存、根本不读磁盘）。
            self._cached_input_mtime = self._file_mtime_signature(file_path)
            # v43.186：把源数据里的「编码→名称」沉淀进 audit.db 持久缓存，
            # 供数据稳定性看板 / 物料画像跨月份复用（deviation_history 三表均无名称列）。
            # 失败时静默降级（名称只是锦上添花，绝不阻断加载主流程）。
            try:
                self._persist_material_names(df)
            except Exception as _e:
                _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
            if hasattr(self, 'preview_label') and self.preview_label:
                self.preview_label.setText(self._format_preview_stats(df))
            # 数据读到 → 自动展开「数据预览」面板
            if self.left_panel_component:
                self.left_panel_component.open_data_preview()
        except Exception as e:
            if hasattr(self, 'preview_label') and self.preview_label:
                self.preview_label.setText(f"读取失败：{e}")
        finally:
            if self._file_worker is not None:
                self._file_worker.deleteLater()
                self._file_worker = None

    def _persist_material_names(self, df):
        """v43.186：从当前 DataFrame 抽「编码→名称」，沉淀进 audit.db 持久缓存。

        兼容两种列名：分析后的主表用「物料编码/物料名称」，原始 Data sheet
        用「组件物料号/组件物料描述」。`_on_file_loaded` 拿到的是原始 Data sheet，
        故两列都要探测。空值/脏值经 normalize_text 归一后再写入。
        """
        code_key = next((c for c in ('物料编码', '组件物料号', '物料号')
                         if c in df.columns), None)
        name_key = next((c for c in ('物料名称', '组件物料描述', '物料描述')
                         if c in df.columns), None)
        if not code_key or not name_key:
            return
        mapping = {}
        for code, nm in zip(df[code_key], df[name_key]):
            c = normalize_text(code)
            n = normalize_text(nm)
            if c and n:
                mapping[c] = n   # 后出现的覆盖先出现的，取到非空
        if mapping:
            upsert_material_names(mapping)

    def _on_file_failed(self, msg):
        if hasattr(self, 'preview_label') and self.preview_label:
            self.preview_label.setText(f"读取失败：{msg}")
        if self._file_worker is not None:
            self._file_worker.deleteLater()
            self._file_worker = None

    def _select_output_dir(self):
        dir_path = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if dir_path:
            self.output_dir_edit.setText(dir_path)
            # 只显示最后一级目录名，避免路径过长
            self.output_dir_edit.setToolTip(dir_path)

    def _format_preview_stats(self, df):
        """根据 DataFrame 生成数据预览统计文字（列数只算可见列）"""
        factory_col = None
        for cand in ['工厂名称', '工厂', 'plant']:
            if cand in df.columns:
                factory_col = cand
                break
        # 列数 = 总列数 - 隐藏列数（按列名匹配）
        total_cols = len(df.columns)
        hidden_count = sum(1 for c in df.columns if c in self._hidden_column_names)
        visible_cols = total_cols - hidden_count
        # 再剔除当前被拖成 0 宽（挤没）的列，使预览与实际可见列一致
        model = self.table_view.model() if hasattr(self, 'table_view') else None
        if model is not None:
            try:
                for col in range(model.columnCount()):
                    if self.table_view.columnWidth(col) <= 1:
                        visible_cols -= 1
            except Exception as _e:
                _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

        lines = [f"总行数：{len(df)} 行"]
        if factory_col:
            food = int((df[factory_col].astype(str).str.contains('食品')).sum())
            drink = int((df[factory_col].astype(str).str.contains('饮料')).sum())
            other = len(df) - food - drink
            lines.append(f"食品厂：{food} 行")
            lines.append(f"饮料厂：{drink} 行")
            if other > 0:
                lines.append(f"其他：{other} 行")
        lines.append(f"列数：{visible_cols} 列")
        return "\n".join(lines)

    # -----------------------------------------------------------
    # 半成品类目管理（持久化到 config/semi_user_categories.json）
    # JSON 格式: [{"name": "分类名", "factory": "工厂"}, ...]
    # 兼容旧格式: {"name":..., "col":..., "cond":..., "val":...}
    # -----------------------------------------------------------
    def _open_output_dir(self):
        dir_path = self.output_dir_edit.text()
        if not dir_path:
            dir_path = os.path.expanduser("~/Documents/ZPP011分析报告")
        if os.path.exists(dir_path):
            _open_file(dir_path)
        else:
            QMessageBox.warning(self, "提示", "输出目录不存在")

    # -----------------------------------------------------------
    # 文件夹监控自动加载
    # -----------------------------------------------------------
    # 监控自动加载文件名白名单：只自动加载符合 SAP 导出命名的真实文件，
    # 排除测试产物（如 _verify_fallback.xlsx）、分析报告、临时锁文件（~$ 开头）。
    # 接受两类：
    #   1) ZPP011_导出范围.xlsx  -> ZPP011_YYYYMMDD[-YYYYMMDD].xlsx（容忍 Excel 副本后缀 (1)）
    #   2) ZPP011_SAP_*.xlsx     -> SAP 自动拉取输出（当前为时间戳命名，鲁棒兼容任意后缀）
    _MONITOR_ACCEPT_RE = re.compile(
        r'^ZPP011_(?:\d{8}(?:-\d{8})?(?:\s*\(\d+\))?|SAP_.*)\.xlsx?$',
        re.IGNORECASE,
    )

    def _is_monitor_accepted_file(self, fname):
        """薄壳：文件系统接受规则（ARC-003 第十刀切出到 FileMonitorController）。
"""
        return self.file_monitor_controller._is_monitor_accepted_file(fname)

    # ---- 文件监控状态属性代理（v44.55）----
    # 扫描逻辑（FileMonitorController）与消费方（分析完成/失败路径、view_manager）
    # 必须读写同一份状态；此前 MainWindow 自己还有一套同名副本，导致「自动」标记
    # 恒为手动、失败回滚无效。以下属性把旧读写点全部代理到控制器。

    @property
    def _monitor_auto_loading(self):
        return self.file_monitor_controller._monitor_auto_loading

    @_monitor_auto_loading.setter
    def _monitor_auto_loading(self, value):
        self.file_monitor_controller._monitor_auto_loading = value

    @property
    def _monitor_current_key(self):
        return self.file_monitor_controller._monitor_current_key

    @_monitor_current_key.setter
    def _monitor_current_key(self, value):
        self.file_monitor_controller._monitor_current_key = value

    @property
    def _monitor_loaded(self):
        return self.file_monitor_controller._monitor_loaded

    @_monitor_loaded.setter
    def _monitor_loaded(self, value):
        self.file_monitor_controller._monitor_loaded = value

    @property
    def _monitor_pending(self):
        return self.file_monitor_controller._monitor_pending

    @_monitor_pending.setter
    def _monitor_pending(self, value):
        self.file_monitor_controller._monitor_pending = value

    def _toggle_folder_monitor(self, checked):
        """薄壳：文件夹监控开关（ARC-003 第十刀切出到 FileMonitorController）。
"""
        return self.file_monitor_controller._toggle_folder_monitor(checked)

    def _seed_monitor_baseline(self):
        """薄壳：设置监控基线（ARC-003 第十刀切出到 FileMonitorController）。
"""
        return self.file_monitor_controller._seed_monitor_baseline()

    def _scan_monitor_dir(self):
        """薄壳：扫描监控目录（ARC-003 第十刀切出到 FileMonitorController）。
"""
        return self.file_monitor_controller._scan_monitor_dir()

    def _monitor_file_busy(self, fp):
        """薄壳：检测文件占用（ARC-003 第十刀切出到 FileMonitorController）。
"""
        return self.file_monitor_controller._monitor_file_busy(fp)

    def _monitor_try_load(self, fp, key, attempt=0):
        """薄壳：监控加载重试（ARC-003 第十刀切出到 FileMonitorController）。
"""
        return self.file_monitor_controller._monitor_try_load(fp, key, attempt)

    def _auto_load_from_monitor(self, fp, key=None, attempt=0):
        """薄壳：监控自动加载（ARC-003 第十刀切出到 FileMonitorController）。
"""
        return self.file_monitor_controller._auto_load_from_monitor(fp, key, attempt)


    # -----------------------------------------------------------
    # 替代料配对
    # -----------------------------------------------------------
    def _refresh_alt_view(self):
        self.alt_controller.refresh_view(self.alt_table, self.alt_count_label)
        # 左栏「替代料配对」导航徽标 = 配对数（徽标只放数字，完整口径看表单内说明）
        self.left_panel_component.set_badge("alt", len(self.alt_controller.get_pairs()))

    def _on_alt_pairs_changed(self):
        self.alt_controller.on_pairs_changed(self)

    def _on_alt_rows_moved(self, parent, start, end, destination, row):
        self.alt_controller.on_rows_moved(self, parent, start, end, destination, row)

    def _add_alt_pair(self):
        self.alt_controller.show_add_dialog(self)

    def _add_alt_pair_from_selection(self):
        """智能添加替代料：从主表选中 2 行自动提取工厂/编码/名称，弹窗核对后写入。"""
        if self.view_model is None or self.view_model.df is None or self.view_model.df.empty:
            QMessageBox.warning(self, "提示", "请先加载并分析数据")
            return
        if self.proxy_model is None or self.source_model is None:
            QMessageBox.warning(self, "提示", "主表尚未就绪，无法读取选中行")
            return
        # 使用 selectedIndexes() 而非 selectedRows()，兼容右键点击无显式选中的场景
        selected_rows = set()
        for idx in self.table_view.selectionModel().selectedIndexes():
            source_index = self.proxy_model.mapToSource(idx)
            selected_rows.add(source_index.row())
        # 若无显式选中行，则取右键点击位置对应的行
        if not selected_rows:
            return
        src_rows = sorted(selected_rows)
        if len(src_rows) != 2:
            QMessageBox.warning(
                self, "提示",
                f"请在主表选中恰好 2 行（当前选中 {len(src_rows)} 行）\n"
                "选中两行后，将自动提取它们的物料信息作为替代料配对。"
            )
            return
        df = self.source_model.getDataFrame()

        def extract(r):
            row = df.iloc[r]
            # 兼容多种列名：优先中文列名，降级英文列名
            def get_col(*keys):
                for k in keys:
                    if k in df.columns:
                        return str(row.get(k, '') or '').strip()
                return ''
            factory = get_col('工厂', '工厂名称', 'plant', 'factory')
            # 工厂名转数字编码（兼容手动添加的 1101/1102 格式）
            if factory in ('云南达利-食品厂',):
                factory = '1101'
            elif factory in ('云南达利-饮料厂',):
                factory = '1102'
            code = get_col('物料编码', '物料号', 'code', '组件物料号')
            name = get_col('物料名称', '物料描述', 'name')
            return (factory, code, name)

        a = extract(src_rows[0])
        b = extract(src_rows[1])
        if not a[1] or not b[1]:
            QMessageBox.warning(self, "提示", "选中的两行中至少有一行「物料号」为空，无法作为替代料配对")
            return
        if a[1] == b[1]:
            QMessageBox.warning(self, "提示", f"两行「物料号」均为 {a[1]}，是同一物料，不能作为替代料配对")
            return
        if self.alt_controller.show_add_from_rows_dialog(self, a, b):
            # add_pair 已 emit data_changed → 刷新替代料列表并重算净偏差
            toast(f"已添加替代料配对：{a[1]} ↔ {b[1]}", "success", parent=self)

    def _delete_alt_pair(self):
        current_row = self.alt_table.currentRow()
        if current_row < 0:
            QMessageBox.warning(self, "提示", "请先选中要删除的配对")
            return
        item = self.alt_table.item(current_row, 0)
        if item:
            idx = item.data(Qt.UserRole)
            if idx is not None:
                self.alt_controller.delete_pair(idx)

    def _reset_alt_pairs(self):
        self.alt_controller.reset_pairs()

    def _import_alt_pairs(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "导入替代料配对", "", "JSON files (*.json);;Excel files (*.xlsx *.xls)")
        if not file_path:
            return
        self.alt_controller.import_from_file(file_path, self)

    def _export_alt_pairs(self):
        file_path, _ = QFileDialog.getSaveFileName(self, "导出替代料配对", "alt_pairs.json", "JSON (*.json)")
        if file_path:
            if self.alt_controller.export_to_file(file_path):
                QMessageBox.information(self, "成功", f"已导出到 {file_path}")
            else:
                QMessageBox.critical(self, "错误", "导出失败")

    def _zoom_alt_table(self):
        self.alt_controller.show_zoom_window(self)

    def _zoom_semi_table(self):
        """弹出半成品分类放大窗口（v43.315 起真身迁 DashboardController，此处薄委托）。"""
        return self.dashboard_controller._zoom_semi_table()

    def _sort_alt_pairs(self):
        self.alt_controller.sort_pairs()
        QMessageBox.information(self, "排序完成", "已按物料A编码升序排列")

    def _on_left_panel_visibility_changed(self, visible: bool):
        """左侧面板显隐时的回调"""
        pass

    # -----------------------------------------------------------
    # 数据加载
    # -----------------------------------------------------------
    def _init_table_model(self):
        self.source_model = DataFrameModel()
        self.proxy_model = AuditProxyModel()
        self.proxy_model.setDynamicSortFilter(False)  # 关键性能修复：关闭 dataChanged 触发的整表重过滤风暴
        self.proxy_model.setSourceModel(self.source_model)
        # 自定义表头：在已排序列角上叠加 1/2/3 层级角标 + 升降箭头，让 Ctrl+多级排序可见
        self._sort_header = SortBadgeHeader(Qt.Horizontal, self.table_view)
        self._sort_header.set_sort_columns_getter(lambda: self.sort_columns)
        self._sort_header.set_filtered_columns_getter(lambda: self._filtered_col_set)
        # 点击已筛选列左侧漏斗图标 → 直接打开该列筛选浮层（无需先开启「列头筛选」模式）
        self._sort_header.set_funnel_clicked(
            lambda col: QTimer.singleShot(0, lambda c=col: self._open_column_filter(c)))
        self.table_view.setHorizontalHeader(self._sort_header)
        self._sort_header.setSectionsMovable(True)
        # 列序（拖拽排序）即时落盘：不能用 _schedule_save_column_widths——它的
        # user_touched 守卫只在「拖过列宽」时才放行，纯排序永远不进守卫、不落盘，
        # 导致下次分析/切视图 _set_column_widths 拿旧序覆盖回来（表现为列序"弹回去"）。
        self._sort_header.sectionMoved.connect(
            lambda _f, _t: self._save_column_widths())
        self.table_view.setModel(self.proxy_model)
        try:
            self.table_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
        self.source_model.dataChanged.connect(self._update_summary)
        self.source_model.dataRefreshed.connect(self._update_summary)
        # self.source_model.dataChanged.connect(self._refresh_stats_cards)  # stats_cards 已删除
        # 标记已读/加隔离等会走 source_model.setDataFrame → 实时刷新未读弹窗条数
        self.source_model.dataChanged.connect(self._refresh_unread_popup)
        self.source_model.dataRefreshed.connect(self._refresh_unread_popup)
        self.proxy_model.layoutChanged.connect(self._update_summary)
        self.proxy_model.layoutChanged.connect(self._schedule_mark_stats)
        # 筛选变化 → 刷新底部「筛选 N 行」（满足当前筛选条件的可见行数）
        self.proxy_model.layoutChanged.connect(self._update_filtered_count)
        # 筛选后 0 条（典型：只看未读 + 未读被清光）→ 主表空态提示原因
        self.proxy_model.layoutChanged.connect(self._update_main_empty_hint)
        # self.proxy_model.layoutChanged.connect(self._refresh_stats_cards)  # stats_cards 已删除
        self.source_model.dataChanged.connect(self._schedule_mark_stats)
        self.source_model.dataRefreshed.connect(self._schedule_mark_stats)
        self.source_model.modelReset.connect(self._schedule_mark_stats)
        # 三态排序：禁用 Qt 自动排序，改用列头点击（sectionClicked）自行管理 升/降/取消
        self.table_view.setSortingEnabled(False)
        # 关键修复：setSortingEnabled(False) 会把表头 sectionsClickable 一并关成 False，
        # 导致列头点击不再发 sectionClicked 信号、排序引擎(_on_header_clicked→_apply_multi_sort)
        # 完全不被触发（"排序彻底失效"根因）。重新打开可点击：原生自动排序仍由
        # setSortingEnabled(False) 关闭，不会双排序，排序只走我们自己的 handler。
        self.table_view.horizontalHeader().setSectionsClickable(True)
        # 排序状态完全自绘（SortBadgeHeader.paintEvent 画「层级数字+▲▼」角标），不依赖原生
        # sortIndicator（setSortingEnabled(False) 下原生箭头不可靠）。原生自动排序仍由
        # setSortingEnabled(False) 关闭，不会双排序，排序只走我们自己的 handler。
        # ⚠️ 这条 connect 是**唯一有效**的排序连接，勿删（v43.283 曾被误删导致
        # 点列头排序全失效）：main_table.py:136 那条连的是**旧原生 header**，而
        # _init_table_model 上方 setHorizontalHeader(self._sort_header) 已把表头
        # 整个替换 → 旧连接随旧对象作废（实测 receivers('sectionClicked(int)')==0）。
        # 不存在"双重连接压扁三态"——死的那条不会触发。
        self.table_view.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        self._natural_df = None          # 原始（加载时）顺序，供"取消排序"恢复
        self._in_sort = False            # 排序过程中的 setDataFrame 不刷新 _natural_df
        self.source_model.modelReset.connect(self._capture_natural_df)
        self._set_column_widths()
        self.table_view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        # v43.300：主表列宽统一自适应（方案 C 全项目收编）。distribute 只把
        # 「视口宽 − 已设列宽总和」的余量按列名权重分给可见列，绝不测内容、
        # 绝不调用 resizeColumnsToContents()（万行红线）。表头已在 1966 行被
        # SortBadgeHeader 整个替换，main_table.py 对原生 header 的设置早已作废，
        # 勿依赖。showMaximized() 在本方法返回后才执行，控制器通过 window 的
        # Resize 事件自动重算；这里再补一次 schedule_initial，确保首帧渲染完也算一次余量。
        self._col_autofit = install_adaptive(
            self.table_view, mode='distribute', key='main_table')
        self._col_autofit.schedule_initial()
        # v43.300：用户手动拖拽列宽实时落盘（原先只在 closeEvent 保存，异常退出会丢）。
        # 防抖 + user_touched 守卫，避免程序自身批量设宽导致疯狂写盘。
        self.table_view.horizontalHeader().sectionResized.connect(
            self._schedule_save_column_widths)
        # v43.349 第五期E：表头照抄设计稿 —— 单行 32px 左对齐（原来两行居中）。
        # 左对齐后文字左侧空出的 20px 内边距（见 light/dark_theme.qss 的
        # #tableView QHeaderView::section）正好留给 SortBadgeHeader 画筛选漏斗角标，
        # 右端角标（1▲/2▼）另留 8px；因此数值列表头不再右对齐，否则会被角标压住。
        _hdr = self.table_view.horizontalHeader()
        _hdr.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        _hdr.setFixedHeight(SIZE_PX["tableHeader"])
        self.table_view.setWordWrap(False)   # 设计稿 th/td 都是 white-space:nowrap
        self.lock_btn.setChecked(False)
        self.log("主表模型已初始化", "info")

    def _on_view_model_data_changed(self):
        df = self.view_model.df
        if df is None or df.empty:
            self._update_summary()
            self.filter_panel.update_options(pd.DataFrame())
            self.main_table.set_empty_hint_visible(True)
        else:
            self._update_summary()
            self.stats_cards.refresh(df)
            self.filter_panel.update_options(df)
            self.main_table.set_empty_hint_visible(False)
        # v43.337：底部状态条随数据变化刷新（记录总数 / 偏差合计 / 未读）
        # v43.349 第五期C：左栏导航徽标（审核队列未读数 / 隔离区数）同源刷新
        try:
            self.bottom_bar.refresh_from_df(df)
            self.left_panel_component.refresh_counts(df)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
        # 真实数据载入后，弹未读汇总（非模态 + 延迟到渲染完成后，避免卡顿）
        if getattr(self, '_pending_unread_summary', False):
            self._pending_unread_summary = False
            if df is not None and not df.empty:
                QTimer.singleShot(0, self._show_unread_summary)
        # 数据变化（隔离/标记已读等）→ 实时刷新已弹出的未读汇总弹窗
        try:
            self._refresh_unread_popup()
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

    def _schedule_unread_summary(self):
        """标记「本次为真实数据载入」，待 _on_view_model_data_changed 末尾弹未读汇总。"""
        self._pending_unread_summary = True

    def _get_master_df(self):
        """未读计数 / 各看板的唯一取数口径。

        source_model 持有的才是主表实际显示的那份数据：DataFrameModel.setDataFrame
        内部做了 df.copy()，因此「标记已读 / 加隔离」等操作只会改到 source_model，
        view_model.df 不会同步。两者一旦分叉，就会出现「弹窗数 ≠ 看板数」
        （用户实测：隔离区 2 条未读，弹窗只报 1 条）。
        故统一以 source_model 为准，仅在其不可用时回退 view_model.df。
        """
        try:
            if getattr(self, 'source_model', None) is not None:
                df = self.source_model.getDataFrame()
                if df is not None and not df.empty:
                    return df
        except Exception as _e:
            _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）
        return getattr(self.view_model, 'df', None)

    def _unread_audit_masks(self, df):
        """审核队列的唯一判据：4 类「未读且值得核对」的行掩码（各与 df 等长）。

        - 隔离区未读     = _quarantined==1 且 _read==0
        - 变动提醒未读   = _post_audit_changed==1 且 _read==0（已改动且未读的行）
        - 替代料未读     = filter_alt_alerts 命中 且 _read==0（与替代料看板一致）
        - 偏差率预警未读 = 命中 core.threshold_config 的预警判据 且 _read==0
                          （阈值、SAP 除零钳位与未投料两个排除开关都归它管）

        汇总弹窗的四行条数、左栏「审核队列」徽标、清零自动关闭判定都读这一份。
        改造前徽标走的是 `(df['_read']==0).sum()`，那是**全表未读**：主表装的是每一行
        物料（分析阈值取 0.0，零偏差的行也在表里），而且从没标过已读的行默认就是未读，
        于是裴哥看到「徽标 1591 / 队列实际 100」——不是数错了，是两处口径本来不一样。
        """
        return self.dashboard_controller._unread_audit_masks(df)

    def _unread_audit_count(self):
        """「审核队列」徽标数字：4 类去重之后的行数。

        不是四个数相加——同一行可以既是隔离区又是偏差预警，那样会被数两遍。
        """
        return self.dashboard_controller._unread_audit_count()

    def _count_unread_items(self):
        """统计未读条数，返回 items 列表（供弹窗构建 + 实时刷新共用）。

        前 4 类判据全在 _unread_audit_masks，这里只负责把掩码换成带回调的
        展示条目；第 5 类「翻箱守恒异常」由 dashboard_controller.flip_anomaly_stats
        按翻箱守恒看板同源口径另算（订单粒度，非主表行掩码）；第 6 类「未投料」
        由 dashboard_controller.unfed_stats 按未投料看板同源口径另算
        （订单粒度、区分食品/饮料厂）。无数据时返回 None。
        """
        df = self._get_master_df()
        if df is None or df.empty:
            return None
        counts = {label: int(m.sum()) for label, m in self._unread_audit_masks(df).items()}

        items = [
            # v43.264：icon 传线性图标名（utils/icons.py），弹窗渲染成 SVG 图标
            {"icon": "box", "label": "隔离区", "count": counts["隔离区"],
             "callback": self._open_quarantine_dialog},
            {"icon": "edit", "label": "变动提醒", "count": counts["变动提醒"],
             "callback": self._show_audit_changes_dialog},
            {"icon": "refresh", "label": "替代料", "count": counts["替代料"],
             "callback": self._show_alert_dashboard},
            {"icon": "alert", "label": "偏差率预警", "count": counts["偏差率预警"],
             "callback": self._show_deviation_warning_dialog},
        ]
        # v43.381：第 5 行——翻箱守恒异常（疑似漏记）单，口径与翻箱守恒看板同源。
        # 计数 = 仍未读的异常单数（该单在主表还有 _read==0 的组件行）；
        # 点「查看」打开翻箱守恒预警看板（板内可用「结论」下拉筛疑似漏记）。
        flip_unread, _flip_total = self.dashboard_controller.flip_anomaly_stats(df)
        items.append({
            "icon": "layers", "label": "翻箱守恒异常", "count": flip_unread,
            "suffix": "单疑似漏记",
            "callback": self._show_flip_check_dashboard,
        })
        # v43.386：第 6 行——未投料订单（整单零投料），订单粒度、区分食品/饮料厂。
        # 口径与未投料看板同源（unfed_order_mask）；「未读」约定与翻箱行相同
        # （该单仍有 _read==0 的组件行才算未读，全读后归 0、弹窗可自动关闭）。
        unfed_unread, _unfed_total, unfed_detail = self.dashboard_controller.unfed_stats(df)
        items.append({
            "icon": "flag", "label": "未投料", "count": unfed_unread,
            "suffix": "单未投料", "detail": unfed_detail,
            "callback": self._show_unfed_dashboard,
        })
        # v44.42：第 7 行——自动包偏差（自动包物料自身偏差数量 > 10kg），行级视图，
        # 口径与自动包偏差看板内部同源（compute_auto_package_deviation_rows）；
        # 计数 = 自动包且偏差数量 > 10kg 的主表行数，点「查看」打开看板。
        # v44.49：计数改未读口径（_read==0 的行数，与未读概览其它行同口径——
        # 原来数全部偏差行，标完已读数字纹丝不动，用户实测「数据没有变」），
        # 标注同步写明「未读·」，点「查看」进看板仍看全量、状态筛选可切未读/已读。
        auto_pkg_cnt, auto_pkg_sum = self.dashboard_controller._auto_package_deviation_stats(df)
        items.append({
            "icon": "gauge", "label": "自动包偏差", "count": auto_pkg_cnt,
            "suffix": "未读·偏差超10kg",
            "callback": self._show_auto_package_deviation_dialog,
        })
        return items

    def _show_unread_summary(self, force=False):
        """分析/加载完成后，弹常驻非模态未读汇总弹窗。

        force=False（默认，分析后自动调）：全部已读则不弹，避免无意义打扰。
        force=True（工具栏按钮/用户主动调）：不论是否全已读都弹，全已读时显示
                  0 条 + 「全清零啦」提示语，方便用户随时复查。
        """
        try:
            items = self._count_unread_items()
            if not items:
                if force:
                    toast("主表无任何未读数据可统计", "info", parent=self, duration=4000)
                return
            all_zero = all(it["count"] == 0 for it in items)
            if all_zero and not force:
                return  # 分析后自动调：全已读不弹，避免无意义打扰

            # 单例：已有弹窗就地刷新并置前，不重复弹、不销毁重建（避免闪烁/引用环）
            existing = getattr(self, '_unread_popup', None)
            if existing is not None:
                try:
                    if all_zero:
                        # 全已读：把现有弹窗刷成 0 条，并在标题旁加 "全清零啦"
                        existing.update_counts(items)
                        existing.mark_all_clear()
                    else:
                        existing.update_counts(items)
                        existing.clear_all_clear()
                    existing.show()
                    existing.raise_()
                    existing.activateWindow()
                    return
                except RuntimeError:
                    self._unread_popup = None

            popup = UnreadSummaryPopup(items, self)
            if all_zero:
                popup.mark_all_clear()
            popup.closed.connect(self._on_unread_popup_closed)
            self._unread_popup = popup
            popup.show()
            popup.raise_()
            popup.activateWindow()
        except Exception:
            import traceback as _tb
            _tb.print_exc()

    def show_unread_summary(self, force=False):
        """工具栏「📋 未读概览」按钮入口——用户主动复查。"""
        self._show_unread_summary(force=force)

    def _on_unread_popup_closed(self):
        """弹窗关闭（用户点「关闭」或清零自动关）→ 清掉单例引用。"""
        self._unread_popup = None

    def _refresh_unread_popup(self):
        """数据变化（加隔离 / 标记已读等）→ 实时刷新已弹出的未读汇总弹窗。

        - 弹窗不存在：什么都不做（不主动弹，避免打扰）。
        - 4 类全部清零：自动关闭（满足「信息清零自动关闭」）。
        - 否则：就地刷新条数（满足「没清零就一直挂着」）。
        """
        popup = getattr(self, '_unread_popup', None)
        if popup is None:
            return
        try:
            items = self._count_unread_items()
            if not items:
                return
            if all(it["count"] == 0 for it in items):
                popup._safe_close()
                self._unread_popup = None
                return
            popup.update_counts(items)
        except RuntimeError:
            # C++ 对象已销毁，丢弃引用即可
            self._unread_popup = None
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

    def mark_rows_read_by_ids(self, data_ids):
        """把一组 data_id 手动标记为已读（v44.07 未读看板「标记已读」入口）。

        走与变动提醒弹窗「全部标记为已读」同一条管道：
        ① data_service.mark_changes_as_read 写库（is_read=1 + 当前值快照基线，
           防止重导后被 restore_read_status 重新翻成变动提醒）；
        ② 主表同步 _read=1 / _read_source='manual' 并 setDataFrame 触发全界面刷新；
        ③ 状态栏手动标记计数 + 未读概览弹窗就地刷新。
        返回实际在主表命中的标记条数（0 = 没标上任何行）。
        """
        dids = [str(d) for d in (data_ids or []) if str(d)]
        if not dids:
            return 0
        df = self.source_model.getDataFrame() if self.source_model else None
        if df is None or (hasattr(df, 'empty') and df.empty):
            df = getattr(self.view_model, 'df', None)
        if df is None or (hasattr(df, 'empty') and df.empty) \
                or 'data_id' not in df.columns or '_read' not in df.columns:
            return 0
        pseudo = [{'data_id': d} for d in dids]
        n, marked = self.data_service.mark_changes_as_read(pseudo, df)
        marked_dids = {str(d) for d in (marked or [])}
        if n <= 0 or not marked_dids:
            return 0
        mask = df['data_id'].astype(str).isin(marked_dids)
        hit = int(mask.sum())
        if hit:
            df.loc[mask, '_read'] = 1
            df.loc[mask, '_read_source'] = 'manual'
            # v44.31：两份主表必须同步落。否则看板式标记（改 view_model.df 后整表
            # setDataFrame 推回 source_model）会把本次标记整体冲掉——表现为
            # 「未读概览数字回跳/不实时」（探针实测：A 管道标 5 行后，B 管道一推，
            # A 的标记全部消失）。
            self.view_model.df = df
            if self.source_model:
                self.source_model.setDataFrame(df)
        cb = getattr(self, '_on_manual_marked', None)
        if callable(cb):
            cb(hit)
        self._refresh_unread_popup()
        return hit

    def _on_stats_card_clicked(self, card_type: str):
        """统计卡片点击：隔离区/偏差率预警开对应窗口，其余切换筛选

        注意：这里绝不能直接改写 proxy._custom_filters（旧实现拿 proxy 旧字典
        改一改再 setCustomFilters 写回，会把面板已清掉的条件重新塞回 proxy，
        造成「界面没勾选、proxy 却在暗中过滤」的状态残留 bug——表现为筛选
        结果莫名为 0 行/假数据，重启才恢复）。
        唯一数据源 = 筛选面板：只操作面板控件，由面板 _emit_filter 用完整
        状态整体替换 proxy 条件。
        """
        if self.proxy_model is None or self.view_model.df is None:
            return
        if card_type == 'changed':
            cb = self.filter_panel.color_checks.get('_changed_only')
            if cb is not None and cb.isChecked():
                self.filter_panel.set_color_filter('all')
                msg = "已显示全部记录"
            else:
                self.filter_panel.set_color_filter('changed')
                msg = "已过滤：仅显示审核后变更的记录"
            self.statusBar().showMessage(msg, 3000)
        elif card_type == 'quarantine':
            # v43.151：原先只 set_color_filter('quarantine') 勾主表颜色标记、不开窗口，
            # 用户点卡片看不到任何「跳转」，且隔离区的失效复核/按原因筛选/导出/取消隔离
            # 等能力全在窗口里用不到。改为与顶部「⚠️ 隔离区」菜单一致：直接开窗口。
            self._open_quarantine_dialog()
        elif card_type == 'anomaly':
            df = self.view_model.df
            if _thr.rate_series(df) is not None:
                # 与 KPI「真异常」那一格调同一个函数。改造前这里自己抄了一份 > 30，
                # 文案写着「已排除替代料」却没真排（KPI 排了）—— 两处数对不上，
                # 状态条说什么就是什么，说的却是没做过的事。
                count = _thr.count_anomalies(df)
                self.statusBar().showMessage(
                    "真异常 %d 条（|偏差率| > %.2f%%，已排除替代料）"
                    % (count, _thr.get_thresholds()["anomaly_dev_rate_pct"]), 5000)
        elif card_type == 'unread':
            if self.filter_panel.read_status_combo.currentText() == '未读':
                self.filter_panel.set_read_status_filter('全部')
                msg = "已显示全部记录"
            else:
                self.filter_panel.set_read_status_filter('未读')
                msg = "已过滤：仅显示未读记录"
            self.statusBar().showMessage(msg, 3000)
        elif card_type == 'deviation':
            self._show_deviation_warning_dialog()

    def log(self, msg, level="info"):
        """运行日志面板已移除（v43.235 前为空操作 pass）。

        历史坑：空实现导致「双击定位主表」等自诊断路径完全静默——用户侧看起来
        「功能失效」却无任何提示，排查无从下手。v43.239 起回显到状态栏 + 落盘
        logs/（复用 core.logger.get_logger，避免重复造轮子 / 重复加 handler）。

        行为约定：
          - 状态栏瞬时提示 5s（level=info/debug 也显示，便于现场看）；
          - 文件写 logs/YYYY-MM-DD.log（get_logger 已配 TimedRotatingFileHandler，
            按天滚动保留 30 天）；
          - 任何一步失败都不抛——日志接口本身绝不能成为新的故障源。
        """
        # 1) 状态栏回显（最直观的现场反馈）——debug 只落盘不回显：
        #    以前 debug 也写状态栏，5 秒一次刷屏，还会盖住用户正在看的行数/未读。
        try:
            if level != "debug":
                self.statusBar().showMessage(f"[{level}] {msg}", 5000)
        except Exception as _e:
            _log_swallow(_e, level="debug")  # P2（日志输出本身失败，按治理清单补 debug）
        # 2) 落盘（复用项目统一 logger，自动去重 handler）
        try:
            from core.logger import get_logger
            get_logger("ZPP011").info("%s", f"[{level}] {msg}")
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（配置/导入失败留痕，按治理清单）

    # -----------------------------------------------------------
    # 数据相关
    # -----------------------------------------------------------

    def _on_filter_reset_requested(self):
        """重置筛选：面板已归位，这里同步清理 proxy 残留的列头取值过滤。

        修复（2026-10-01）：侧栏「重置筛选」原先只复位面板控件，没有清理 proxy_model
        里的列头取值过滤残留（_value_filters / _filters），导致「点重置后表格仍空白、
        必须重新分析才恢复」。
        性能（2026-10-02）：面板 reset_filters() 在发本信号前已经 _emit_filter() 应用过
        重置后的 _custom_filters（一遍完整重筛），故这里只清「列头取值/顶部行」残留
        （clearHeaderFilters，无残留时零重筛），不再 clearFilters() + 重复 setCustomFilters
        多打两遍 17k 行全表。
        """
        try:
            if self.proxy_model is not None:
                self.proxy_model.clearHeaderFilters()
            if getattr(self, "_filtered_col_set", None):
                self._filtered_col_set.clear()
                if getattr(self, "_sort_header", None) is not None:
                    # 同分析完成路径：自绘画在表头本体，必须 header.update()
                    self._sort_header.update()
            self._link_snapshot = None  # 清除联动钻取快照（重置后不应再保留钻取）
            self._link_return = None
            self._link_return_board = None
            self._update_col_filter_hint()
        except Exception as e:
            self.log(f"[重置筛选] 清理 proxy 残留失败: {e}", "warning")

    # ------------------------------------------------------------------ #
    # 看板 → 主表 联动钻取（可撤销）
    # ------------------------------------------------------------------ #
    def _apply_link_drilldown(self, record, source_label, drop_keys=()):
        """看板行定位后：主表叠加「流程订单 + 物料 + 工厂上下文」筛选钻取到该条，"""
        """并显示联动横幅；清除按钮恢复联动前快照。联动失败不影响定位本身。

        drop_keys：合并前从联动前条件里剔除的键（如 ('_read_status',)），给「跳过去
        必须看得见这一行」的调用方（变动提醒）用；缺省不剔除，其它看板行为不变。
        """
        if self.proxy_model is None or record is None:
            return
        try:
            order = record.get("流程订单")
        except Exception:
            return
        if order is None:
            return
        order_text = str(order).strip()
        if not order_text or order_text.lower() in ("nan", "none"):
            return
        # v43.362：钻取前记住「用户原本停在哪一行、流程订单框里原本填的什么」，
        # 点横幅「清除」时一并回到那个位置——否则筛掉的就是自己刚看的那一行。
        if self._link_snapshot is None:
            self._link_return = self._current_main_position()

        try:
            ep = self.filter_panel.process_order_edit
            ep.blockSignals(True)
            ep.setText(order_text)
            ep.blockSignals(False)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
        keys = {"_process_order": order_text}
        # v43.153：记下「本次联动前」的条件，作为 0 行回退的基底。
        # 不能用 _link_snapshot（那是首次联动前的快照，可能已含上一轮联动条件），
        # 也不能用当前条件（已含刚失败的 _material_code）——都会让回退失效。
        try:
            pre_base = dict(self.proxy_model.getCustomFilters())
        except Exception:
            pre_base = {}
        try:
            factory_val = record.get("工厂")
            if factory_val is not None and str(factory_val).strip():
                keys["工厂"] = str(factory_val).strip()
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

        # v43.150：v43.149 及之前只按订单过滤 → 一个订单几十行时联动视图无法定位到具体物料
        # （原辅料订单本机实测最多 39 行）。这里叠加物料条件，把钻取收敛到「该订单的该物料」。
        # _link_material_condition 返回的是「待合并的 dict」而不是 (key, value) 序列。
        # v43.153 修复：原写法 mat_key[0] / mat_key[1] 是在按整数下标取 dict 的键，
        # 必然抛 KeyError: 1，异常又被 locate.py 静默吞掉 → 表现为
        # 「会跳转到主表、但不筛选、也没有联动横幅」。正确写法是 update 整个 dict。
        mat_key, mat_label = self._link_material_condition(record)
        if mat_key:
            keys.update(mat_key)
        label = "订单 %s · %s" % (order_text, source_label)
        if mat_label:
            label += " · " + mat_label
        self._apply_focus_filters(keys, label, drop_keys=drop_keys)

        # v43.150：叠加物料条件后若一行都没命中（编码异常 / 列缺失 / 名称有前后差异），
        # 自动回退到纯订单过滤，绝不给用户一张空表。
        if mat_key and not self._link_hit_any_row():
            self.log("[联动钻取] 叠加物料条件命中 0 行，回退为纯订单过滤", "warning")
            fallback = {"_process_order": order_text}
            if "工厂" in keys:
                fallback["工厂"] = keys["工厂"]
            label_fb = "订单 %s · %s" % (order_text, source_label)
            if mat_label:
                label_fb += " · " + mat_label
            # base=pre_base：以本次联动前的条件为基底重建，
            # 否则刚失败的 _material_code 仍留在条件里，回退后依旧 0 行。
            self._apply_focus_filters(fallback, label_fb, replace=True, base=pre_base,
                                      drop_keys=drop_keys)

    @staticmethod
    def _link_material_condition(record):
        """从看板行记录里取出用于精确定位的物料条件。

        返回 (keys_dict_for_merge, 显示用标签)；无可用物料条件时返回 (None, "")。
        物料编码是 8 位等长，proxy 的子串匹配等价于精确匹配，故优先用编码；
        编码缺失时才退到物料名称（子串，宽松些但仍远窄于整个订单）。
        """
        def _txt(key):
            try:
                v = record.get(key)
            except Exception:
                return ""
            if v is None:
                return ""
            s = str(v).strip()
            if not s or s.lower() in ("nan", "none", "nat"):
                return ""
            return s

        code = _txt("物料编码")
        if code:
            name = _txt("物料名称")
            label = code + ((" " + name) if name else "")
            return {"_material_code": code}, label
        name = _txt("物料名称")
        if name:
            return {"_material_names": name}, name
        return None, ""

    def _link_hit_any_row(self):
        """当前联动筛选下主表是否还有可见行（用于物料条件兜底回退）。"""
        if self.proxy_model is None:
            return True
        try:
            sm = self.proxy_model.sourceModel()
            if sm is None:
                return True
            for row in range(sm.rowCount()):
                if self.proxy_model.filterAcceptsRow(row, QModelIndex()):
                    return True
            return False
        except Exception:
            return True

    def _current_main_position(self):
        """联动钻取前的主表位置：(当前行 data_id, 流程订单框原值)。

        data_id 取当前行的值（不是表格位置）——恢复筛选后行序可能变，按值找才靠得住。
        """
        try:
            idx = self.table_view.selectionModel().currentIndex()
            data_id = ""
            if idx.isValid():
                src = self.proxy_model.mapToSource(idx)
                df = self.source_model.getDataFrame()
                if src.isValid() and src.row() < len(df) and "data_id" in df.columns:
                    v = df.iloc[src.row()]["data_id"]
                    data_id = "" if v is None else str(v).strip()
        except Exception:
            data_id = ""
        try:
            order_text = self.filter_panel.process_order_edit.text()
        except Exception:
            order_text = ""
        return (data_id, order_text)

    def _clear_link_drilldown(self):
        """清除联动：恢复钻取前的筛选快照与光标位置，隐藏横幅。"""
        ret = self._link_return
        self._link_return = None
        if self._link_snapshot is not None and self.proxy_model is not None:
            self.proxy_model.setCustomFilters(self._link_snapshot)
            self._update_summary()
        self._link_snapshot = None
        if ret is not None:
            # 流程订单框在钻取时被改写成那个订单号，条件恢复后必须回填原值，
            # 否则面板显示的仍是联动条件，下次动筛选会把它悄悄带回来。
            try:
                ep = self.filter_panel.process_order_edit
                ep.blockSignals(True)
                ep.setText(ret[1])
                ep.blockSignals(False)
            except Exception as _e:
                _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
            if ret[0] and self._main_row_visible_for_data_id(ret[0]):
                self._locate_row_in_main_table(ret[0], silent=True)
        self.main_table.clear_link_banner()
        self._recall_stashed_board()

    def _recall_stashed_board(self):
        """把为这次联动「让位」隐藏的看板弹回原处（v43.363）。

        看板当初只是 hide()，没走 close()（WA_DeleteOnClose 不触发），所以里面的
        筛选条件、滚动位置、选中行都还是离开时的样子。
        """
        return self.dashboard_controller._recall_stashed_board()

    def _main_row_visible_for_data_id(self, data_id):
        """恢复筛选后该行是否仍可见——可见才跳，否则会把选区丢到隐藏行上。"""
        try:
            df = self.source_model.getDataFrame()
            hit = df.index[df["data_id"].astype(str) == str(data_id)].tolist()
            if not hit:
                return False
            return bool(self.proxy_model.filterAcceptsRow(
                int(df.index.get_loc(hit[0])), QModelIndex()))
        except Exception:
            return False

    def _apply_focus_filters(self, filter_keys, label, replace=False, base=None,
                             drop_keys=()):
        """通用焦点钻取：在现有筛选上叠加 filter_keys 并显示联动横幅（可撤销）。

        filter_keys 与 AuditProxyModel._custom_filters 同构：
          普通列名（车间/工厂…）→ 精确匹配；"_material_names"/"_process_order" 等
          特殊键 → proxy 内置语义。缺列键由 proxy 自动跳过，不会报错。

        replace=True 时不再叠加当前条件，而是以 base（缺省取联动前快照）为基底重建。
        v43.153 必需：0 行兜底回退时若仍走叠加语义，刚失败的 _material_code 会
        留在条件里 → 回退后依旧 0 行（死循环空表）。
        drop_keys: v43.329 车间下钻专用，合并前从基底剔除这些键（如 _read_status），
                  避免「未读」筛选与工厂/车间叠加成 0 行。不影响其它调用方。
        """
        if self.proxy_model is None:
            return
        if replace:
            if base is None:
                base = self._link_snapshot if self._link_snapshot is not None else {}
        else:
            base = self.proxy_model.getCustomFilters()
            if self._link_snapshot is None:
                self._link_snapshot = base
        merged = dict(base or {})
        for _k in (drop_keys or ()):
            merged.pop(_k, None)
        merged.update(filter_keys)
        self.proxy_model.setCustomFilters(merged)
        self._update_summary()
        self.main_table.show_link_banner(label)

    def _apply_board_focus(self, url):
        """管理看板「到主表」芯片：zpp011://link?type=…&v=…&fac=… → 主表联动钻取。"""
        if not url or not url.startswith("zpp011:"):
            return
        try:
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(url).query)
            t = q.get("type", [""])[0]
            v = q.get("v", [""])[0].strip()
            fac = q.get("fac", [""])[0].strip()
            if not t or not v:
                return
            keys = {}
            parts = []
            if t in ("worst_workshop", "lowest_coverage_workshop"):
                keys["车间"] = v
                parts.append("车间 " + v)
            elif t == "top_material":
                keys["_material_names"] = v
                parts.append("物料 " + v)
            elif t == "top_product":
                keys["_material_names"] = v
                parts.append("成品线 " + v)
            else:
                return
            if fac:
                keys["工厂"] = fac
                parts.insert(0, fac.split("-")[-1])
            self._apply_focus_filters(keys, " · ".join(parts) + "（来自管理看板）")
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

    def _filter_main_table_to_workshop(self, factory, workshop, source_label="车间批量筛选"):
        """按 工厂+车间 聚焦主表（可撤销，复用联动钻取快照/横幅机制）。

        factory/workshop 任一为空则忽略该条件；都为空返回 False。
        调用方：看板右键「下钻该车间」。
        """
        if self.proxy_model is None:
            return False
        factory = (factory or "").strip()
        workshop = (workshop or "").strip()
        if not factory and not workshop:
            return False
        keys = {}
        if factory:
            keys["工厂"] = factory
        if workshop:
            keys["车间"] = workshop
        label = "工厂 %s · 车间 %s" % (factory or "*", workshop or "*")
        if source_label:
            label += "（%s）" % source_label
        # v43.329：下钻意在「看这批数据」，不能被面板当前挂着的「未读」筛选
        # 叠加成 0 行（用户实测现象：点了没反应/主表空白）。仅本次联动放开
        # _read_status，不动筛选面板状态机；清除联动横幅时由 _link_snapshot
        # 自动恢复原条件。
        drop = ()
        try:
            cur = self.proxy_model.getCustomFilters() or {}
            if cur.get('_read_status') not in (None, '', '全部'):
                drop = ('_read_status',)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
        try:
            self._apply_focus_filters(keys, label, drop_keys=drop)
            rows = self.proxy_model.rowCount()
            try:
                from gui_pyside6.widgets.toast import toast
                toast("🔍 已聚焦 %s · %s（%d 行）" % (factory or "全部工厂", workshop, rows),
                      "success", parent=self, duration=6000)
            except Exception as _e:
                _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
            return True
        except Exception as e:
            self.log("[车间下钻] 失败: %s" % e, "error")
            return False

    # ------------------------------------------------------------------ #
    def _capture_natural_df(self):
        """数据（重新）加载时记录原始顺序，供"取消排序"恢复；排序过程中的 setDataFrame 忽略。"""
        if getattr(self, "_in_sort", False):
            return
        if self.source_model is not None:
            df = self.source_model.getDataFrame()
            if df is not None:
                self._natural_df = df.copy()

    def _on_factory_changed(self, factory_name):
        """工厂切换（v43.316 真身迁入 DataController._on_factory_changed，此处薄委托）。"""
        result = self.data_controller._on_factory_changed(factory_name)
        try:
            self.title_bar.set_current_factory(factory_name)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）
        return result

    def _on_factory_picked(self, code):
        """标题栏三段开关 → 找到数据里实际的工厂键再切（键可能是 1101 / 1101食品）。"""
        keys = list(getattr(self.analysis_controller, 'factory_data', {}) or {})
        if code == '全部':
            self._on_factory_changed('全部')
            return
        from core.factory_context import identify
        for key in keys:
            if identify(key) == code:
                self._on_factory_changed(key)
                return
        self.statusBar().showMessage(f"当前数据里没有工厂 {code}", 2500)
        self.title_bar.set_current_factory(self.title_bar.current_factory_key())

    def _startup_factory(self):
        """分析完成后默认落到哪个工厂：能认出“上次看的厂”就回到它，否则全部。

        食品厂 / 饮料厂两块业务本来就互不相干，每次分析都要手动再切一次很烦；
        这里只恢复选择，不改变任何统计口径。
        """
        try:
            from core.factory_context import pick_startup_factory
            keys = list(getattr(self.analysis_controller, 'factory_data', {}) or {})
            try:
                self.title_bar.set_available_factories(keys)
            except Exception as _e:
                _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）
            picked = pick_startup_factory(keys)
            if picked is not None:
                return picked
        except Exception as _e:
            _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）
        return '全部'

    # -----------------------------------------------------------
    # 统计与合计
    # -----------------------------------------------------------
    # _refresh_stats_cards 已删除（stats_cards 不再使用）

    def _update_summary(self):
        self.ui_settings_controller.update_summary()

    def _update_mark_stats(self):
        self.ui_settings_controller.update_mark_stats()

    def _schedule_mark_stats(self):
        """v44.60：合并同一事件循环轮内的「标记统计」重算请求。

        setDataFrame 会连发 modelReset + dataRefreshed + layoutChanged，
        批量标记已读逐行发 dataChanged —— 旧实现每个信号都立即重算一遍
        （每遍全表逐行 mapToSource）。singleShot(0) 让一轮事件循环只重算一次。
        """
        try:
            if self._mark_stats_timer is None:
                self._mark_stats_timer = QTimer(self)
                self._mark_stats_timer.setSingleShot(True)
                self._mark_stats_timer.setInterval(0)
                self._mark_stats_timer.timeout.connect(self._update_mark_stats)
            self._mark_stats_timer.start()
        except RuntimeError as _e:
            _log_swallow(_e, level="debug")  # P2（关窗后残余信号，无害）

    def _update_filtered_count(self):
        """筛选（列头取值/侧栏）变化后刷新底部「筛选 N 行」。

        满足当前筛选条件的可见行数 = 代理模型当前的行数（无筛选时等于总数）。"""
        try:
            if self.proxy_model is not None:
                self.bottom_bar.set_filtered(self.proxy_model.rowCount())
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

    def _update_main_empty_hint(self):
        """主表「筛选后 0 条」空态提示。

        主表默认「只看未读」，自动/手动已读把未读清光后主表就 0 行——空表本身没错，
        但得告诉用户为什么空、怎么切回全部。数据源为空（还没导入）时不动这个提示，
        那条「暂无数据」由无数据路径自己管。"""
        try:
            if self.proxy_model is None or self.source_model is None:
                return
            total = self.source_model.rowCount()
            if total == 0:
                return
            visible = self.proxy_model.rowCount()
            if visible > 0:
                self.main_table.set_empty_hint_visible(False)
                return
            cf = {}
            try:
                cf = self.proxy_model.getCustomFilters() or {}
            except Exception:
                cf = {}
            if cf.get('_read_status') == '未读':
                text = ("未读 0 条 · 未读行已全部自动/手动已读；"
                        "想看全部 %d 条，把筛选面板「已读状态」切到「全部」" % total)
            else:
                text = "当前筛选 0 条 · 共 %d 条。可调整右侧筛选面板条件" % total
            self.main_table.set_empty_hint_text(text)
            self.main_table.set_empty_hint_visible(True)
        except Exception as _e:
            _log_swallow(_e, level="warning")  # P1（可吞但必须留痕，按治理清单）

    def _update_selection_summary(self, col_sums: dict):
        """更新选中行合计到底部栏"""
        return self.interaction_controller._update_selection_summary(col_sums)

    def _clear_selection_summary(self):
        """清空选中合计，恢复默认"""
        return self.interaction_controller._clear_selection_summary()


    # _update_stat_cards 已删除（统计卡片不再使用）

    def _on_export_full_excel(self):
        """点击「导出完整Excel」（v43.312 迁入 ExportController.on_export_full_excel_from_mw）"""
        return self.export_controller.on_export_full_excel_from_mw()

    def _sync_alt_pairs_for_full_report(self):
        self.export_controller.sync_alt_pairs_for_full_report()

    def _recalculate_net_offset(self, silent=False):
        """重算净偏差（v43.312 迁入 ExportController.recalculate_net_offset）"""
        return self.export_controller.recalculate_net_offset(silent=silent)

    # -----------------------------------------------------------
    # 右键菜单
    # -----------------------------------------------------------
    def _show_context_menu(self, pos: QPoint):
        index = self.table_view.indexAt(pos)
        if not index.isValid():
            return
        # 右键先选中命中行：否则批量操作会作用在上一次的选择上（所见非所改）
        clicked_row = index.row()
        _cur_rows = {ix.row() for ix in self.table_view.selectionModel().selectedIndexes()}
        if clicked_row not in _cur_rows:
            self.table_view.selectRow(clicked_row)
        selected_rows = set()
        for idx in self.table_view.selectionModel().selectedIndexes():
            source_index = self.proxy_model.mapToSource(idx)
            selected_rows.add(source_index.row())
        if not selected_rows:
            source_index = self.proxy_model.mapToSource(index)
            selected_rows.add(source_index.row())
        selected_rows = list(selected_rows)
        row = selected_rows[0]
        row_data = self.source_model.getDataFrame().iloc[row]
        menu = QMenu()
        copy_action = menu.addAction("复制物料编码")
        copy_action.triggered.connect(
            lambda: self.audit_controller.copy_material_code(row_data, self.statusBar().showMessage)
        )
        profile_action = add_icon_action(menu, "🪪 查看物料画像")
        profile_action.triggered.connect(
            lambda: self._show_material_profile(row_data.get('物料编码', ''))
        )
        # F1 审核证据卡
        evid_action = add_icon_action(menu, "📋 查看审核证据卡")
        evid_action.triggered.connect(
            lambda: self._show_evidence_card(row_data.get('data_id', ''))
        )
        # 时间线（B/C/D/F1/F2 整合收口）
        tl_action = add_icon_action(menu, "🕐 查看偏差时间线")
        tl_action.triggered.connect(
            lambda: self._show_deviation_timeline(row_data.get('data_id', ''))
        )
        # 完整订单（v44.18）：订单无耗用时区分漏投/不用投（全组件口径，纯查看）
        full_order_action = add_icon_action(menu, "📜 查看完整订单")
        full_order_action.triggered.connect(lambda: self._show_full_order(row_data))
        menu.addSeparator()
        add_sel_action = add_icon_action(menu, "➕ 添加为替代料配对（选中2行）")
        add_sel_action.triggered.connect(lambda: self._add_alt_pair_from_selection())
        menu.addSeparator()
        # 审核相关操作
        save_action = menu.addAction(get_icon("save", 14), "保存")
        save_action.triggered.connect(lambda: self._save_selected())

        save_copy_action = menu.addAction(get_icon("file-text", 14), "另存为Excel")
        save_copy_action.triggered.connect(lambda: self._save_excel_from_selected())

        duplicate_action = menu.addAction(get_icon("clipboard", 14), "克隆到新行")
        duplicate_action.triggered.connect(lambda: self._duplicate_selected())

        delete_action = menu.addAction(get_icon("trash", 14), "删除")
        delete_action.triggered.connect(lambda: self._delete_selected())

        cancel_action = menu.addAction(get_icon("undo", 14), "撤消删除")
        cancel_action.triggered.connect(lambda: self._cancel_delete())
        
        menu.addSeparator()
        mark_read_action = menu.addAction("标记为已读")
        mark_read_action.triggered.connect(
            lambda: self.audit_controller.batch_mark_read(selected_rows, self.source_model, 1, self.statusBar().showMessage)
        )
        mark_unread_action = menu.addAction("标记为未读")
        mark_unread_action.triggered.connect(
            lambda: self.audit_controller.batch_mark_read(selected_rows, self.source_model, 0, self.statusBar().showMessage)
        )
        menu.addSeparator()
        batch_status = menu.addAction("批量改状态")
        batch_status.triggered.connect(lambda: self.audit_controller.batch_change_status(selected_rows, self))
        batch_export = menu.addAction("批量导出")
        batch_export.triggered.connect(lambda: self._batch_export_wrapper(selected_rows))
        menu.addSeparator()
        # 隔离区：按选中行是否已隔离显示不同操作
        already_q = False
        if self.view_model.df is not None and '_quarantined' in self.view_model.df.columns:
            try:
                first_id = self.view_model.df.iloc[selected_rows[0]].get('data_id')
                already_q = bool(first_id) and int(self.view_model.df.loc[self.view_model.df['data_id'] == first_id, '_quarantined'].iloc[0]) == 1
            except Exception:
                already_q = False
        if already_q:
            q_action = add_icon_action(menu, "↩ 取消隔离（选中行）")
            q_action.triggered.connect(lambda: self._set_quarantine(selected_rows, False))
        else:
            q_action = add_icon_action(menu, "⚠️ 移入隔离区（选中行）")
            q_action.triggered.connect(lambda: self._set_quarantine(selected_rows, True))
        menu.addSeparator()
        repair_action = add_icon_action(menu, "🔧 修复隔离区一致性（补写库内缺失行）")
        repair_action.triggered.connect(lambda: self._repair_quarantine_consistency())
        # 复制为微信草稿（用于快速沟通）
        wechat_action = add_icon_action(menu, "📋 复制为微信草稿")
        wechat_action.triggered.connect(lambda: self._copy_wechat_draft(selected_rows))
        # 复制选中区域（原功能保留）
        copy_region_action = menu.addAction("复制选中区域")
        copy_region_action.triggered.connect(self.copy_selected_cells)
        menu.exec_(self.table_view.viewport().mapToGlobal(pos))

    # -----------------------------------------------------------
    # 行内小按钮（v43.351 第五期G2，右侧操作道 RowActionLane 触发）
    # -----------------------------------------------------------
    def _open_row_evidence_card(self, view_row: int):
        """铅笔：打开该行审核证据卡。与右键菜单同一条链路，纯查看、不改数据。"""
        src = self._source_row_of_view_row(view_row)
        if src is None:
            return
        row_data = self.source_model.getDataFrame().iloc[src]
        self._show_evidence_card(row_data.get('data_id', ''))

    def _popup_row_menu_for_row(self, view_row: int):
        """三点：弹菜单。视口内点一个坐标转发给 _show_context_menu —— 菜单本体不复制。"""
        tv = self.table_view
        y = tv.rowViewportPosition(view_row) + tv.rowHeight(view_row) // 2
        x = tv.columnViewportPosition(0) + 10
        self._show_context_menu(QPoint(max(x, 1), max(y, 0)))

    def _source_row_of_view_row(self, view_row: int):
        """视图（筛选/排序后）行号 → 源 DataFrame 行号；越界返回 None。"""
        mdl = self.table_view.model()
        if mdl is None or view_row < 0 or view_row >= mdl.rowCount():
            return None
        src = self.proxy_model.mapToSource(mdl.index(view_row, 0))
        return src.row() if src.isValid() else None

    def _copy_wechat_draft(self, rows):
        """将选中行整理成微信沟通草稿，复制到剪贴板（已迁入 InteractionController）"""
        self.interaction_controller._copy_wechat_draft(rows)

    def _save_selected(self):
        """保存编辑后的当前行（已迁入 InteractionController）"""
        self.interaction_controller._save_selected()

    def _save_excel_from_selected(self):
        """另存为 Excel 文件（已迁入 InteractionController）"""
        self.interaction_controller._save_excel_from_selected()

    def _duplicate_selected(self):
        """克隆行到新的数据行（已迁入 InteractionController）"""
        self.interaction_controller._duplicate_selected()

    def _delete_selected(self):
        """删除选中的行（已迁入 InteractionController）"""
        self.interaction_controller._delete_selected()

    def _cancel_delete(self):
        """撤销删除操作（已迁入 InteractionController）"""
        self.interaction_controller._cancel_delete()

    # 审核队列方法
    def _audit_row(self, data_id):
        """审核指定行"""
        if not self.source_model or self.view_model.df is None:
            return False
        row_idx = self.view_model.df[self.view_model.df['data_id'] == data_id].index
        if len(row_idx) == 0:
            return False
        row = row_idx[0]
        # 打开审核对话框
        from gui_pyside6.dialogs.audit_dialog import AuditDialog
        dialog = AuditDialog(data_id, self)
        if dialog.exec_() == 1:  # 接受
            result = dialog.get_audit_result()
            # 更新数据
            if 'new_value' in result:
                # 找到对应的列（实际、quantity等）
                col = next((c for c in ['实际', '数量-实际', 'actual'] if c in self.view_model.df.columns), None)
                if col:
                    self.view_model.df.loc[row, col] = result['new_value']
                    self.source_model.setDataFrame(self.view_model.df)
                    self.proxy_model.invalidate()
            # 更新审核状态标志
            if '_post_audit_changed' in self.view_model.df.columns:
                self.view_model.df.loc[row, '_post_audit_changed'] = 1
                self.source_model.setDataFrame(self.view_model.df)
            toast("审核完成", level="success", parent=self)
            return True
        return False

    def _change_row_status(self, data_id, status):
        """直接修改行状态（used by quick actions）"""
        if not self.source_model or self.view_model.df is None:
            return False
        row_idx = self.view_model.df[self.view_model.df['data_id'] == data_id].index
        if len(row_idx) == 0:
            return False
        row = row_idx[0]
        if 'status' in self.view_model.df.columns:
            self.view_model.df.loc[row, 'status'] = status
            self.source_model.setDataFrame(self.view_model.df)
            self.proxy_model.invalidate()
            toast(f"状态已更改为：{status}", level="success", parent=self)
            return True
        return False

    def _get_selected_audit_rows(self):
        """获取当前选中的审核行"""
        selection = self.table_view.selectionModel().selectedRows()
        if not selection:
            return []
        rows = {idx.row() for idx in selection}
        df = self.source_model.getDataFrame()
        if df is None or df.empty:
            return []
        selected_data = df.iloc[list(rows)]
        return selected_data['data_id'].tolist()

    def _get_displayed_dataframe(self):
        """返回当前主表筛选+排序后「正在显示」的数据（按显示顺序）。

        主表显示走 proxy_model（在 source_model 之上做筛选/排序），
        而 view_model.df 是全量、未筛选的 DataFrame。
        导出应取的是屏幕上看得见的子集，故遍历 proxy_model 可见行 mapToSource 回源表取数。
        若无 proxy / 无数据，回退为 view_model.df 全量。
        """
        if self.proxy_model is None or self.source_model is None:
            return self.view_model.df
        src_rows = []
        for r in range(self.proxy_model.rowCount()):
            src_idx = self.proxy_model.mapToSource(self.proxy_model.index(r, 0))
            src_rows.append(src_idx.row())
        df_full = self.source_model.getDataFrame()
        if df_full is None or df_full.empty:
            return df_full
        if not src_rows:
            # 筛选后无可见行：返回空表（保留列结构）
            return df_full.iloc[0:0].copy()
        return df_full.iloc[src_rows].copy()

    def _batch_export_wrapper(self, rows):
        df_subset = self._get_displayed_dataframe()
        if df_subset is None or (hasattr(df_subset, 'empty') and df_subset.empty):
            QMessageBox.warning(self, "提示", "当前筛选后没有可导出的数据")
            return
        self.audit_controller.batch_export(rows, df_subset, self)

    def _set_quarantine(self, rows, flag: bool):
        """薄壳：手动移入/移出隔离区（ARC-003 第七刀切出到 QuarantineManagerController）。"""
        return self.quarantine_manager_controller._set_quarantine(rows, flag)

    def _repair_quarantine_consistency(self, silent=False, report_only=False):
        """薄壳：修复/检测隔离区一致性（ARC-003 第七刀切出到 QuarantineManagerController）。"""
        return self.quarantine_manager_controller._repair_quarantine_consistency(silent, report_only)

    def _auto_move_to_quarantine(self, manual=False):
        """薄壳：按规则自动移入隔离区（ARC-003 第七刀切出到 QuarantineManagerController）。"""
        return self.quarantine_manager_controller._auto_move_to_quarantine(manual)

    def _revoke_exemptions_on_post_audit_change(self, df=None):
        """薄壳：已豁免记录发生审核后变动时作废豁免（v43.358）。"""
        return self.quarantine_manager_controller._revoke_exemptions_on_post_audit_change(df)

    # ------------------------------------------------------------------ #
    # 隔离区失效复核（监控旧数据改动：负损→补投相符 / 自动规则不再命中）
    # —— ARC-003 第七刀：主体已切出到 QuarantineManagerController，此处保留薄壳
    # ------------------------------------------------------------------ #
    def _update_quarantine_badge(self, expired_list):
        """薄壳：隔离区角标刷新（ARC-003 第七刀切出到 QuarantineManagerController）。"""
        return self.quarantine_manager_controller._update_quarantine_badge(expired_list)

    def _scan_expired_quarantine_after_analysis(self):
        """薄壳：分析完成后失效扫描（ARC-003 第七刀切出到 QuarantineManagerController）。"""
        return self.quarantine_manager_controller._scan_expired_quarantine_after_analysis()

    def _notify_expired_quarantine(self, new_uids, expired_all):
        """薄壳：失效记录弹窗（ARC-003 第七刀切出到 QuarantineManagerController）。"""
        return self.quarantine_manager_controller._notify_expired_quarantine(new_uids, expired_all)

    def _open_auto_quarantine_rule_dialog(self):
        """旧「更多 ▸ 自动隔离规则」入口：收敛到规则中心 Tab①，不再另开一个窗口。

        保留方法名是因为 layout_composer 的 more_menu 指向这里；实现只有一行转发，
        这样「规则中心」成为隔离/已读/阈值三套规则的唯一编辑处。
        """
        self._open_rule_center(open_tab=0)

    def _apply_thresholds(self):
        """阈值页保存后把新值推给所有活对象。

        「同一屏两种红」的根因是阈值写在五处；真源统一后还差这一步——改完当场生效，
        不靠重启。set_alert_threshold 从写下来就没有调用者，这里就是它的调用者。
        """
        return self.threshold_controller.apply_thresholds()

    def _open_rule_center(self, open_tab=0):
        """打开「规则中心」：自动隔离 / 自动已读 / 阈值与提醒 / 命中预览，四页一窗。"""
        from PySide6.QtWidgets import QDialog
        from gui_pyside6.dialogs.auto_rules_center_dialog import AutoRulesCenterDialog
        # v43.341：把主表数据按唯一口径喂给③命中预览页（只读，不改变保存行为）
        _master = self._get_master_df()
        dlg = AutoRulesCenterDialog(self, open_tab=open_tab, df=_master)
        if dlg.exec_() == QDialog.DialogCode.Accepted:
            cfg = load_auto_quarantine_config()
            self.action_btn_auto_q.setToolTip("按规则自动移入隔离区：" + build_all_summary(cfg))
            self._apply_thresholds()
            toast("规则已更新（隔离 / 已读 / 阈值已同步到主表）", parent=self)

    def _open_quarantine_dialog(self):
        """顶部按钮：打开隔离区弹窗"""
        df = self._get_master_df()  # 与未读弹窗同源，避免两边数对不上
        if df is None or '_quarantined' not in df.columns:
            QMessageBox.information(self, "隔离区", "暂无数据，无法打开隔离区")
            return
        qdf = df[df['_quarantined'] == 1].copy().reset_index(drop=True)
        if qdf.empty:
            QMessageBox.information(self, "隔离区", "隔离区当前为空")
            return
        dlg = QuarantineDialog(qdf, self, self)
        dlg.exec_()

    def _open_ai_audit_result_dialog(self):
        """左栏「AI审核结果」：按行列出审核结果明细，可点击跳主表对应行。"""
        df = self._get_master_df()
        if df is None or len(df) == 0:
            QMessageBox.information(self, "AI审核结果", "暂无数据，无法打开审核结果")
            return
        if "审核结果" not in df.columns:
            QMessageBox.information(
                self, "AI审核结果", "还没跑过 AI审核，暂无审核结果。\n请先在菜单里执行 AI审核。")
            return
        from gui_pyside6.dialogs.ai_audit_result_dialog import AiAuditResultDialog
        prev = getattr(self, "_ai_audit_result_dlg", None)
        if prev is not None:
            prev.close()
        dlg = AiAuditResultDialog(df, self, parent=self)
        self._ai_audit_result_dlg = dlg
        dlg.show()

    # -----------------------------------------------------------
    # 表格复制
    # -----------------------------------------------------------
    def _install_table_copy_handler(self):
        # 故障（v43.276 已修）：把本窗口注册为应用级 eventFilter（app.installEventFilter）后，
        #       应用级 filter 会收到 ALL 控件递交的事件，其中弹层 Show 事件
        #       （filter_panel.eventFilter 拦截 QDateEdit / QCalendarWidget 等）在 delivery 期间
        #       触发窗口级 eventFilter 的再入调用，导致
        #       "Error calling Python override of QMainWindow::eventFilter()" 无限嵌套、
        #       启动即崩溃。
        # 修复：只保留 self.table_view 的控件级过滤器，Ctrl 键状态改由该过滤器的
        #       KeyPress/KeyRelease 事件流自行维护（见下方 eventFilter）。
        self.table_view.installEventFilter(self)

    @staticmethod
    def _mod_has_ctrl(mods):
        mv = mods.value if hasattr(mods, "value") else int(mods)
        return bool(mv & int(Qt.ControlModifier.value))

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        et = event.type()
        # —— Ctrl 状态跟踪（多级排序用）——
        if et == QEvent.KeyPress and event.key() == Qt.Key_Control:
            self._ctrl_down = True
        elif et == QEvent.KeyRelease and event.key() == Qt.Key_Control:
            self._ctrl_down = False
        elif et in (QEvent.KeyPress, QEvent.KeyRelease):
            # 其它按键时同步修饰符态（例如 Ctrl 已按住但焦点切换）
            self._ctrl_down = self._mod_has_ctrl(event.modifiers())
        # —— 原有：表格复制快捷键 ——
        if obj is self.table_view and et == QEvent.KeyPress:
            key_event = event
            if key_event.matches(QKeySequence.Copy):
                self.copy_selected_cells()
                return True
        return super().eventFilter(obj, event)

    def copy_selected_cells(self):
        """复制选中区域到剪贴板（Excel 式：按选中矩形输出，空洞填空）。

        原先 main_window 有两份实现：菜单连这份、Ctrl+C 连 _copy_selected_cells，
        两者行为不一致；现统一为本实现，两条入口共用。
        """
        return self.interaction_controller._copy_selected_cells()

    # -----------------------------------------------------------
    # 双击明细
    # -----------------------------------------------------------
    def _on_cell_double_clicked(self, index):
        return self.interaction_controller._on_cell_double_clicked(index)

    def _show_row_detail(self, row_data):
        return self.interaction_controller._show_row_detail(row_data)

    # -----------------------------------------------------------
    # 工具函数
    # -----------------------------------------------------------
    # ------------------- 通过控制器转发 -------------------
    def _update_countdown(self):
        return self.ui_settings_controller.update_countdown()

    def _stop_countdown(self):
        return self.ui_settings_controller.stop_countdown()

    def _format_elapsed(self):
        return self.ui_settings_controller.format_elapsed()

    def _generate_ppt_report(self):
        """薄壳：PPT 生成入口（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._generate_ppt_report()

    def _on_ppt_done(self, path):
        """薄壳：PPT 完成回调（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._on_ppt_done(path)

    def _on_ppt_fail(self, err):
        """薄壳：PPT 失败回调（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._on_ppt_fail(err)

    def _resolve_smart_ppt_excel(self):
        """薄壳：智能 PPT 取数（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._resolve_smart_ppt_excel()

    def _generate_smart_ppt_simple(self):
        """薄壳：分厂版智能 PPT（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._generate_smart_ppt_simple()

    def _generate_smart_ppt_pro(self):
        """薄壳：专业版智能 PPT（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._generate_smart_ppt_pro()

    def _open_guizang_magazine(self):
        """薄壳：归藏-Magazine（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._open_guizang_magazine()

    def _open_guizang_swiss(self):
        """薄壳：归藏-Swiss（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._open_guizang_swiss()

    def _open_guizang(self, style):
        """薄壳：归藏报告通用方法（ARC-003 第九刀切出到 PptController）。"""
        return self.ppt_controller._open_guizang(style)

    def _show_health_check(self):
        dialog = HealthCheckDialog(self)
        dialog.exec()

    def _show_data_health(self):
        """v44.58：导入前数据体检（analysis/data_health.py，只读，不触发分析）。"""
        from gui_pyside6.dialogs.data_health_dialog import DataHealthDialog
        DataHealthDialog(parent=self, main_window=self).exec()

    def _show_change_summary_dialog(self):
        """v44.58：月报关账 / 一键 PDF / 变更摘要独立弹窗（D2/D3/D4 入口）。"""
        from gui_pyside6.dialogs.change_summary_dialog import ChangeSummaryDialog
        ChangeSummaryDialog(main_window=self, parent=self).exec()

    def _show_wechat_draft_config(self):
        """v44.58：微信草稿格式配置窗（此前对话框零入口）。"""
        from gui_pyside6.dialogs.wechat_draft_config_dialog import WechatDraftConfigDialog
        WechatDraftConfigDialog(self).exec()

    def _show_unit_summary(self):
        if self.view_model.df is None or self.view_model.df.empty:
            QMessageBox.warning(self, "提示", "无数据")
            return
        dialog = UnitSummaryDialog(self, self.view_model.df)
        dialog.exec()

    def _show_about(self):
        """「关于」弹窗（v43.317 真身迁 UISettingsController._show_about，此处薄委托）。"""
        return self.ui_settings_controller._show_about()

    def _build_version_log_html(self):
        """生成版本日志 HTML（v43.317 真身迁 UISettingsController，此处薄委托）。"""
        return self.ui_settings_controller._build_version_log_html()

    def _show_import_wizard(self):
        dialog = ImportWizard(self)
        dialog.exec()

    def _show_source_backup(self):
        """打开历史源码备份目录"""
        from PySide6.QtWidgets import QMessageBox
        
        backup_dir = os.path.expanduser("~/.zpp011_audit/source_backups")
        if not os.path.exists(backup_dir):
            QMessageBox.information(self, "提示", f"源码备份目录不存在:\n{backup_dir}\n\n请先运行一次打包脚本以生成备份")
            return
        
        # 尝试打开文件夹（v43.257：内联的平台分发收敛到 _open_file，不再重复第四份）
        _open_file(backup_dir)
        
        QMessageBox.information(self, "已打开", f"已打开源码备份目录:\n{backup_dir}")

    def _toggle_left_panel(self):
        """切换左侧导航栏（工作区 / 快捷入口 / 底部工具）的显示与隐藏"""
        if self.left_panel.isVisible():
            self.left_panel.setVisible(False)
            prev_sizes = self.body_splitter.sizes()
            # 将左侧栏宽度让给右侧表格区域
            self.body_splitter.setSizes([0, prev_sizes[1], prev_sizes[2] + prev_sizes[0]])
            self.action_btn_left_panel.setText("显示左侧栏")
            self.action_btn_left_panel.setChecked(False)
        else:
            self.left_panel.setVisible(True)
            prev_sizes = self.body_splitter.sizes()
            # left_panel | filter_panel | table_area；左栏是固定宽（236 收起 / 360 展开
            # 表单），按当前实际宽度取值，别写死，否则展开态下恢复会把 splitter 设歪。
            nav_w = self.left_panel.width()
            self.body_splitter.setSizes([nav_w, prev_sizes[1],
                                         max(prev_sizes[2] - nav_w, 200)])
            self.action_btn_left_panel.setText("隐藏左侧栏")
            self.action_btn_left_panel.setChecked(True)

    def _toggle_filter_panel(self):
        """切换右侧筛选面板（FilterPanel）的显示/隐藏"""
        if self.filter_panel.isVisible():
            self.filter_panel.setVisible(False)
            prev_sizes = self.body_splitter.sizes()
            # 将 FilterPanel 的宽度加到右侧表格区域
            self.body_splitter.setSizes([prev_sizes[0], 0, prev_sizes[2] + prev_sizes[1]])
            self.action_btn_filter.setText("显示筛选")
            self.action_btn_filter.setChecked(False)
        else:
            self.filter_panel.setVisible(True)
            # 展开时给筛选面板合适宽度（360px），与 FilterPanel 自身最大宽度一致
            self.filter_panel.setFixedWidth(440)
            prev_sizes = self.body_splitter.sizes()
            # left_panel | filter_panel | table_area
            self.body_splitter.setSizes([prev_sizes[0], 440, prev_sizes[2]])
            self.action_btn_filter.setText("隐藏筛选")
            self.action_btn_filter.setChecked(True)

    def _toggle_alt_panel(self):
        if hasattr(self, "_alt_panel_shown") and self._alt_panel_shown:
            self.left_panel.setVisible(False)
            self._alt_panel_shown = False
        else:
            self.left_panel.setVisible(True)
            self._alt_panel_shown = True

    def closeEvent(self, event):
        # v44.59：关窗标记——延迟的监控加载回调（QTimer.singleShot）与定时器
        # 之后再触发时直接放弃，不再把 AnalysisWorker 拉起来。
        self._is_closing = True
        # 保存列宽配置
        self._save_column_widths()
        if self.analysis_controller.worker and self.analysis_controller.worker.isRunning():
            self.analysis_controller.cancel()
        if self.audit_controller.ai_worker and self.audit_controller.ai_worker.isRunning():
            self.audit_controller.cancel_ai_audit()
        if hasattr(self, "alert_monitor") and self.alert_monitor.isRunning():
            self.alert_monitor.stop()
        # v44.59：关窗停掉文件夹监控 2s 定时器——否则关窗前还在扫真实数据目录，
        # 已排队的延迟加载回调也可能在关窗后把分析线程拉起来。
        try:
            _mt = getattr(getattr(self, "file_monitor_controller", None),
                          "_monitor_timer", None)
            if _mt is not None and _mt.isRunning():
                _mt.stop()
        except Exception as _e:
            _log_swallow(_e, level="debug")  # P2（关窗清理失败不影响关闭）
        if self._cache_worker:
            if self._cache_worker.isRunning():
                # v43.198：quit() 对正在执行 run() 的 QThread 是空操作，先置取消
                # 标志让它在下一分析检查点自行退出，再 quit()+wait() 收尾
                if hasattr(self._cache_worker, "request_cancel"):
                    self._cache_worker.request_cancel()
                self._cache_worker.quit()
                self._cache_worker.wait(3000)
            else:
                self._cache_worker.wait(3000)
            self._cache_worker = None
        # v42.26: 补齐完整报告 / PPT 生成 / 文件读取三个后台线程的收尾。
        # 此前关窗时它们若仍在跑，主窗口先析构、线程回调再触发，可能崩溃。
        # 一律只 quit + wait(3000)，超时就放行，不用 terminate 强杀（同 v42.23 口径）。
        for _attr in ("_full_report_worker", "_ppt_worker", "_file_worker",
                      "_monthly_backfill_worker"):
            _w = getattr(self, _attr, None)
            if _w is None:
                continue
            try:
                if _w.isRunning():
                    # 支持协作式取消的 worker（如完整报告）先置取消标志，
                    # 让它在下一个检查点自行退出，比硬等 3 秒快得多
                    if hasattr(_w, "request_cancel"):
                        _w.request_cancel()
                    _w.quit()
                    _w.wait(3000)
                else:
                    _w.wait(3000)
            except RuntimeError as _e:
                # 底层 C++ 对象已被 deleteLater 回收，忽略即可
                _log_swallow(_e, level="debug")  # P2（无害路径，按治理清单补 debug）
            setattr(self, _attr, None)
        # v43.379: 关闭前只【检测并提示】隔离区不一致，绝不静默写库。
        # 旧版 silent=True 静默补写是 2026-11-16 事故根源（把清库后内存未同步的
        # 236 条 KG 错隔离行又偷偷写回库）。数据改动必须可追溯，需用户主动点
        # 「修复一致性」菜单/按钮才写库。异常须 traceback 记录，不许 pass 吞掉。
        try:
            self._repair_quarantine_consistency(silent=True, report_only=True)
        except Exception:
            import traceback
            traceback.print_exc()
        event.accept()
        self.close_accepted.emit()

    # ------------------------------------------------------------------ #
    # 列头筛选取消入口（v43.143）
    # 说明：这三个方法必须放在 class 末尾。0 缩进 def 会让 Python 判定上层 class
    # 在此提前结束，若插在 __init__ 等方法序列中间，其后所有语句会被吸进新方法体，
    # __init__ 提前 return → 组件装配全部缺失（proxy_model 为 None）。
    # ------------------------------------------------------------------ #

    # ------------------------------------------------------------------ #
    # ARC-003 薄壳转发层（v43.193）：列过滤/排序/宽度 24 个方法已切出到
    # controllers/column_controller.py。以下薄壳仅为保持既有外部调用签名不变
    # （components/main_table.py 信号绑定 self.mw._on_header_clicked 等、
    #  各看板 dialog 的 self.main_window._apply_column_visibility_by_name()），
    # 逻辑零改动。禁止在薄壳内新增业务逻辑。
    # ------------------------------------------------------------------ #
    # ARC-003 第三刀薄壳（v43.195）：筛选预设 9 个方法已切出到
    # controllers/filter_preset_controller.py。其中 _filters_to_jsonable /
    # _jsonable_to_filters 在 controller 侧仍为 @staticmethod，此处经实例转发亦合法。
    # ------------------------------------------------------------------ #
    def _filter_preset_store(self):
        return self.filter_preset_controller._filter_preset_store()

    @staticmethod
    def _filters_to_jsonable(state):
        return FilterPresetController._filters_to_jsonable(state)

    @staticmethod
    def _jsonable_to_filters(state):
        return FilterPresetController._jsonable_to_filters(state)

    def _capture_last_used_filter(self):
        return self.filter_preset_controller._capture_last_used_filter()

    def _save_filter_preset(self, name):
        return self.filter_preset_controller._save_filter_preset(name)

    def _prompt_save_preset(self):
        return self.filter_preset_controller._prompt_save_preset()

    def _apply_filter_preset(self, name):
        return self.filter_preset_controller._apply_filter_preset(name)

    def _delete_filter_preset(self, name):
        return self.filter_preset_controller._delete_filter_preset(name)

    def _refresh_filter_preset_menu(self):
        return self.filter_preset_controller._refresh_filter_preset_menu()

    # ------------------------------------------------------------------ #
    # ARC-003 第四刀薄壳（v43.196）：11 个看板/弹窗展示方法已切出到
    # controllers/dashboard_controller.py。保持签名不变，故既有绑定照旧：
    #   components/menu_bar.py:76  alert_action -> self.mw._show_alert_dashboard
    #   components/left_panel.py:316  self.mw._show_semi_detail_window(category)
    # _show_material_profile 保留 code=None, name=None 默认参数。
    # ------------------------------------------------------------------ #
    def _show_alert_dashboard(self):
        return self.dashboard_controller._show_alert_dashboard()

    def _show_deviation_warning_dialog(self):
        return self.dashboard_controller._show_deviation_warning_dialog()

    def _show_neg_loss_dashboard(self):
        return self.dashboard_controller._show_neg_loss_dashboard()

    def _show_unread_dashboard(self):
        return self.dashboard_controller._show_unread_dashboard()

    def _show_pos_loss_dashboard(self):
        return self.dashboard_controller._show_pos_loss_dashboard()

    def _show_data_stability_dashboard(self):
        return self.dashboard_controller._show_data_stability_dashboard()

    def _show_quarantine_review_dashboard(self):
        return self.dashboard_controller._show_quarantine_review_dashboard()

    def _show_alt_chain_dashboard(self):
        return self.dashboard_controller._show_alt_chain_dashboard()

    def _show_material_profile(self, code=None, name=None):
        return self.dashboard_controller._show_material_profile(code, name)

    def _show_evidence_card(self, data_id=None):
        """F1：打开单笔审核证据卡。data_id 为空时给出提示。"""
        if not data_id:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "审核证据卡", "当前行没有 data_id，无法定位审核证据。")
            return
        from gui_pyside6.dialogs.evidence_card_dialog import EvidenceCardDialog
        dlg = EvidenceCardDialog(data_id, parent=self)
        dlg.exec()

    def _show_deviation_timeline(self, data_id=None):
        """时间线：单笔偏差全生命周期（变更/审核/证据/归因/状态）。data_id 为空时提示。"""
        if not data_id:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "偏差时间线", "当前行没有 data_id，无法定位时间线。")
            return
        from gui_pyside6.dialogs.deviation_timeline_dialog import DeviationTimelineDialog
        dlg = DeviationTimelineDialog(data_id, parent=self)
        dlg.exec()

    def _show_full_order(self, row_data):
        """v44.18：查看完整订单——该流程订单下全部物料行（全组件口径）。

        业务场景：订单某物料无耗用时，分不清"漏投"还是"本来不用投"。
        SAP 导入是全组件的，按「流程订单」分组即可对照判定，纯查看。
        """
        # 流程订单：主表「流程订单」列；缺失时从 data_id 4 段（工厂|日期|流程订单|物料编码）取第 3 段
        order_key = str(row_data.get('流程订单', '') or '').strip()
        if not order_key:
            did = str(row_data.get('data_id', '') or '')
            parts = did.split('|')
            order_key = parts[2] if len(parts) == 4 else ''
        mat_code = str(row_data.get('物料编码', '') or row_data.get('物料号', '') or '').strip()
        mat_name = str(row_data.get('物料名称', '') or row_data.get('物料描述', '')
                       or row_data.get('物料', '') or '').strip()
        if not order_key:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "完整订单", "当前行没有流程订单号，无法定位完整订单。")
            return
        df = self.source_model.getDataFrame() if self.source_model else None
        if df is None:
            df = getattr(self.view_model, 'df', None)
        from gui_pyside6.dialogs.full_order_dialog import FullOrderDialog
        dlg = FullOrderDialog(order_key, mat_code, df, target_name=mat_name, parent=self)
        dlg.exec()

    def _show_audit_summary(self):
        """F1：打开期间审核证据汇总报告。"""
        from gui_pyside6.dialogs.audit_summary_dialog import AuditSummaryDialog
        dlg = AuditSummaryDialog(parent=self)
        dlg.exec()

    def _show_attribution_list(self):
        """F2：打开归因建议清单（待办 / 需关注）。"""
        from gui_pyside6.dialogs.attribution_list_dialog import AttributionListDialog
        dlg = AttributionListDialog(parent=self)
        dlg.exec()

    def _show_semi_dashboard(self):
        return self.dashboard_controller._show_semi_dashboard()

    def _show_flip_check_dashboard(self):
        return self.dashboard_controller._show_flip_check_dashboard()

    def _show_auto_package_deviation_dialog(self):
        return self.dashboard_controller._show_auto_package_deviation_dialog()

    def _show_unfed_dashboard(self):
        return self.dashboard_controller._show_unfed_dashboard()

    def _show_semi_detail_window(self, category):
        return self.dashboard_controller._show_semi_detail_window(category)

    def _show_dashboard(self):
        return self.dashboard_controller._show_dashboard()

    def _show_trend_dashboard(self):
        """跨月偏差趋势看板（v43.370）：读归档表画某物料逐月峰值/期末偏差走势。"""
        from gui_pyside6.dialogs.trend_dialog import TrendDialog
        dark = None
        try:
            from utils.theme_manager import Thm
            dark = bool(Thm.is_dark)
        except Exception:  # noqa: BLE001
            dark = None
        TrendDialog(owner=self, dark=dark).exec()

    def _show_monthly_overview(self):
        """v44.59：跨月偏差月度总览（全部物料 + 环比上月）。"""
        from gui_pyside6.dialogs.monthly_overview_dialog import MonthlyOverviewDialog
        MonthlyOverviewDialog(parent=self, main_window=self).exec()

    def _show_audit_activity(self):
        """v44.59：审核操作记录 / 审核进度（只读 audit.db 三表）。"""
        from gui_pyside6.dialogs.audit_activity_dialog import AuditActivityDialog
        AuditActivityDialog(self).exec()

    def _export_word_report(self):
        """v44.59：导出 Word 报告（.docx，零新依赖，与 D3 PDF 同源）。"""
        df = self.view_model.df
        if df is None or len(df) == 0:
            QMessageBox.warning(self, "提示", "无数据，请先进行分析")
            return
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出 Word 报告", f"ZPP011_偏差分析报告_{ts}.docx",
            "Word 文档 (*.docx)")
        if not path:
            return
        try:
            from core.report_docx import build_docx
            saved = build_docx(df, save_path=path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "导出失败", f"生成 Word 报告出错：\n{e}")
            return
        QMessageBox.information(self, "已导出", f"Word 报告已保存到：\n{saved}")

    def _show_export_template(self):
        """导出列模板编辑器（v43.372）：勾选导出列/排序/合计行，只影响「导出当前表格」。"""
        from gui_pyside6.dialogs.export_template_dialog import open_export_template_dialog
        open_export_template_dialog(owner=self, df=self.view_model.df)

    # ------------------------------------------------------------------ #
    # ARC-003 第五刀薄壳（v43.197）：半成品分类管理 11 个方法已切出到
    # controllers/semi_category_controller.py。保持签名不变，故既有绑定照旧：
    #   components/left_panel.py:285-289  添加/删除/重置/导入/导出 五个按钮
    #   components/left_panel.py:316     _show_semi_detail_window（已在第四刀切出）
    # 状态字段 self._semi_categories 仍留在 MainWindow（__init__:224 初始化，
    # 早于本 controller 装配点，且经 view_model 间接读），controller 经
    # self.mw._semi_categories 访问。
    # ------------------------------------------------------------------ #
    def _filter_semi_materials(self, category):
        return self.semi_category_controller._filter_semi_materials(category)

    def _reset_semi_filter(self):
        return self.semi_category_controller._reset_semi_filter()

    def _load_semi_categories(self):
        return self.semi_category_controller._load_semi_categories()

    def _get_semi_category_list(self):
        return self.semi_category_controller._get_semi_category_list()

    def _save_semi_categories(self, mapping):
        return self.semi_category_controller._save_semi_categories(mapping)

    def _refresh_semi_list_ui(self):
        return self.semi_category_controller._refresh_semi_list_ui()

    def _add_semi_category(self):
        return self.semi_category_controller._add_semi_category()

    def _delete_semi_category(self):
        return self.semi_category_controller._delete_semi_category()

    def _reset_semi_categories(self):
        return self.semi_category_controller._reset_semi_categories()

    def _import_semi_categories(self):
        return self.semi_category_controller._import_semi_categories()

    def _export_semi_categories(self):
        return self.semi_category_controller._export_semi_categories()

    def _toggle_column_lock(self, *args, **kwargs):
        return self.column_controller._toggle_column_lock(*args, **kwargs)

    def _toggle_table_fullscreen(self, *args, **kwargs):
        return self.column_controller._toggle_table_fullscreen(*args, **kwargs)

    def _show_column_hide_dialog(self, *args, **kwargs):
        return self.column_controller._show_column_hide_dialog(*args, **kwargs)

    def _open_column_order_dialog(self, *args, **kwargs):
        return self.column_controller._open_column_order_dialog(*args, **kwargs)

    def _is_column_effectively_hidden(self, *args, **kwargs):
        return self.column_controller._is_column_effectively_hidden(*args, **kwargs)

    def _ensure_column_visible_width(self, *args, **kwargs):
        return self.column_controller._ensure_column_visible_width(*args, **kwargs)

    def _apply_column_visibility_by_name(self, *args, **kwargs):
        return self.column_controller._apply_column_visibility_by_name(*args, **kwargs)

    def _set_column_widths(self, *args, **kwargs):
        return self.column_controller._set_column_widths(*args, **kwargs)

    def _apply_default_width(self, *args, **kwargs):
        return self.column_controller._apply_default_width(*args, **kwargs)

    def _get_user_config_dir(self, *args, **kwargs):
        return self.column_controller._get_user_config_dir(*args, **kwargs)

    def _get_config_path(self, *args, **kwargs):
        return self.column_controller._get_config_path(*args, **kwargs)

    def _get_default_config_path(self, *args, **kwargs):
        return self.column_controller._get_default_config_path(*args, **kwargs)

    def _save_column_widths(self, *args, **kwargs):
        return self.column_controller._save_column_widths(*args, **kwargs)

    def _schedule_save_column_widths(self, *_args):
        """用户手动拖拽列宽后防抖落盘（约 500ms）。仅当自适应控制器确认
        user_touched（用户真拖过）才排程，避免程序自身批量设宽疯狂写盘。
        绑定在 horizontalHeader().sectionResized 上，信号参数用 *_args 忽略。"""
        ctrl = get_adaptive(self.table_view)
        if ctrl is None or not ctrl.user_touched:
            return
        timer = getattr(self, '_col_width_save_timer', None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._save_column_widths)
            self._col_width_save_timer = timer
        timer.start(500)

    def _load_column_widths(self, *args, **kwargs):
        return self.column_controller._load_column_widths(*args, **kwargs)

    def _on_header_clicked(self, *args, **kwargs):
        return self.column_controller._on_header_clicked(*args, **kwargs)

    def _update_col_filter_hint(self, *args, **kwargs):
        return self.column_controller._update_col_filter_hint(*args, **kwargs)

    def _toggle_col_filter_mode(self, *args, **kwargs):
        return self.column_controller._toggle_col_filter_mode(*args, **kwargs)

    def _open_column_filter(self, *args, **kwargs):
        return self.column_controller._open_column_filter(*args, **kwargs)

    def _open_empty_column_filter_popup(self, *args, **kwargs):
        return self.column_controller._open_empty_column_filter_popup(*args, **kwargs)

    def _apply_multi_sort(self, *args, **kwargs):
        return self.column_controller._apply_multi_sort(*args, **kwargs)

    def _update_sort_indicators(self, *args, **kwargs):
        return self.column_controller._update_sort_indicators(*args, **kwargs)

    def _show_col_filter_clear_menu(self, *args, **kwargs):
        return self.column_controller._show_col_filter_clear_menu(*args, **kwargs)

    def _clear_col_filter_by_name(self, *args, **kwargs):
        return self.column_controller._clear_col_filter_by_name(*args, **kwargs)

    def _clear_all_col_filters(self, *args, **kwargs):
        return self.column_controller._clear_all_col_filters(*args, **kwargs)

    def _drop_sort_columns(self, *args, **kwargs):
        return self.column_controller._drop_sort_columns(*args, **kwargs)

def _ask_quarantine_reason(parent, title: str) -> str | None:
    """弹出自定义「移入隔离区」对话框（显式确定/取消按钮，替代 QInputDialog.getText）。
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
