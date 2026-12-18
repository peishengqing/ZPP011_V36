# -*- coding: utf-8 -*-
"""菜单栏组件 — 暗色主题 v43.0
裴哥 2026-06-23
"""
from PySide6.QtWidgets import QMenu
from PySide6.QtGui import QAction
from gui_pyside6.utils.icons import get_icon


class MenuBarComponent:
    """菜单栏组件：创建并设置菜单栏到 MainWindow"""

    def __init__(self, main_window):
        self.mw = main_window
        self._setup()

    def _setup(self):
        menubar = self.mw.menuBar()
        menubar.setObjectName("menuBar")

        # 文件菜单
        file_menu = menubar.addMenu("文件")
        open_action = QAction("打开 Excel", self.mw)
        open_action.triggered.connect(self.mw._select_input_file)
        file_menu.addAction(open_action)

        export_action = QAction("导出当前表格", self.mw)
        export_action.triggered.connect(
            lambda: self.mw.export_controller.export_current_table(
                self.mw.view_model.df, self.mw
            )
        )
        file_menu.addAction(export_action)

        # v43.372：导出列模板设置 —— 勾选导出列/排序/合计行（只影响「导出当前表格」）
        tpl_action = QAction("导出列模板设置…", self.mw)
        tpl_action.triggered.connect(self.mw._show_export_template)
        file_menu.addAction(tpl_action)

        # v44.59：导出 Word 报告（.docx，零新依赖，与 D3 PDF 同源）
        word_action = QAction("导出 Word 报告（.docx）…", self.mw)
        word_action.triggered.connect(self.mw._export_word_report)
        file_menu.addAction(word_action)

        file_menu.addSeparator()
        exit_action = QAction("退出", self.mw)
        exit_action.triggered.connect(self.mw.close)
        file_menu.addAction(exit_action)

        # 分析菜单
        analysis_menu = menubar.addMenu("分析")
        start_action = QAction("开始分析", self.mw)
        start_action.triggered.connect(self.mw._start_analysis)
        analysis_menu.addAction(start_action)

        refresh_action = QAction("刷新净偏差", self.mw)
        refresh_action.triggered.connect(self.mw._recalculate_net_offset)
        analysis_menu.addAction(refresh_action)

        # v43.370：跨月偏差趋势看板 —— 某物料逐月峰值/期末偏差走势（读归档表）
        trend_action = QAction(get_icon("chart", 14), "跨月偏差趋势看板", self.mw)
        trend_action.triggered.connect(self.mw._show_trend_dashboard)
        analysis_menu.addAction(trend_action)

        # v44.59：跨月偏差月度总览（全部物料 + 环比上月）
        overview_action = QAction(get_icon("chart", 14), "跨月偏差总览", self.mw)
        overview_action.triggered.connect(self.mw._show_monthly_overview)
        analysis_menu.addAction(overview_action)

        # v44.39：分析耗时趋势 —— 每次分析快慢 + 与数据量的关系（读 analysis_runs.json）
        time_trend_action = QAction(get_icon("chart", 14), "分析耗时趋势", self.mw)
        time_trend_action.triggered.connect(self.mw._show_analysis_time_dialog)
        analysis_menu.addAction(time_trend_action)

        # v44.58：月报关账 / 一键 PDF / 变更摘要（D2/D3/D4 独立入口，不占看板空间）
        change_summary_action = QAction(get_icon("chart", 14), "月报关账与变更摘要…", self.mw)
        change_summary_action.triggered.connect(self.mw._show_change_summary_dialog)
        analysis_menu.addAction(change_summary_action)

        # 审核菜单
        audit_menu = menubar.addMenu("审核")
        # v44.40：取消「AI 审核」入口（裴哥 2026-12-12「直接把ai审核给他取消了」）。
        # 该按钮实际只跑本地规则分级、从不调用模型（ai_client 未接），名字却叫 AI；
        # 日常已由「自动隔离区 + 自动已读 + 手动已读/移入隔离区」覆盖。
        # 只下掉入口：audit_controller / AIAuditWorker / 证据三表 / 4 列全部保留，
        # 历史 6494 行审核结果与 3 万条归因照常在各看板显示。
        # 原接线（保留备查）：
        #   ai_action = QAction("AI 审核", self.mw)
        #   ai_action.triggered.connect(
        #       lambda: self.mw.audit_controller.run_ai_audit(self.mw.view_model.df))
        #   audit_menu.addAction(ai_action)

        mark_read_action = QAction("批量标记已读", self.mw)
        mark_read_action.triggered.connect(
            lambda: self.mw._batch_mark_selected_read(1)
        )
        audit_menu.addAction(mark_read_action)

        mark_unread_action = QAction("批量标记未读", self.mw)
        mark_unread_action.triggered.connect(
            lambda: self.mw._batch_mark_selected_read(0)
        )
        audit_menu.addAction(mark_unread_action)

        audit_menu.addSeparator()

        rule_center_action = QAction(get_icon("gear", 14), "规则中心（隔离/已读/阈值）", self.mw)
        rule_center_action.triggered.connect(self.mw._open_rule_center)
        audit_menu.addAction(rule_center_action)

        alert_action = QAction(get_icon("bell", 14), "替代料看板", self.mw)
        alert_action.triggered.connect(self.mw._show_alert_dashboard)
        audit_menu.addAction(alert_action)

        # v43.364：翻箱守恒预警看板挪进操作栏「看板」下拉菜单（下级项），
        # 这里不再挂——它和负损/正损/半成品是同一类专项看板，散在两个菜单里找不到。

        audit_menu.addSeparator()

        summary_action = QAction(get_icon("chart", 14), "审核证据汇总（F1）", self.mw)
        summary_action.triggered.connect(self.mw._show_audit_summary)
        audit_menu.addAction(summary_action)

        attrib_action = QAction(get_icon("clipboard", 14), "归因建议清单（F2）", self.mw)
        attrib_action.triggered.connect(self.mw._show_attribution_list)
        audit_menu.addAction(attrib_action)

        # v44.59：审核操作记录 / 审核进度（只读 audit.db 三表）
        activity_action = QAction(get_icon("clipboard", 14), "审核操作记录", self.mw)
        activity_action.triggered.connect(self.mw._show_audit_activity)
        audit_menu.addAction(activity_action)

        # 工具菜单
        tools_menu = menubar.addMenu("工具")
        # v44.58：导入前数据体检（analysis/data_health.py，只读）
        health_data_action = QAction("导入前数据体检…", self.mw)
        health_data_action.triggered.connect(self.mw._show_data_health)
        tools_menu.addAction(health_data_action)

        import_action = QAction("模板导入向导", self.mw)
        import_action.triggered.connect(self.mw._show_import_wizard)
        tools_menu.addAction(import_action)

        benefit_action = QAction("生成PPT报告", self.mw)
        benefit_action.triggered.connect(self.mw._generate_ppt_report)
        tools_menu.addAction(benefit_action)

        # 智能PPT(试用) 子菜单 —— 两个入口走两套完全不同的生成器，需完整分析 Excel
        #   · 分厂版(9页) → core/ppt_trae.py（TRAE 版式，食品/饮料分厂专题，数据实时算）
        #   · 专业版(20+页) → core/advanced_ppt_generator_v2.py（20+ 页深度分析）
        #   · 归藏-Magazine / 归藏-Swiss → 网页版横滑报告（QWebEngineView 渲染，
        #     动态注入版：叙事骨架在 resources/guizang/，数字每次从分析结果
        #     Excel 实时计算，动效库本地内置、断网可用）
        smart_ppt_menu = QMenu("智能PPT(试用)", self.mw)
        smart_simple_action = QAction("分厂版(9页)", self.mw)
        smart_simple_action.triggered.connect(self.mw._generate_smart_ppt_simple)
        smart_ppt_menu.addAction(smart_simple_action)
        smart_pro_action = QAction("专业版(20+页)", self.mw)
        smart_pro_action.triggered.connect(self.mw._generate_smart_ppt_pro)
        smart_ppt_menu.addAction(smart_pro_action)

        smart_ppt_menu.addSeparator()
        guizang_magazine_action = QAction("归藏-Magazine（网页版）", self.mw)
        guizang_magazine_action.triggered.connect(self.mw._open_guizang_magazine)
        smart_ppt_menu.addAction(guizang_magazine_action)
        guizang_swiss_action = QAction("归藏-Swiss（网页版）", self.mw)
        guizang_swiss_action.triggered.connect(self.mw._open_guizang_swiss)
        smart_ppt_menu.addAction(guizang_swiss_action)

        tools_menu.addMenu(smart_ppt_menu)

        alt_action = QAction("备选料管理", self.mw)
        alt_action.triggered.connect(self.mw._toggle_alt_panel)
        tools_menu.addAction(alt_action)

        tools_menu.addSeparator()
        monitor_action = QAction("监控文件夹自动加载", self.mw)
        monitor_action.setCheckable(True)
        monitor_action.setChecked(True)  # 默认开启
        monitor_action.setObjectName("monitor_action")
        monitor_action.triggered.connect(self.mw._toggle_folder_monitor)
        tools_menu.addAction(monitor_action)

        # v43.368：系统设置面板 —— 数据目录等硬编码配置的可视化编辑入口
        settings_action = QAction(get_icon("gear", 14), "系统设置（数据目录…）", self.mw)

        def _open_settings():
            from gui_pyside6.dialogs.settings_dialog import SettingsDialog
            SettingsDialog(self.mw).exec()

        settings_action.triggered.connect(_open_settings)
        tools_menu.addAction(settings_action)

        # v44.58：微信草稿格式配置窗（此前对话框零入口，右键「复制为微信草稿」的格式只能手改 JSON）
        wechat_tpl_action = QAction("微信草稿格式…", self.mw)
        wechat_tpl_action.triggered.connect(self.mw._show_wechat_draft_config)
        tools_menu.addAction(wechat_tpl_action)

        # 历史菜单
        history_menu = menubar.addMenu("历史")
        source_backup_action = QAction("历史源码", self.mw)
        source_backup_action.triggered.connect(self.mw._show_source_backup)
        history_menu.addAction(source_backup_action)

        # 帮助菜单
        help_menu = menubar.addMenu("帮助")
        about_action = QAction("关于", self.mw)
        about_action.triggered.connect(self.mw._show_about)
        help_menu.addAction(about_action)

        help_menu.addSeparator()
        health_action = QAction("系统健康检查", self.mw)
        health_action.triggered.connect(self.mw._show_health_check)
        help_menu.addAction(health_action)
