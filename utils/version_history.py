# -*- coding: utf-8 -*-
"""
ZPP011 生产偏差分析器 — 版本历史集中管理

所有版本号、版本日志均由此文件统一管理，其他模块（GUI、打包脚本等）
通过 import 动态读取，避免硬编码分散。

⚠️ 修改版本号时只需更新本文件，无需改动其他代码。
"""

APP_NAME = "云南达利ZPP011生产偏差分析器"
AUTHOR = "裴盛清"

# 版本列表：最新版本在索引 0
VERSION_HISTORY = [
    {
        "version": "v44.60",
        "date": "2026-12-23",
        "features": """UI 未响应治理三件（日志实锤定位）：
① 监控自动加载 busy 重试去重 + 上限：2026-12-23 日志实锤启动后同一文件被完整
   分析两次（09:17:01 / 09:17:35，15602 行白跑一遍）——_auto_load_from_monitor
   的 3 秒 busy 重试链从不检查"等待期间文件是否已被别的路径加载"，分析一结束
   就又触发一遍。修：每次重试先看当前输入文件与指纹是否已是该版本（是则放弃）；
   重试 10 次（30 秒）仍在忙也放弃并提示，不再无限重试；重新导出（指纹变化）
   不受影响，照常自动加载。
② 跨月归档回填改真·单文件增量：旧版增量是整目录全有全无——数据目录每天多
   一个当天导出，指纹集必然不等，每天首次启动都全量重扫 137 个 Excel
   （12-21/22 日志实锤 140+ 秒，后台线程与主界面抢 CPU）。store 新增
   archive_file_rows 文件级明细表（每文件按 工厂×物料×业务月 的偏差合计），
   backfill 只 parse 新增/改动/消失的文件，聚合改从明细库重建（毫秒级）；
   解析失败的文件不更新指纹、下轮自动重试；归档表重建前先清空，删掉的源文件
   不留残行。趋势看板"回填归档"完成提示区分增量/全量；自动回填线程降
   LowestPriority。老库（v44.59 只有整表指纹）首次升级仍会全量一次写入明细。
③ 标记统计(update_mark_stats)性能：旧实现逐可见代理行 mapToSource 全表扫
   （"全部"下 15602 行 × 每行一次 QModelIndex 创建+映射，一次 150~300ms），
   且挂在 dataChanged/layoutChanged/dataRefreshed/modelReset 四个信号上——
   标已读/切厂/筛选每动一下就整表重算。改：按"集合里的源行问代理可见吗"
   遍历（O(|集合|) 而非 O(可见行数)，口径与全量扫描逐行一致）；MainWindow
   新增 _mark_stats_timer(0) 合并同一事件循环轮内的多次重算请求。
④ 顺手修一个预存 flake（与本次改动无关、字母序也跑不到它前面，如实记）：
   test_set_cache_elapsed_backfills_only_that_run 里两条 record_run 的 id
   = time.time()，Windows 该时钟约 15.6ms 分辨率，连续两条可能同 tick 撞 id
   （2026-12-23 全量实撞一次）；改用显式 now= 错开时间戳 + 断言 id 不同。
【验证】py_compile + pyflakes 改动文件 0 issues；新增 test_file_monitor_controller
   v44.60 四例（已加载放弃/重试上限/空闲照常加载/重导出不受影响）、
   test_monthly_overview 增量回填四例（只重读新文件、删文件清残行、单文件变化
   与全量重建结果一致、坏文件不记忆指纹）、test_mark_stats_perf 四例（新算法与
   逐行扫描口径一致/统计正确/无模型容错）；""",
    },
        {
            "version": "v44.59",
            "date": "2026-12-18",
            "features": (
                "数据深挖六件（全盘扫描第二组）：\n"
                "① 跨月偏差月度总览（新 dialogs/monthly_overview_dialog.py）：从 monthly_archive.db 按\n"
                "   业务月看全部物料排行（本月峰值/期末、上月峰值、环比变化）+ 趋势标签（新增/扩大/收敛/\n"
                "   持平/消失），双击行可跳该物料趋势；核心纯函数 core.monthly_archive.monthly_overview /\n"
                "   overview_months（主键 factory+material_code 分厂列，不混算）。分析菜单加「跨月偏差总览」，\n"
                "   趋势看板顶栏也加「月度总览」按钮；趋势看板 TrendDialog 支持 initial_material 带码进入。\n"
                "② 月度归档增量回填 + 分析后自动回填：store 新增 archive_file_state 表记每个源文件\n"
                "   (mtime_ns,size)；builder.backfill 文件集与指纹都没变且归档有行时 unchanged=True 直接跳过\n"
                "   （force=True 强制全量），回填后写指纹。新增 utils/monthly_auto_backfill.py：分析完成后\n"
                "   后台 QThread 自动 backfill（增量秒回；有变化才 log info；关窗 closeEvent 协作取消）。\n"
                "③ 审核操作记录/审核进度（新 core/audit_activity.py + dialogs/audit_activity_dialog.py）：\n"
                "   只读聚合 audit.db 的 read_status / quarantine_records / deviation_history 三表时间 → 倒序\n"
                "   活动流（已读/未读/隔离/放回/变更）+ 进度计数（已读/未读/隔离中/已放回/变更笔数），可按\n"
                "   类型/关键字过滤并导出 CSV；审核菜单加「审核操作记录」。\n"
                "④ 审核行级快捷键（仅主表聚焦时生效，QShortcut WidgetWithChildrenShortcut）：Alt+J / Alt+K\n"
                "   上/下移当前行、Alt+R 切换选中行已读/未读（全已读→未读，否则→已读）、Alt+Q 切换选中行\n"
                "   移入/取消隔离。\n"
                "⑤ 物料画像联动：底部加「查看跨月趋势」（带物料码打开 TrendDialog）与「查看最近一笔时间线」\n"
                "   （取该物料最近一条 data_id 开偏差时间线；无记录时置灰）。\n"
                "⑥ Word 报告导出（新 core/report_docx.py，零新依赖：zipfile + WordprocessingML）：\n"
                "   与 D3 一键 PDF 同源 —— 摘要（report_pdf._summary_lines：未完结/变更/评分卡）+ Top15 异常\n"
                "   表；文件菜单加「导出 Word 报告（.docx）…」，可传 internal=False 隐藏物料编码、month 过滤。\n"
                "⑦ 测试稳定：定位全量 pytest 热机原生崩溃的泄漏源 —— MainWindow.__init__ 会把监控 2s 定时器\n"
                "   指向真实数据目录，测试只 patch MainWindow 薄壳拦不住控制器的定时器/延迟 singleShot →\n"
                "   5 秒后 _auto_load_from_monitor → _start_analysis 拉起 AnalysisWorker 泄漏 QThread。\n"
                "   修：tests/conftest.py 加 autouse fixture 禁真实目录监控自动加载（test_file_monitor_controller\n"
                "   放行，它自己用 tmp 目录）；product 侧 closeEvent 停监控定时器 + 置 _is_closing，\n"
                "   _scan_monitor_dir/_monitor_try_load/_auto_load_from_monitor 见到 _is_closing 直接放弃。\n"
                "【验证】py_compile + pyflakes 0 issues；新增 test_monthly_overview 5/5、test_audit_activity 4/4、\n"
                "test_report_docx 3/3、test_v4459_wiring 6/6；全量 pytest 1116 passed / 2 skipped / 2 xfailed /\n"
                "4 xpassed（修复泄漏后 0 原生崩溃）；test_dialog_chrome_phase3、test_design_tokens、\n"
                "test_ai_audit_entry_removed 全绿；全量门禁 5/5 EXIT=0。\n"
            ),
        },
        {
            "version": "v44.58",
            "date": "2026-12-18",
            "features": (
                "补四个「核心/对话框早已写好、全仓零入口」的接线（全盘扫描产物，不动既有口径）：\n"
                "① 导入前数据体检弹窗：analysis/data_health.py 早已完成（体检分/逐项问题/HTML 单页 + 单测），\n"
                "   但 gui_pyside6 零引用、只能 CLI。新增 dialogs/data_health_dialog.py（选 Excel 体检、\n"
                "   显示体检分与逐项问题、导出 HTML 体检单、可一键体检当前文件），工具菜单加「导入前数据体检…」。\n"
                "② 月报关账 / 一键 PDF / 变更摘要入口：core.closing（D4 关账状态机）+ core.report_pdf（D3 只读\n"
                "   PDF）+ core.change_summary（D2）+ utils/change_summary_panel.py 都在，但 v43.319 拆掉看板\n"
                "   顶部面板后 attach_change_summary 全仓零调用。新增 dialogs/change_summary_dialog.py 独立\n"
                "   弹窗（月份下拉 / 刷新摘要+三图 / 导出 PDF / 关账），分析菜单加「月报关账与变更摘要…」。\n"
                "③ F3 反馈闭环：audit_evidence 新增 audit_feedback 表（audit_id/data_id/decision accept|reject/\n"
                "   reason/user/created_at）+ write_feedback/get_feedback/get_latest_feedback/feedback_stats；\n"
                "   证据卡加「采纳此建议 / 驳回此建议」（驳回可填原因）；时间线追加 kind=feedback 事件、\n"
                "   feedback_available 翻 True、底部显采纳/驳回计数；审核证据汇总弹窗去掉「F3 未上线」占位，\n"
                "   改为真实显示反馈总数 / 人工采纳率 / 驳回原因分布。\n"
                "④ 微信草稿格式配置窗入口：dialogs/wechat_draft_config_dialog.py 定义完整但零引用；\n"
                "   工具菜单加「微信草稿格式…」。顺带修 3 个必崩 bug：对话框先 _init_ui 后 load 配置导致字段\n"
                "   列表永远空；DEFAULT_CONFIG 带 lambda format_func 导致 json.dump 必失败（新增\n"
                "   _json_safe_config 剥离 callable）；_copy_wechat_draft 现在真的读配置（默认字段未改→原排版\n"
                "   零变化；改过字段才按配置逐字段渲染）。\n"
                "【验证】py_compile + pyflakes（改动文件 0 issues）；新增 test_audit_feedback 7/7、\n"
                "test_v4458_wiring 6/6；test_bcdf_linkage（feedback_available 断言改 True）、\n"
                "test_interaction_controller、test_dialog_chrome_phase3、test_design_tokens、\n"
                "test_ai_audit_entry_removed、test_stray_windows 全绿。全量门禁 ①②④⑤ 绿；③全量\n"
                "pytest 本轮热机触发预存原生 Qt 崩溃（EXIT=3221225477，点 test_row_action_lane 构造\n"
                "控件；单跑 9/9、与新增测试合跑 22/22 全过，与本次改动无关），如实记录待冷机复跑。\n"
            ),
        },
        {
            "version": "v44.57",
            "date": "2026-12-18",
            "features": (
                "修 v44.56 单元格十字准星上线后漏网的崩溃：启用准星后一选格即\n"
                "「程序发生未捕获的异常：CrosshairVHeader.update() takes exactly one\n"
                "argument (0 given)」。根因是本 PySide6 构建里 QHeaderView 子类的\n"
                "QWidget.update() 无参重载被 QAbstractItemView.update(QModelIndex) 遮蔽，\n"
                "无参 self.update() 直接抛 TypeError——v43.328 已在 SortBadgeHeader、\n"
                "RowCheckHeader 各自 override 修好，唯独这次新增的 CrosshairVHeader 漏了。\n"
                "现给 CrosshairVHeader 补同款 update(*args) override（无参→QWidget.update(self)、\n"
                "带 QModelIndex→交父类、其余→QWidget 重载），行为与另两个表头一致，零新增逻辑。\n"
                "【为何旧单测没抓到】test_cell_crosshair 的准星走 selectionModel().currentChanged\n"
                "信号槽，槽内 throw 会被 PySide 吞掉、断言照过，故新增\n"
                "test_crosshair_vheader_noarg_update_does_not_throw 直接调 vh.update()/\n"
                "set_crosshair_row() 暴露异常（修复前必红）。回归 test_cell_crosshair 6/6。\n"
                "【验证】offscreen 探针直调无参 update()：修复前抛、修复后 OK；test_cell_crosshair\n"
                "6/6；冷机全量门禁 5/5 EXIT=0（③全量 pytest 本轮过）。热机重跑 ③ 偶发预存原生\n"
                "flake（_pytest/main.py:384 teardown、EXIT=3221225477，offscreen-Qt worker vs GC，\n"
                "与本次改动无关）；①②④⑤ 两轮全绿。\n"
            ),
        },
        {
            "version": "v44.56",
            "date": "2026-12-18",
            "features": (
                "单元格十字准星：点中某格时高亮其「列头 + 行号」，一眼看清哪一列 / 哪一行\n"
                "（替代料看板「点了个格子却不知是哪列、还容易看错行」，用户选表头+行号\n"
                "十字高亮样式）。沿用表格软件老习惯的十字准星——当前格所在列的列头、所在\n"
                "行的行号道各画一条随当前格移动的半透明主色准星带；不新增列、不改单元格级\n"
                "选中（仍 SelectItems），只在表头/行号道两层叠加，零回归风险。\n"
                "【收口三处、不逐看板接】①列头准星画在 SortBadgeHeader（主表与全部看板共\n"
                "用）：set_crosshair_section + paintEvent 叠一条准星带，画在排序角标/漏斗之\n"
                "下；②行号准星画在新 CrosshairVHeader（enable_row_numbers 装到看板垂直表头）：\n"
                "set_crosshair_row + paintEvent 叠带并重描被盖住的行号；③驱动：本 PySide6 构建\n"
                "view 层 currentChanged/cellEntered 等接不上，改接 selectionModel().currentChanged\n"
                "（鼠标/键盘/setCurrentIndex 都发），由表头 setModel 钩子在模型挂上时自疗接线\n"
                "（看板 enable_row_numbers 先于 setModel），另挂 viewport 事件过滤器兜底（延迟\n"
                "一拍现读 currentIndex）。enable_row_numbers 是所有看板行号栏唯一真源，装上即\n"
                "全看板生效；主表走 RowCheckHeader，在 main_table 显式接一次。\n"
                "【行高保护】enable_row_numbers 换新表头会丢掉原垂直表头的 defaultSectionSize\n"
                "（各看板靠它设 28/36 行高），现换新头前记下、换后搬回，行号道不改行高。\n"
                "【回归】tests/unit/test_cell_crosshair.py 新增 5 例（装表头+幂等、准星随当\n"
                "前格走、失效清零、容错普通表头、同值不重画）；test_row_number_gutter 行高保护\n"
                "例全绿。\n"
                "【验证】py_compile + pyflakes 通过；test_cell_crosshair 5/5、test_row_number_\n"
                "gutter 全绿；全量门禁 EXIT=0。\n"
            ),
        },
        {
            "version": "v44.55",
            "date": "2026-12-18",
            "features": (
                "文件夹监控自动加载修复（真修「导出 → 启动程序不自动加载」）+ ARC-003 收口。\n"
                "【①根因：基线策略把「新导出」当「已处理」】_seed_monitor_baseline 此前\n"
                "每次启动都无条件把监控目录里**最新**文件登记为已加载，且「已加载」\n"
                "指纹只在内存、不落盘——结果是 2026-12-18 实测「08:48 导出、08:50 启动，\n"
                "什么都没加载」：最新文件正是刚导出的那份，被当成已处理跳过。现改为\n"
                "**跨会话指纹落盘**（~/.zpp011_audit/monitor_state.json，与 last_import.json\n"
                "同目录约定，最多留 50 条按 mtime 去旧）：启动 _load_monitor_state 恢复，\n"
                "最新文件与上次会话处理过的相同 → 静默跳过；不同（新导出/重导出）→\n"
                "交给原有扫描逻辑按 5 秒延迟自动加载；首次运行（无落盘）仍按最新文件\n"
                "为基线，避免首次启动即触发一次分析。落盘点在 mark/加载成功处，读取点\n"
                "在 seed；缺失/损坏一律按首次运行处理（不阻塞启动）。\n"
                "【②ARC-003 收口：删掉 MainWindow/DataController 的同名监控副本】拆分前\n"
                "迁到 FileMonitorController 后没清旧副本，MainWindow/DataController 各留\n"
                "一套 _monitor_*（_monitor_dir 还写错了、中间多了个空格），导致消费方\n"
                "（分析完成/失败路径、view_manager）读到的「自动」标记/回滚集合与扫描逻辑\n"
                "不是同一份。现全删，MainWindow 加 5 组**属性代理**统一指向控制器；构造\n"
                "时自建的死定时器（设了 interval 从没接 timeout，菜单开关启停的正是它）\n"
                "现接 timeout→_scan_monitor_dir，扫描统一由本控制器驱动。\n"
                "【③失败回滚落盘】main_window / view_manager 分析失败路径原来的\n"
                "_monitor_loaded/pending.discard 改走控制器 forget_fingerprint(key)（撤销\n"
                "并落盘），否则失败文件会留在跨会话记忆里、重启后被当成「已处理」跳过。\n"
                "【④数据目录热更新】设置面板保存目录后调控制器 refresh_monitor_dir()\n"
                "（重取 get_data_dir + 清稳定性缓存），下个扫描周期即用新目录——旧行为\n"
                "弹窗承诺「下周期生效」实际要重启才生效；select_input_file 的默认目录也\n"
                "统一改走 get_data_dir（原硬编码带空格的错误路径）。\n"
                "【回归】tests/unit/test_file_monitor_controller.py 新增 4 例（落盘/恢复\n"
                "/失败回滚落盘/热更新重置缓存），现 14/14。\n"
                "【验证】py_compile + pyflakes 通过；file_monitor 测试 14/14；全量门禁\n"
                "（克隆叠放）EXIT=0。\n"
            ),
        },
        {
            "version": "v44.54",
            "date": "2026-12-18",
            "features": (
                "完整报告后台导出接线 + 依赖声明纠偏（一项真功能修复 + 三件小件）。\n"
                "【①完整报告导出真正后台化】export_controller.export_full_analysis_\n"
                "background 此前把 do_analysis_v2 直接在 UI 线程同步跑、只靠\n"
                "processEvents 维持重绘（大文件时界面明显卡顿，取消也只在\n"
                "processEvents 间隙才生效），而同仓库 gui_pyside6/workers/\n"
                "report_workers.py 的 _FullReportWorker 早就写好却零使用。现接上：\n"
                "分析跑在独立 QThread，progress/finished_ok/failed 走信号回主线程；\n"
                "取消按钮接 request_cancel（协作式取消）；开工置 _heavy_busy、线程\n"
                "finished（成功/失败/取消都发）时复位，防与再次分析并发抢 GIL；\n"
                "对话框 setAutoClose/AutoReset(False)，避免 100% 先自动关闭；\n"
                "QProgressDialog.closeEvent 会内部触发 canceled，用 done 标志吞掉\n"
                "结果关闭时的误报。口径差异一处：净偏差开关从硬编码 True 改读\n"
                "get_net_offset_enabled()（默认开），与主分析一致——关掉开关后\n"
                "重导出的报告不再与主分析口径不一致。\n"
                "【②回归】tests/unit/test_export_full_background.py 新增 3 例（假\n"
                "worker 替真线程）：成功路径（worker 参数、完成后回调\n"
                "on_full_report_done、_heavy_busy 复位、引用释放）、取消路径（只记\n"
                "warning 不弹错误框）、失败路径（错误框带 detail + 日志 error）。\n"
                "【③测试白名单清空】test_dialog_chrome_phase3 的 APPLY_TODO 原列的\n"
                "三个「待删副本」弹窗文件早已删除，清空白名单。\n"
                "【④依赖声明纠偏】requirements.txt / tests/requirements-test.txt：\n"
                "pandas 加上限 <4（3.0 改过 DataFrame 迭代语义与 astype(errors)\n"
                "签名，v44.42/v44.50 各踩过一次）；numpy 下限 1.21→1.26（pandas 3\n"
                "要求）；README 的 Python 3.13 改为 3.11+（本机实测 3.11.9，\n"
                "pyproject 下限 3.10）。\n"
                "【验证】py_compile + pyflakes 通过；新测试 3/3；全量门禁\n"
                "（克隆叠放）EXIT=0。\n"
            ),
        },
        {
            "version": "v44.53",
            "date": "2026-12-16",
            "features": (
                "工程治理收尾（死模块归档 + 看板入口去重），均不改业务口径。\n"
                "【①死模块归档】4 个零功能引用模块移出仓库、本地保留在 _archive/：\n"
                "utils/data_inspection.py（137 行，全仓库零引用）、gui_pyside6/services/\n"
                "undo_redo_service.py 与 smart_search_service.py（各约 180 行，仅有自身\n"
                "模块级单例、无任何调用方）、core/scheduled_report.py（159 行，\n"
                "ScheduledReportScheduler 无实例化点）。核实链：全仓库 import 引用 +\n"
                "tests/ 引用 + importlib/getattr 动态引用 + __init__.py 再导出 +\n"
                "config 启用项，五项全空才归档；主窗口链 import 冒烟通过。\n"
                "【②看板入口去重】dashboard_controller 的 _show_neg_loss_dashboard 与\n"
                "_show_pos_loss_dashboard 原为 93% 相同的复制件（各约 50 行：取数 +\n"
                "27 列白名单逐字一致 + DashboardShell 组装），抽两个公共方法收敛：\n"
                "_prepare_board_sub(extra_cols) 取数裁列（未读看板同源白名单 +3 状态列，\n"
                "一并复用）、_assemble_shell_board(board_key/window_title/shell_title/\n"
                "content_cls/status_subject/sub) 统一组装顺序（attach_shell 必须在\n"
                "set_content 之前，控件位置契约保留在注释里）。两方法各剩 try + 两次\n"
                "调用，口径判定仍在各自 Content 类里（NegLossContent._core_mask /\n"
                "PosLossContent._core_mask），零行为改动；_BOARD_CANDIDATES 收口为\n"
                "类常量并同步更新文件头的白名单纪律注释（原注释「刻意不抽」的顾虑在\n"
                "白名单逐字一致的三者间不成立，已在注释中说明边界）。\n"
                "【③数据卫生（不进代码）】~/.zpp011_audit/ 10 份手工备份留最近 3 份，\n"
                "删 7 份 9-19~11-7 旧备份（约 92MB）+ 9-6 的 _recovery_needed.flag\n"
                "（全仓库零代码引用）。\n"
                "【验证】py_compile + pyflakes + 主窗口/控制器 import 冒烟通过；\n"
                "全量门禁（克隆叠放）EXIT=0。\n"
            ),
        },
        {
            "version": "v44.52",
            "date": "2026-12-16",
            "features": (
                "工程健康小件（三件，均纯工程不影响业务逻辑）。\n"
                "【①README 刷新】「当前版本」从 v44.10（2026-11-20）更新到 v44.51；\n"
                "业务看板由 8 类改 9 类并补「自动包偏差看板」一行（绝对值>10kg 口径）；\n"
                "近期版本摘录表补 v44.37/v44.39/v44.41/v44.42~v44.50/v44.51；开发与测试\n"
                "一节补 v44.41 起测试与门禁自动隔离用户目录的说明。\n"
                "【②新增 .gitattributes】* text=auto（文本入库归一 LF、签出仍按平台\n"
                "core.autocrlf），防止协作者关掉 autocrlf 后 CRLF 混进提交；bat/cmd/ps1\n"
                "保持 CRLF，png/jpg/ico/db 声明二进制。注意未用 eol=lf——仓库 blob 本就是\n"
                "LF、工作树 351 个 .py 是 CRLF（autocrlf=true 转换），强制 eol=lf 会让\n"
                "这些文件全部显示为已修改（phantom diff）。\n"
                "【③.gitignore】config/ui_state.json（运行时 UI 状态，last_viewed_factory\n"
                "等，每台机器不同）加入忽略，git status 不再一直挂着它。\n"
                "【验证】git status 无 phantom diff（仅预期三个文件变动）。\n"
            ),
        },
        {
            "version": "v44.51",
            "date": "2026-12-14",
            "features": (
                "工程治理（两项）+ 修复版本史。\n"
                "【①静默吞错治理】gui_pyside6/main_window.py 共 34 处 except 静默 pass 改走\n"
                "模块级 _log_swallow：P1（数据处理/界面刷新/配置导入/待人工归因，可吞但必须留痕）\n"
                "记 warning，P2（状态推断/日志输出/清理收尾，无害路径）记 debug，一律 exc_info 带栈。\n"
                "纪律：只改 except 块体（pass -> _log_swallow(...)），不动块外逻辑与原有行内注释；\n"
                "清单 30 处之外新增的 4 处（_record_cache_elapsed/_on_factory_changed/\n"
                "_startup_factory×2）一并按同规则治理；helper 自身的 guard 仍保留静默 pass\n"
                "（日志绝不能成为新的失败源）。改后 AST 验证：除该 guard 外无残留静默吞错。\n"
                "【②pyflakes 还债】全量消息从 168 条降到 13 条：清掉约 60 个文件的未使用 import、\n"
                "3 个无占位符 f-string、lint 工具自身的缺失 import；剩余 13 条全是\n"
                "「local variable assigned but never used」判断项（analyzer 10 个 style 局部变量\n"
                "被同模块另一函数按名引用、audit_status_delegate 的 badge、sap_pull 的 label、\n"
                "测试里的 result），删除会引入运行时 NameError，按纪律保留不删。\n"
                "【③修复版本史】v44.42 条目字符串里的裸换行（d75c486 提交时带进去的）会导致\n"
                "import utils.version_history 即 SyntaxError、程序启动崩溃，本次恢复 \\n 转义并\n"
                "把该条目移回列表头（「最新版本在索引 0」的约定）；另 v44.43~v44.50 六个提交\n"
                "漏登记版本史，本次一并补齐。\n"
                "【教训】本版本的两项工程改动曾被中间会话的 checkout 连带吞掉（未提交改动\n"
                "与对方的选择性 add 冲突），已按原始治理清单重做；后续工程改动应及时提交落盘。\n"
                "【验证】py_compile + pyflakes 全绿（main_window/analyzer 单文件 0 消息）；\n"
                "相关测试 + 全量门禁（克隆叠放）EXIT=0。\n"
            ),
        },
        {
            "version": "v44.50",
            "date": "2026-12-14",
            "features": (
                "新增：自动包偏差看板加「净偏差数量(kg)」「净偏差率(%)」两列（净口径列贴毛口径列的\n"
                "列位惯例），数据取主表 analyzer 净偏差抵消结果（未配对时=偏差数量本身），看板只展示\n"
                "不重算，缺列显示空白；_HEADER_ALIAS 补「净偏差数量(kg)」映射（v44.44 同款坑：表头带\n"
                "单位、主表列名不带，不映射取不到键整列空）；列顺序记忆自带容错，老顺序的新列殿后。\n"
                "【回归】自动包看板测试列下标 +2，新增 3 例（两列展示/缺列空白/导出映射）。\n"
            ),
        },
        {
            "version": "v44.49",
            "date": "2026-12-14",
            "features": (
                "修复：未读概览「偏差超10kg」条目计数改只数 _read==0 的未读口径——原先数全部\n"
                "偏差>10kg 行，标完已读数字纹丝不动（用户实测）；缺 _read 列（旧数据路径）退回\n"
                "总数；合计仍按全部入选行（不随已读变动）。条目标注改「未读·偏差超10kg」。\n"
                "【回归】新增 tests/unit/test_auto_package_unread_stats.py 6 例（未读数/全已读归零/\n"
                "缺列退回/合计不随已读/空表/标注文案）。\n"
            ),
        },
        {
            "version": "v44.48",
            "date": "2026-12-14",
            "features": (
                "重构：联动登记抽共用函数并推广——gui_pyside6/utils/locate.py 加\n"
                "link_stash_accept(dialog, main_window)（登记 _link_return_board 再 accept()，\n"
                "从 v44.47 自动包专用的 _accept_with_recall 抽出）；替代料×2、偏差率预警×2、\n"
                "隔离区、未投料共 6 个模态看板入口接入；双击入口语义改「定位成功才登记+关窗」\n"
                "（定位失败留在看板看 toast）。test_drill_workshop 结构护栏断言扩到 5 个模态看板\n"
                "全入口。\n"
            ),
        },
        {
            "version": "v44.47",
            "date": "2026-12-14",
            "features": (
                "修复：联动清除后弹回看板——从自动包看板双击定位/右键下钻到主表后，点横幅「清除」\n"
                "只还原了主表筛选、看板不会回来。根因：召回靠主窗口 mw._link_return_board（非模态\n"
                "看板让位时经 handoff_to_main→_stash_board 登记），而自动包看板是模态 exec()+accept()，\n"
                "关窗前从没登记。修复：新增 _accept_with_recall()——locate_row/drill_to_workshop 成功后\n"
                "先登记 self 到 _link_return_board 再 accept()；清除联动时\n"
                "_clear_link_drilldown→_recall_stashed_board show() 弹回，看板内筛选/排序/已读状态\n"
                "原样保留（关窗只是隐藏不销毁）；main_window 为 None（测试）时跳过登记不崩。\n"
                "【回归】新增 test_link_recall_stash。\n"
            ),
        },
        {
            "version": "v44.46",
            "date": "2026-12-14",
            "features": (
                "新增：自动包偏差看板加「已读」列 + 状态筛选。用户反馈「没有已读未读，我不知道状态」：\n"
                "表格新增「已读」列（插在「是否自动包」前，导出同源，显示由内部列 _read 的 0/1 转中文，\n"
                "缺失按未读）；顶部加「状态」下拉（未读/已读/全部），默认未读——看板就是看还没看的，\n"
                "标记已读后该行被筛走、切「已读/全部」可回看；标记后 _sync_read_to_all_rows 把 _read\n"
                "同步进 _all_rows（加载时的独立副本，主表改 _read 不会自动跟过来）；修 _fill_table\n"
                "筛空不重置 rowCount 的残留。\n"
                "【回归】新增 3 例（默认未读显示/状态筛选/标记后同步），列下标常量随表头更新。\n"
            ),
        },
        {
            "version": "v44.45",
            "date": "2026-12-14",
            "features": (
                "修复：看板表格物理行与数据源脱钩（用户实测两条，同源）。①点列头排序乱套：\n"
                "setSortingEnabled(True) 只挪物理行、self._rows 不动，后续标记已读(iloc[r])/双击定位/\n"
                "右键下钻全作用错行——关掉假排序改数据层预排：新增「排序」下拉（默认 |偏差数量| 降序，\n"
                "另有升序/订单日期新→旧），排完再填表，行号映射永远正确（与主表 v44.13 同款思路）。\n"
                "②选中多行只能已读一行：缺 ExtendedSelection（Ctrl/Shift 多选无效）+ 右键\n"
                "idx.row()==row 把选区过滤成点击那行——补 ExtendedSelection，右键改为点在选区里标记\n"
                "全部选中行、点在选区外只标记该行。\n"
                "【回归】新增 4 例（关假排序/默认降序/三种排序序/多选批量已读 3 行全生效）。\n"
            ),
        },
        {
            "version": "v44.44",
            "date": "2026-12-14",
            "features": (
                "修复：导出偏差数量整列空白。根因：记录键是主表列名「偏差数量」，导出按表头名\n"
                "「偏差数量(kg)」取值，_HEADERS 别名映射只在显示时用、导出漏掉 → pandas 取不到键\n"
                "整列 NaN。新增 build_export_rows() 统一映射（表头名->记录键），显示/导出同源；\n"
                "_on_export 改用该函数。【回归】导出「偏差数量(kg)」必须为 10.19 而非 NaN。\n"
            ),
        },
        {
            "version": "v44.43",
            "date": "2026-12-14",
            "features": (
                "新增：自动包偏差看板接入主表联动。双击看板行 -> locate_row 定位主表 + 联动钻取\n"
                "（link_source=自动包偏差），成功后关窗；右键菜单新增「下钻该车间」（复用\n"
                "drill_to_workshop，与偏差率预警看板同款）。修复批量/右键标记已读抛\n"
                "'list' object has no attribute 'columns'：self._rows（list[dict]）经 _rows_as_df()\n"
                "转 DataFrame 后再传 build_data_id/snapshot_*；controller 保列补齐\n"
                "data_id/原表行号/_read/fingerprint/净偏差数量（联动定位+快照所需）。\n"
                "【回归】新增 2 用例（双击联动/标记已读不崩）。\n"
            ),
        },
        {
            "version": "v44.42",
            "date": "2026-12-13",
            "features": (
                "新增：自动包偏差看板——自动包类物料（物料名称含「自动包」）的偏差数量绝对值 > 10kg 的视图。\n"
                "【口径】自动包 = 物料名称含「自动包」的散货食物类物料；偏差数量由主表 bias_calculator 统一算出；只看绝对值 > 10kg（正负偏差都算），与翻箱守恒看板（投入产出净含量KG守恒差额）无关。\n"
                "【改动】新增 gui_pyside6/dialogs/auto_package_deviation_dialog.py（看板：口径说明 + 车间筛选 + 行级表格 + 导出 + 列顺序持久化；纯函数 compute_auto_package_deviation_rows 供看板与左栏计数共用（单一口径来源，避免数与板对不上）。主表列与表头名对齐（主表「偏差数量」显示为表头「偏差数量(kg)」）。\n"
                "【工程注意】本环境实测：pandas 3.0.2 的 DataFrame 迭代会 yield 列名而非行、PySide6 下 QTableWidget.setItem 不会自动增加行、pandas 3.0 的 astype 要求显式 errors 参数——看板按同款做法显式转记录、先 setRowCount、astype(errors='ignore')。\n"
                "【回归】tests/unit/test_auto_package_deviation_dialog.py 7 例（正/负偏差绝对值口径、边界 10、车间筛选、空数据/缺列、看板行数与纯函数口径一致）。\n"
            ),
        },
        {
            "version": "v44.41",
            "date": "2026-12-13",
            "features": (
                "修复：测试不再触碰真实用户目录——conftest 在 import 期把用户目录整体重定向到\n"
                "一次性沙箱，并支持 ZPP011_LOG_DIR 控制日志目录；冒烟脚本与门禁自带同一层隔离；\n"
                "新增路径隔离回归测试。\n"
                "【背景】2026-12-12 实证：在仓库根目录直接跑过一个只在 fixture 里 patch 了\n"
                "core.read_status.DB_PATH 的测试，它照样连上了真实的 ~/.zpp011_audit/audit.db——\n"
                "core/quarantine_manager.py、core/audit_evidence.py 等是 `from core.read_status import DB_PATH`\n"
                "按值抄的路径，patch 不到；这类「import 期定死用户目录路径」的全仓库有十几处，\n"
                "逐个 patch 不可能可靠。唯一可靠的做法是先把「用户目录」整体挪走。那次连接未写入\n"
                "数据，但测试日志混进了真实的 logs/<日期>.log。\n"
                "【改动】\n"
                "1. tests/conftest.py：import 期**无条件覆盖** HOME/USERPROFILE/APPDATA/LOCALAPPDATA\n"
                "   到 TEMP 下的一次性沙箱（zpp011_pytest_home_*），ZPP011_LOG_DIR 默认指到沙箱日志目录；\n"
                "   会话结束释放沙箱内的日志 handler 与审核库连接、删除沙箱并清理超期残留沙箱。\n"
                "   无条件覆盖而非 setdefault：调用方传来的用户目录一律不信任。\n"
                "2. core/logger.py：支持 ZPP011_LOG_DIR 环境变量（默认仍为相对路径 \"logs\"，\n"
                "   行为完全不变），测试/门禁用它把日志指到沙箱。\n"
                "3. tools/gui_smoke_offscreen.py：脚本自身隔离用户目录与日志目录（README 允许单独运行它，\n"
                "   不依赖门禁或调用方），结束清理沙箱。\n"
                "4. tools/pre_push_gate.py：给 ③pytest ④F01 ⑤GUI 冒烟三个子进程套同一层用户目录隔离，\n"
                "   门禁本身不依赖每个子环节记得做。\n"
                "5. tests/unit/test_profile_isolation.py（新增，3 例）：①全仓库用户目录推导出的路径常量\n"
                "   （语法树扫描 + 手工登记的间接推导/按值抄送项 + 调用时解析函数）都落在系统临时目录内；\n"
                "   ②子进程验证调用方指到的诱饵目录不会被写入。\n"
                "【验证】仓库工作树与沙箱克隆各跑新测试 3 例全绿；克隆上改动前/改动后对照（同一诱饵目录）：\n"
                "改动前 2 例失败且诱饵目录被写入（真实审核库、ZPP011 配置目录），改动后 3 例全绿、\n"
                "诱饵目录无新增。\n"
            ),
        },
        {
            "version": "v44.40",
            "date": "2026-12-12",
            "features": (
                "下线：取消「AI 审核」入口（浅取消，代码与历史数据全部保留）。\n"
                "【背景】裴哥 2026-12-12 问「我的ai审核是不是并没有生效」，查证后确认：\n"
                "①「AI 审核」按钮实际只跑本地规则分级（AIAuditWorker），从不调用模型——\n"
                "ai_client 实例化后从未被调用；②ai_client 本身是通的（Agnes 免费额度，\n"
                "实测单条调用成功并给出具体建议），但批量审核经 model_router 路由到 \n"
                "glm-4.5，而本机 models.json 里没有该模型（只有 GLM-5.3-Flash / \n"
                "agnes-3.0-flash），抛「模型未配置」后**静默降级为本地 Mock**——日志只\n"
                "写「批量审核异常，降级逐条 Mock」，界面看不出来，这正是「看着能跑、\n"
                "实际没效果」的原因。③结论：与其保留一个不调模型却叫 AI 的按钮，\n"
                "不如直接下掉。裴哥确认「直接把ai审核给他取消了」，并补充日常工作已由\n"
                "「自动隔离区 + 自动已读 + 手动已读/移入隔离区」覆盖。\n"
                "【改动】浅取消——只下线两个入口，一行业务代码、一行数据都不删：\n"
                "①审核菜单去掉「AI 审核」动作（menu_bar.py，接线注释保留备查）；\n"
                "②左栏去掉「AI审核结果」导航行（left_panel.py）。audit_controller / \n"
                "AIAuditWorker / 结果弹窗方法 / 证据三表 /「审核结果 + 归因 3 列」\n"
                "全部保留——历史 6494 行审核结果与 3 万条归因照常在各看板显示，\n"
                "凭据卡（F1 证据汇总）与归因清单（F2）也能继续查历史。\n"
                "【为什么不深取消】深清要动数据预处理（恢复已读/隔离区/审核结果）与\n"
                "两个看板的列布局，且会让历史审核数据不再显示；收益为零。\n"
                "【同步】tools/gui_smoke_offscreen.py 左栏导航 10→9 行；\n"
                "tests/unit/test_stray_windows.py 去掉「AI 审核结果」入口（它已不是入口）。\n"
                "【新增回归测试】tests/unit/test_ai_audit_entry_removed.py 4 例：审核菜单无\n"
                "「AI 审核」、左栏无「AI审核结果」、方法与 F1/F2 入口仍在、历史审核结果\n"
                "列经数据预处理照常恢复到主表。\n"
                "【验证】4 例通过；沙箱全量门禁见提交记录。\n"
            ),
        },
        {
            "version": "v44.39",
            "date": "2026-12-12",
            "features": (
                "新增：分析耗时显示 + 分析耗时趋势；顺带修好「重置筛选」的既有隐患。\n"
                "【需求】裴哥 2026-12-12：分析耗时显示一下，然后添加个（耗时）趋势分析；\n"
                "确认要看的是「分析耗时趋势」（每次分析的耗时与数据量走势）。\n"
                "【改动一：耗时显示】状态栏常驻「分析」标签从「分析：手动 12-12 16:19」\n"
                "扩成「分析：手动 12-12 16:19 · 耗时 2.6 秒」——取 0.1 秒精度，\n"
                "不足一分钟不取整秒（分析通常两三秒，取整就全挤成「2 秒/3 秒」）；\n"
                "同时把计时精度从「整秒 mm:ss」换成同一套格式（进度条旁的计时仍是 mm:ss，\n"
                "那是给长时间运行看的）。\n"
                "【改动二：趋势看板】新增「分析耗时趋势」（core/analysis_run_history.py +\n"
                "gui_pyside6/dialogs/analysis_time_dialog.py + widgets/clickable_label.py）：\n"
                "每次分析自动记一笔（耗时 / 行数 / 触发方式 / 来源文件 / 版本）到\n"
                "~/.zpp011_audit/analysis_runs.json（最多 500 条，先写临时文件再原子替换）；\n"
                "完整报告缓存（Sheet6~10 + Excel）那一段单独计时，跑完补到同一条记录上，\n"
                "看板里能分开看「主分析」和「完整报告」。\n"
                "看板内容：顶部一行摘要（最新耗时、比上次快/慢多少、近期均值与走势）→\n"
                "走势图（柱=分析耗时左轴、最后一条换色；线=行数右轴；虚线=平均）→\n"
                "明细表（旧→新可切最近 20 / 50 次 / 全部，每万行耗时换算后不同数据量也能比）。\n"
                "两个入口：点状态栏那个「分析」标签（ClickableLabel，只保留 objectName，\n"
                "主题 QSS 照旧生效）、「分析」菜单 →「分析耗时趋势」。\n"
                "出图沿用项目惯例（matplotlib），但走 Figure + Agg 面向对象接口、在后台\n"
                "QThread 里画：不用 pyplot、不改全局后端——GUI 线程那边可能正挂着 qtagg。\n"
                "耗时记录是纯附属信息：读、写、出图任何一步失败都吞掉，绝不影响分析本身。\n"
                "【改动三：重置筛选】裴哥问要不要一起修——修。原实现把 DataFrame 推给\n"
                "data_controller.on_data_changed()，而那是 Phase-3 遗留路径：它会把主表模型\n"
                "换成裸 DataFrameModel，绕过排序 / 列头筛选 / 行颜色；分析过一批之后\n"
                "`_cached_input_df` 为 None，还会走进 on_data_changed(None) 里\n"
                "「先置 None 再访问 .data_loaded」的 AttributeError。主表实际由\n"
                "source_model + proxy_model 驱动，「恢复原表」= 清掉 proxy 上的残留筛选\n"
                "（clearHeaderFilters），不需要换模型。\n"
                "【顺手修两处】format_seconds(59.96) 原会显示「60.0 秒」，按分钟进位为\n"
                "「1 分 00 秒」；走势图横轴末位标签会与倒数第二个叠在一起、平均线标注被\n"
                "折线与柱顶数字压住，一并调整（标注挪到左上并加同底色衬底、柱顶数字上移\n"
                "2pt、末位刻度独占）。\n"
                "【新增回归测试】tests/unit/test_analysis_time_trend.py 24 例：耗时格式化\n"
                "边界（含 59.96 进位）、记录落盘与上限截断、缓存耗时只回填本次那条、\n"
                "汇总走势、出图是合法 PNG（6 点 / 40 点两种规模）、看板明细与空态、\n"
                "可点标签、状态栏耗时文案、菜单入口、点标签打开看板、记录失败不影响分析，\n"
                "以及重置筛选不换模型 / 分析后不抛 AttributeError。红绿双向确认：把重置筛选\n"
                "的旧实现放回去，两个用例立刻红（含真实 AttributeError）。\n"
                "【验证】相关测试 41 例通过；沙箱全量门禁见提交记录。\n"
            ),
        },
        {
            "version": "v44.38",
            "date": "2026-12-12",
            "features": (
                "修复：变动提醒「旧值」全是（无旧值）——启动后首次分析把审核基线刷成当前值。\n"
                "【报障】裴哥 2026-12-12：变动提醒 39 行，旧值列全是「（无旧值）」，\n"
                "净偏差数量「前 / 后」两列还一模一样。\n"
                "【取证】审核库副本（只读）：这 39 行对应的 deviation_history 明明记着\n"
                "真实旧值（实际数量 400→401、净偏差数量 0→1），读时间停在 12-10，\n"
                "说明这些变动至今没被确认；可 read_status 里它们的基线已经等于新值，\n"
                "备注基线更是五万多行全是 NULL。\n"
                "【根因】两段代码合起来造成的：①init_db 每次程序启动都把「空备注」基线\n"
                "统一改成 NULL（2026-07-30 的旧逻辑）；②restore_read_status 的「老记录\n"
                "没基线就静默建基线」把「备注基线为 NULL」也算成没基线，于是每次启动后\n"
                "的第一次分析都用当前值把整条基线重写一遍。变动在内存里检测到了、历史表\n"
                "也记下了真实旧值，可库里的基线同时变成了新值；变动提醒显示时重新读库\n"
                "比对，已经比不出差异，旧值取不出来。更糟的是这些没确认的变动再分析一次\n"
                "/ 重启一次就直接消失（副本里这种「检测到、没确认、基线却已是新值」的\n"
                "记录累计两千多条）。\n"
                "【改动】\n"
                "①建基线只补「确实缺」的项（gui_pyside6/services/read_status_service.py）：\n"
                "数量 / 产量 / 净偏差基线原样写回；备注基线分两种——从未建过基线的老记录\n"
                "取当前备注（与旧行为一致），有数量基线、只是备注为空的，空本身就是它的\n"
                "基线，补成空串，不再用当前备注顶掉。\n"
                "②旧值只读回落：基线已经比不出差异时（存量行），变动提醒从变动历史表里\n"
                "取同一行同一字段最近一次的真实旧值补上，不写库、不改基线。\n"
                "③顺手把重复计算的历史基线序列提到前面共用。\n"
                "【新增回归测试】tests/unit/test_baseline_wipe_on_launch.py 6 例：真实\n"
                "临时库、不打桩，按「上次审核 → 程序重启（空备注基线被改成 NULL）→ 新\n"
                "数据进来」的真实顺序走；含报障现场（基线必须还是 400 / 0，旧值取得到、\n"
                "再分析一次仍在）、从没建过基线的老记录照旧静默建基线、只缺产量一项时\n"
                "其余基线不动、基线备注为空时新写备注要被检测到、存量行旧值回落历史、\n"
                "回落不写库。先红后绿：未修复代码上库里的基线被刷成 401 / 1（就是报障\n"
                "现场），备注变动也被吞掉。\n"
                "【验证】相关测试 46 例通过；沙箱全量门禁见提交记录。\n"
            ),
        },
        {
            "version": "v44.37",
            "date": "2026-12-12",
            "features": (
                "修复：任务栏里那几个「ZPP011」小窗口——偏差率预警看板里没父窗口的筛选行。\n"
                "【报障】裴哥 2026-12-12：这个小窗口还是有（任务栏缩略图：一个白色空窗\n"
                "带竖线、「车间」小控件、「全部 ▾」下拉、「组件物料类型：」一行、\n"
                "「半成品分类：」一行，标题都是 ZPP011）。\n"
                "【取证】只读枚举运行中进程的顶层窗口：这 5 个都没有 owner（所以各占一个\n"
                "任务栏按钮），尺寸 656×519 / 136×55 / 169×67 / 216×67 / 292×67，内容\n"
                "正是车间分隔线、车间标签、车间下拉、料别+组件物料类型行、半成品分类行。\n"
                "全量测试挂探针再抓：偏差率预警看板一打开就冒这 5 个，与报障截图一一对应。\n"
                "【根因】偏差率预警看板从 v43.397 起有一批筛选行「只创建、不进可见布局」\n"
                "（对齐隔离区的两行筛选），它们根本没有父窗口；set_data 又按数据列存在性\n"
                "对它们调 setVisible(True)——对一个没有父窗口的控件来说，这就是 show()\n"
                "一个独立顶层窗口，标题取程序名「ZPP011」。与 v44.17 / v44.22 / v44.32\n"
                "修的 setParent(None) 不是同一条路径：那些是「把可见控件摘离父窗口」，\n"
                "这里是「给从未有过父窗口的控件调 show」。\n"
                "【改动】\n"
                "①看板里给未摆放的筛选行一个隐藏的停放容器 _unplaced（挂在看板下），\n"
                "孤儿布局装进承载控件再挂进去；它们怎么 setVisible 都只在容器里面，\n"
                "不可能再漏成窗口（gui_pyside6/dialogs/deviation_warning_dialog.py）。\n"
                "②主窗口状态栏「列头筛选」标签：原来先 show 再挂进状态栏，中间那一瞬也是\n"
                "独立窗口；改成先挂后 show（gui_pyside6/main_window.py）。\n"
                "③结论条副标题：同样先入布局再定显隐（gui_pyside6/components/dialog_chrome.py）。\n"
                "【新增回归测试】tests/unit/test_stray_windows.py 6 例：真实主窗口 + 全局\n"
                "事件过滤器，把「没有父窗口、带标题栏的普通控件窗口」当游离窗口抓，连一闪\n"
                "就被收回的瞬时窗口也算；覆盖偏差率预警看板（列全 / 列缺两种形态）、主窗口\n"
                "30 个看板 / 弹窗入口逐个打开（每个入口前重灌数据、必须真的开出窗口）、\n"
                "主窗口启动本身、结论条副标题。先红后绿：未修复代码上偏差率预警看板冒出的\n"
                "正是报障那 5 个（车间标签 / 车间下拉 / 半成品分类行 / 料别行 / 分隔线），\n"
                "6 例全红；修复后 6 例全绿。\n"
                "【验证】相关测试 46 例通过；沙箱全量门禁见提交记录。\n"
            ),
        },
        {
            "version": "v44.36",
            "date": "2026-12-12",
            "features": (
                "修复：变动提醒双击跳不到主表；新增「显示完整订单」。\n"
                "【报障】裴哥 2026-12-12：变动提醒跳转主看板或者显示完整订单。\n"
                "【根因】主表 data_id 是四段式「工厂|订单日期|流程订单|物料编码」，\n"
                "变动提醒弹窗双击却拿表格里的「日期|流程订单|物料编码」三段拼回去\n"
                "找主表，永远对不上 → 每次都提示「主表中未找到该记录」。即使对上，\n"
                "主表当前筛选把这一行挡住时也只是关掉弹窗，主表里什么也看不到。\n"
                "【改动】①双击 / 右键「定位到主表对应行」：用变动记录里完整的\n"
                "data_id，走与其它看板同款的定位 + 联动钻取链路（横幅可清除），\n"
                "主表筛到「该订单的该物料」；联动前挂着的「未读/已读」筛选挡住它\n"
                "时本次放开，仍被别的条件挡住时只按订单 + 工厂 + 物料重建；筛选\n"
                "落定后把这一行选中。②新增「显示完整订单」按钮 + 右键菜单：按该\n"
                "条的流程订单打开完整订单，数据取该工厂整片（live_full_df），不受\n"
                "当前筛选影响；变动提醒弹窗不关闭，看完接着处理下一条。\n"
                "_apply_link_drilldown 新增可选 drop_keys（缺省不剔除，其它看板\n"
                "行为不变）。\n"
                "【新增回归测试】tests/unit/test_audit_change_jump.py 11 例（含\n"
                "驱动真实弹窗的双击 / 按钮 / 右键菜单）。先红后绿：未修复代码上\n"
                "双击后弹窗不关、弹窗里没有完整订单按钮。\n"
                "【验证】相关旧测试 106 例通过；沙箱全量门禁 EXIT=0。\n"
            ),
        },
        {
            "version": "v44.35",
            "date": "2026-12-12",
            "features": (
                "修复：run_pyside6.bat 闪退——关主窗口后进程残留、占着\n"
                "单实例锁。\n"
                "【报障】裴哥 2026-12-12：双击 run_pyside6.bat 控制台一闪\n"
                "就没，窗口不出。\n"
                "【取证】有一个残留进程占着单实例管道 ZPP011-single-instance，\n"
                "主窗口早已关闭。新进程连上旧实例、发 ACTIVATE 后自行退出\n"
                "（单实例保护的设计），旧实例却无窗可弹。\n"
                "【根因】替代料看板是无父窗口的独立窗口。它开着时关主窗口，\n"
                "Qt 不认「最后一个窗口已关」；再关看板时 Qt 请求退出，但\n"
                "未读概览的 _open_board 紧接着把自己重新显示出来，这次退出\n"
                "被 Qt 取消 → 主窗口、看板都没了，事件循环继续跑。真窗口\n"
                "平台与纯 Qt 小实验均已复现（离屏平台此前没测到「看板关后\n"
                "弹窗复活」这一步）。\n"
                "【改动】新增 utils/app_lifecycle.py：①主窗口 closeEvent 走\n"
                "完即退出进程——quit() 关掉全部窗口并退出事件循环（含看板\n"
                "的嵌套模态循环）；quit() 被放弃（有窗口拒绝关闭 / app.exec\n"
                "未运行）则 2 秒后 exit(0)；10 秒退出看门狗兜底。②单实例\n"
                "改握手：旧实例主窗口可见则提到前台回 KEEP，已不可见则回\n"
                "QUIT 并让位退出；新实例只有收到 QUIT 才接着启动。管道名\n"
                "可用环境变量 ZPP011_SINGLE_INSTANCE_NAME 改写（测试 /\n"
                "沙箱用）。未读概览 _open_board：主窗口已关时不再把自己\n"
                "显示回来。\n"
                "【握手时序】Windows 命名管道写完立刻关闭，对端有概率读\n"
                "不到（实测 3 次丢 2 次）——发完消息的一端保持连接，直到\n"
                "对端读完并断开。\n"
                "【新增回归测试】tests/unit/test_app_lifecycle.py 19 例\n"
                "（握手、让位、强制退出、看门狗、未读概览、真实启动入口\n"
                "端到端 4 例）。先红后绿：未修复代码上端到端 zombie 场景\n"
                "进程残留 exit 97。\n"
                "【验证】真窗口平台：报障路径关主窗口当场退出；残留实例遇\n"
                "新启动回 QUIT 并释放锁；沙箱全量门禁 EXIT=0。\n"
            ),
        },
        {
            "version": "v44.34",
            "date": "2026-12-12",
            "features": (
                "修复：替代料按「净偏差率 + 10% 阈值」判预警——配对后不再被原始\n"
                "偏差率钉在预警/看板里。\n"
                "【报障】裴哥 2026-12-12：添加为替代料后不会重算（切工厂回退已由\n"
                "v44.33 修复；本条是同一次报障里剩下的判据问题）。\n"
                "【口径】裴哥 2026-12-12 拍板：替代料行按组净偏差率判偏差率预警；\n"
                "替代料看板只列组净偏差率绝对值 ≥ 阈值的替代料行；其余行照旧看\n"
                "原始偏差率。\n"
                "【根因】判据只看单行原始偏差率：替代料一正一负互相顶替后，原始\n"
                "偏差率不反映订单真实偏差（实测两种面粉 −52.87% / +127.29%，配对后\n"
                "组净偏差率 7.18%）。旧规则下配对后这两行仍计偏差率预警，还因\n"
                "「原始偏差率 > 阈值 或 净偏差数量非零」新进替代料看板（同一对料\n"
                "27 个订单，一次多出 54 行）。\n"
                "【改动】core/threshold_config 新增 effective_rate_series（替代料行\n"
                "取组净偏差率，其余取原始偏差率），dev_alert_mask 改用它；除零钳位\n"
                "排除只作用于原始偏差率。core.alert_monitor.filter_alt_alerts 改为\n"
                "|组净偏差率| ≥ 阈值（阈值留空读配置）。data_frame_model 的颜色筛选\n"
                "计划不再手抄判据，直接调 dev_alert_mask；逐行版同口径。主表橙色 /\n"
                "KPI / 看板 / 未读队列随之同变。缺「净偏差率(%)」列时退回原始偏差率\n"
                "（旧行为不变）。\n"
                "【新增回归测试】tests/unit/test_alt_net_rate_criteria.py 14 例\n"
                "（先红后绿：改口径前 12 例失败，改后全过）。\n"
                "【验证】真实数据（7212 行，当前配对）：订单 300557699 偏差率预警\n"
                "4→2 行、替代料看板 2→0 行；全表偏差率预警 1002→966、替代料看板\n"
                "255→50（退出的 205 行分属 100 个组，净偏差率最大 9.26%、中位\n"
                "1.96%）；另有 13 行组净偏差率确 ≥10% 的替代料行开始计预警；沙箱\n"
                "全量门禁 EXIT=0。\n"
            ),
        },
        {
            "version": "v44.33",
            "date": "2026-12-12",
            "features": (
                "修复：添加为替代料后「不会重算」——切工厂把重算结果打回旧快照。\n"
                "【报障】裴哥 2026-12-12：添加为替代料后不会重算。\n"
                "【取证】12:31:58 配对落盘、主表已算出净偏差（212.46/是）；\n"
                "12:33:38 切了一次工厂（config/ui_state.json 被改写），随后\n"
                "两行被打回添加前的 -1043.21 / 1255.67 / 否。\n"
                "【根因】analysis_controller.factory_data 是「分析完成那一刻」\n"
                "按工厂切好的快照：替代料重算只改主表当前这一片、不回写缓存；\n"
                "切工厂又从缓存回填主表 → 刚算好的结果被旧快照覆盖。连带两处：\n"
                "看着单厂视图加配对，其他厂的订单根本没重算；快照切在自动已读\n"
                "之前，之后落在主表上的已读标记切一次工厂即丢失。\n"
                "【改动】主表那一份数据永远是它所显示范围的最新状态：\n"
                "1) data_controller 新增 _sync_factory_cache / live_full_df /\n"
                "commit_full_df，切工厂前先把主表写回缓存；2) 替代料重算一律\n"
                "按全量算，算完按工厂重新切分缓存（空配对分支同）；3) 分析收尾\n"
                "整份铺主表时置 _view_factory=None，收尾切厂以它为准重新切分。\n"
                "切工厂本身仍不做任何规则重算（v44.05 口径不变）。\n"
                "【新增回归测试】tests/unit/test_factory_cache_sync.py 8 例\n"
                "（先红后绿：修复前即失败，修复后全过）。\n"
                "【验证】真实数据探针（7212 行）：添加后切「全部/食品厂/饮料厂」\n"
                "两行均保持 212.46/是，已读标记不再丢；py_compile+pyflakes 相对\n"
                "基线零新增；沙箱全量门禁 EXIT=0。\n"
                "【顺带纠正】v44.32 条目此前误排在 v44.31 之后，VERSION_HISTORY[0]\n"
                "实为 v44.31（标题栏/审核证据记的版本号因此停在 v44.31）；本次\n"
                "起恢复「最新在索引 0」。\n"
            ),
        },
        {
            "version": "v44.32",
            "date": "2026-12-12",
            "features": (
                "修复：任务栏刷出大量 ZPP011 小窗口（控件重建泄漏）。\n"
                "【报障】点击 ZPP011 后小窗口一个叠一个，任务栏 160×28 级小窗口\n"
                "堆满（12 个可见顶层窗口，无 owner）。\n"
                "【根因】筛选/半成品分类/参数/导入预览等控件在**高频重建**时走\n"
                "`takeAt→setParent(None)→deleteLater`：setParent(None) 立刻让旧\n"
                "控件变成独立顶层窗口（默认标题 ZPP011、进任务栏），deleteLater\n"
                "延迟到下一事件循环才销毁——每批重建一拍内这批顶层窗口就堆满任务栏\n"
                "（v44.22 已修 filter_panel/semi_content/tag_multi_select/rule_preview_widget\n"
                "等，但 auto_read_rule_dialog/import_wizard_dialog 残留裸 deleteLater\n"
                "未一并清理，构成残余泄漏点）。\n"
                "【改动】统一纪律：setParent(None) 后先 hide() 掐掉可见性再 deleteLater()\n"
                "（auto_read_rule_dialog.py:_clear_params；import_wizard_dialog.py:\n"
                "mapping_widgets；其余高频重建点保持 v43.147/v44.17 原写法）。\n"
                "【验证】py_compile+pyflakes+pytest 全量（942 passed）+F01 闭合自检 +\n"
                "GUI 冒烟（offscreen 16 项）端到端 PASS。\n"
                "验证：在沙箱干净克隆中跑完整门禁 EXIT=0，942 passed 全绿，修复前后未\n"
                "破坏既有行为。\n"
                "【补记】提交 ed2be31 时本条目漏了收尾引号，version_history.py 语法\n"
                "报错、程序启动即崩；392aa4a 已修正（当时门禁跑在写本条目之前，\n"
                "并未覆盖到这个错误）。\n"
            ),
        },
        {
            "version": "v44.31",
            "date": "2026-12-12",
            "features": (
                "修复：未读概览数字不实时/回跳——主表两份数据分叉根治。\n"
                "【报障】裴哥 2026-12-12：未读概览没有实时更新。\n"
                "【根因】主表存在两份数据：source_model（实际显示）与\n"
                "view_model.df，标记已读的两类管道各改各的：A 类\n"
                "（mark_rows_read_by_ids / 变动提醒弹窗 _sync_main_read_status /\n"
                "audit_controller）只改 source_model 不回写 view_model.df；B 类\n"
                "（替代料/偏差率预警看板的 _sync_main_df）读 view_model.df 改完\n"
                "整表 setDataFrame 推回 source_model。offscreen 探针实测：A 标\n"
                "5 行后 B 一推，A 的标记被旧副本整体冲掉——概览数字回跳/不实时。\n"
                "这正是 _get_master_df 注释里记载过的「两份分叉」隐患的写入侧。\n"
                "【改动】两端堵口：1) A 类三处标记后同步回写 view_model.df\n"
                "（mark_rows_read_by_ids / _sync_main_read_status /\n"
                "audit_controller.batch_mark_read）；2) B 类两处（alert_dialog /\n"
                "deviation_warning_dialog 的 _sync_main_df）改读唯一权威副本\n"
                "_get_master_df()（source_model 优先）。\n"
                "【新增回归测试】tests/unit/test_master_df_sync.py 2 例：\n"
                "A 标记→B 推回→标记存活 + 弹窗计数就地刷新（含 v44.06 变动\n"
                "提醒掩码排除隔离区行的口径断言）；AI 审核标记→看板推回不复活。\n"
                "验证：py_compile+pyflakes 零新增；相关测试 11 例全过；全量门禁\n"
                "见提交说明。"
            ),
        },
        {
            "version": "v44.30",
            "date": "2026-12-12",
            "features": (
                "修复：变动提醒把「已提醒未处理」当新变动，每次导入都重复弹、\n"
                "重复写历史（裴哥 2026-12-12 拍板口径：只报新变动）。\n"
                "【取证】deviation_history 50,555 条里 54%（27,416 条）是同一\n"
                "差异被反复写入的重复记录；同一行同一字段连续两次标记中 67%\n"
                "前后值完全相同。根因三层：①翻未读不落库、库里基线停在旧值，\n"
                "每次分析都把「基线 vs 当前」的差异重新算一遍，系统没有『这条\n"
                "已提醒过』的记忆；②旧去重实现（v43.x 落库查重）被\n"
                "get_deviation_history_batch 的查询层打断——_chunked_load 按\n"
                "第一列 data_id 折叠结果，每行最多留一条（DESC 遍历被覆盖后\n"
                "留下的还是最旧一条），去重基本没生效；③落库 str(None) 把缺失\n"
                "旧值存成字符串 'None'，读回与 None 比对永远不等。\n"
                "【口径（裴哥选定）】同 (data_id, field) 上一条历史 old/new 完全\n"
                "相同 → 「已提醒未处理」：行仍翻未读、仍在变动提醒看板，但不\n"
                "重复写历史、不重复计入提醒；old 或 new 任一不同 → 新变动，\n"
                "照常留痕并提醒。重新标已读后基线更新，行为不变。\n"
                "【改动】1) core/read_status.py：重写 get_deviation_history_batch\n"
                "（按 (data_id, field) 取 MAX(id) 那条，old/new 一起比对）+ 落库\n"
                "None→NULL 归一（_norm_store）+ 单条/批量落库都带防重护栏\n"
                "（批量返回实际写入序号）；2) read_status_service：restore 与\n"
                "同会话重算两条路径都只对新变动发提醒/留痕，新增\n"
                "_post_audit_new 列，无新变动时记 info「无新变动（已提醒未处理\n"
                "N 条）」；3) get_audit_changes 每条带 is_new；4) 变动提醒弹窗\n"
                "表格加「状态」列（新变动 / 已提醒未处理）。\n"
                "【验证】新增 tests/unit/test_change_alert_new_only.py 9 例\n"
                "（core 去重 6 + 服务层 3：首报新变动/同数据二报不再计/继续变\n"
                "重新计）+ 既有变动检测相关 25 例全过；弹窗表格在 GUI 冒烟\n"
                "⑰ 覆盖。真实库首次运行时，历史遗留的 'None' 旧值记录可能\n"
                "一次性补一条 NULL 形态记录，其后去重生效。"
            ),
        },
        {
            "version": "v44.29",
            "date": "2026-12-12",
            "features": (
                "修复：提交通前门禁在本机不可运行（解释器硬编码指向不存在的 venv）。\n"
                "【现状】tools/pre_push_gate.py 的 PYFLAKES_PY/TEST_PY 默认值硬编码\n"
                "两台旧机器的绝对路径（.workbuddy envs/default 与\n"
                "hermes-agent\\venv）。本机 hermes venv 已不存在 → ③pytest、\n"
                "④F01 闭合自检、⑤GUI 冒烟三个环节直接崩；②pyflakes 还能靠\n"
                ".workbuddy 环境撞对。换机即崩的隐患正是《ZPP011_优化方案\n"
                "_20261128.md》方向二点名的问题，本次落地修复。\n"
                "【改动】两个解释器默认改为 sys.executable（当前解释器），\n"
                "ZPP011_PYFLAKES_PY / ZPP011_TEST_PY 环境变量覆盖保留，\n"
                "多环境机器行为不变。配套：本机开发环境补装\n"
                "pytest-cov 7.1.0 / pytest-mock 3.17.0（此前 pytest.ini 的\n"
                "--cov 参数让 python -m pytest tests/ 直接报错，README 的\n"
                "测试命令在本机不可用）。\n"
                "【验证】git 克隆沙箱（用户目录重定向）里跑修复后的完整门禁：\n"
                "五环节 py_compile+pyflakes(动态基线)+pytest 全量+F01+GUI 冒烟\n"
                "端到端 PASS。"
            ),
        },
        {
            "version": "v44.28",
            "date": "2026-12-12",
            "features": (
                "修复：文件夹监控把 Excel/WPS 锁文件当数据文件，空转刷日志。\n"
                "【报障】正主文件在 Excel 里打开期间，日志每 ~24 秒重复一轮\n"
                "「📥 监控到新文件 → ⚠️ 文件仍被占用，暂未加载：~$ZPP011_….xlsx」\n"
                "（实测 2026-12-11 日志 78 次，09:55~10:26 不间断）。\n"
                "【根因】~$ 开头是 Excel/WPS 打开文件时的 owner 锁文件，与正主\n"
                "文件同名同后缀、且打开期间 mtime 最新。_scan_monitor_dir 只取\n"
                "「mtime 最新的一个」，于是锁文件永远排第一：排队 → 被占用重试\n"
                "6 次 → 放弃 → 下一轮再来；正主文件被永久遮住排不上。\n"
                "【改动】file_monitor_controller._is_monitor_accepted_file 对\n"
                "「~$」前缀直接返回 False（owner 锁文件固定该前缀）；正主文件的\n"
                "占用重试逻辑不动。v43.388 的 mark_file_loaded 指纹机制管的是\n"
                "「同一文件重复提示」，管不到锁文件这个不同路径，两者互补。\n"
                "【新增回归测试】test_file_monitor_controller 3 例：~$ 被过滤器\n"
                "拒绝 / 锁文件永不排队不刷日志 / 锁文件存在时正主文件照常排队。\n"
                "验证：py_compile + pyflakes 0 issue；test_file_monitor_controller\n"
                "8/8 通过。"
            ),
        },
        {
            "version": "v44.27",
            "date": "2026-12-11",
            "features": (
                "性能：替代料明细（Sheet2）构建提速约 230 倍，单次分析从 25~70 秒\n"
                "降到 1 秒量级。\n"
                "【取证】从应用日志解析 31 次分析记录：「Sheet2-替代料明细」一步\n"
                "每次占总耗时 96%~99%（如 11-28 为 54.5s 中占 53.2s、12-11 为\n"
                "24.7s 中占 24.1s）。v43.225/v43.233 两轮优化只缩小了订单集合\n"
                "（_target_orders），循环体仍是「每个订单 × 每个物料组 × 3 次\n"
                "pandas 布尔过滤」——替代料物料多为常见料，目标订单几乎等于全量\n"
                "订单（实测 6,716 行 / 1,164 订单 / 74 组配对下 291 订单 × 64 组\n"
                "= 18,624 次组合、5.6 万次 pandas 调用 ≈ 19.5s），时间全耗在\n"
                "pandas 调用开销上，不在数据量上。\n"
                "【改动】analysis/excel_builder/sheet2_alt.py 匹配主循环改为\n"
                "「反查表 + 逐订单一次线性扫描挂桶」：①建表阶段对每个**不同的**\n"
                "组件物料描述/编码一次性判定其精确/包含/编码包含的配对物料\n"
                "（_exact_desc/_sub_desc/_sub_code 三张反查表），把「包含判定」\n"
                "从循环体挪出；②每订单一次线性扫描把行号挂到\n"
                "{物料: (精确行, 包含行, 编码行)} 桶上；③取行时按\n"
                "精确→包含→编码取第一个非空桶的首行，与原 _match_rows 的三级\n"
                "匹配、组内 iloc[0] 逐条语义一致；④自配对守卫（v43.168）原样\n"
                "保留（仍比 (编码,描述) 键）。兼容性细节：pandas 3 起 astype(str)\n"
                "对 NaN 保留缺失值不再转 'nan' 串，编码反查表只对 str 实例建键，\n"
                "与原 .str.contains(na=False) 行为一致（等价性用例实测覆盖）。\n"
                "【等价性验证】新旧实现（git HEAD 原版动态加载）对真实数据\n"
                "（6,716 行 / 1,164 订单 / 74 组）输出逐格一致（116 行 alt_df\n"
                "equals + alt_order_mat 集合相等）；5 组边界用例（同订单重复行\n"
                "自配对、编码列 NaN、空串描述、三级降级、订单号 int/str 混型）\n"
                "全部一致。基准：19.51s → 0.085s（232 倍）。\n"
                "【新增回归测试】test_sheet2_worst_case_pairing_performance：\n"
                "100 订单 × 10 组全命中最坏情形 <2s（旧实现跑不进该阈值），\n"
                "守住「不回退到逐组合 pandas 过滤」的底线。\n"
                "验证：py_compile + pyflakes 零新增；全量 pytest 927 通过（沙箱\n"
                "隔离环境）；F01 闭合自检通过；GUI 冒烟 25/25 通过。"
            ),
        },
        {
            "version": "v44.22",
            "date": "2026-12-02",
            "features": (
                "修复任务栏堆满「ZPP011」160×28 小窗口（控件泄漏）。\n"
                "【报障】任务栏一排 N 个 ZPP011 小窗口（12/2 09:06 截图）。\n"
                "【根因】多处筛选控件重建走 takeAt→setParent(None)→\n"
                "deleteLater：setParent(None) 立刻让旧控件变成独立顶层窗口\n"
                "（默认标题 ZPP011、进任务栏），deleteLater 要等下一拍事件\n"
                "循环才销毁——半成品分类按钮在筛选/数据刷新时高频重建，\n"
                "每批都放出一拍可见的顶层小窗口堆满任务栏。v44.17 已修\n"
                "filter_panel/semi_content 两处，本次补齐其余 5 处同款：\n"
                "alert_dialog 半成品筛选复选框重建 ×2（:535/:678）、\n"
                "deviation_warning_dialog _build_semi_buttons（:774，最高频）、\n"
                "tag_multi_select _clear_host（:362）、\n"
                "rule_preview_widget remove_row（:106）。修法同款：\n"
                "setParent(None) 后先 hide() 掐掉可见性再 deleteLater，\n"
                "防任务栏堆积且不破坏 v43.147 防残影本意。\n"
                "验证：py_compile+pyflakes+pytest+GUI冒烟通过。"
            ),
        },
        {
            "version": "v44.21",
            "date": "2026-12-01",
            "features": (
                "修复「加替代料后已读记录被翻成未读」的回归 bug。\n"
                "【报障】完整订单弹窗添加替代料配对（v44.20）后，替代料\n"
                "行重算净偏差 → restore_read_status 的 v43.380 净偏差基线\n"
                "比对把「净偏差变了」误判为审核后数据被改动 → _read=0\n"
                "翻未读 + 进变动提醒。但净偏变化是程序按替代料抵扣算出\n"
                "的，不是源数据被改，不该翻未读。\n"
                "【改动】1) read_status_service.restore_read_status 新增\n"
                "check_net_change 参数（默认 True，导入路径行为完全不变：\n"
                "源数据重导入后净偏差真变了仍翻未读）；False 时跳过净\n"
                "偏差变更检测，qty/note/yield 三项检测不动。\n"
                "2) export_controller.recalculate_net_offset 两个分支\n"
                "（空配对 / 有配对）改传 check_net_change=False——重算只\n"
                "改净偏差列，已读保持已读。\n"
                "【新增回归测试】tests/unit/test_recalc_net_no_unread_flip.py\n"
                "3 例：默认口径净偏变化仍翻未读（钉死导入路径不变）/\n"
                "重算路径仅净偏变保持已读零留痕 / 重算路径实际数量真变\n"
                "仍翻未读（开关不误伤其余检测）。\n"
                "验证：3 例回归 + 全量门禁 py_compile+pyflakes+pytest+F01\n"
                "+GUI冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.20",
            "date": "2026-12-01",
            "features": (
                "完整订单弹窗：底部新增「➕ 添加为替代料配对（选中2行）」\n"
                "+ 表格新增「订单类型」列。\n"
                "【场景】弹窗里对照出同订单的替代料两行（如 10000123 益海金融\n"
                "专用油脂 ↔ 100000147 欧洲混合植物油脂），直接就地建配对，\n"
                "不用回主表再选中两行右键；「订单类型」列（ZPFX/ZPxx）\n"
                "补足订单属性，与翻箱守恒口径对齐。\n"
                "【改动】1) full_order_dialog 表格改保留 self._table/self._rows，\n"
                "底部按钮行加「添加为替代料配对」：选中恰好 2 行且物料编码\n"
                "不同 → 提取 (工厂, 编码, 名称)（工厂/编码/名称候选兜底与主表\n"
                "右键入口同口径）；已配对（alt_pairs.json 存在同编码对）→\n"
                "提示已存在不重复写；否则转交 alt_controller.show_add_from_rows\n"
                "dialog 走既有核对弹窗（交换 A/B + 添加写库），成功 toast 提示。\n"
                "2) 展示列新增「订单类型」（主表既有列名，行上如实展示）。\n"
                "3) 测试新增 4 例：候选提取/行数不足/已存在拦截/成功路径。\n"
                "验证：test_full_order_dialog 12 例 + 全量门禁 py_compile+\n"
                "pyflakes+pytest+F01+GUI冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.19",
            "date": "2026-12-01",
            "features": (
                "完整订单弹窗横幅目标物料显示「名称（编码）」。\n"
                "【改动】1) FullOrderDialog.__init__ 新增 target_name 参数，"
                "有名称时横幅显示「白砂糖（60000001）」式样，无名称回落纯编码；"
                "判定口径不变，仍按物料编码匹配。\n"
                "2) main_window._show_full_order 取物料名称（候选兜底"
                "物料名称/物料描述/物料）传入弹窗。\n"
                "验证：test_full_order_dialog 8 例（新增横幅名称断言）+ "
                "offscreen GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.18",
            "date": "2026-12-01",
            "features": (
                "主表右键新增「📜 查看完整订单」（全组件口径，纯查看）。\n"
                "【业务场景】某订单+物料没有耗用数据时，分不清是「漏投」还是\n"
                "「本来就不用投」（裴哥 2026-12-01 提出）。SAP 导入的是订单全\n"
                "组件行，本功能按「流程订单」从主表拉出该订单全部物料行，对照即可。\n"
                "【改动】1) 新增 dialogs/full_order_dialog.py：FullOrderDialog\n"
                "（结论横幅 + 物料行表格 + 口径标注；目标物料命中行黄色高亮；\n"
                "按 流程订单 列分组，缺失时回退 data_id 4 段式取第 3 段；列名走\n"
                "data_frame_model 同款候选兜底）；横幅判定=目标物料在清单且定额>0\n"
                "→ 漏投嫌疑（绿）；定额=0 → 不用投（蓝）；不在清单 → 不用投（蓝）。\n"
                "2) main_window._show_context_menu 查看区加「📜 查看完整订单」条目\n"
                "+ _show_full_order(row_data) 转发（取 流程订单/物料编码，缺时从\n"
                "data_id 4 段取第 3/4 段兜底）。\n"
                "【口径边界】本视图 = 本次 SAP 导入范围内该订单的物料行，导入\n"
                "范围外的行不显示（弹窗底部有标注）。\n"
                "验证：py_compile + pyflakes 通过 + 新增 tests/unit/\n"
                "test_full_order_dialog.py 7 例 + offscreen GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.17",
            "date": "2026-12-01",
            "features": (
                "变动提醒「旧值缺失」占位符 + 提示语，区分数据缺失与程序故障。\n"
                "背景：净偏差基线（snapshot_net_qty）v43.380 才引入，本机历史\n"
                "80% 已读记录无基线；无基线/首次录入的行走兜底分支 old_value=None，\n"
                "弹窗与导出显示空白，容易被误读为程序没取到值。\n"
                "【改动】仅显示层三处（main_window._show_audit_changes_dialog）：\n"
                "1) 弹窗填表旧值 None → 显示\"(无旧值)\"占位（新值保持空）；\n"
                "2) 导出 xlsx 旧值 None → 写\"(无旧值)\"，与弹窗同口径；\n"
                "3) 弹窗顶部 tip 提示语补一句：\"旧值列显示(无旧值)表示该记录无\n"
                "基线快照或为首次录入，属数据缺失而非故障\"。\n"
                "数据源 get_audit_changes 的 old_value=None 语义不动，不污染\n"
                "排序/标记已读等下游逻辑。\n"
                "【连带清理】unread_dashboard.py 移除 e2bb73b 筛选迁移遗留的未用导入\n"
                "QGroupBox/QVBoxLayout（gate 动态基线拦截项，属 v44.17 同窗技术修复）。\n"
                "验证：py_compile + pyflakes 通过 + offscreen GUI 冒烟 25 项通过 +\n"
                "全量 pytest 912 passed。"
            ),
        },
        {
            "version": "v44.16",
            "date": "2026-11-28",
            "features": (
                "看板「列顺序设置」对话框（方案B）+ 两处 UI 体验修复。\n"
                "【列顺序设置 - 方案B 对话框】针对「列多时拖表头不准」，新增\n"
                "dialogs/column_order_dialog.py：列出全部列 + 上移/下移/置顶/置底 +\n"
                "恢复默认，确定后持久化。看板侧新增模块级 open_board_column_order() 与\n"
                "BoardLayoutManager.apply_column_order()（读-改-写，互不影响其它看板），\n"
                "neg/pos 走 BaseBoardContent、semi 走 SemiContent，各自挂「列顺序」按钮 +\n"
                "set_data 末尾恢复已存顺序 + 拖表头即时保存（与 quarantine/unfed 同款\n"
                "board_layouts.json）。主表走 column_controller._open_column_order_dialog\n"
                "（复用既有 __order__ 落盘，与「隐藏/显示列」对话框同一持久化字段，互不\n"
                "冲突）+ main_table 工具栏「列顺序」按钮。新增 tests/unit/\n"
                "test_column_order_persistence.py 4 例（对话框调序/恢复默认/应用落盘/编排）\n"
                "+ 把新转发纳入 test_column_controller_split.py 薄壳白名单；列控制器 6 例、\n"
                "看板回归 75 例、弹窗门禁 69 例全绿。\n"
                "【任务栏堆积修复】回收看板 QDialog 的最小化按钮：v43.336 曾给 26 个顶层\n"
                "弹窗统一追加 WindowMinMaxButtonsHint，Windows 上带最小化按钮的顶层窗口会\n"
                "被任务栏各出一个独立按钮；看板非模态多开 + 让位隐藏不销毁，导致任务栏被\n"
                "「ZPP011」刷屏。现 _present_board 改为只保留最大化（WindowMaximizeButtonHint）、\n"
                "去掉最小化按钮。\n"
                "【筛选日志降噪】_on_filter_panel_changed 改为只在筛选条件真正变化时才打\n"
                "debug（加 _last_filter_log 去重），消除同一条件（恒 _read_status=未读）被\n"
                "反复触发时刷屏几十条。验证：py_compile 通过 + offscreen GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.15",
            "date": "2026-11-28",
            "features": (
                "看板架构去重 + 死代码清理（技术债专项）。\n"
                "【死代码清理 -5127 行】删除看板旧架构死代码簇：dashboard_manager.py\n"
                "（ARC-003 拆分前旧副本）+ NegLoss/PosLoss/Semi 三个 DashboardDialog\n"
                "（自 v43.334/335 迁 DashboardShell+Content 后即零引用）+ 2 个死测试。\n"
                "另清理根目录残留（归档 14 个一次性产物/调试脚本、删 backups 快照\n"
                "8.5MB、nul 残骸、pytest 生成物与旧日志）。\n"
                "【看板 Content 去重】新增 widgets/base_board_content.py，把 neg/pos\n"
                "两看板 45+ 共通方法（筛选 mask/表格交互/已读与隔离同步/导出/列头筛选）\n"
                "上提，看板差异收口在唯一抽象点 _core_mask(df)；NegLossContent\n"
                "1320→62 行、PosLossContent 1343→95 行；新增 _extra_filter_terms\n"
                "（额外筛选维度）/ _status_message（状态条文案）钩子 + 净偏差数量 300ms 防抖。\n"
                "semi 看板经评估保持独立（与 neg/pos 差异本质性，强行统一是伪抽象）。\n"
                "验证：每阶段 py -3.11 全量 pytest 912-913 passed / 0 failed +\n"
                "GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.14",
            "date": "2026-11-24",
            "fixes": (
                "修复变动提醒「净偏差数量(后)」等数值列排序错乱（裴哥 2026-11-24\n"
                "截图：13.37 排在 -134.84 前、256.0 夹在 -25.47 与 -26.05 之间）。\n"
                "根因：v44.13 加的列头排序走 QTableWidget 默认字典序，而 _populate\n"
                "把数值列写成字符串（str(float)），负数/小数按字符比必然乱。\n"
                "修法：模块级新增 _NumericSortItem(QTableWidgetItem)，重写 __lt__\n"
                "（能转 float 按数值比，转不了回退字符串，显示文本原样不动）；\n"
                "_populate 的 4 个数值列（旧值/新值/净偏差前/净偏差后）改用该类，\n"
                "其余文本列（日期/车间/订单/物料/变更字段）保持原样。\n"
                "验证：新增 tests/unit/test_audit_changes_num_sort.py 回归；\n"
                "全量 pytest + GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.13",
            "date": "2026-11-24",
            "fixes": (
                "修复变动提醒弹窗表格不能排序（裴哥 2026-11-24）。根因：本项目\n"
                "PySide6/Qt6 下 QTableWidget.setSortingEnabled(True) 的内部\n"
                "「sectionClicked → 自动排序」连接不可靠（同款坑项目里其他表格\n"
                "都靠显式连接绕过），变动提醒弹窗只调了开关没接信号，点列头无反应。\n"
                "修法：_show_audit_changes_dialog 里显式连\n"
                "header.sectionClicked → 自管 handler（升/降切换 + table.sortItems\n"
                "+ setSortIndicator）；排序状态存闭包，_populate 重填表后恢复排序，\n"
                "标记已读刷新不丢排序。QTableWidget.sortItems 整行移动，UserRole\n"
                "存的 remaining 索引跟随 item，双击定位/标记已读不错位（已实测）。\n"
                "验证：py_compile+pyflakes+全量 pytest+GUI 冒烟 25 项通过；\n"
                "offscreen 实测显式连接后升降序切换与 UserRole 跟随均正确。"
            ),
        },
        {
            "version": "v44.12",
            "date": "2026-11-23",
            "fixes": (
                "修复所有 Qt.Popup 浮层搜索框打不进中文（裴哥 2026-11-23：\n"
                "列头筛选/各面板搜索框一直只能打英文和拼音）。根因：Qt.Popup\n"
                "窗口默认不被激活，Windows 输入法候选框不弹，键盘事件绕过 IME\n"
                "直接落到 QLineEdit → 只出拼音字母。v43.251 只设了\n"
                "WA_InputMethodEnabled + setFocus，方向错在没激活窗口。\n"
                "修法（Windows 下 Qt.Popup+QLineEdit 公认解法）：三处浮层在\n"
                "popup.show() 后补 popup.activateWindow()，并在搜索框 textEdited\n"
                "后再激活一次（删空重输否则又失效）。覆盖：主表列头筛选\n"
                "column_controller.py、各看板共用 column_filter.py、多选下拉\n"
                "tag_multi_select.py。\n"
                "验证：py_compile + pyflakes + 全量 pytest + GUI 冒烟 25 项通过；\n"
                "真机 IME 效果需裴哥在搜索框敲中文确认（offscreen 无法模拟 IME）。"
            ),
        },
        {
            "version": "v44.11",
            "date": "2026-11-23",
            "fixes": (
                "修复变动提醒「净偏差数量(后)」与主表净偏差不符（裴哥 2026-11-23\n"
                "报障：杏仁片 2026-11-05/300525247/40000060，主表净偏差 13.37，\n"
                "变动提醒导出写 103.37，虚高 90 = 变更增量 210−120）。\n"
                "① 根因：read_status_service 两处 v43.401/402 补偿逻辑，在实际数量\n"
                "   变动时于主表当前净偏差上再加「新实际−旧实际」，属重复计入。\n"
                "   那段当年是为「重导后偏差数量源列未重算」写的；如今 analyzer\n"
                "   已重算净偏差，补偿变成双加。\n"
                "② 修法：净偏差(后)直接取主表当前净偏差（唯一真源），不再补增量；\n"
                "   净偏差(前)有基线快照用快照，老数据无基线且实际变动时用\n"
                "   「当前净值−变更量」反推。get_audit_changes 与\n"
                "   detect_and_notify_changes 两条路径口径统一。\n"
                "验证：新增 tests/unit/test_audit_changes_net_qty.py 回归；全量 pytest\n"
                "通过；GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.10",
            "date": "2026-11-20",
            "features": (
                "「无备注预警」「中间地带明细」两张导出表补上【净偏差数量】列\n"
                "（裴哥 2026-11-20：净偏差数量很重要，24 张表里只有这两张逐行\n"
                "明细缺它）。\n"
                "① 口径与「异常预警/完整偏差明细」完全一致：替代料组行取\n"
                "   net_offset_map 的组净偏差；非替代料行 = 偏差数量（毛口径）。\n"
                "② 列位置：紧跟「偏差数量」之后、「偏差率」之前，列宽同步。\n"
                "③ GUI 看板侧（未读/负损/替代料/偏差率预警/未投料/半成品/正损/\n"
                "   主表/隔离区）此前已全部有净偏差数量，本次仅补齐导出表。\n"
                "验证：新增 tests/unit/test_sheet_net_qty.py 4 例（键列生成 /\n"
                "查表命中 / 未命中回退毛口径 / 空表与缺键列兜底）；全量 pytest\n"
                "通过；GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.09",
            "date": "2026-11-20",
            "fixes": (
                "规则中心「自动隔离」的「偏差数量」条件改按【净偏差数量】列判定\n"
                "（裴哥 2026-11-20：有的材料偏差数量是负的，但替代料抵扣后净偏差\n"
                "数量可能是正的，就不该进隔离区）。\n"
                "① 列探测优先级：净偏差数量 → 偏差数量 → 偏差量 → 差异数量\n"
                "   （缺净偏差数量列的旧数据路径自动回退毛口径，行为不变）。\n"
                "② 规则编辑弹窗条件名、命中预览规则摘要、筛选器标签同步改为\n"
                "   「净偏差数量」。\n"
                "③ 当前 5 条规则的该条件均未启用（dev_qty_required=false），\n"
                "   本次改动不改变现有命中结果；启用后即按净口径判定。\n"
                "验证：新增 2 例回归（净口径优先命中 / 缺列回退毛口径）；\n"
                "影子预览金矿 21 例全过；全量 pytest 通过；GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.08",
            "date": "2026-11-20",
            "fixes": (
                "修复未读看板首次打开「已读状态=未读」筛选不生效（裴哥 2026-11-20\n"
                "截图：筛的是未读，表格却混着已读✓行）。根因：set_data 在\n"
                "_initializing=True 守卫期内调用 _apply_default_filter，而\n"
                "_apply_filter 首行 `if self._initializing: return` 使首次筛选\n"
                "成为空操作，表格停留全量数据；下拉仍显示「未读」。修复：两个\n"
                "看板均改为先解除守卫再应用默认筛选（docstring 本就如此要求）。\n"
                "顺修负损看板三处既有隐患：① 同款初始化次序问题；② 级联下拉\n"
                "_replace_combo_items 自 v43.175 起按 6 参调用、定义只有 4 参，\n"
                "每次筛选后级联刷新静默 TypeError（表格能刷、物料类型/车间/单位\n"
                "下拉不级联）；③ 构建筛选器清空布局时 child.widget() 不判 None，\n"
                "布局含 spacer 即 AttributeError。\n"
                "验证：新增 tests/unit/test_board_default_filter.py 3 例（未读\n"
                "默认只显未读 / 全已读回退「全部」且只显分类行 / 负损同款）；\n"
                "tests/unit 全量通过；GUI 冒烟 25 项通过。"
            ),
        },
        {
            "version": "v44.07",
            "date": "2026-11-20",
            "features": (
                "未读看板支持「标记已读」（裴哥 2026-11-20：不单单只能看）。\n"
                "① 操作条新增两个按钮：「选中标记已读」（点击行高亮选中，\n"
                "   Ctrl/Shift 可多选）与「全部标记已读」（当前筛选出的未读行\n"
                "   一次标完，带确认框防误触）。\n"
                "② 走既有已读管道：mark_read_batch 写库（is_read=1 + 当前值\n"
                "   快照基线，防重导后重新翻出）+ 主表 _read=1/_read_source=\n"
                "   manual 同步 + 未读概览弹窗/审核队列徽标实时刷新。\n"
                "③ 标完看板就地刷新：KPI 未读计数下降、未读视图下已标行消失、\n"
                "   已读来源列记「手动」，不重置用户已设的筛选条件。\n"
                "验证：新增 tests/unit/test_unread_board_mark_read.py 7 例\n"
                "   （MainWindow 管道 3 例 + 看板交互 4 例，data_service 打桩\n"
                "   不写真库）；tests/unit 801 passed / 2 skipped / 4 xpassed。"
            ),
        },
        {
            "version": "v44.06",
            "date": "2026-11-20",
            "features": (
                "变动提醒默认口径收窄 + 导出表头修复（裴哥 2026-11-20）。\n"
                "① 变动提醒弹窗/导出默认排除两类行：已在隔离区（_quarantined==1）\n"
                "   与替代料（substitute_mask 命中）——这类行走隔离区/替代料流程，\n"
                "   混在变动提醒里容易被误审核。例：纸箱原本无负损，改产量后净偏差\n"
                "   数量转负，应进隔离区，不再挂在变动提醒。\n"
                "② 未读概览「变动提醒」计数与弹窗同口径（dashboard_controller\n"
                "   ._unread_audit_masks 同步排除），弹窗条数=概览数字。\n"
                "③ 修复变动提醒导出表头错位：4 段 data_id（工厂|日期|流程订单|\n"
                "   物料编码）下旧代码无脑取前 3 段，导出表「日期」列是工厂名、\n"
                "   「物料编码」列是流程订单号（真编码丢失）；现与弹窗表格同一\n"
                "   拆段逻辑（4 段取后 3 段 / 3 段取前 3 段）。\n"
                "④ KPI「审核后变更」仍按 _post_audit_changed 原口径统计，不变。\n"
                "验证：新增 tests/unit/test_audit_changes_scope.py 4 例；\n"
                "   test_audit_queue_badge 7 例按新口径更新；tests/unit 794 passed。"
            ),
        },
        {
            "version": "v44.05",
            "date": "2026-11-19",
            "features": (
                "工厂视图与规则命名空间拆开：默认按「全部」规则跑一次，切分工厂不重跑。\n"
                "① 原来标题栏点分工厂 → remember_factory 会写 config/factory.json，\n"
                "   连带把自动已读/自动隔离/阈值的配置切到该厂那份；现在只写\n"
                "   config/ui_state.json（纯视图偏好），规则仍读共享。\n"
                "② 「上次看的厂」仍会恢复（pick_startup_factory 改读视图偏好）；\n"
                "   选「全部」会清掉偏好，下次启动回到全部。\n"
                "③ 启用某厂自己的配置仍需显式操作：env ZPP011_FACTORY 或\n"
                "   python -m core.factory_context --use 1101。\n"
                "④ 回归钉死：切厂函数不包含任何规则重算调用，工厂切片天然带 _read。\n"
                "验证：test_factory_context 34 例 + test_factory_switch_no_rerun 4 例；\n"
                "   tests/unit 790 passed。"
            ),
        },
        {
            "version": "v44.04",
            "date": "2026-11-19",
            "features": (
                "看板默认口径：非隔离区 + 非替代料。\n"
                "① 偏差率预警看板：隔离区 / 替代料两个筛选默认改为「否」（此前默认全部）；\n"
                "   替代料的 no 分支改判「!=\u662f」，列值空白行不再被当成替代料筛掉。\n"
                "② 正损 / 负损看板（DashboardShell + PosLossContent / NegLossContent）：\n"
                "   补上「替代料」三态筛选（此前只能靠列头筛选），默认「否」；\n"
                "   替代料判定统一走 core.threshold_config.substitute_mask，不再另写一份。\n"
                "③ 数据里没有替代料列时，看板自动收起这条筛选（不摆无效按钮）。\n"
                "验证：新增 tests/unit/test_board_default_scope.py 7 例；tests/unit 786 passed。"
            ),
        },
        {
            "version": "v44.03",
            "date": "2026-11-19",
            "features": (
                "UI 收尾三项（接 v44.02 走查）。\n"
                "① 列宽自适应补「回收」分支：此前只在有剩余宽度时分配，列宽总和\n"
                "   略超市口就会留下一条无意义横向滚动条 + 右侧空白；现在轻微超出按\n"
                "   比例收回（并逐像素补齐取整误差），超出过多（窗窄/列多）则保留\n"
                "   自然宽度、宁可滚动，不把每列压成 50px 省略号。\n"
                "② 工具栏「共 N 条」加最小宽度，窄窗口下不再被右侧 F5/F11 提示挤\n"
                "   成「共 12 条」。\n"
                "③ 启动日志「Table model initialized」改为中文「主表模型已初始化」。\n"
                "验证：tests/unit 779 passed / 2 skipped / 4 xpassed；1900 与 1280\n"
                "   宽度离屏截图实测（1900 无横向滚动，1280 保留按列滚动）。"
            ),
        },
        {
            "version": "v44.02",
            "date": "2026-11-18",
            "features": (
                "UI 走查整改（离屏截图定位到像素问题后逐项修）。\n"
                "① 底部状态条叠字：QStatusBar.showMessage 默认把提示画在常驻指标上，\n"
                "   实测「共 N 行 / 未读」与提示叠成一团；现改为分时显示（有提示隐指标、\n"
                "   超时恢复），debug 级只落盘不回显。\n"
                "② 工厂三段开关：从「本次分析」旁移到标题栏右端并用竖线分隔；三个按钮\n"
                "   连成一个分段控件；主题切换重刷样式（暗色下不再白底）。\n"
                "③ 表格行高 36→32，一屏多显示 2–3 行。\n"
                "验证：标题栏/主窗口冒烟 32 passed / 2 xfailed；离屏截图对比前后。"
            ),
        },
        {
            "version": "v44.01",
            "date": "2026-11-18",
            "features": (
                "食品厂 / 饮料厂分开看，导入前可先体检。\n"
                "① 工厂记忆：切换工厂后写入 config/factory.json，下次分析完成自动回到\n"
                "   上次看的厂；认不出或不选「全部」时不写。\n"
                "② 每厂独立配置（core/factory_context.py）：config/factories/<1101|1102>/\n"
                "   下存在同名文件即覆盖共享的自动已读/自动隔离/阈值配置，否则照旧\n"
                "   共用；读写各自解析，切换工厂无需重启。\n"
                "③ 导入前数据体检（analysis/data_health.py）：必需列、核心列、空行、\n"
                "   重复行、关键列空值、数值列文本污染、日期解析、定额为 0、税率写法、\n"
                "   工厂分布，输出体检分 + HTML；只读，不改数不触发分析。\n"
                "④ 配置路径支持 ZPP011_CONFIG_DIR 重定向，测试不再可能写真实 config。\n"
                "⑤ 标题栏三段开关（全部 / 食品 / 饮料）：点一下整屏切到该厂，主表 / 统计 /\n"
                "   筛选 / 看板随当前数据走；未分析的工厂按钮置灰，切换后自动记忆。\n"
                "核查结论：「规则影响预览」已存在（规则中心第 ④ 页影子命中），未重复\n"
                "   实现；金额/物料影响面仍为后续项。\n"
                "验证：tests/unit 773 passed / 2 skipped / 4 xpassed，黄金基线通过。"
            ),
        },
        {
            "version": "v43.409",
            "date": "2026-11-18",
            "features": (
                "推送门禁自愈（v43.406 删除死代码后暴露的门禁盲区）。\n"
                "① pre_push_gate 的目标清单取自 git diff，会包含「diff 中出现但工作区\n"
                "   已删除」的文件，py_compile/pyflakes 对不存在路径直接 FAIL——删死\n"
                "   代码反而推不出去；现按工作区存在性过滤。\n"
                "② main_window 清理 _FullCacheWorker 收口后残留的 QThread/Signal 未使\n"
                "   用导入（门禁「新增即红」真实命中，非误报）。\n"
                "验证：py_compile + pyflakes 全绿；push_log 门禁 25/25 PASS 后推送。"
            ),
        },
        {
            "version": "v43.408",
            "date": "2026-11-18",
            "features": (
                "门禁与基线自纠（复核发现的2个真问题）。\n"
                "① 新 CI 门禁上线即红：存量2条 redefinition 命中自己的规则。改为源码消除：\n"
                "   analyzer.py 删函数内重复 load_workbook 导入；scheduled_report.py 修正\n"
                "   datetime 的 time 覆盖（原写法会让 sched.scheduler(time.time, time.sleep)\n"
                "   执行即 AttributeError；该模块当前全仓零引用，属潜伏缺陷）。\n"
                "② 黄金基线绑定用户本地替代料配置：基线记了 sha256 却比对时不校验，\n"
                "   73 组生产配置下被误报成 8 处“口径变化”。现比对前校验来源/组数/sha，\n"
                "   不一致直接 exit 2 并提示重建，不再伪装成口径回归。\n"
                "③ 基线改用 73 组生产配置重建；跨机器无同配置时测试自动 skip 而非报红。\n"
                "④ 统一用例口径：tests/unit 723 passed；含黄金基线用例共 724。"
            ),
        },
        {
            "version": "v43.407",
            "date": "2026-11-18",
            "features": (
                "analyzer 输入容错（红区外科手术，黄金基线 51 点零差异）。\n"
                "① TRACE-1 日志在数值强制转换之前做 .sum()，数量列混入文本即抛\n"
                "   numpy TypeError 中断分析；改为先 to_numeric 再求和。\n"
                "② input_df 复用分支缺列时误引用未定义 _sheet，报错丢列名；改为\n"
                "   进入分支前预置默认值。\n"
                "③ 日期过滤 except BaseException: pass 静默跳过，选了区间却拿到\n"
                "   全期报告；改为 _dprint + progress_callback 明确告警。\n"
                "④ 同源第二处：date_min 又重复 pd.to_datetime(start_date)，非法\n"
                "   日期仍抛 DateParseError（只修 ③ 等于白修）；改为复用已解析值，\n"
                "   失败回退数据实际日期范围。\n"
                "新增防回归设施：tools/analyzer_golden_baseline.py（--write/--compare，\n"
                "51 个口径点）、tests/test_analyzer_golden.py、12 个输入契约用例。\n"
                "验证：基线零差异；全量单元 723 passed / 2 skipped / 4 xpassed。"
            ),
        },
        {
            "version": "v43.406",
            "date": "2026-11-18",
            "features": (
                "审核整改（全仓审核报告落地，只动绿区，未触碰红区计算口径）。\n"
                "① P0-1 workers/report_workers.py 补 import os（_FullCacheWorker 实例化即\n"
                "   NameError；此前仅因 analysis_orchestrator 从未接线才未爆）。\n"
                "② P0-2 dashboard_manager.py 21 处 QMessageBox 父窗口由 self 改为 self.mw\n"
                "   （self 不是 QWidget，异常分支里的提示框可能二次抛错）。\n"
                "③ P0-3 data_service 预处理失败不再静默：写 last_preprocess_error 与\n"
                "   df.attrs['preprocess_failed']，发 error 日志，主窗口弹 toast 告知降级。\n"
                "④ P1 修 event_bus（补 List、reset 改 classmethod）、filter_title_bar\n"
                "   （补 QPushButton）、_PptViewShim.log（改用跨线程信号）。\n"
                "⑤ 删除死代码：analysis_orchestrator.py（283 行，实例化但零调用）、\n"
                "   integration/audit_integration.py（84 行，3 个入口指向不存在函数）；\n"
                "   _FullCacheWorker 收口为唯一实现，main_window 改为导入。\n"
                "⑥ CI：pyflakes 门禁原 grep \"F821\" 永远匹配不到（pyflakes 输出无此编号），\n"
                "   改为匹配 undefined name/redefinition；删除冗余且缺 PySide6 的 test.yml。\n"
                "⑦ 文档/依赖：README 修正 peewee、api.views、入口点与版本表；pyproject 补 numpy。\n"
                "验证：compileall 通过；pyflakes 未定义名 8 → 0；新增 3 个回归测试文件，\n"
                "定向 13 个用例全绿；main_window 3,660 → 3,599 行。"
            ),
        },
        {
            "version": "v43.405",
            "date": "2026-11-18",
            "features": (
                "修复「点看板按钮文字崩溃、只有点倒三角正常」：看板按钮\n"
                "曾是 MenuButtonPopup + clicked 直连管理看板（14 图重型窗口），\n"
                "点文字就走这条隐式入口，在真实主表环境崩溃。现在按钮改\n"
                "InstantPopup（点文字/倒三角都只展开菜单），管理看板作为\n"
                "显式菜单项加在看板清单末尾，功能不丢。"
            ),
        },
        {
            "version": "v43.404",
            "date": "2026-11-18",
            "features": (
                "未读概览看板的「净偏差数量范围」筛选从抽屉第四组移到\n"
                "第一组「已读状态」行之后，与负损/正损/半成品（v43.403）\n"
                "及偏差率预警看板的排布一致——五个看板都是「已读后面\n"
                "紧接着净偏差数量」。控件与掩码逻辑零改动，仅调整位置。"
            ),
        },
        {
            "version": "v43.403",
            "date": "2026-11-18",
            "features": (
                "负损/正损/半成品三看板：「净偏差数量」筛选从抽屉移到常驻筛选条，\n"
                "排在「已读」之后（key 统一 net_dev_qty，控件形态/掩码逻辑不变，\n"
                "仅位置移动）。常驻看板控件上限 5→6，一个常驻都不撤；按用户明确\n"
                "要求突破设计稿原红线，含外壳按钮合计 7 个。"
            ),
        },
        {
            "version": "v43.402",
            "date": "2026-11-18",
            "features": (
                "变动提醒「净偏差数量(前/后)」去掉浮点长尾：v43.398~401 的\n"
                "偏差增量补给是裸浮点相加，出现 -40.867000000000006 这类\n"
                "十几位小数。三处补给点统一 round(2)，与净偏差列本身的\n"
                "写入口径（analyzer 的 .round(2)）一致；数值不变，仅显示收敛。"
            ),
        },
        {
            "version": "v43.401",
            "date": "2026-11-18",
            "features": (
                "真正修好变动提醒「净偏差数量前后相等」：前三版改的都是\n"
                "last_audit_changes，但弹窗根本不读它（main_window:726 调\n"
                "data_service.get_audit_changes 从主表实时重算）。现在在这条\n"
                "唯一数据源里，对实际数量变动行补给偏差增量；无基线老数据\n"
                "用「后值−变动量」反推前值。替代料/备注/产量变动口径不变。"
            ),
        },
        {
            "version": "v43.400",
            "date": "2026-11-18",
            "features": (
                "接续 v43.398 修复变动提醒净偏差前后相等：裴哥截图那批数据\n"
                "无 audit.db 基线，走的是「同会话重新分析」detect_and_notify_\n"
                "changes 路径（v43.398 改的是另一条有基线路径，没命中）。\n"
                "现在这条路径也对「实际数量」变动行补给偏差增量，净偏差后\n"
                "= 导入净值 + (新实际−旧实际)，两条路径口径统一。"
            ),
        },
        {
            "version": "v43.399",
            "date": "2026-11-18",
            "features": (
                "变动提醒弹窗表格启用真正的列宽自适应：改造前只是形式收编\n"
                "（mode='off' + 8 列 Fixed + 2 列 Stretch，从不重算），长物料名/\n"
                "长备注被固定列宽截断。现在全列交给 AdaptiveTable 的 content\n"
                "模式（表头 + ≤120 行采样估宽 + 视口余量按权重分配），窗口变宽\n"
                "自动消留白；数据刷新后延迟一拍重算，不阻塞首帧。"
            ),
        },
        {
            "version": "v43.398",
            "date": "2026-11-18",
            "features": (
                "修复「重新分析导入后，变动提醒里净偏差数量前后不变」：\n"
                "净偏差数量本由偏差数量派生（非替代行净偏差=偏差数量，\n"
                "替代行按组内偏差和），SAP 重导时实际数量变了而「偏差数量」\n"
                "源表列未跟着变，于是净偏差前后相等。现在检测到实际数量\n"
                "变动的行，按「净偏差后 = 导入净值 + (新实际−旧实际)」补给\n"
                "后值（等价于按新实际修正偏差数量），变动提醒前后列由此\n"
                "反映真实变化。"
            ),
        },
        {
            "version": "v43.397",
            "date": "2026-11-18",
            "features": (
                "替代料看板、偏差率预警看板筛选区彻底对齐隔离区：筛选区只留\n"
                "两行——「搜索: 关键字 + ✕清空 + 列头筛选 + 已读未读下拉」与\n"
                "「净偏差数量区间: 不限 ~ 不限」。已读未读下拉（全部/未读/已读，\n"
                "默认未读）占据隔离区「是否备注」下拉的位置，接管原三按钮的\n"
                "筛选语义并与之双向同步；其余筛选行控件保留但不再显示。"
            ),
        },
        {
            "version": "v43.396",
            "date": "2026-11-18",
            "features": (
                "替代料看板、偏差率预警看板筛选区整体对齐隔离区：\n"
                "① 新增「搜索:」关键字行（跨列模糊搜索、✕清空、300ms 防抖，\n"
                "列头筛选按钮/提示一并挪到搜索行）；② 拥挤的筛选行拆薄——\n"
                "替代料拆为 搜索/已读状态/批量操作 三行，偏差率预警拆为\n"
                "搜索/已读状态/工厂·隔离区·偏差·车间 三行；③ 去掉顶部外壳\n"
                "筛选层（「筛选 (0)」按钮 / 重置 / 共 X 条命中），与隔离区一致。"
            ),
        },
        {
            "version": "v43.395",
            "date": "2026-11-18",
            "features": (
                "替代料看板、偏差率预警看板的净偏差数量行对齐隔离区同款：\n"
                "标签统一为「净偏差数量区间：」（全角冒号），输入改为 300ms\n"
                "防抖（不再每敲一个字符就全量重筛），其余样式（QLineEdit 短框、\n"
                "placeholder「不限」、留空一端=不限）保持一致。"
            ),
        },
        {
            "version": "v43.394",
            "date": "2026-11-18",
            "features": (
                "替代料看板筛选区改造（对齐偏差率预警看板 v43.382 同款）：\n"
                "筛选行全部常显，取消外壳「筛选/收起筛选」折叠；净偏差数量\n"
                "由 QDoubleSpinBox 改为 QLineEdit 短框 + placeholder「不限」\n"
                "（留空一端=不限、双端留空=不筛选），布局与隔离区看板一致。"
            ),
        },
        {
            "version": "v43.393",
            "date": "2026-11-18",
            "features": (
                "看板表格列顺序自定义：未投料（组件/订单页分别记忆）、负损、\n"
                "正损、隔离区四张看板表格开启列头拖拽重排，拖完即时保存到\n"
                "board_layouts.json，下次打开自动恢复；新增列自动殿后、删除列\n"
                "忽略，导出 Excel 跟随界面列序。看板菜单顺序也可自定义：\n"
                "「更多 → 看板菜单顺序…」弹窗上移/下移调整，保存后立即生效。"
            ),
        },
        {
            "version": "v43.392",
            "date": "2026-11-17",
            "features": (
                "「看板」下拉菜单顺序调整：按使用频率把「隔离区」「未投料」\n"
                "两个入口提到「未读看板」之后（第 2、3 位），其余看板相对顺序\n"
                "不变。纯菜单排序，功能与口径零改动。"
            ),
        },
        {
            "version": "v43.391",
            "date": "2026-11-17",
            "features": (
                "GUI 侧全部 Excel 导出列宽自适应：新增共享工具 excel_autofit\n"
                "（to_excel_autofit，按表头+前 500 行内容估宽，中文/全角按 2 个\n"
                "字符宽，列宽夹在 8~60），17 处 to_excel 导出全部接入——主表格\n"
                "当前视图、完整偏差明细、选中行另存、未投料/负损/正损/半成品/\n"
                "替代料/偏差率预警/隔离区/翻箱守恒/批量操作等看板弹窗及三个内容\n"
                "组件、变更明细导出。长中文列不再挤成一条。完整分析报告（12\n"
                "sheet）原本就有列宽补齐，不受影响。"
            ),
        },
        {
            "version": "v43.390",
            "date": "2026-11-17",
            "features": (
                "右键「复制为微信草稿」在【偏差沟通】标题下一行增加「车间：××」\n"
                "（此前草稿里没有车间）。取全部选中行的车间去重、按行序，多车间\n"
                "用「、」连接；选中行没有车间数据时写「车间：无」。"
            ),
        },
        {
            "version": "v43.389",
            "date": "2026-11-17",
            "features": (
                "未投料看板新增第 3 个页签「工厂·车间·日期汇总」：Excel 透视表式\n"
                "汇总——行=工厂+车间，列=订单日期（升序，随数据期自动展开，跨年\n"
                "自动用完整日期），格内=该厂该车间该日的未投料订单数（按流程订单\n"
                "去重，非组件行数），带行合计/列合计/总计，空格显示 0，订单日期为\n"
                "空的单归入「未知」列。随关键字/是否备注/净偏差区间筛选实时联动；\n"
                "切到本页点「导出 Excel」即导出透视表（未投料工厂车间日期汇总.xlsx）。\n"
                "本页为聚合结果，列头筛选按钮置禁用、不接双击定位。"
            ),
        },
        {
            "version": "v43.388",
            "date": "2026-11-17",
            "fixes": (
                "修复文件监控死循环刷屏：文件已加载成功后，监控仍把同一文件当\n"
                "「新文件」反复排队自动加载，遇文件被 Excel/WPS 占用就每 ~24 秒\n"
                "循环打「监控到新文件 / 被占用，暂未加载」日志，永不停止。\n"
                "现在手动选择/开始分析/监控自动加载都会把文件指纹（路径+修改时间+\n"
                "大小）登记为「已加载」，监控扫描对同一版本直接静默跳过；文件被\n"
                "重新导出（指纹变化）时仍会照常触发自动加载，自动重载不受影响。"
            ),
        },
        {
            "version": "v43.387",
            "date": "2026-11-17",
            "features": (
                "未投料看板增强：① 组件明细表新增「产量」「产量单位」两列\n"
                "（插在「单位」与「定额」之间，取自主表同名列）；\n"
                "② 新增「订单汇总」页签——按流程订单一单一行聚合，不到组件级：\n"
                "组件数、定额/实际/净偏差数量/偏差金额合计，维度列取首值、\n"
                "备注取首个非空；随组件页筛选联动，双击定位主表、可导出 Excel。"
            ),
        },
        {
            "version": "v43.386",
            "date": "2026-11-16",
            "features": (
                "未读概览弹窗新增第 6 行「未投料」：显示未投料订单数（订单粒度），\n"
                "并区分食品/饮料厂（名称下方小字「食品厂 26单 · 饮料厂 9单」）。\n"
                "口径与未投料看板同源（unfed_order_mask）；「未读」约定与翻箱守恒\n"
                "异常行相同——该单仍有未读组件行才计入，全部标读后归 0，弹窗可按\n"
                "「全清零自动关闭」收起。点「查看」打开未投料看板。"
            ),
        },
        {
            "version": "v43.385",
            "date": "2026-11-16",
            "features": (
                "新增「未投料看板」：整张流程订单所有组件行实际用量均为 0（整单零投料）\n"
                "的订单预警，口径与导出「完整偏差明细.未投料订单」列完全同源\n"
                "（post_process._add_unfed_flag，|实际|≤0.001 容差、部分投料不算）。\n"
                "筛选区照搬隔离区同款：关键字搜索 + 列头取值筛选（Excel 式勾选浮层）+\n"
                "是否备注 + 净偏差数量区间；组件行级展示，双击定位主表，可导出 Excel。\n"
                "统计行随筛选联动：订单数（按流程订单去重）+ 工厂·车间分布。\n"
                "入口挂操作栏「看板」下拉菜单（翻箱守恒旁）。"
            ),
        },
        {
            "version": "v43.384",
            "date": "2026-11-16",
            "features": (
                "收编并行会话的翻箱守恒预警看板功能（裴哥确认收编）：新增「总表·食+饮」页签，\n"
                "食品/饮料订单合并一屏，新增「口径」列（KG守恒/容器数守恒）区分两套守恒算法，\n"
                "结论/偏差率两厂同屏可比；食品/饮料组件明细页「产量(件)」列前移，饮料明细\n"
                "补齐产量列；导出记录（_record_for_tab/_all_record）与页签索引同步更新；\n"
                "配套测试 test_flip_check_detail_page 新增总表合并/饮料产量 2 例；\n"
                "pytest.ini testpaths 收窄为 tests（不再扫仓库根目录）。"
            ),
        },
        {
            "version": "v43.383",
            "date": "2026-11-16",
            "features": (
                "看板外壳标题条移除「导出/全屏/关闭」三个死按钮（裴哥实报：这3个键不能用，\n"
                "好几个看板都是）：DashboardShell 标题条右侧三按钮只发 action_triggered 信号、\n"
                "全项目无任何连接，点击毫无效果。删除按钮与对应 titleToolBtn QSS；\n"
                "关闭仍走窗口 X/ESC（closeEvent），导出保留各看板操作条原有可用按钮\n"
                "（如「导出 Excel (Alt+V)」）。负损/正损/半成品/替代料/偏差率预警/替代料长链/\n"
                "未读等所有用外壳的看板一并生效。"
            ),
        },
        {
            "version": "v43.382",
            "date": "2026-11-16",
            "features": (
                "偏差率预警看板筛选区整体改为「隔离区同款」扁平常显布局（裴哥点名，1+2+3 全做）：\n"
                "①移除「筛选▾」展开/收起按钮与带计数的胶囊按钮，筛选行全部平铺、始终可见，\n"
                "不再分收起/展开两种形态；\n"
                "②半成品分类由 2×3 复选框网格改为一行式按钮组（与隔离区同风格），级联收窄时\n"
                "只保留实际有行的分类；\n"
                "③净偏差数量区间从「组件物料类型」行拆回独立一行（撤销 v43.380 的并行动作），\n"
                "标签「净偏差数量区间： 不限~不限」；料别与组件物料类型同行显示。\n"
                "筛选逻辑（级联、半成品 mask、净偏差数量 mask）不变，仅重排 UI。"
            ),
        },
        {
            "version": "v43.381",
            "date": "2026-11-16",
            "features": (
                "未读概览弹窗新增第 5 行「翻箱守恒异常」（裴哥点名）：显示本期疑似漏记单中\n"
                "仍未读的单数，口径与翻箱守恒看板/导出「翻箱守恒预警」sheet 完全同源\n"
                "（食品厂净含量KG守恒 + 饮料厂总容器数守恒，复用 analysis_extra_flip 单一判别）；\n"
                "计数文案为「N 单疑似漏记」（订单粒度），点「查看」打开翻箱守恒预警看板，\n"
                "板内可用「结论」下拉筛疑似漏记；异常单的全部组件行标已读后计数归零，\n"
                "参与「全清零自动关闭」判定。审核队列徽标/未读看板维持原 4 类口径不变。"
            ),
        },
        {
            "version": "v43.380",
            "date": "2026-11-16",
            "fixes": (
                "偏差率预警看板筛选布局修正（裴哥实报「这个筛选格式不合适」「移到上面去」）：\n"
                "净偏差数量区间筛选从独立一行并入「组件物料类型」同一行（两行并一行，均始终可见），\n"
                "不再单独占一整行只放两个小输入框；组件物料类型列缺失只藏下拉本身、净偏差数量列缺失\n"
                "只藏区间框本身，整行仅在两列都缺时才隐藏。"
            ),
            "features": (
                "变动提醒支持查看「修改前/修改后 净偏差数量」（裴哥点名，方案B落地）：\n"
                "①read_status 表新增 snapshot_net_qty 基线列：所有标已读路径（变动提醒弹窗、审核弹窗、\n"
                "  自动已读规则、隔离区对话框、负损/正损/半成品/偏差率看板）建立变更检测基线时，\n"
                "  一并快照当前净偏差数量，替代料抵扣口径变化也能拿到真实「修改前」值；\n"
                "②老记录基线缺净偏差数量时静默补写（只补 net 列，不动数量/备注/产量基线）；\n"
                "③净偏差数量变动纳入变更检测：实际数量未变但净偏差数量变了（如替代料抵扣调整）同样\n"
                "  翻回未读、写 deviation_history 留痕（变更字段=净偏差数量）并计入变动提醒；\n"
                "④变动提醒弹窗与导出 Excel 新增「净偏差数量(前)/(后)」两列；字段筛选新增 产量/净偏差数量。"
            ),
        },
        {
            "version": "v43.379",
            "date": "2026-11-16",
            "fixes": (
                "自动隔离区被改坏修复（裴哥实报：限定「罐/袋/包」却混进巧克力果粒、5 条规则 4 条命中 0）：\n"
                "①单位条件被架空——误把单位匹配的 else 缩进写成 for...else，for 正常结束即执行 else 把命中掩码覆盖成全 True，"
                "单位条件形同虚设；且把精确相等改成 contains（「包」会匹配「包材」）。恢复精确相等 + else 归属 if vals。\n"
                "②偏差率被强制校验——误改成无论开关都按 dev_rate_min/max 校验，多数规则下限是正数(7/10/11)，"
                "负损记录偏差率为负被全排除。恢复 dev_rate_required 开关控制 + 端点不含。\n"
                "③半成品分类回退分支恢复原逐行 where 逻辑。\n"
                "配套：rule_filter.py 修 3 处 widget 崩溃(QWidget 误传 setLayout / 结果表 0 列 / 卡片重复添加)；"
                "test_rule_filter 辅助函数按真实语义重写(单位取单值、偏差率取区间中点)。\n"
                "自动已读模块全量核查无同类污染，5 条规则命中正常。"
            ),
            "features": (
                "净偏差数量筛选改为「默认留空=全部」短输入框：\n"
                "主表筛选面板与偏差率看板不再用 ±1e9 哨兵 + 超长 1000000000.00 输入框，"
                "改 QLineEdit 短框、占位提示「不限」，留空一端即不限该端、双端留空=不筛选，输入数字即按区间过滤。"
                "偏差率看板的净偏差数量从隐藏的第 3 行提到顶部始终可见。\n"
                "v43.379 补漏：隔离区对话框(quarantine_dialog)同款净偏差数量区间仍是 ±1e9 "
                "哨兵长输入框，一并改留空短输入框（裴哥截图实报「隔离区没修好」）。\n"
                "v43.379 失效复核修复：scan_expired_quarantine 负损类分支只看「现在是否还负损」，"
                "不看单位/偏差率/前缀等其他规则条件——导致规则改好后，KG 半成品虽已不命中规则、"
                "但仍是负损，失效复核永远扫不出它。修复：自动规则隔离的记录若当前规则集已不命中，"
                "无论是否仍负损一律判 rule_no_match 失效；手动隔离负损记录不受影响。\n"
                "v43.379 自动修复 basis 污染修复：_repair_quarantine_consistency 关闭程序时静默补写"
                "「界面标隔离但库内缺失」的行，basis 写死「手动:自动修复」——导致这些行在失效复核里"
                "既不算自动规则类、也不算负损类，落到「手动+仍负损=合理」兜底被全部跳过（实测 236 条 KG"
                " 半成品只查出 2 条）。修复：补写 basis 改为「自动规则[界面孤儿待复核]」，使其能被失效复核"
                "按自动规则重判；reason 保留自动修复字样可追溯。\n"
                "v43.379 一致性自动修复改「只提示不写库」：关闭程序时 (_repair_quarantine_consistency"
                " silent=True) 静默把界面孤儿写回库是本次事故根源(悄悄改数据、basis 还写错)，"
                "移除静默写回——关闭时只检测并在状态栏提示「检测到N条界面与库不一致」，不自动入库；"
                "用户主动点菜单/修库按钮仍可写库(走正常路径、basis 可识别)。同时清掉关闭处的"
                " except Exception: pass 静默吞错。"
            ),
        },
        {
            "version": "v43.378",
            "date": "2026-11-16",
            "fixes": (
                "翻箱守恒看板「食品 0 单」提取不到数据（裴哥 2026-11-16 实报：主表有 6 行 ZPFX"
                "，翻箱看板却显示食品 0 单 / 暂无数据）。\n"
                "根因：分厂路由 split_by_factory 只按精确集合判厂（{'1101','云南达利-食品厂',"
                "'食品厂'} / {'1102','云南达利-饮料厂','饮料厂'}），主表 dev_df 的「工厂」列常是"
                "「1101食品 / 1102饮料」这类码+名连写，精确集合套不上 → 整单被甩进未知厂 →"
                "食品/饮料结论页全 0 单。\n"
                "修复：split_by_factory 精确集合失配时回退到「食品/饮料」子串路由（与本仓预览统计"
                "main_window._format_preview_stats 一贯的分厂口径同源），任意拼写都能落对厂；"
                "子串兜底绝不覆盖精确命中，未知厂（如「其他厂」）仍原样返回、不猜。看板与导出四张"
                "sheet 共用这一个路由，一次改两边都对齐。\n"
                "配套：test_flip_check_detail_page 加回归用例（1101食品→食品页、1102饮料→饮料页、"
                "不进未知厂），钉死本次修的这条线。"
            ),
        },
        {
            "version": "v43.377",
            "date": "2026-11-15",
            "fixes": (
                "看板筛选与自动已读规则完善：\n"
                "①自动已读规则「原料小偏差」不再生效修复：规则 dev_qty_range 原 min==max=-5.0，开区间 "
                "(-5,-5) 为空集、条件恒不匹配，规则永不命中 → 改为 min=-5.0 / max=5.0（开区间 (-5,5)），恢复生效。\n"
                "②主表「净偏差数量」min~max 区间筛选改可折叠抽屉：QFormLayout 宽行 → QGroupBox 抽屉，收起时仅隐藏区间控件行、"
                "保留切换钮与标题、不占面板宽度；补缺失的抽屉展开/收起切换方法，避免运行时 AttributeError。\n"
                "③未读看板新增列头点击排序：Qt6 下 setSortingEnabled 内部 sectionClicked 连接失效，改用 utils/table_sort 的 "
                "HeaderSortController 显式连接；模型被筛选替换后由 _apply_filter 调 reapply() 恢复用户排序态（筛选后不丢排序）。"
            ),
        },
        {
            "version": "v43.376",
            "date": "2026-11-15",
            "fixes": (
                "恢复两处被误删的入口（用户报修：变动提醒看板入口 + 未读概览按钮都不见了）：\n"
                "①看板下拉菜单补回「变动提醒」项（layout_composer.boards_menu），点击直达 "
                "mw._show_audit_changes_dialog()（与未读概览弹窗里「变动提醒」条目同一入口）。\n"
                "②工具栏收纳段补回「未读概览」按钮（mw.action_btn_unread，📋 图标），点击调用 "
                "mw.show_unread_summary(force=True)，与「审核」按钮同队列但独立成键，方便随时复查未读/待核对清单。"
            ),
        },
        {
            "version": "v43.375",
            "date": "2026-11-15",
            "fixes": (
                "未读看板致命 bug 修复：打开即崩溃「'QTableView' object has no attribute 'cellClicked'」。\n"
                "根因：外壳代建的是 QTableView，点击信号是 clicked(QModelIndex)（继承自 QAbstractItemView），"
                "而 cellClicked(row,col) 是 QTableWidget 专属信号，QTableView 上不存在。\n"
                "修复：连接改用 table_view.clicked，处理函数 _on_table_cell_clicked 改为接收 QModelIndex 后取 "
                "row()/column()；entered(QModelIndex) 本就正确无需改。"
            ),
        },
        {
            "version": "v43.374",
            "date": "2026-11-15",
            "features": (
                "未读看板「归属看板」列升级为可交互入口：\n"
                "①点击「归属看板」单元格标签（负损/正损/变动提醒/替代料/偏差率预警/隔离区/半成品）"
                "直接下钻对应看板——负损→负损看板、正损→正损看板、变动提醒→变动提醒弹窗、"
                "替代料→替代料看板、偏差率预警→偏差率预警对话框、隔离区→隔离区对话框、半成品→半成品看板"
                "（均非模态多开，不关闭未读看板）；悬停该列提示「点击下钻」。\n"
                "②「归属看板」新增为独立筛选维度（抽屉-组织与分类分组），与「未读分类」正交并存，"
                "下拉可选 全部/负损/正损/变动提醒/替代料/偏差率预警/隔离区/半成品，按逐行标签子串匹配。\n"
                "③修复口径分叉：归属看板标签补回「变动提醒」（此前漏列，纯变动提醒行被错标「其他」），"
                "现与未读看板 4 大未读分类完全对齐。"
            ),
        },
        {
            "version": "v43.373",
            "date": "2026-11-15",
            "features": (
                "未读看板（看板下拉新增「未读看板」入口，DashboardShell 同范式）：聚合 4 类未读"
                "（隔离区/变动提醒/替代料/偏差率预警），与未读概览弹窗、审核队列徽标同一取数口径"
                "（_unread_audit_masks）。\n"
                "①新增「未读分类」筛选维度（全部未读/隔离区/变动提醒/替代料/偏差率预警），与独立的"
                "「已读状态」筛选正交叠加——选中具体分类 + 已读=全部可显示该分类全部行（含已读），"
                "修复分类筛选被 _read 卡死的历史 bug。\n"
                "②多维筛选：关键字、车间、工厂、物料类型(组件物料类型描述)、半成品分类、单位、"
                "隔离区(是/否)、备注(有/无)，沿用负损看板级联自适应与清空回退纪律。\n"
                "③表格每行新增「归属看板」列，逐行标注命中哪些看板（负损/正损/替代料/偏差率预警/"
                "隔离区/半成品），多标签「、」连接，全不命中标「其他」，判定与各看板自身口径一致。\n"
                "④KPI 卡：全部未读/隔离区/变动提醒/替代料/偏差率预警 五张，数值与未读概览弹窗完全一致。"
            ),
        },
        {
            "version": "v43.372",
            "date": "2026-11-14",
            "features": (
                "导出列模板（模板自定义第一档）——「导出当前表格」支持勾选导出哪些列、"
                "什么顺序、末尾要不要合计行（裴哥「做4砍3」保留项②）。\n"
                "范围：只做 GUI 层「导出当前表格」（裴哥确认），完整多 Sheet 报告由 "
                "analysis.do_analysis_v2 硬编码 10 Sheet，第一档不动（动它回归风险大一个量级）。\n"
                "①core/export_template.py：纯逻辑核心——列模板持久化（config/export_template.json，"
                "临时文件+原子替换）、内部字段过滤（data_id/fingerprint/_开头/原表行号等不进导出）、"
                "apply_template() 按模板重排 + 可选合计行。合计行只对数值列求和（dtype 判定 + "
                "业务数值列名兜底），比率列（偏差率%等）求和无业务意义故排除；首列标「合计」。\n"
                "②gui_pyside6/dialogs/export_template_dialog.py：列勾选编辑器——左候选/右已选双栏 + "
                "添加/移除/上移/下移（双击也可加/减）+ 合计行开关 + 恢复默认顺序，保存即落盘模板。\n"
                "③接线：export_controller.export_current_table 改为读模板→apply_template→导出"
                "（模板为空时回退 df 原顺序，行为不变）；文件菜单新增「导出列模板设置…」入口；"
                "main_window 加 _show_export_template()。\n"
                "验证：核心逻辑实测（内部字段全过滤、比率列排除、重排生效、合计行数值列求和正确）；"
                "py_compile + pyflakes 全绿（main_window/menu_bar/export_controller 的 unused 是"
                "既有告警，本轮未动，零新增 F821）。",
            ),
            "author": "裴盛清",
            "type": "feat",
        },
        {
            "version": "v43.371",
            "date": "2026-11-14",
            "features": (
                "翻箱守恒看板分食品/饮料两厂·四页（裴哥「我们之前讨论过应该区分食品和饮料」）。"
                "看板过去对每个 ZPFX 单都套食品那套净含量 KG 守恒，饮料订单一律 "
                "parse_net_kg('乐虎380mlx3瓶x5组')=None → 静默落「待人工确认」，跟导出"
                "四张 sheet（食品KG / 饮料容器数）对不上。\n"
                "①analysis_extra_flip.py：工厂识别集合补简称「食品厂/饮料厂」（原只认码 "
                "1101/1102 与成品工作簿全称「云南达利-食品厂/饮料厂」）。主表 dev_df（看板走 "
                "_get_master_df）与单测用的简称现在也能进 split_by_factory，看板与导出共用这一个"
                "路由、谁都不再自判厂。纯加成员、不动既有码/全称，饮料黄金集（test_flip_drink）"
                "断言不受影响。\n"
                "②flip_check_dashboard_dialog.py 重做为四页：食品·守恒结论 + 食品·组件明细 + "
                "饮料·守恒结论 + 饮料·组件明细，与导出四张 sheet 一一对齐。食品走 _check_order"
                "（净含量 KG）、饮料走 check_drink_order（总容器数、明确不按 KG）；路由统一 "
                "split_by_factory，被排出的组件/实际=0/Z005 半成品在明细「排除原因」留痕不静默丢；"
                "未识别工厂单不进任何守恒表、单独留痕提示。「工厂」从筛选器改成页签，筛选只剩"
                "「结论/车间」两把、同一套同时作用于同厂两页；空表中央提示文案同步改成「结论 / 车间」。\n"
                "③配套改单测：test_flip_check_detail_page 重做为五单三厂（食品2/饮料2/未知1），"
                "钉住分厂路由、食品KG结论、饮料容器数结论、明细一行一组件、明细求和回对结论页"
                "（食品KG、饮料容器数各一套反证）、包材/实际0/Z005 排除留痕、两把筛选、计数跟页、"
                "四页导出键与表头对齐；test_board_empty_hint 翻箱块改新 API（food_table、工厂"
                "筛选已移除、文案改「结论 / 车间」）。\n"
                "验证：34 条翻箱/看板单测全绿（test_flip_drink + test_flip_check_detail_page + "
                "test_board_empty_hint）；离屏冒烟 25/25 PASS。",
            ),
            "author": "裴盛清",
            "type": "feat",
        },
        {
            "version": "v43.370",
            "date": "2026-11-14",
            "features": (
                "跨月偏差趋势对比——看某物料逐月偏差走势，盯反复出问题的（裴哥「做4砍3」保留项①）。\n"
                "为什么直读源 Excel 不反推 deviation_history：库里记的是「实际数量」逐次变动"
                "（每次重导文件还重复记账，实测膨胀 2.18 倍），且不含定额、算不出偏差；而 ZPP011 "
                "源文件本身就是完整快照、自带「材料偏差」列，同一订单 9 月偏差 10、10 月归 0，"
                "趋势直接可读，零反推、零脏数据。\n"
                "归月口径：取 data_id/行内「订单开始日期」的业务月，绝不用文件导出时间——"
                "9 月订单 10 月补投仍归 9 月（「9 月不止 1004」教训）。\n"
                "期末/峰值/被修正三字段：期末=该月最新文件偏差合计，峰值=该月所有文件偏差合计的"
                "最大绝对值，被修正=峰值非 0 但期末为 0（黄原胶式补投归零，绝不塌成一个数）。\n"
                "①core/monthly_archive.py：纯逻辑聚合核心（读源文件快照 + 工厂×物料×业务月聚合 + "
                "趋势序列），无 PyQt 可 offscreen 单测；\n"
                "②core/monthly_archive_store.py：归档表持久化（~/.zpp011_audit/monthly_archive.db，"
                "独立库不挤 audit.db，WAL + 主线程单例/子线程独立连接，upsert 幂等）；\n"
                "③core/monthly_archive_builder.py：扫数据目录（含「前期」）全量回填，坏文件跳过不中断；\n"
                "④analysis/trend_html.py：趋势折线图 HTML（matplotlib Agg 后端，峰值线实心/"
                "期末线虚线，被修正月金圈高亮，亮暗双主题）；\n"
                "⑤gui_pyside6/dialogs/trend_dialog.py：趋势看板（物料按峰值降序 + 搜索 + 工厂切换 + "
                "期末线开关 + 回填按钮 + 导出 HTML，后台 QThread 画图不卡 GUI，WebEngine 降级兜底）；\n"
                "⑥分析菜单新增「跨月偏差趋势看板」入口，main_window 加 _show_trend_dashboard()。\n"
                "端到端实测：全量回填 115 文件/82.6s 落库 7474 行，覆盖 6 个业务月（2026-06~11）、"
                "1250 行带被修正标志、工厂 1101/1102；黄原胶 10001119 趋势序列正确；"
                "订单 100322314 物料 20004496「手包袋」9 月峰值 4392、期末 243，补投归零场景抓得到；"
                "py_compile + pyflakes 全绿（main_window/menu_bar 里 unused 是原有告警，本轮未动）。",
            ),
            "author": "裴盛清",
            "type": "feat",
        },
        {
            "version": "v43.369",
            "date": "2026-11-14",
            "features": (
                "配置集中管理（第一步）——SAP 数据目录收口。换机器/换盘以前要动源码重打包："
                "文件夹监控目录（file_monitor_controller）和「打开 Excel」默认目录（"
                "main_window._select_input_file）各写死一份 E:\\ZPP011导出文件原数据，"
                "且 data_controller 里还残留一份带空格的旧写法 E:\\ZPP011 导出文件原数据"
                "（真实目录无空格，那份是死代码/死赋值，会落空，本轮不碰）。统一走 "
                "config.paths.get_data_dir()：优先读 config.yaml 的 data.dir，缺失回退默认值；"
                "改目录只改配置、无需重启无需重打包。set_data_dir() 逐行替换写回 config.yaml、"
                "保留全部中文注释（不用全量 yaml.dump 以免冲掉注释）、临时文件+原子替换、"
                "热更新内存配置。\n"
                "①config/paths.py：新增 get_data_dir() / set_data_dir() / DEFAULT_DATA_DIR；\n"
                "②core/config_loader.py + config/config.yaml：新增 data.dir 配置项；\n"
                "③收口活代码 2 处硬编码：file_monitor_controller.py（监控目录）、"
                "main_window.py:_select_input_file（默认目录）；\n"
                "④新增 gui_pyside6/dialogs/settings_dialog.py 系统设置面板（浏览/手填/实时校验/"
                "保存即时落盘生效）；工具菜单新增「系统设置（数据目录…）」入口。\n"
                "往返测试：改→验→还原后与原 config.yaml 逐字节一致，中文注释零丢失；"
                "offscreen 冒烟：对话框构造、初始回填、非法目录校验、落盘热更新全通；"
                "py_compile + pyflakes 全绿（menu_bar 里 QMenuBar unused 是原有告警，本轮未动）。",
            ),
            "author": "裴盛清",
            "type": "feat",
        },
        {
            "version": "v43.368",
            "date": "2026-11-14",
            "features": (
                "AI 审核结果落成「看板」（裴哥 11-14：审核跑完看不清单、左栏想要一个"
                "能逐行看、点一下就跳回主表那条的入口）。\n"
                "①跑完不再弹那句挤成一行的完成框：新增 "
                "gui_pyside6/dialogs/ai_audit_result_dialog.py「AI审核结果」明细窗口——按行"
                "列出（已读/未读 · 审核结果 · 物料 · 车间 · 偏差率 · 归因 · 建议动作 ·"
                "候选建议 · 备注来源），顶部可按类型过滤，双击一行或点「定位到主表」跳对应"
                "主表行（走既有 locate_row 链路，带 AI审核 联动钻取），窗口非模态、主表还看得"
                "见。main_window._on_ai_finished_ui 结尾接上。\n"
                "②左栏「工作区」新增「AI审核结果」导航入口（sparkles 图标），随时可打开；"
                "没数据 / 还没跑过 AI 审核时给明确提示不硬开。main_window._open_ai_audit_result_dialog。\n"
                "③窗口支持「已读/未读」筛选：状态下拉（全部/未读/已读）与类型叠加，表格最左"
                "加「已读/未读」列；_read 一律先强转数值再判，字符串 '0'/'1' 不再被误标全未读。\n"
                "④窗口支持最大化：标题栏最大/还原 + 底部「最大化/还原」按钮（文字跟窗口态同步），"
                "表格铺满。\n"
                "⑤配套修：AI 审核进度条按 total//100 分段刷新不再中途停；审核结果/备注来源列名"
                "归一（audit_result → 审核结果）+ 空表也保证两列存在，主表审核结果不再漏显。\n"
                "验证：新增文件 py_compile 通过；离屏冒烟 25/25 PASS（含 ⑩ 左栏 10 行序）。"
            ),
        },
        {
            "version": "v43.367",
            "date": "2026-11-12",
            "features": (
                "改完替代料列表，数据马上跟着退回去（裴哥：「我之前修改了替代料列表，数据可以"
                "实时更新，现在不行」）。链路本身没断——加/删/改/排序/导入每一步都会发信号、"
                "重算净偏差、刷主表；断的是**标记只加不减**：净偏差每轮都从「偏差数量」重新"
                "起算，`_替代料组` 却从不清空，于是删掉一对配对后净偏差数量回到了原始值，那两行"
                "还挂着上一轮的组名，「是否替代料」停在「是」。凡读这一列的都跟着错到底：替代料"
                "预警（filter_alt_alerts）、审核队列的「替代料」分类、统计卡替代料数、自动已读/"
                "自动隔离的 alt 判据、同组行色。\n"
                "①每轮重算先记下上一轮在这里成过组的行，再把分组列清空；算完只把「上轮成组、"
                "这轮散伙」的行退回「否」。为什么只退这些行：分析阶段是按「订单+物料」另打的一"
                "层标记（analyzer 里那套），净偏差函数不该顺手抹掉别人判的结果，散伙的行才是自己"
                "标上的。\n"
                "②「一条配对都不剩」那条提前返回的路径同样补上清空，否则整表退回时标记全留在"
                "「是」。这条以前靠调用方（导出控制器）自己写「否」兜着，谁换条路径调就漏。\n"
                "③坑：清空列图省事写 `= np.nan` 会被 pandas 定成 float64 列，随后往里面塞组名"
                "直接 TypeError（pandas 2.x 拒绝隐式升型），而这个异常正好被调用方的 "
                "try/except + silent 吞掉，表现成「点了没反应、也不报错」——所以这里必须是 "
                "object 列。改完拿四种走法各过一遍：加配对/删配对/换成不相干配对/原样重算，"
                "最后一项验证幂等。\n"
                "验证：tests/test_net_offset.py 新增 TestAltFlagRoundTrip 5 条（删配对后标记"
                "退回否且分组列清空、重算幂等、清空配对不留旧组、重置列必须能再写组名、分析阶段"
                "标记不被误伤）。反向验证过：把清空那行撤掉，第一条立刻红。离屏真起 MainWindow "
                "跑过一遍 add_pair/delete_pair，主表 净偏差数量 与 是否替代料 双向都跟着变。"
                "全量 731 passed / 1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，"
                "版本 v43.367。"
            ),
        },
        {
            "version": "v43.366",
            "date": "2026-11-12",
            "features": (
                "各看板最左亮起一列连续行号（裴哥 11-12：「看板里能不能显示序号」，选定"
                "「最左行号栏」）。要的是「这一屏第几行」：筛完从 1 重排、点列头排序后也"
                "还是 1、2、3 连着，方便口头定位「看板第 7 行那条」。\n"
                "①为什么不走「加一个序号数据列」：看板排序走 DataFrameModel.sort()（整块 "
                "DataFrame 就地重排），数据列跟着数值一起跑，排完序 1 号能跑到第 40 行；"
                "原先隔离区那条「序号」正是这么做的，还挤在首列 20 多 px，三位数就打省略号。"
                "这次把它删掉，改用 Qt 给行号留的那块**垂直表头**（主表的勾选道就在同一处）。"
                "新增 gui_pyside6/utils/row_number_gutter.py 一个出口：点亮 + 定宽 44px"
                "（新令牌 SIZE_PX[\"rowNumberLane\"]）+ 数字右对齐。⚠️ 垂直表头的 "
                "setDefaultSectionSize 管的是**行高**不是道宽，各看板原有的 28/36 行高一个没动。\n"
                "②行号文本的真源改一处：DataFrameModel.headerData 垂直分支原先返回 "
                "_data.index[section]+1（= DataFrame 行标签，筛完就跳号 1、7、23…），现在"
                "返回 section+1。主表不受影响：它挂的是 AuditProxyModel，那里早就写的是 "
                "section+1，两处从此同一句话；顺手把 row_check_header 里那句「= 原表行号」"
                "的错注释改对。\n"
                "③接线覆盖九块看板的十几张表：替代料、偏差率预警、负损/正损/半成品（内容组件"
                "与 DashboardShell 外壳代建的表）、隔离区三个页签（列表/失效复核/豁免台账）、"
                "翻箱守恒两页、数据稳定性四页、替代料长链。样式在 app 级 QSS 与"
                "tokens.build_dashboard_qss()/build_board_qss() 两处都加了 "
                "QHeaderView::section:vertical（看板实际吃的是外壳那份，只写 app 级不生效），"
                "生成产物 themes/*_dashboard.qss 已同步重生成。\n"
                "④顺手修掉截图里那个真 bug：**「已读来源」出现两列**。根因不在 pandas——"
                "DataFrameModel 本来就把第0列渲染成已读图标、第1列渲染成「手动/自动」，表头"
                "文字「状态 / 已读来源」也是它硬写的；隔离区又自己加了一对同名的文本列，于是"
                "并排两个「已读来源」。同时 setDataFrame 会把 _read/_read_source 提到最前两列，"
                "而隐藏代码拿的是**输入 df 的列号**，整套隐藏列因此错位（同一函数里恢复默认"
                "排序用的却是模型列号，两处不一致）。改成隐藏列号一律按模型列序算，并把那对"
                "重复文本列只藏不删（导出 Excel 仍然有字可写）。\n"
                "验证：新增 tests/unit/test_row_number_gutter.py（19 条：模型行号=视图序号且"
                "排序后仍连续（含「排序确实生效」的反证）、道点亮/定宽/右对齐/幂等/不碰行高、"
                "十个文件逐个点名必须调用 enable_row_numbers 且不再 setVisible(False)、"
                "隔离区不再有 序号 数据列且隐藏按模型列序、setDataFrame 会把内部列提到最前、"
                "两套主题三处 QSS 都带 section:vertical）。反向验证过：把 helper 从某个看板"
                "撤掉、或把 headerData 改回 _data.index，对应用例立刻红。"
                "全量 726 passed / 1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，"
                "版本 v43.366。"
            ),
        },
        {
            "version": "v43.365",
            "date": "2026-11-12",
            "features": (
                "左栏「审核队列」徽标不再虚高（裴哥 11-12：「我未审核的只有 100，他审核队列"
                "还有 1591」）。不是数错了，是它一直在数另一件事：点开队列看到的是"
                "「隔离区 / 变动提醒 / 替代料 / 偏差率预警」四类里未读且值得核对的行，"
                "而徽标走的是 (主表 _read==0).sum() = **全表未读**——主表装的是每一行物料"
                "（分析阈值取 0.0，零偏差的也在表里），加上从没被标过已读的行默认算未读，"
                "于是 100 变 1591。\n"
                "①判据收成一处真源 MainWindow._unread_audit_masks：四类各返回一条与主表等长"
                "的布尔掩码。汇总弹窗的四行条数、左栏徽标、清零自动关闭判定都读这一份，"
                "从此不存在「弹窗说 100、徽标说 1591」。\n"
                "②徽标 = 四类掩码求并集后计数（去重，不是四个数相加）——同一行既在隔离区又"
                "命中偏差预警只数一次；相加会把它算两遍。胶囊上加了悬浮说明，点之前就知道"
                "这个数是怎么来的。\n"
                "③KPI「未读」卡片与底部状态条的未读保持原口径（它们本来就叫未读，说的"
                "是全表，改反而误导）。只有「审核队列」这一行按队列算。\n"
                "验证：新增 tests/unit/test_audit_queue_badge.py（7 条：去重 4 / 相加 6 / 全表 10 "
                "三个数互不相同以区分口径、重叠行只数一次、徽标与弹窗四行同源、标已读后两边"
                "一起掉、空数据返回 0/None、左栏确实改走 _unread_audit_count 且全表未读算式已"
                "移出）。反向验证过：把徽标改回 (df['_read']==0).sum()，前两条立刻红。"
                "全量 707 passed / 1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，"
                "版本 v43.365。"
            ),
        },
        {
            "version": "v43.364",
            "date": "2026-11-12",
            "features": (
                "四件小功能一起走（裴哥 11-12 连着提的四句话）：\n"
                "①「导入数据的时候数据预览自动展开」——读到数据那一刻，左栏「数据预览」"
                "自己展开，不用再点一次。收在 DataController._set_preview 一个出口里"
                "（成功/失败两条路径都经过它），展开走 setChecked 而不是直接显示 body，"
                "于是「互斥收起别项 + 栏宽拉回 360」都沿用 _on_toggle，不会出现两个 body"
                "同时开的畸形态；已经开着就什么都不做，免得用户刚手动收起、下次刷新又弹开。\n"
                "②「翻箱守恒这里按明细列出，现在在同一行不好核对」——看板加第二页「组件明细」，"
                "一行一组件（原先一单一行、整单组件用「；」挤在两个格子里）。判别照用导出侧"
                "同一个 _food_kg_of，所以明细的「计入KG」按单求和必然等于结论页的「投入食物合计KG」，"
                "两页不会各算一套；筛选两页共用，导出跟着当前页走。\n"
                "③「把这个看板移到看板里」——「翻箱守恒」从菜单栏「审核」搬进操作栏「看板」"
                "下拉，和别的看板同一处（看板菜单 8 项 → 9 项）。\n"
                "④「各看板默认展示未读的数据，如果没有数据要给出提示」——负损/正损/替代料三块"
                "看板原先在「未读 0 条」时会悄悄把口径换成「全部」，用户以为在看待办其实看的是全量，"
                "而按钮还写着「未读」（显示与生效两套）。这条退路全部删掉，默认就是未读、不退；"
                "偏差率预警补上同样的默认。空表不再是一片白：新增 gui_pyside6/utils/board_empty_hint.py，"
                "提示浮在表体中央，三种空各说各话——真没数据 / 「未读 0 条 · 已读 N 条，要看已读请切全部」/"
                "被筛选条件筛没了（报原始条数）。翻箱守恒、隔离区、数据稳定性、替代料长链四块没有"
                "已读概念，按各自的控件写提示语（不会让人去找一个不存在的「重置」按钮）；字色走设计"
                "令牌 Thm.color(\"textMuted\")，暗色主题下不错色。\n"
                "验证：新增 tests/unit/test_board_empty_hint.py（14 条：文案真源三种空各一条、"
                "提示显示/撤换/清空、负损全已读时口径仍停在未读且反证切「全部」能看到那 4 行、"
                "正损与半成品默认同为未读、替代料看板不再放宽、翻箱两页提示跟着筛选）+ "
                "tests/unit/test_flip_check_detail_page.py（7 条，含「明细求和回对结论」这条反证）+ "
                "test_toolbar_reorg.py 补导入自动展开；看板菜单计数 8→9。反向验证过：把 "
                "_recall_stashed_board 提前 return、把 alert_dialog 的回退留着，对应用例立刻红。"
                "全量 700 passed / 1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，"
                "版本 v43.364。"
            ),
        },
        {
            "version": "v43.363",
            "date": "2026-11-12",
            "features": (
                "看板「让位」而不是关掉：双击看板行跳到主表后，点横幅「清除」→ 那块看板自己"
                "弹回屏幕原来位置，筛选、滚动、选中行都还在（裴哥 11-12：「跳转到主面板，清除"
                "之后可以返回到原来的看板那个位置」）。\n"
                "①上一版 v43.361 只解决了「不留空白面板」：双击之后看板整窗隐藏。这一版把隐藏"
                "变成可逆——看板不 close()，只 hide()，所以 WA_DeleteOnClose 不触发，窗口和里面"
                "的状态都还活着。\n"
                "②内容组件新增第二条信号 handoff_to_main（已让位给主表），和原有的 close_requested"
                "（用户点「关闭」，整窗真销毁）分开，两条语义不同不能并成一条：负损/正损/半成品"
                "三块看板的双击定位、右键「下钻该车间」共 6 个发射点全部改走 handoff_to_main；"
                "关闭按钮仍走 close_requested。\n"
                "③承载控制器 _stash_board 隐藏窗口的同时把「要弹回哪个窗」交给主窗（_link_return_board）；"
                "主窗清除联动时在恢复筛选、跳回原来那行之后调 _recall_stashed_board 把窗口 show/"
                "raise/activateWindow。期间用户从任务栏把看板真关了也不报错（C++ 侧已销毁只吞掉）。\n"
                "④半路「重置筛选」会把这条待弹回的引用一并清掉，不会出现「清了别的、看板莫名弹出」。\n"
                "验证：tests/unit/test_dashboard_shell_filters.py 的看板关闭用例重写成三条（双击只让位"
                "不销毁、关闭按钮仍真关、三个组件里都不许出现 self.close()）+ test_filter_presets.py"
                "补 1 条端到端（开看板 → 联动 → 让位 → 清除 → 看板弹回且主表停在原来那行）；反向验证"
                "过——把 _recall_stashed_board 提前 return，用例报「清除联动后看板没有弹回原位」；"
                "全量 678 passed / 1 "
                "skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，版本 v43.363。"
            ),
        },
        {
            "version": "v43.362",
            "date": "2026-11-12",
            "features": (
                "联动视图点「清除」之后，主表回到钻取前停着的那一行（裴哥 11-12：「联动视图关掉，"
                "能不能跳回原来的位置」）。原先清除只做了一半：筛选条件按快照恢复，光标却留在"
                "刚才钻进去的那一行上，等于「看回来时自己在哪儿」这件事每次都要重新找。\n"
                "①发起联动那一刻记两样东西：主表当前行的 data_id、流程订单框里的原值。用 data_id "
                "而不是表格第几行——恢复筛选后行序可能重排，按值找才靠得住。\n"
                "②清除时：条件恢复 → 流程订单框回填原值（原先它一直显示着联动用的那个订单号，"
                "面板显示的与生效条件不一致，下次动筛选会把订单号悄悄带回来）→ 按 data_id 选回"
                "原来那行并滚动过去。\n"
                "③只在这一行「恢复筛选后仍然看得见」时才跳；被筛掉了就不硬跳（硬跳等于把选区丢"
                "到隐藏行上，反而清空选区）。\n"
                "④横幅文案改为「点击「清除」恢复原筛选并回到原来那行」，让这条行为写得出来。\n"
                "验证：tests/unit/test_filter_presets.py 补 2 条 + 一个把模块级主窗恢复到干净态的"
                "helper（前面用例把 w.proxy_model 换成过裸模型）；反向验证过——去掉跳转那一步用例"
                "报 'd3' != 'd5'，去掉可见性判据用例报「不该往隐藏行跳」；全量 673 passed / 1 "
                "skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，版本 v43.362。"
            ),
        },
        {
            "version": "v43.361",
            "date": "2026-11-12",
            "features": (
                "修好「在看板里双击某行 → 变成一块空白面板，还要再关一次」（裴哥 11-12 原话）。"
                "先答「是不是刚改的锅」——是：11-10 那次「看板可以多开几个」的改造（v43.340 / `1ba50f6`）"
                "把负损/正损/半成品三块看板从模态单开改成非模态多开：承载窗口换成了控制器现建的"
                "一个 QDialog，看板内容组件"
                "从「窗口本身」降级成窗口里的一个子控件；而双击定位主表、右键下钻车间之后那句"
                "关窗代码还写着 self.close()。旧语境下它关的是整窗，新语境下它只把内容组件藏起来，"
                "空壳窗口照样开着——于是主表其实已经跳好并选中了，挡在前面的却是一块空白面板，"
                "关掉它才看到主表。\n"
                "①neg_loss_content / pos_loss_content 各两处（双击定位后、右键「下钻该车间」成功"
                "后）改成发 close_requested 信号，由承载窗口自己 close()——这条路径本就是半成品看板"
                "v43.340 当时的正确写法，另两块看板漏改。\n"
                "②离屏实测对照：旧写法 close() 后窗口 visible=True、内容 visible=False（正是空白"
                "面板）；新写法窗口 visible=False。整块看板组件里已不允许再出现 self.close()。\n"
                "验证：tests/unit/test_dashboard_shell_filters.py 补 3 条（负损/正损各自宿主窗口"
                "在双击后整窗关闭 / 两个组件文件 AST 无 self.close() / close_requested 信号在位）；"
                "全量 671 passed / 1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，版本 "
                "v43.361。"
            ),
        },
        {
            "version": "v43.360",
            "date": "2026-11-12",
            "features": (
                "右键「复制为微信草稿」不再把物料名称截成 20 个字（裴哥 11-12：「复制微信草稿的时候，"
                "物料名称不全」）。先回答「是不是刚改的锅」——不是：这个 20 字上限从功能诞生那天"
                "（v43.231 加右键菜单时）就写死在代码里，11-07 那次重构只是把整段实现原样搬进 "
                "InteractionController，一直没被注意到；名字超过 20 字的物料（带规格/箱装/出口口径"
                "的那种）尾部就被切掉，而对方要看的恰恰是尾部。\n"
                "①interaction_controller.py 的 `get_col('物料名称', …)[:20]` 去掉切片，名称按原样"
                "整段进草稿；其余字段（订单/编码/定额/实际/偏差/备注）口径不变。\n"
                "②wechat_draft_config 默认字段里那条同样的 `str(v)[:20]` 一并去掉，避免哪天草稿改"
                "回读配置时截断又自己长回来。\n"
                "验证：tests/unit/test_interaction_controller.py 补 1 条行为用例（真实 controller + "
                "23 字物料名，断言剪贴板文本里名字完整、且用例自带「名字必须长于 20 字」的防空跑）；"
                "全量 668 passed / 1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，版本 "
                "v43.360。"
            ),
        },
        {
            "version": "v43.359",
            "date": "2026-11-12",
            "features": (
                "负损看板去掉开箱默认关键字（裴哥 11-12 一句话：「把负损看板里的默认关键字去掉」）。"
                "原先 NegLossContent 一打开就在关键字框里预填「彩罐 , 托盘 , 手包袋」，那是当年"
                "为包材负损定的业务口径，写在代码里；问题在于它长得像「没筛选」——框里有字，用户"
                "以为是自己的筛选条件，其实一打开就已经被过滤掉一大批行，而状态条那句「名称含"
                "「…」」也把这层当成常规口径在播报。\n"
                "①_DEFAULT_KEYWORDS 常量整个删掉，关键字框留空并加占位提示「留空=不过滤」，"
                "让人一眼看出空着是有意为之而不是筛选器坏了。\n"
                "②「重置」跟着改：不再回填那三个词，而是清空关键字框，其余仍回到开箱口径（未读、"
                "不含未投料、排除隔离区、其他条件全部）——负损口径与未读是看板本身的定义，留着；"
                "关键字是用户自己填的，重置就清掉。\n"
                "③状态条文案：关键字为空时不再输出「名称含「」」这种空壳，只剩「共 N 条（不含未"
                "投料 · 全部）」。\n"
                "④范围只按原话动负损：正损看板（pos_loss_content.py）里同样那三个默认值这期没碰，"
                "要不要一起去掉等裴哥定。\n"
                "验证：tests/unit/test_dashboard_shell_filters.py 补 3 条（开箱关键字框为空且不"
                "计入激活条件 / 重置清空关键字 / 占位说明在位）；全量 667 passed / 1 skipped / "
                "2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，版本 v43.359。"
            ),
        },
        {
            "version": "v43.358",
            "date": "2026-11-12",
            "features": (
                "隔离区「豁免」全修 + 审核后变动自动作废（裴哥 11-12：「我选择全修，但是有一点，"
                "如果触发了审核后变动，豁免失效，并给出提示」）。先回话「是不是没生效」：一半生效。"
                "当场移出隔离区、失效复核跳过它、快照未完结跳过它、列表里的「豁免」列都是真的；"
                "漏的是最要紧的一环 —— 自动隔离从来不看豁免，于是每次分析完，规则命中的这条又被"
                "抓回隔离区，看上去就是「豁免点了没用」。\n"
                "①语义先定死：豁免说的是「这条人被人工判过了」，与它此刻在不在区里无关。所以"
                "core/quarantine_manager.get_exempted_uids() 刻意不加 restored_at IS NULL —— 标记"
                "豁免那一步会同时把记录移出（restored_at 有值），一按在区过滤，豁免就只在点下的"
                "那一刻生效，下次自动隔离又抓回来。get_exempted_records() 把 restored_at 带出来，"
                "台账才能区分「在隔离区」和「已移出（豁免生效中）」。\n"
                "②三个消费点接线：自动隔离把 exempted_hit 从 new_ids 里减掉，提示诚实写明"
                "「N 条已豁免未抓回」，全部命中项都被豁免挡掉时不再假装「均已在隔离区」，而是告诉"
                "去哪取消；已读对账 uids -= get_exempted_uids()（挡的是库里 exempted=1 且仍在区的"
                "历史遗留行，既不自动标已读也不翻回未读）；新增第三页「豁免台账」，因为一旦不再"
                "抓回，旧界面上就再也找不到这条记录，「取消豁免」会变成永远点不到的按钮 —— 台账"
                "列出所有已豁免行，「↩ 取消豁免并放回隔离区（选中行）」作标记、写回库、置主表 "
                "_quarantined=1，反悔有路可走。\n"
                "③作废判据不自造：改动检测的唯一真相是主表 _post_audit_changed==1（由 "
                "ReadStatusService.restore_read_status 拿实际数量/备注原因/产量与已读基线快照比"
                "对得出，KPI「审核后变更」格和变动提醒读的是同一列）。作废只取「已豁免 ∩ 已变动」"
                "的交集，绝不重算第二套判据 —— 同口径原则。\n"
                "④作废不等于塞回隔离区：_revoke_exemptions_on_post_audit_change 只解除标记，"
                "重新入区交给紧随其后的自动隔离按现行规则判定，所以调用点必须排在 "
                "_auto_move_to_quarantine 之前（这次分析就重新过一遍）。提示三处齐发：toast "
                "warning「🔓 N 条已豁免记录在审核后又被改动，豁免已作废…」+ 状态栏 + 日志，"
                "文案指向「隔离区 ▸ 豁免台账」。没有 _post_audit_changed 列（还没建基线）或库里"
                "没有豁免行时静默返回，不打扰正常分析。\n"
                "⑤顺手修掉两处显示 bug：_toggle_exempted 的「取消豁免」分支写的是「豁免 = 是」，"
                "点完列表仍显示已豁免；DataFrameModel.setDataFrame 会给任何表自动补 "
                "_read/_read_source 两列，失效复核与豁免台账里露出来就是「一列 0 + 一列空白」，"
                "两页改用同一个 _hide_read_cols 收掉。批量作废的返回值用 len(uids) 而不是 "
                "conn.total_changes —— 后者是连接累计值，会把别人做过的改动一起报进来。\n"
                "⑥测试卫生：控制器里 _auto_move_to_quarantine 有一处函数内 "
                "from core.quarantine_manager import add_quarantine_batch，补丁目标因此分两套"
                "（QM 与 CTRL）；新增的豁免读走模块级名，既有 7 处对账测试不 patch 就会去读真实 "
                "audit.db，已一并补上 patch(CTRL.get_exempted_uids, return_value=set())。\n"
                "验证：新增 tests/unit/test_quarantine_exempt_phase4g.py 23 条（豁免语义不看 "
                "restored_at / 台账明细带状态与判定依据 / 批量作废只动传入项 / 自动隔离跳过豁免并"
                "诚实提示 / 无豁免时行为与修复前一致 / 对账既不标已读也不翻回 / 全豁免时提前返回"
                "零读零写 / 作废只取交集且不越权写隔离区 / 提示文案与 warning 级别 / 调用顺序钉死"
                "在自动隔离之前 / 台账三页结构与计数 / 取消豁免闭环与依据快照回落 / 辅助列隐藏）；"
                "失效复核页补 1 条同口径；全量 664 passed / 1 skipped / 2 xfailed / 4 xpassed；"
                "离屏冒烟 25/25 PASS，版本 v43.358。"
            ),
        },
        {
            "version": "v43.357",
            "date": "2026-11-12",
            "features": (
                "隔离区「失效复核」扫描后自动选中（裴哥 11-12 提的新功能：「点击扫描失效，"
                "可以自动选中列出的行，然后我就可以点击设为已读并移出隔离区（选中行），不需要"
                "我手动选中」）。原先点完扫描只是把失效记录列出来，右侧两个「（选中行）」按钮"
                "仍然要先手动框一遍才可用 —— 而列出来的这批本来就是准备一起处理的，多出来的"
                "一次框选纯属白干，还会让人误以为「没选中＝没生效」。\n"
                "①渲染顺序决定了写法：_render_expired 末尾会 setModel 换掉整个模型，Qt 也随之"
                "换掉 selectionModel，选中态在换模型的瞬间就没了；所以自动全选必须排在恢复排序"
                "之后、作为整段渲染的最后一步，放在扫描入口反而会被排序冲掉。\n"
                "②只有「扫描失效」这一个入口会自动全选。打开弹窗时的初始渲染、移出后的 "
                "_refresh_self、关键字搜索后的重渲染都保持原样不预选 —— 尤其搜索会重建模型，"
                "若顺手全选，用户刚缩小了范围就被整批选中，等于把筛选结果悄悄放大回去。\n"
                "③红线：只改选中态，不改状态。扫描不会调用 save_read_status_batch，也不会把谁"
                "移出隔离区，主表 _read/_quarantined 一根手指都没碰；已读与移出仍然要点按钮，"
                "符合「状态变更要手动」的既定口径。超额投料（>10%）压根不进失效列表，自然也不"
                "会被自动选中。\n"
                "④看得见的说明：计数条扫描后写「失效记录：N 条（已自动全选，可直接点右侧按钮）」，"
                "toast 同样写明；Tab2 顶部说明补一句「扫描只会选中行，不会替你改状态」，两个按钮"
                "加悬浮提示说明想只处理一部分就用 Ctrl/Shift 改选；空结果时提示改成「没有失效记录」，"
                "不再显示「已全选」。扫描按钮也收成了 self.btn_scan_expired 属性，测试能真点。\n"
                "验证：新增 tests/unit/test_quarantine_expired_autoselect.py 9 条（扫描后全选 / "
                "文案与计数 / 点按钮直接生效且带全部 id / 移出按钮同样可用 / 扫描本身绝不落库 / "
                "空结果不选中 / 初始渲染不预选 / 手动改选后按用户选择走 / 说明文案钉字）；全量 "
                "640 passed / 1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，版本 v43.357。"
            ),
        },
        {
            "version": "v43.356",
            "date": "2026-11-12",
            "features": (
                "第四期E · 阈值与提醒（设计稿 rules.html 第三页）+ 同口径落地。设计稿"
                "把这一页写成「第四个独立窗口」，实际情况更轻也更要命：压根没有窗口。"
                "五个数抄在十一处 —— 偏差率预警阈值写在主表橙色高亮（data_frame_model."
                "_build_cache）、颜色筛选（classify_row_color_keys 与筛选计划）、偏差率"
                "预警看板（dashboard_controller）、KPI 偏差预警格、未读汇总计数；真异常"
                "阈值写在 KPI 与状态条两处；两个「排除」开关是每处各自抄一遍的注释；AI "
                "通过率下限只存在于设计稿里。动手时又翻出四处：替代料看板与三个看板内容"
                "组件的颜色筛选各自 ``threshold = 10.0``，再试着从 AlertMonitor 猜一个值，"
                "猜不到就用 10 —— 而 AlertMonitor.threshold 从来没人更新过。改一个数要改"
                "十一行代码，而 core/config_loader.py 里那个 alert.threshold_percent 没有"
                "任何调用者 —— 配置里写着、代码里没人读，比没写更容易骗人，所以本期不复用"
                "它，另立真源。\n"
                "①core/threshold_config.py 成为唯一真源：5 个键（两个阈值 + 一个下限 + "
                "两个开关）、原子写（.tmp + os.replace）、坏文件回落默认并留日志、进程内"
                "缓存供热路径；判据 API 是 dev_alert_mask / anomaly_mask / unfed_mask / "
                "substitute_mask / rate_series / ai_pass_rate，全部在缺列或缺表时返回 "
                "None 而不是 False —— 「无从判断」和「一条都没有」是两回事，界面必须能"
                "区分。路径复用 core/auto_read_rules._resolve_config_path，不再抄第三份 "
                "frozen 分支。\n"
                "②先钉后改：改造前那几处字面量的共同表达式逐字抄成参考实现（金矿快照 17 "
                "条，test_threshold_config_phase4e.py），默认配置下新函数与它逐行等价，"
                "然后才动七处消费点。钉 >=（不是 >）、+100.0% 才算 SAP 钳位（-100.0% 是"
                "未投料、走另一个开关）、定额=0 与 实际=0 的差别、NaN 记 0、真异常沿用"
                "今天「只排替代料、不排钳位与未投料」的别扭口径 —— 本期改的是谁说了算，"
                "不是怎么算。顺手抓到两处真不一致并一并修掉：带百分号的字符串偏差率在主表"
                "算命中、在 KPI 算 0（这就是「同一屏两种红」的成因之一），统一由 rate_series "
                "剥 % 与空白；状态条那句「已排除替代料」其实从来没排过，现在真排。\n"
                "③Tab③ 三张卡：gauge 偏差率口径（预警阈值含等号 / 真异常阈值不含）、"
                "shield 不计入预警（两个开关）、bell AI 通过率提醒。默认值就是改造前的字面量"
                "10 / 30 / 80 / 两开，不动行为不变。预览条用**草稿值**走生产同一个 "
                "dev_alert_mask，红线下钻行写明「以上是未保存的草稿；当前生效值仍是已保存"
                "的那一套」；关掉未投料排除时红字写「N 行实际=0 会一起亮橙色；它们仍留在"
                "隔离区等人工审计，本页不改变谁被自动已读」—— 设计稿那条红线在界面上必须"
                "看得见，测试直接钉文案。主表没有偏差率列时数值显示「—」并写「无从判断…」，"
                "不许显示 0。\n"
                "④保存当场生效，不靠重启：新增 MainWindow._apply_thresholds 把新值推到 "
                "AlertMonitor.update_config、AuditProxyModel.set_alert_threshold（这个 "
                "setter 从写下来到今天零调用者，本期终于有了第一个）、源模型新增的 "
                "refresh_threshold_colors（只重算颜色缓存，不走 setDataFrame 的 df.copy()，"
                "否则勾选/滚动/排序这些视图状态全丢），最后复用 _on_view_model_data_changed "
                "把 KPI 带、状态条、左栏徽标、未读汇总拉一遍。规则中心「保存全部」与三页"
                "各自的保存按钮都走这条链。\n"
                "⑤入口收敛：工具栏「更多 ▸ 自动隔离规则」原先单开一个旧窗口（和规则中心"
                " Tab① 是同一套配置的两个编辑处），现在只是转发 _open_rule_center(open_tab=0)；"
                "中心插成四页（③ 阈值与提醒，影子预览顺延为 ④），菜单标题与窗口副标都补上"
                "「阈值」—— 入口收了，名字也得跟着收，否则用户找不到。KPI 通过率那格原先只认"
                "英文列 audit_result，而阈值页预览两种列名都认，同一张表会 KPI 显示「--」、"
                "预览显示「67%」，列探测统一交给 ai_pass_rate。\n"
                "⑥四处看板颜色筛选（替代料看板 + 负损/正损/半成品三个内容组件）不再自己"
                "凑 10.0 与猜 AlertMonitor，改为让 classify_row_color_keys 直接读配置。另外"
                "三处显示给用户看的百分号同样不再写死：偏差率预警看板的窗口副标题、KPI 偏差"
                "预警与真异常两格的悬浮提示，都改成刷新时按当前取值现拼 —— 阈值调成 15 还写"
                "「≥10%」是另一种「同一屏两种红」。\n"
                "⑦两处刻意没并进来，写进模块 docstring 免得下个人当已完成：(a) 筛选面板的"
                "「动态阈值」dyn_thresh_spin（默认 10.0）只喂 Excel 导出的 Sheet3 无备注预警"
                "与 Sheet4 中间地带分界，它是每次分析前可手改的报表参数，和界面判据并成一个"
                "就意味着改一次阈值悄悄改导出结果，得单独决策；(b) 偏差率区间筛选下拉的"
                "「绝对值>=10% / >20% / >30%」是用户挑的过滤档位而不是阈值，跟着配置漂移只会"
                "让保存后筛选条件莫名变宽。\n"
                "验证：新增 tests/unit/test_threshold_config_phase4e.py 17 条（金矿快照 + "
                "开关语义 + 读写）与 tests/unit/test_rules_center_phase4e.py 27 条（表单→落库 /"
                " 预览=生产 / 保存→活对象 / 入口收敛 / 红线文案）；test_rules_center_phase4d.py "
                "的中心 tabs 3→4、冒烟项 ⑪ 同步；全量 631 passed / 1 skipped / 2 xfailed / "
                "4 xpassed；离屏冒烟 25/25 PASS，版本 v43.356。"
            ),
        },
        {
            "version": "v43.355",
            "date": "2026-11-12",
            "features": (
                "第四期D · 规则中心 Tab② 自动已读重做（与 Tab① 同一套形态，设计稿 "
                "rules.html 的第三页）。旧版是一条从上到下的长表单：总开关、两个全局排除开关、"
                "只有「1. 名称（已停用）」一句的规则列表，再一个 QGroupBox 塞规则名、两个豁免"
                "复选框、动态条件行和一句自然语言摘要 —— 配完规则只知道「写了什么」，不知道"
                "「会读掉谁」，尤其不知道实际=0（未投料）的行默认会被一起读掉。\n"
                "①形态：左列 240px 规则列表（每条「命中 N 条 · 占比 x.x%」）+ 右列抬头"
                "（名称/启用/编号 R-00N/↑↓/删除）+ 语义行（条件 全部满足 AND × 规则 任一命中 "
                "OR）+ 三张卡（条件 / 全局排除（所有规则共用）/ 本条规则的豁免）在固定高度里"
                "滚动 + 底部真实命中预览条。条件行收成「若/且 + 类型下拉 + 参数」，示例进悬浮"
                "提示。两页共用的外壳件（尺寸常量、全套零 hex QSS、列表行控件、卡片与字段工厂）"
                "抽成 gui_pyside6/dialogs/rule_editor_kit.py —— 同一个窗口的两页各抄一份 QSS，"
                "改一处圆角另一处必然漏，正是设计稿改进点 4 点名的「两个真源」；本页只剩三个特有"
                "选择器。顺带修 4C 留下的缺陷：↑↓ 两个工具按钮没设图标，看着是两块空白。\n"
                "②schema 与语义一个字没动：每条规则仍只有 name / enabled / "
                "ignore_exclude_unfed / ignore_exclude_units / conditions 五个键，"
                "config/auto_read_rules.json 不需要迁移；_commit_editor 用 update 保留历史键。"
                "动手前先把模块头那句「已读原因取列表顺序靠前的那条规则（列表顺序即优先级）」拿去"
                "对照生产落库路径 —— mark_read_batch 只记 read_source='auto'，从不记规则名，"
                "所以自动已读根本没有「命中即停」这回事，两处过期注释已改，界面脚注写成"
                "「上下顺序不改变哪些行被读掉，排序只影响这里的阅读顺序」，也没照抄 Tab① 的"
                "「命中即停」。\n"
                "③预览与生产同源：core/auto_read_rules.py 新增只读 API（match_read_rule_mask / "
                "compute_read_rule_hit_counts / describe_read_rule_hits / read_scope_mask / "
                "count_unfed_rows），生产 compute_auto_read_mask 改为委托同一个 "
                "_iter_read_rule_masks。重构前先把当时的输出抄死成金矿快照 12 条，重构后逐字节"
                "相同；「真跑会读掉几条」用 read_scope_mask（未读 且 不在隔离区）算，与隔离区"
                "控制器同一判据 —— 隔离区记录由「隔离区已读对账」专门管，规则中心不碰。\n"
                "④实际=0 红线不许粉饰：预览条正面写「其中 N 条实际=0（未投料）—— 现在会被一起"
                "自动已读」，被全局开关挡掉时改口「已被全局开关挡掉：排除未投料（实际=0）」；"
                "试跑走生产并集，未投料条数 >0 时用提醒弹窗并在详情里给出「勾排除未投料或把单位"
                "列进清单」的出路；主表没有 _read 列时写「说不准真跑会读掉几条」，不许把 0 说成"
                "「一条都没读掉」；表里没有「实际数量」列时 count_unfed_rows 返回 None，界面写"
                "「无从判断」，不写「不含未投料行」。全程界面上不出现「已处理」暗示。\n"
                "⑤两个自己写出来的坑，测试当场抓到：(a) text 类条件只设了 placeholder 没 "
                "setText，回填后已保存的「600」前缀在界面上是空的 —— 现在按 get_condition() 的"
                "真值钉住；(b) 条件类型清单与 core 注册表不同步会让 combo 与参数控件错位、"
                ".value() 撞 QLineEdit 直接崩，沿用末尾自动追加的兜底并补了四种类型切换的用例。"
                "规则中心同时把主表递给 Tab②（原先只有 Tab① 拿到），两页的「保存规则」都接 "
                "saved 信号收起中心；dialog_chrome 白名单里 auto_read_rule_dialog.py 已套档、"
                "移出 APPLY_TODO 并加入 message_box 迁移清单。\n"
                "⑥还有两个是量出来的、不是看出来的：(a) Tab② 的 minimumSizeHint 宽度 1078，"
                "比 large 档的 960 还宽（Tab① 是 898）—— 长段免责话全塞在不换行的预览条后缀"
                "里，档位只是起点、内容最小尺寸会把窗口顶开，于是把说明拆进可换行的红线下钻"
                "行、试跑后缀改短，实测 946；(b) 数值类条件只有一个输入控件时，QHBoxLayout 把"
                "剩余空间摊到控件两侧，参数飘到行的正中间，补一个 addStretch 让它贴着类型下拉"
                "左靠。两条各钉了一个几何用例，免得下次改 QSS 又飘回去。\n"
                "验证：新增 tests/unit/test_auto_read_hit_preview.py 12 条（金矿快照 + 只读预览 "
                "API + 红线）与 tests/unit/test_rules_center_phase4d.py 27 条（形态 + 同源 + "
                "诚实的「说不准」+ schema + 只读 + 外壳 + 两条尺寸几何）；全量 585 passed / "
                "1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS，项数与 4C 相同 —— 冒烟里"
                "「规则中心 tabs=3」这条没变，说明没误伤既有结构。"
            ),
        },
        {
            "version": "v43.354",
            "date": "2026-11-12",
            "features": (
                "第四期C · 规则中心 Tab① 自动隔离重做（设计稿 v43.333 rules.html 的新形态"
                "落到 Qt：旧版是一条 18 字段的长表单，勾一下「限定类别」整张表从 680px 长到 "
                "1180px、滚动位置丢失，20 个单位复选框吃掉半屏，预览只有一句自然语言摘要 —— "
                "设计稿现状诊断 1~4 点逐条对应，本期一次做完）。\n"
                "①形态：左列 240px 规则列表（每条显示「命中 N 条 · 占比 x.x%」，停用那条显示"
                "「已停用 · 命中 —」而不是 0），右列抬头（名称/启用/编号 R-00N/上移·下移·删除）"
                "+ 语义行（组内 任一满足 OR × AND × 组间 全部满足，把原先靠一行「—— 偏差率 / "
                "编码 / 车间 等条件 ——」假装说过的组间关系写成一句人话）+ 三张条件卡（物料维度 / "
                "数值维度 / 组织与状态）在固定高度区里滚动 + 底部真实命中预览条（试跑 / 保存）。\n"
                "②持久化 schema 一个字没动：编辑区仍然只产出 DEFAULT_RULE 那 16 个键，"
                "config/auto_quarantine_config.json 不需要迁移。设计稿第三张卡画的「半成品分类」"
                "刻意没做成新字段 —— 匹配器把「半成品重分类」列当作 category_value 的优先匹配源"
                "（v43.97），单独立一行等于两个控件抢写同一个键；那一行只留解释文案，候选值直接"
                "并进「限定类别」多选。_commit_editor 用 update 而不是整体替换，历史键（旧版本或"
                "外部工具写的备注）不会被静默删掉，测试专门钉了这一点。\n"
                "③预览接 4B 的 describe_rule_hits / compute_rule_hit_counts，与生产隔离同一个 "
                "_match_single_rule：界面上的数字等于匹配器的数字，「预览一套算法、真跑另一套」"
                "从结构上没了第二个来源。试跑把草稿替换进 rules 再走 compute_auto_quarantine_ids，"
                "因此能看到「全表净隔离 N 条 · 归属本条 M 条」—— 被靠前规则抢走多少一目了然。"
                "全程只读：不写配置、不改主表、不碰隔离区，测试用 deepcopy 与字节对比钉住。\n"
                "④标签换行被裁这一坑，记下来免得再踩（三次尝试都错，最后一次才对）：Qt 的 "
                "heightForWidth 只在顶层布局兑现，控件一旦嵌进 QHBoxLayout（字段行）再套 "
                "QScrollArea，父布局就只按 minimumSize 分配高度。改 _ChipFlow.minimumSize 报多行 "
                "→ 单位标签 56px 仍缺 19px；改控件级 minimumSizeHint/sizeHint → 反而退到 31px；"
                "真正的原因有两层：一是标签的实际宽度要等 QSS 的 padding 在 polish 后才生效，"
                "构造时量到的偏窄，所需行数会少算一行（49px 实为 75px），所以补救必须延后一拍"
                "（QTimer.singleShot(0)）；二是 widgetResizable 的 QScrollArea 只在 viewport 变化时"
                "重问内容尺寸，控件自己长高它不知道 —— 实测内容停在 640 而布局已需要 655，缺的 "
                "27px 正好从标签第三行身上抠走，第三行于是和下面的提示叠在一起。最终做法：控件按"
                "当前行宽算出要几行，用 setFixedHeight 把高度变成自己的最小尺寸（宿主压不掉），"
                "再向上找到 QScrollArea，先 layout().invalidate() 再按 max(viewport, 布局需要) 补"
                "一次 resize —— 直接读 sizeHint() 拿到的是本轮还没重算的旧值，这一步试过才对上。"
                "tests/unit/test_rules_center_phase4c.py 用「chip 底部 ≤ 控件高度、提示行 y ≥ 标签"
                "底边」把这条钉住。\n"
                "⑤顺手修了一处自相矛盾：_refresh_list 原先读 cfg['enabled'] 判断总开关，而"
                "cfg 要到保存才更新，导致勾掉开关时整列文案没反应、底部预览条却已经改了。现在"
                "开关状态一律取复选框（草稿），列表与预览条同源。\n"
                "⑥诚实措辞优先于好看：列表脚注写「排序请用编辑区上方的 ↑ ↓」，不照抄设计稿的"
                "「可拖动排序」（拖动没做）；「实际=0（未投料）」按口径永远进不了自动隔离，界面"
                "在数值卡里明写它须留在隔离区人工审计，任何视觉编码都不暗示它已被处理。旧版那句"
                "「当前规则预览」一句话摘要没丢，挪成了整页 tooltip（build_rule_summary）。\n"
                "验证：新增 tests/unit/test_rules_center_phase4c.py 17 条（形态 4 + 与生产同源 4 "
                "+ schema 与只读红线 5 + 布局回归 1 + 外壳/令牌 3）；全量 544 passed / 1 skipped / "
                "2 xfailed / 4 xpassed（4B 后 527）；离屏冒烟 25/25 PASS 且项数不变；pyflakes 干净。"
                "规则中心 Tab① 与独立薄壳都套了 dialog_chrome 的 large 档，APPLY_TODO 白名单随之"
                "缩到 4 个文件（自动已读页与三个看板弹窗，留给 4D/4E）。"
            ),
        },
        {
            "version": "v43.353",
            "date": "2026-11-12",
            "features": (
                "第四期B · 影子预览接生产匹配器（设计稿 rules.html 改进点 4 原话"
                "「预览必须跑真匹配器」—— 旧规则弹窗自己拼了一套布尔，预览报 428 条、"
                "真跑却是别的数。本期先把 core/auto_quarantine.py 的匹配口开出来，"
                "4C 才把控件接上去，所以界面这版还看不到变化）。\n"
                "①列探测成为唯一真源。12 组候选列名原先硬写在 compute_auto_quarantine_ids "
                "的循环前面，预览若要用就得照抄一份 —— 抄一份就是给「两套口径」留门。"
                "抽成模块级 _COL_CANDIDATES + _probe_columns(df)：一次探完整表，返回 "
                "{条件键: 实际列名或 None}。「多规则循环共用一次探测」由测试钉住（monkeypatch "
                "计数 == 1，旧实现是每条规则重探 12 列）。\n"
                "  amount（净偏差金额）只进预览、不参与任何匹配，候选与 "
                "components/bottom_bar.py 状态条「偏差合计」逐个对齐 —— 两处显示的金额口径"
                "必须一致，否则底部说 ¥1.5万、预览说 ¥1.8万。\n"
                "②「单条规则 OR 合并、列表顺序即优先级」也抽成唯一实现 _iter_rule_masks，"
                "按列表位置产出 (序号, 规则, 掩码)；序号跳过停用规则也不重排，隔离原因里的"
                "「第N条」必须等于用户在规则列表里看到的行号。新公开三件套全部只读、只走这"
                "一条路：match_rule_mask（刻意不看 enabled 与总开关，停用规则照样回答"
                "「若启用会匹配多少行」）、compute_rule_hit_counts（hits=本条单独命中数，"
                "net_hits=靠前规则抢剩后真正归属本条的数；总开关关闭时 net 恒为 0）、"
                "describe_rule_hits（命中数/占比/涉及金额/前 N 条样例，供预览结论条）。\n"
                "③生产结果一个字不许变 —— 动手前先把当时的 _match_single_rule（一长串位置"
                "参数那版）对一张 10 行 × 10 规则的表跑一遍，输出抄死成金矿快照 "
                "GOLDEN_HITS，重构后逐字节相同（A|1→第1条、A|2→第4条、A|6→第1条、"
                "A|7→第2条、A|8→第3条）。这张表是挑着写的：替代料、差值<1、超投、实际=0、"
                "半成品重分类有值/为 None、备注开区间边界、单位列候选、缺列保守，每条条件的"
                "开/关/缺列分支各占一格，语义一漂移就红。空表 / 无 data_id / 总开关关闭也"
                "分别钉住。\n"
                "④写测试时自己先错了一处，记下来免得再犯：以为 R1 命中 3 条（把「定制彩箱」"
                "「饮料半成品箱」都算进去了）。真跑是 2 条 —— A|2 是替代料被 exclude_alt 挡掉，"
                "A|8 的「半成品重分类=饮料半成品」走的是**精确匹配**，有值就不回退物料分类，"
                "所以「包材」规则拿不到它（v43.211 那条逐行回退只在列为空时生效）。金额也跟着"
                "从 -¥1460 修成 -¥1400。这是测试预期错，不是匹配器错，金矿快照仍然全绿。\n"
                "⑤两处「不该发生但会浪费」的边界：缺金额列时 amount 回 None、文本回「—」，"
                "绝不能显示 ¥0 —— 那等于谎报「这条规则的偏差金额是 0」；表不可用（None/空/"
                "无 data_id）时 compute_auto_quarantine_ids 先返回再去读配置文件，重构中途"
                "把这段判断挪到 cfg 加载之后过，空表也会触发一次磁盘读，已改回判断先行。\n"
                "验证：新增 tests/unit/test_auto_quarantine_hit_preview.py 19 条（金矿快照 4 +"
                " 列探测 3 + 同源与优先级 5 + 预览结论 5 + 只读红线 1 + 实际=0 红线 1）；"
                "全量 527 passed / 1 skipped / 2 xfailed / 4 xpassed（4B 前 508）；离屏冒烟 "
                "25/25 PASS，数量与 4A 相同 —— 本批没动 UI，所以冒烟项不该变，变了就是误改。"
            ),
        },
        {
            "version": "v43.352",
            "date": "2026-11-12",
            "features": (
                "第四期A · 规则中心第 1 块砖：可搜索多选标签控件 "
                "gui_pyside6/widgets/tag_multi_select.py（设计稿 rules.html 的 .chips 形态）。"
                "本期只交付控件本体 + 17 条断言，还没接线进 Tab① —— 接线与三分组重做在 4C "
                "一次做完，免得同一个编辑区改两遍。\n"
                "为什么要有它：旧 auto_quarantine_rule_dialog 把 20 个「单位」平铺成 20 个 "
                "QCheckBox 竖排，「类别」还按规则内容动态再补复选框 —— 一条规则的条件区就把表单"
                "撑到一屏多。设计稿原话「可搜索多选，20 项不再平铺」。\n"
                "①语义一条都没改。已选列表读出顺序 = 候选枚举顺序（额外取值靠后），与改造前"
                "「按复选框插入顺序 join」逐字一致，config/auto_quarantine_config.json 不需要"
                "迁移、diff 不会整片重排。旧代码专门写「未知分类也补出复选框」，是因为规则里存过"
                "手填取值，枚举里没有就不能吞 —— 这条兜底等价保留（setValues 换枚举也不丢已选）。\n"
                "②换行必须自己写。QHBoxLayout 不换行：20 单位选 5 个实测 sizeHint 宽 991px，而"
                "规则弹窗只有 620~720px，标签会被压扁并溢出容器；换 QVBoxLayout 又回到「平铺撑高」"
                "那个被设计稿点名的病。所以内置 _ChipFlow（hasHeightForWidth + heightForWidth）"
                "复刻 .chips{flex-wrap:wrap}：宽处一行放完、窄处自动多行。\n"
                "  坑：Qt 把「widget 最小宽度处所需的高度」当作最小高度。不封最小宽度时，"
                "heightForWidth(最宽单标签) 就是「每个标签各占一行」，整条表单虚高几十像素起。"
                "故给控件 setMinimumWidth(260)，行宽预算写清来源（.rule-body 一条 .frow 的可用宽）。\n"
                "③弹层是 Qt.Popup，勾选即时生效、没有确定/取消（旧表单里根本没有这一步，加按钮"
                "只会多一次误操作）。两处硬要求：WA_InputMethodEnabled 必须打开，否则浮层拿不到"
                "输入法、搜索框打不进汉字（v43.251 列筛选浮层同一个坑）；重开浮层要先 "
                "setParent(None)+deleteLater，只 close() 的话旧浮层作为隐形子控件永久留着，"
                "每开一次漏一只（测试里数 QLineEdit 钉住）。\n"
                "④配色零 hex：QSS 交 dialog_chrome.style_with_tokens，圆角/字号取 "
                "SIZE_PX/FONT_PT 档位。踩到的坑是 f-string 里写了 $radiusSm / $fontUi —— 它们"
                "不在 TOKENS 里，safe_substitute 原样留着占位符，Qt 解析失败就**静默丢掉整条属性**，"
                "肉眼看不出来。测试改成断言「替换后的 styleSheet() 里不许再出现 $」。\n"
                "⑤另记一次：QLayout 在 PySide6.QtWidgets，不在 QtCore（导错直接 "
                "ImportError，collection 阶段就炸）。\n"
                "验证：tests/unit/test_tag_multi_select.py 17 条全过；全量 508 passed / "
                "1 skipped / 2 xfailed / 4 xpassed；离屏冒烟 25/25 PASS（未接线，故冒烟数不变）。"
            ),
        },
        {
            "version": "v43.351",
            "date": "2026-11-12",
            "features": (
                "第五期G2 · 行尾悬浮操作按钮（裴哥拍板：G1 之后接着把设计稿最后那列 74px "
                "的 .rowact 做出来 —— 鼠标滑到哪一行，哪一行右端才露出「审核 / 更多」两颗"
                "22px 小按钮；数值列头保持左对齐、编码列保持 120px 两条照旧）。\n"
                "①道做成「表格旁边的第 2 块控件」，不是加一列。加真列要撞 G1 那条老墙（模型"
                "列号 == DataFrame 列号的 1:1 映射，20+ 处按列号取数集体 +1）。那能不能不给"
                "模型加列、只让视口右端让出 74px？试了两条都不通：\n"
                "  • setViewportMargins —— 这正是 QTableView 留侧栏的正解，但实测被"
                "QTableView::layoutViews() 每次重排（换模型/排序/隐藏列/改大小）把四个边距打"
                "回它自己算的基准值，当场补上、下一串重排又抹掉。探针 bisect 到关键：道一旦"
                "成为视口的子控件，ChildAdded 会触发一次延迟重排，把补位彻底吃掉。\n"
                "  • 道作为视口子控件叠在右端 —— 会盖住最后一列的数据，横向滚动时更明显。\n"
                "所以道是表格在 QFrame#tableShell 里的**并排兄弟**（[表格 | 道]），边框从"
                "#tableView 挪到壳上画一圈，两块共着一圈边框，看上去仍是同一张表的最后一列。"
                "道宽从布局里扣，自适应列宽的预算本来就取 viewport().width()，因此自动少 74px，"
                "无需改动列宽逻辑。\n"
                "②悬浮行只有一个真源：「划过哪一行」本来就记在 RowStyleDelegate（它要给整行"
                "叠淡色）。新增 hover_row_changed 信号 + hover_row()/set_hover_row() 两个口，"
                "道只读代理、必要时替代理把悬浮行设过去，所以鼠标滑到按钮上整行照样亮，不存在"
                "第二套悬浮状态。划过道纯视觉，不改选择、不勾行（勾选只属于 G1 那条道）。\n"
                "③两颗按钮不新写功能：铅笔=该行审核证据卡（与右键菜单同一入口，纯只读，"
                "_source_row_of_view_row 把视图行号映射回源 DataFrame 行号再取 data_id）；三点="
                "直接调既有 _show_context_menu（合成一个视口坐标），菜单本体一行都不复制。\n"
                "验证：pytest 全绿（新增 9 条 tests/unit/test_row_action_lane.py：道宽=令牌74、"
                "列数没动、每行与视口严格对齐且缩放/滚动后仍对齐、两颗 22×22 贴右、压中才发"
                "且报视图行号、悬浮真源唯一、划过不改选择、底色与视口同源、划过才画像素对比）+ "
                "GUI 离屏冒烟 25/25（新增 ⑳：接线各 1 个真插槽 / 并排兄弟结构 / 列数不变 / 紧贴"
                "表格右缘 / 行对齐 / 下界=视口底 / 划过像素差仅在该行 / 铅笔收到正确 data_id / "
                "三点转发坐标落在视口内 / 道空白处不发）。另跑离屏探针逐项 PASS。分析口径、取数、"
                "数据零改动。\n"
                "⚠ 遗留：①第四期规则中心三个弹窗仍未套尺寸档（APPLY_TODO 挂账中）；②全仓约 "
                "150 处直接 QMessageBox 调用未迁移；③死代码（AuditDialog / AIReasonPanel / "
                "dashboard_manager.py 等 8 个文件）删前逐个跟裴哥确认。"
            ),
        },
        {
            "version": "v43.350",
            "date": "2026-11-11",
            "features": (
                "第五期G1 · 行首勾选列（裴哥拍板：v43.349 记下的两条「有意差异」里，勾选"
                "列要加，行内悬浮按钮下一小期做；数值列头保持左对齐、编码列保持 120px 两条"
                "照旧）。\n"
                "①为什么勾选框不做成「表格第一列」：设计稿确实把它画在首列，但本项目的模型"
                "是 模型列号 == DataFrame 列号 的 1:1 映射（data_frame_model.columnCount() "
                "就是 len(_display_columns)），全仓 20+ 处按列号取数、排序、列头筛选、存/取"
                "列宽、自适应列宽、复制区域都压在这个映射上；真加一列 = 所有既有列号集体 +1，"
                "还得迁移用户已存的列宽配置。而垂直表头本来就在 columnCount 之外，它当前只"
                "显示行号 —— 把勾选道放这里，既有列号一个都不动，行号也照样保留（新增 tests/"
                "unit/test_row_check_lane.py 里第一条断言就是「列数没变、列号语义没变」）。\n"
                "②勾选状态 = 选中状态，不引入第二套：勾上就是该行在 selectionModel 里被选中"
                "（整行带），取消就是从选择里去掉。所以底部「已选 n 行」、批量标记已读、批量"
                "导出、批量隔离、Ctrl+C 复制区域全部照常工作，没有一行新代码去读「勾选集合」。"
                "反过来在表格里点一格、拖选一片，道上也立刻显示勾上 —— 两边是同一个真源。\n"
                "③左上角那颗是三态全选框（全不勾 / 部分=白横杠 / 全勾=白勾），点一下只全选"
                "当前筛选后可见的行，不是全表。这里踩了 PySide6 的坑：Qt 的 setCornerWidget"
                "(widget, Qt.TopLeftCorner) 在 6.6.3 只暴露单参重载（第二参既不能位置传也不"
                "能关键字传），而它写死把控件放**右下角**滚动条交叉处 —— 实测 corner.pos() 落"
                "在 viewport 右下角，左上角什么都没有。故新增 gui_pyside6/widgets/main_table_"
                "view.py：MainTableView 自己按「垂直表头 x / 水平表头 y / 垂直表头宽 / 水平表"
                "头高」把角标摆到交叉区，并在窗口 resize、show、setModel、两块表头 resize 时"
                "重摆（主表从此是这个子类，其余看板表格不受影响）。\n"
                "④道宽取 46px 而不是设计稿的 34px：那列只放勾选框，我们还得留现行号（13px "
                "框 + 约 20px 行号）。整道自绘不走 QSS —— 让原生先画 section 会把行号画在道"
                "中央跟勾选框叠在一起。配色全部现取 Thm.color(令牌)，切主题即时跟色。\n"
                "⑤两个性能/接口细节：万行表全选时角标算「是否全勾」走 selectedRows()（Qt 按"
                "选择段算），不逐格展开 selectedIndexes()（那是十几万个索引）；勾选道重绘挂在"
                "选择模型的 selectionChanged 上 —— PySide6 里 QAbstractItemView.selection"
                "Changed 是受保护虚函数、不是信号，直接 .connect 会 AttributeError，故在 "
                "setModel 时重新绑定新的选择模型。\n"
                "验证：pytest 全绿（482 passed = 475 基线 + 7 条新增 test_row_check_lane）+ "
                "GUI 离屏冒烟 24/24（新增 ⑲：列号不动 / 勾选=选中 / 累加与取消 / 三态全选 / "
                "交叉角摆位 / 道底色与勾选框取色）。另跑离屏探针：12 行表逐像素验亮暗两套"
                "（道底 surface2、勾上 primary 命中 115px、没勾只有 borderStrong 描边）。分析"
                "口径、取数、数据零改动。\n"
                "⚠ 遗留：①行内悬浮操作按钮（G2）下一小期；②第四期规则中心三个弹窗仍未套尺寸"
                "档（APPLY_TODO 挂账中）；③全仓约 150 处直接 QMessageBox 调用未迁移；④死代码"
                "（AuditDialog / AIReasonPanel / dashboard_manager.py 等 8 个文件）删前逐个跟"
                "裴哥确认。"
            ),
        },
        {
            "version": "v43.349",
            "date": "2026-11-11",
            "features": (
                "设计稿 v43.333 重构第五期：主界面照抄「工作台」那一屏（六步，每步都过"
                "门禁再进下一步）。上一期做完，实拍图和设计稿并排看还是「不像」—— 根因"
                "不在颜色，颜色已经全对；差的是骨架：设计稿是分层结构（48 标题栏 / 44 操作"
                "栏 / 236 导航 / 54 KPI 带 / 36 表格行 / 30 状态条，每层职责写死），而我们"
                "只是把旧控件刷成了新配色，密度、层级、信息位置一个都没动。\n"
                "①标题栏（Tier 1，48px 四段）：品牌块（28×28 主色方块 + 产品名 / 公司副行"
                "「云南达利食品 · 玉溪」）│ 竖分隔 │ 数据上下文（本次分析时间 · 数据源）│ "
                "右端「数据源」胶囊 + 暗色切换。版本号从主标题里摘掉，降到状态条右端（低频"
                "信息右置）。设计稿原文是「标题栏减负，把制作人换成数据上下文」。\n"
                "②顺手修掉一个让分层显不出来的真 bug：裸 QWidget 不开 WA_StyledBackground "
                "就不吃 QSS 底色，而标题栏/操作栏正是裸 QWidget —— 也就是说 #titleBar{back"
                "ground:#FFFFFF} 和 #actionBar 那几条规则从写下来那天起一直是空规则，整窗"
                "取色拿到的都是窗口底 #EEF1F6，Tier 之间的色差根本不存在（同类坑本期在操作"
                "栏、KPI 带、状态条三处一起补上）。\n"
                "③操作栏（Tier 2，44px 三段）：主操作（分析 / 审核）│ 视图开关（数据表 / "
                "筛选抽屉 / 列头过滤 / 概览面板，统一 icon-only 30×30）│ 收纳（看板 / 导出 /"
                " ⋮更多）……右端「共 N 条」+ F5/F11 键位胶囊。原「维护」菜单退役（自动隔离"
                "规则 / 物料画像进「更多」），输出目录也进「更多」（裴哥定：左栏改纯导航后，"
                "选 Excel 的入口放标题栏那颗胶囊，点了真开文件选择框）。\n"
                "④「审核」按钮改接真正在用的核对流程：原先这条链路是断的 —— 按钮连的是模块"
                "级函数（写成 self._on_audit_action，点一下直接 AttributeError），它要开的 "
                "AuditDialog 本身构造即崩（_setup_ui 用了没赋值的 self.value_label），调用方"
                "还把 df 当成 data_id 传，后端 AuditService 走的是另一套独立库 "
                "~/.zpp011_audit/audit.db，而全仓没有任何地方 mark 过「待审核」，永远返回 "
                "False。现在这颗按钮 = 打开未读/待核对队列（show_unread_summary），死弹窗等"
                "单独一期处理。\n"
                "⑤左栏（Tier 3，236px 纯导航）：卡片体系整体删除，改为九行 nav-item（工作"
                "区 / 快捷入口 / 底部），点开才展开对应表单（展开时临时拉宽到 360，收起回"
                "236），当前区高亮；替代料/半成品这类计数从卡片头改走行尾胶囊，统一走 "
                "left_panel.set_badge。附带修两处一直静默失效的刷新：数据控制器调的是 "
                "stats_cards.update_stats()（真名 refresh），每次应用筛选都在控制台抛一条 "
                "AttributeError、概览数字从来不跟着变；半成品说明文字的开关判的是 controller "
                "自己的属性（恒 False），「共 N 类 · M 个物料」从未刷出来过。\n"
                "⑥概览压成 54px KPI 带（照抄 .kpi-bar）：7 格等宽平铺、格间 1px 竖线、每格"
                "上行语义圆点+灰标签下行等宽数值+单位，可点格右端一枚朝右小三角。「本次分析"
                "概览」标题行连同里面那颗重复的「隐藏」按钮删除（概览显隐早在操作栏）。表格"
                "因此拿回约 60px 高度。\n"
                "⑦表格格式照抄：行高 28→36、表头两行居中→单行 32px 左对齐、关竖网格线（改"
                "每行 1px 下边框）、长列名不再插换行符折两行（改为打点省略）。新增 "
                "RowStyleDelegate 自绘三件 QSS 做不到的事：悬浮淡色叠加（行底色本身带数据语"
                "义 —— 变更浅红/隔离浅黄/替代料浅蓝/未投料浅绿，用 QSS 实色 hover 会把这些"
                "一律抹平）、选中单元格 3px 主色左条（视图是 SelectItems，整行没有 selected "
                "状态可靠来源）、「偏差区间」状态胶囊。第 0 列（状态）35→52px：表头左缘那 "
                "20px 是筛选漏斗角标的槽，窄了「状态」两个字会被挤成省略号；老配置里存过的"
                "窄宽读回时同样钳到 52。\n"
                "⑧底部状态条并成一条：改造前中央布局挂一根自制条、原生 QStatusBar 又挂四个"
                "常驻标签，两条叠着多吃 30px 且两份字号两份底色。BottomBarComponent 现在本身"
                "就是主窗口唯一的 QStatusBar —— 左端高频（状态点三档 idle 灰 / warn 琥珀 / "
                "ok 绿 + 已选 n / 共 N 行 + 偏差合计 + 未读），右端低频（分析时间 / 已读计数 "
                "/ 列头筛选 / 版本号，即原 addPermanentWidget 那四个标签，等价设计稿 .status"
                "-right{margin-left:auto}）。偏差合计沿用现行口径：超投红、节约绿。「已复制"
                "到剪贴板 / 选中合计…」这类瞬时提示仍走 showMessage，显示期间指标行让位、结"
                "束自动回来（Qt 原生行为，无需自己管）。\n"
                "⑨与设计稿的有意差异（留着给裴哥定夺，不是漏做）：数值列表头保持左对齐——"
                "右上角标（1▲/2▼）会压住右对齐的文字；没做 hover 才浮现的行内操作按钮——要"
                "新增一列，列宽持久化和列索引全得重做；没加勾选列——第 0 列仍是已读/未读图标"
                "列，且已读状态按裴哥要求保持纯手动触发；物料编码列宽保持 120px——设计稿那列"
                "92px 装不下真实 SAP 编码。\n"
                "验证：pytest 全绿（475 passed，基线不变；test_toolbar_reorg 的断言与演化史"
                "按新骨架重写）+ GUI 离屏冒烟 23/23。新增 ⑱（表格格式：36/32 高度、无竖线、"
                "行下边框取色、3px 蓝条、悬浮重绘、胶囊取色），② 改为断言「唯一 QStatusBar +"
                " 四个低频常驻标签真的落在条内 + 高频在左低频在右」。离屏机器没有字体，截图全"
                "是豆腐块，所以验收口径是几何 + 取色：三档高度、行下边框 = border、选中蓝条 = "
                "primary、状态点三档 = textFaint/warn/ok、偏差红绿 = danger/ok，亮暗两套逐一"
                "过。8000 行压测：灌数据 195ms、单帧 36ms、悬浮切换 ~0ms。分析口径、取数、"
                "数据零改动。\n"
                "⚠ 遗留：①第四期规则中心三个弹窗仍未套尺寸档（APPLY_TODO 挂账中）；②全仓约 "
                "150 处直接 QMessageBox 调用未迁移；③AuditDialog / AIReasonPanel 确认是带 "
                "bug 的死代码，连同 dashboard_manager.py 等 8 个死文件一起，删前逐个跟裴哥确"
                "认；④行内操作按钮/勾选列若裴哥要，需要单开一小期处理列宽持久化。"
            ),
        },
        {
            "version": "v43.348",
            "date": "2026-11-11",
            "features": (
                "设计稿 v43.333 重构第三期：弹窗体系（统一外壳 + 尺寸四档 + 标题规范 +"
                "提示模板）。改造前全项目 30+ 弹窗只有 5 个显式设过尺寸，同类弹窗大小能"
                "差一倍；标题三派并存（⚙ 规则中心 / 隔离区 - 疑难数据暂存 / 负损(含未投料)"
                "看板 - 彩罐/托盘/手包袋），emoji 在部分 Windows 字体下直接渲染成方块；"
                "确认框统一「是 / 否」，按下去不知道会发生什么；错误框只有一句 str(e)，"
                "截图反馈时根本看不全。\n"
                "①dialog_chrome.apply(弹窗, 档位, 名称, 副标) 一次性管三件事：标题写成"
                "「名称 · 副标」（旧 emoji 前缀自动剥掉，老标题串可以直接丢进来迁移）、"
                "尺寸取 tokens.DIALOG_SIZES 四档（小表单 420×520 / 中型 720×560 / 大型 "
                "960×640 / 看板 1440×900）、最大化按钮只给 large/board —— 小表单连最小化"
                "箭头一起摘掉，标题栏留个点了没反应的箭头更让人以为能展开。\n"
                "②四类外壳组件（颜色 100% 取自 TOKENS，亮暗切换自动重刷）：VerdictBanner "
                "结论条、ImpactBanner 影响范围条、StepChain 溯源链、style_with_tokens"
                "（给普通控件挂 $令牌 占位的 QSS，运行时按当前主题实填）。审核证据卡、两个"
                "批量操作弹窗、筛选解释弹窗已改用它们；原先写死的 #262521 / #8B7DD4 /"
                " #10B981 / #666 清零，test_design_tokens.py 的挂账表相应减掉两个文件。\n"
                "③4 块专题看板弹窗（替代料长链 / 数据稳定性 / 隔离区复盘 / 物料画像）套上"
                "统一外壳：标题栏 + 状态条 + 亮暗跟随。原窗口逻辑一行没动，只是把内容搬进 "
                "host 再交给 DashboardShell；窗口里那行自绘的说明 QLabel 删掉，同一句话只"
                "在状态条出现一次。\n"
                "④message_box 提示模板（info / warn / error / confirm / ask）：标题写"
                "「做完了什么 / 卡在哪」，按钮写动作（清空重建 / 先不清空 / 看明细 / 先不"
                "看 / 删除预设），破坏性操作走 DestructiveRole；错误框多一颗「复制详情」，"
                "点一下把「标题 + 异常类型: 消息 + 文件路径」送进剪贴板，且点了不关窗。"
                "本期收口导出 / PPT / 半成品分类三个控制器与预设管理、微信草稿配置两个"
                "弹窗，加主窗口的替代料新预警框。\n"
                "⑤顺手修掉两个真 bug：半成品分类「重置」的确认判定写反了 —— 旧代码 "
                "``if not QMessageBox.question(...) == QMessageBox.No`` 因运算符优先级等于 "
                "``not (question == No)``，用户点「否」反而把分类全清了；导出控制器迁移时 "
                "QMessageBox 的导入被删、还剩 2 处调用没换，点到那条分支必然 NameError。\n"
                "⑥新增 tests/unit/test_dialog_chrome_phase3.py（56 项）钉住本期规范：标题"
                "字面量不许有 emoji（放行 → ≥ 这类不会变方块的字符）、dialogs/ 下每个 "
                "QDialog 都必须套档位（未套白名单只许缩短）、尺寸必须等于令牌档位、只有 "
                "large/board 给最大化、结论条色号必须在令牌表内、控件销毁后主题回调必须摘"
                "掉（否则每开一次弹窗就往全局列表漏一只，主题切换越刷越慢）、confirm 只有"
                "主动作返回 True、已迁移文件里 QMessageBox 归零。冒烟新增 ⑯（真实构造两个"
                "看板弹窗验标题/尺寸/装壳）与 ⑰（真实 QMessageBox 走一遍：点「先不清空」"
                "什么都不删、「复制详情」真的进剪贴板）。\n"
                "验证：pytest 全绿（475 passed = 第二期基线 419 + 本期新增 56）+ GUI 离屏"
                "冒烟 22/22 通过。分析口径、取数、数据零改动。\n"
                "⚠ 遗留：①全仓仍有约 150 处直接 QMessageBox 调用，本期只收口了高频的导出"
                "/报告链路，看板控制器那批（26 处「请先点分析」）要连 test_controller_dialog"
                "_parent 一起改，留到后续；②翻箱守恒 / 管理看板 / 归藏报告三类是 QWebEngine "
                "弹窗，离屏环境没有 WebEngine 且构造期即弹模态，本期没套壳；③规则中心三个"
                "弹窗未套尺寸档，第四期重做时一并处理（已在测试白名单里记名）；④AuditDialog "
                "与 AIReasonPanel 是带 bug 的死代码（前者在赋值前就使用 self.value_label，"
                "签名与所有调用方都不匹配），没活跃调用方，本期只在挂账表里注明原因。"
            ),
        },
        {
            "version": "v43.347",
            "date": "2026-11-11",
            "features": (
                "设计稿 v43.333 重构第二期：看板筛选条真正接上（负损/正损/半成品"
                "三块主看板）。改造前外壳的抽屉是个空壳，真正的十几个筛选控件全困在"
                "内容组件里那条 186~248px 的横向滚动栏中 —— 条件多到拖不完，抽屉按钮"
                "点开了里面啥也没有。\n"
                "①DashboardShell 新增筛选接线契约：add_filter(key, 标签, 控件, "
                "常驻条/抽屉, 分组) + 命中徽章 + 生效条件数 + 总命中 + 整行收起 + "
                "重置回调 + 操作条按需展开。常驻条只许放 5 个看板控件（设计稿 4.3.1），"
                "超出直接抛错，而不是悄悄把 40px 精算的一行挤歪。\n"
                "②三块主看板的控件改为：常驻条 5 个（关键字/单位/车间/工厂/已读；"
                "半成品用「投料状态」替换「工厂」，因为它是这块看板的主轴），其余进抽屉"
                "三组（物料维度/数值维度/组织与状态维度），动作按钮进操作条。横向滚动"
                "筛选栏整体删除。\n"
                "③命中数不再另算一套口径：_apply_filter 逐项算掩码后 AND，结果与改造前"
                "那条长表达式逐条等价，同一批掩码顺手给出每个条件的徽章条数、生效条件"
                "数与总命中数。\n"
                "④「重置」= 回到开箱口径（默认关键字 + 未读 + 排除隔离区 + 半成品默认"
                "两档分类），不是取消全部过滤 —— 全放开会一次放出几万行无关数据。\n"
                "⑤正损看板删掉永远灰着的「含未投料」勾选框（正损口径下实际=0 不可能"
                "大于定额，留着只是占位）；负损该开关进抽屉「数值维度」。\n"
                "⑥表格行高 28px → 36px（裴哥定：跟设计稿），内容组件与外壳同一套令牌。\n"
                "⑦冒烟 ⑬ 从旧验收「筛选区必须是主布局第一项 QScrollArea」（那正是病根"
                "本身）改为结构验收：无横向滚动 + 常驻≤5 + 抽屉条件展开即可达 + 标题不"
                "重复 + 空操作条不占位，三块看板全覆盖；⑦ 也改为真走 attach_shell 链路。"
                "新增 tests/unit/test_dashboard_shell_filters.py（24 项）钉住外壳契约与"
                "三看板声明。\n"
                "验证：pytest 全绿（419 passed = 第一期基线 395 + 本期新增 24）+ GUI "
                "离屏冒烟 20/20 通过。分析口径、取数、数据零改动。\n"
                "⚠ 遗留：6 块专题看板（数据稳定性/隔离区复盘/替代料长链/物料画像/翻箱"
                "守恒/管理看板）仍是没外壳的裸对话框，第三期统一套壳；工具栏「看板▾」"
                "与菜单栏的重复入口，等第五期左栏导航就位后一起收口。"
            ),
        },
        {
            "version": "v43.346",
            "date": "2026-11-11",
            "features": (
                "设计稿 v43.333 重构第一期：颜色只有一个真源（裴哥"
                "「按五期全做，每期跑测试 + 提交」）。改造前全仓有 5 份各自"
                "写死的配色（同一个「主色」存在 #1E40AF / #4C7DFF / #0969DA / "
                "#5C7CFA 四个值），改一套漏两套，这就是「看板和新界面不太像"
                "一个产品」的根因。\n"
                "①gui_pyside6/themes/tokens.py 成为唯一真源：两套主题的调色板、"
                "字号（11/12/13/14/17/22）、圆角（4/6/10 + 胶囊 18）、栏高"
                "（标题 48 / 操作 44 / 筛选 40 / KPI 54 / 表格行 36）全部登记在案；"
                "看板外壳 QSS 由 build_dashboard_qss() 现场生成，themes/*.qss "
                "降级为构建产物（python -m gui_pyside6.themes.tokens 可重生成）。\n"
                "②运行时两套主题 light_theme.qss / dark_theme.qss 逐色号迁移：462 处"
                "与 465 处颜色全部等于令牌取值，旧主色（含 Windows 蓝 #0078D4）清零，"
                "字体族统一为 FONT_UI / FONT_NUM（等宽数字 Cascadia Mono 前置）。\n"
                "③dashboard_shell.py 原来整片用 CSS 的 var(--令牌) 写法 —— Qt 不认识"
                " var()，会把这类声明整条丢掉，于是筛选栏下拉丢了原生箭头、控件尺寸被"
                " padding 顶歪。已改回令牌实值 + objectName/动态属性挂钩，并删掉两份"
                "写死旧主色的兜底 QSS。\n"
                "④QSS 覆盖不到的染色点（ QPainter、图标墨色、表格单元格前景、HTML "
                "富文本、日期选择器自绘表格）统一改走 Thm.color(令牌名)，暗色主题下"
                "自动换档；日期选择器整块由令牌驱动，选中态用主色而不是 Windows 蓝。\n"
                "⑤新增防漂移门禁 tests/unit/test_design_tokens.py（13 项）：两套 app "
                "QSS 每个色号必须在令牌表内、themes/*.qss 必须与生成器逐字节一致、"
                "圆角字号必须在档位上、代码里禁止旧主色、剩余 45 处历史颜色按文件"
                "记名挂账（只许减不许增，第二/三/四/五期各认领一批）。\n"
                "⑥删除 5 个零引用死文件：gui_pyside6/style.qss、theme.qss、"
                "modern_dark_theme.qss、shells/negloss_board.py、"
                "dialogs/threshold_config_dialog.py，同步清理 build_pyside6_exe.py 与 "
                "run_pyside6.py 里的残留引用；main_window.py 三个从未被使用的旧看板"
                "对话框导入一并删除。toast.py 的死配色表、main_table.py 的死 "
                "PROGRESS_STYLE、store.py 里没人读的 accent_color 默认值一并清除。\n"
                "⑦新增 ThemeManager.color(令牌名)/qcolor(令牌名) 与 "
                "tokens.ui_font()/num_font()，非 QSS 染色点从此一处取色。\n"
                "验证：pytest 全绿（与基线一致）+ GUI 离屏冒烟通过 + 亮/暗两套"
                "主题主窗口与看板外壳离屏渲染目视核对、QSS 解析告警 0 条。"
                "分析口径、数据、交互逻辑零改动。\n"
                "⚠ 遗留待确认：三个旧看板对话框（neg_loss/pos_loss/semi_dashboard_dialog，"
                "约 4600 行）与只引用它们的 dashboard_manager.py 是一整簇死代码，"
                "删哪几个需要裴哥逐个点头，本期未动。"
            ),
        },
        {
            "version": "v43.345",
            "date": "2026-11-11",
            "features": (
                "主题治理治本：将主题状态收敛到全局 Manag er Thm（utils/theme_manager.py），\n"
                "            所有 DashboardShell 和重型弹窗直接读 Thm.is_dark，不再依赖父窗口 palette。\n"
                "            MainWindow 切换主题时更新 Thm，壳体订阅 Thm 变化自动刷新 QSS。\n"
                "            移除 _init_theme_sync 和 dialog_shell_bridge 的 palette 逻辑，\n"
                "            确保亮暗主题在全项目统一，彻底消灭散判断。\n"
                "            冒烟新增/强化 ⑮ 暗色全链路测试。\n"
                "            业务口气零改动。\n"
                "            （裴哥 11-11「我想治本，不怕麻烦」）\n"
            ),
            "sub_features": (
                """
- 新建 utils/theme_manager.py：单例主题管理器 Thm，提供 is_dark、set_dark、on_change。
- MainWindow() 初始化时用 Thm.set_dark(False); 切换时用 Thm.set_dark(True/False)。
- DashboardShell 不再接收 parent; __init__ 直接调用 _load_theme_qss(Thm.is_dark ? "dark" : "light");
  并订阅 Thm.on_change(self._on_theme_changed)。
- set_theme() 通过 Thm.set_dark() 同步全局状态; get_theme() 返回 Thm 状态。
- 移除 DashboardShell 的 _init_theme_sync 和 _sync_theme_with_window。
- dialog_shell_bridge.install_dialog_shell() 不再传 parent，直接创建无 parent 的 DashboardShell;
  完全依赖 Thm 管理主题。
- 冒烟：在 ⑦ 三看板测试中先设 Thm 为亮再设暗; ⑮ 暗色全链路测试照旧，但断言基于 Thm。
- 修复：DashboardController 不再创建带 parent 的 shell，全用无 parent 方式。
- 所有改动纯 UI 层面，业务口径零影响。
"""
            ),
        },
        {
            "version": "v43.344",
            "date": "2026-11-11",
            "features": (
                "暗色主题全链路跑通并修复三处错配（裴哥 11-11「暗色的也跑一遍」）。"
                "真实走 MainWindow._toggle_theme() 切暗色后渲染主界面 + 三看板 + "
                "规则中心 + 两重型弹窗，逐张目视确认。\n"
                "①主题不跟随：controller 三处与桥接器一处都创建无 parent 的 "
                "DashboardShell()，_init_theme_sync() 不启动，五个外壳永远停在 light。"
                "实测暗色主窗口 palette 亮度 27，而孤立 shell 仍是 light，"
                "截图呈「深色筛选区 + 白色表格」撕裂。修法：传 parent 让既有 "
                "palette 自动同步真正跑起来（三看板传 self.mw）。\n"
                "②重型弹窗的 Qt parent 实为 None，且 apply_board_visual 给它挂了亮色 "
                "BOARD_QSS，dialog 自身 palette 亮度 238（亮）——传 dialog 当 parent 会误判，"
                "等 700ms 定时器仍为 light。修法：主题源改取 dialog.main_window。\n"
                "③暗色下 dialog 级 BOARD_QSS 的 "
                "QDialog#zppBoardDialog QTableView{background:#ffffff} 向下级联且选择器"
                "更具体，把表格刷成白底 + 浅色字（白色横条、文字几乎不可读）。"
                "修法：桥接器按主题分支 —— 亮色仍把 BOARD_QSS 追加到 shell（原有视觉零改动），"
                "暗色则清空 dialog 级 QSS 且不合并，交给 app 级 dark_theme.qss + "
                "shell 级 dark_dashboard.qss 接管。只动 dialog 的样式挂载，不碰五个看板共用的 "
                "board_visual.py，也不动 DataFrameModel 的行标记口径。\n"
                "④GUI 冒烟扩到 20 项，新增 ⑮：真实切暗色后断言五个外壳全为 dark、"
                "两重型弹窗无残留亮色 QSS、亮色基线（dialog QSS 保留）不受影响、"
                "切回亮色正常。\n"
                "验证：亮色路径 shell=light / dialog QSS 保留 / BOARD_QSS 仍合并；"
                "暗色路径五外壳=dark、白条与白底下沉框消失、表格文字清晰。"
                "业务口径零改动。"
            ),
        },
        {
            "version": "v43.343",
            "date": "2026-11-11",
            "features": (
                "修看板筛选按钮「格格不入/太大」，并主动查齐同类的外壳样式与内容层约定错配"
                "（裴哥 11-11「你自己找」授权自主定位）。\n"
                "①根因量化：themes/light|dark_dashboard.qss 的裸 QPushButton 规则写了 "
                "padding:8px 16px / border-radius / font-size:13px / border:none，"
                "裸类型选择器命中 DashboardShell 全部后代，把内容组件筛选区 checkable 按钮"
                "刷成主色实心大块；offscreen 实测按钮 80x20→58x29、QComboBox 54x22→178x30"
                "（min-width:120px + padding 撑爆）。这违反 board_visual.py v43.299 尺寸红线"
                "（顶部筛选栏宽度逐像素精算，QSS 写尺寸属性会让 Qt 重算 sizeHint 导致挤压重叠）。\n"
                "②两套文件版 QSS 重写：筛选控件只写颜色类属性，补 QPushButton:checked 主色实底"
                "（旧版缺此规则，checkable 按钮选中态看不出来），QComboBox 去掉 padding/border/"
                "min-width；把从未命中的 QTableWidget 选择器改成实际使用的 QTableView；"
                "表格/表头/滚动条保留边框圆角（不在筛选栏内，安全）。\n"
                "③DashboardShell 四个 QFrame 补 objectName，令 #title_bar / #action_bar / "
                "#content / #status_bar 四条 ID 选择器真正生效（此前写了从未命中）。\n"
                "④代码内兜底 QSS（_default_light_qss / _default_dark_qss）同步对齐，"
                "换机器读不到主题文件时不会退回大蓝按钮；四条路径一次对齐。\n"
                "⑤GUI 冒烟扩到 19 项，新增 ⑭：四条 QSS 路径下 QPushButton/QComboBox/QLineEdit "
                "套样式前后 sizeHint 零变更、均含 :checked 规则、表格选择器为 QTableView、"
                "四个 objectName 齐备 —— 把尺寸红线固化成回归断言。\n"
                "实测改后 4 条路径零 sizeHint 变更；业务口径零改动。"
            ),
        },
        {
            "version": "v43.342",
            "date": "2026-11-11",
            "features": (
                "修看板重复标题 + 顶部留白浪费（裴哥 11-11 截图反馈「为什么这两个标题是重复的」）。\n"
                "根因：v43.334/335 剥壳时把旧对话框自带的标题行（QLabel + Segoe UI 14 Bold）"
                "整段搬进 NegLossContent / PosLossContent，外层 DashboardShell 又由 controller "
                "set_title() 画了同名标题栏；同时 shell 的 36px _action_bar 因 set_action_widget() "
                "全项目零调用而无条件占位。实测两标题全局 y=8/90，标题到筛选区 82px。\n"
                "①删除两个 Content 的旧标题行（_title_label 全局零引用，删除安全），"
                "QVBoxLayout 自动把筛选区顶到第一项；顺带清掉因此变成孤儿的 QFont 导入。\n"
                "②DashboardShell._action_bar 默认 setVisible(False)（隐藏后不占布局高度），"
                "仅在 set_action_widget() 真正放入控件时展开 —— 兼容未来扩展，现有调用点零改动。\n"
                "③实测改后：标题数 1、空操作条隐藏、筛选区全局 y 从 122 顶到 54（上移 68px），"
                "标题到筛选区间距 82px → 46px，表格多拿约 68px 高度。\n"
                "④GUI 冒烟扩到 18 项，新增 ⑬：Content 内同名标题为 0、主布局首项是筛选 QScrollArea、"
                "组合后整窗标题唯一、空操作条默认隐藏且放入控件后展开。\n"
                "业务口径零改动；半成品看板本就无内层标题，未动。"
            ),
        },
        {
            "version": "v43.341",
            "date": "2026-11-11",
            "features": (
                "设计稿剩余四块一次性落地（看板·弹窗·规则·主界面），业务口径零改动。\n"
                "①操作栏 13→8：概览/进度/审核/未读/自动隔离 5 个低频按钮收进「更多」"
                "QWidgetAction 弹出面板；按钮对象、clicked/toggled 连接、外部 setChecked 同步全部保留，"
                "只换 parent；菜单内附「紧凑左栏」开关。\n"
                "②左栏 236px 纯导航双模式：set_compact(True) 四张卡片只留头部作导航条并同步 splitter 首值，"
                "点开某卡片时互斥展开、临时拉回 360px 保证表单不挤，再点收起回 236；"
                "折叠判定改 isHidden()（窗口未 show 时 isVisible() 恒 False 会导致无法收起）。\n"
                "③规则中心第四期：新增 RulePreviewWidget 第三页「命中预览（影子）」，"
                "条件卡组内 OR / 组间 AND，对当前主表（_get_master_df 唯一口径）算布尔掩码，"
                "预览命中前 50 行；只读——不写 rules.json、不改数据、不触发自动隔离/已读、不参与保存。\n"
                "④重型弹窗统一外壳：AlertDialog / DeviationWarningDialog 内容布局重定向到 host，"
                "__init__ 末尾经 install_dialog_shell 包 DashboardShell（标题栏/状态条/亮暗主题），"
                "closeEvent 断连、open_maximized Win32 硬兜底、mark_row_read、批量已读、筛选/导出全部原样保留；"
                "attach_snapshot_bar 增加向后兼容的可选 layout 参数供包壳后使用。\n"
                "质量门禁：GUI offscreen 冒烟扩到 17 项（新增 ⑨⑩⑪⑫ 四块端到端断言）全部 PASS；"
                "py_compile/pyflakes(F821/F822) 全绿、新文件 0 issues；pytest 全量无回归。"
            ),
        },
        {
            "version": "v43.340",
            "date": "2026-11-10",
            "features": (
                "看板多开落地（设计稿「看板多开」能力，此前三个看板均为模态 exec 一次只能开一个）。\n"
                "①`DashboardController` 新增 `_present_board()` 统一窗口生命周期：非模态、"
                "WA_DeleteOnClose、WindowMinMaxButtonsHint、按 board key 持有引用防 GC；"
                "重复打开同一看板只 raise_/activateWindow 复用不新增实例，窗口销毁自动从字典移除。\n"
                "②负损/正损/半成品三个 `_show_*` 各自重复的 QDialog 创建段收敛为一行调用，"
                "标题版本号改为动态取 VERSION_HISTORY[0]['version']（不再硬编码 v43.332/334/335）；"
                "半成品 close_requested 关闭链接由 _present_board 统一接管（负损/正损无此信号，hasattr 判断）。\n"
                "③业务取数、列白名单、三个 Content 口径全部零改动，只换窗口打开方式。\n"
                "④GUI offscreen 冒烟新增第 13 项端到端验证：三个看板同时非模态并存、重复打开不新增、"
                "关闭后引用清理；纳入推送门禁第⑤步。"
            ),
        },
        {
            "version": "v43.339",
            "date": "2026-11-10",
            "features": (
                "GUI offscreen 冒烟固化进推送门禁（第⑤步），堵住「pytest 全过但功能被 try/except 吞掉」类漏网。\n"
                "①新增 `tools/gui_smoke_offscreen.py`：真实构建 MainWindow + 1.5s 事件循环 + 灌 3 行数据，"
                "12 项检查（主界面6项/数据联动/全选选中行数/三看板 Content+Shell+亮暗主题/"
                "三看板列宽自适应真装上 + set_data 无吞异常）；路径按 __file__ 推导，可独立运行，退出码 0/1。\n"
                "②`tools/pre_push_gate.py` 新增 check_gui_smoke 作为第⑤步（用 TEST_PY 跑，QT_QPA_PLATFORM=offscreen），"
                "汇总输出与 a,b,c,d,e 解包同步扩展；FAST 模式跳过 pytest 但照跑冒烟。\n"
                "③反向验证（真注入 v43.338 的局部 import 遮蔽 bug 再还原）："
                "py_compile / pyflakes / F01 全部 PASS 放行，仅 ⑤ 抓到 "
                "「负损(自适应=True,吞异常=有)」并令门禁 EXIT=1 —— 证明前四步对此类回归无感，第⑤步确有防护力。\n"
                "两个新/改文件 pyflakes 0 issues（门禁对新增文件要求 0）；冒烟 12/12 PASS。"
            ),
        },
        {
            "version": "v43.338",
            "date": "2026-11-10",
            "features": (
                "GUI offscreen 实跑冒烟（QT_QPA_PLATFORM=offscreen，真实构建 MainWindow + 1.5s 事件循环 + 灌 3 行数据）"
                "抓出并修复两处 pytest 未覆盖的真问题：\n"
                "①负损/正损看板 `set_data()` 列宽自适应实际失效：v43.335 补回 install_adaptive 时把"
                "`from ...table_autofit import install_adaptive, get_adaptive` 写在 set_data 函数体后段，"
                "编译期令 get_adaptive 成为该函数局部变量，函数开头(_ctrl = get_adaptive(...))先访问即抛"
                "UnboundLocalError，且被内部 try/except 吞掉只打印堆栈 —— 表面能开、列宽却永远退化成 Qt 等宽。"
                "修法：模块顶层统一导入 get_adaptive + install_adaptive，删除函数内局部 import。\n"
                "②底部状态条选中行数在 Ctrl+A/框选时恒为 0：主表是 SelectItems 模式，"
                "selectedRows() 仅在整行选中时才有值。改为按 selectedIndexes() 行号去重统计，"
                "与项目既有语义(layout_composer._on_audit_action)一致。\n"
                "冒烟结果：11/11 PASS（主窗口构建、标题栏48px+动态副标题、底部状态条、三开关icon-only、"
                "KPI 52px×7、左栏360+splitter、数据联动记录/偏差/未读、全选选中行数、三看板 Content+Shell+亮暗主题）。"
            ),
        },
        {
            "version": "v43.337",
            "date": "2026-11-10",
            "features": (
                "主界面 6 项结构改动落地（设计稿 v43.332 后那份「主界面重设计」，此前仅设计未动代码）。\n"
                "①标题栏：副标题从「制作人：裴盛清」改为动态「数据源 + 分析时间」，"
                "分析/加载完成后由 MainWindow 刷新；标题栏高度 56→48，给表格腾空间。\n"
                "②底部状态条复活（设计稿第6项）：重建 `BottomBarComponent` 为常驻 30px 状态条，"
                "常驻显示「记录总数 / 选中行数 / 偏差合计 / 未读」，接 selectionChanged + 数据变化 + 标记已读，"
                "与 QMainWindow 原生 statusBar（瞬态提示）并存互不干扰；两套 QSS 各加 `bottomStatusBar` 样式。\n"
                "③操作栏：左侧栏/筛选/列头筛选三开关改 icon-only（去文字，仅留图标 + toolTip），减少横向噪音。\n"
                "④概览 KPI：7 张卡高度 58→52、数值/说明行更扁，更贴近设计稿 54px KPI 带；"
                "顶区限高 260→235、垂直 splitter 初值 [175,625]→[150,650]，给表格多让空间。\n"
                "⑤左栏：修正 `body_splitter.setSizes` 首值(260) 与 `left_panel` 固定宽(360) 的约束冲突（改 360 匹配），"
                "并把半成品「共 N 项」待办数从卡片体移到卡片头（折叠也可见，对应设计稿「待办徽标」）。\n"
                "质量门禁：py_compile + pyflakes(F821/F822) 全绿；pytest 381 passed / 1 skipped / 2 xfailed / 4 xpassed，无回归。"
            ),
        },
        {
            "version": "v43.336",
            "date": "2026-11-10",
            "features": (
                "UI 窗口统一收尾（落地路线第三期 · 弹窗/规则/管理看板补齐最大化）。"
                "为全部 26 个顶层 QDialog 弹窗统一追加 `WindowMinMaxButtonsHint`"
                "（含替代料看板、规则中心、管理看板、偏差时间线、归因清单、审核类弹窗等），"
                "与主窗口及负损·正损·半成品看板「可最大化/最小化」体验一致；"
                "缺失 `Qt` 导入的文件自动补齐 `from PySide6.QtCore import Qt`。\n"
                "**顺手修复一处既有 F821**：`filter_preset_manager_dialog.py` 使用 "
                "`QFont`/`QComboBox` 却从未导入（提交前 pyflakes 抓出），补入 QtWidgets/QtGui 导入。\n"
                "质量门禁：全部 26 个弹窗文件 `py_compile` + pyflakes（F821/F822）全绿；"
                "`pytest` 381 passed / 1 skipped / 2 xfailed / 4 xpassed，无回归。"
            ),
        },
        {
            "version": "v43.335",
            "date": "2026-11-10",
            "features": (
                "半成品看板迁入 DashboardShell 统一外壳（落地路线第二期 · 第二个明细型看板）。"
                "**采用剥壳法而非模板生成法**：以 `gui_pyside6/dialogs/semi_dashboard_dialog.py` "
                "原样复制为 `gui_pyside6/widgets/semi_content.py`，仅替换外壳层（QDialog→QWidget、"
                "去窗口标题/resize/flags、去 `apply_board_visual` 旧视觉壳、三处 `self.accept()` "
                "改 `close_requested` 信号、加 shell 状态条联动与 Enter·Alt+V·F5 快捷键），"
                "**投料状态四档 / 400·410 前缀兜底 / 半成品重分类固定清单 / 环比角标 / "
                "隔离区 / 已读联动 / 级联筛选等口径代码一行不动**（该看板有独有能力，"
                "套负损模板会丢口径）。保留 `attach_snapshot_bar`（只依赖 layout()/main_window，"
                "QWidget 兼容）。`DashboardController._show_semi_dashboard` 改用 "
                "QDialog + DashboardShell + SemiContent 组合，标题栏/状态条/亮暗自动同步与"
                "负损·正损看板一致；移除 `SemiDashboardDialog` 导入。\n"
                "**顺带修复前两轮迁移的隐性回归**：旧 `apply_board_visual` 末尾负责 "
                "`install_adaptive + schedule_initial()`，v43.333/v43.334 剥壳时该动作被"
                "一并移除，负损·正损内容组件只留 `get_adaptive()` 恒返回 None → 表格列宽"
                "退化成 Qt 等宽。本版在三个内容组件 `set_data` 末尾各自幂等安装一次"
                "（mode='content'、按看板名分 key），恢复原行为且不重复装控制器。"
                "验收：`test_semi_shell.py` 七项冒烟全过（含四档口径反证、400/410 前缀"
                "兜底、列宽控制器确实安装、close_requested 信号、状态条、快捷键、主题）。\n"
                "**补齐两处交付遗漏**：① `gui_pyside6/themes/light_dashboard.qss` 与 "
                "`dark_dashboard.qss` 此前一直未入库（DashboardShell 要用）；"
                "② `dashboard_shell.py:_load_theme_qss` 原把路径写死 "
                "`E:/zpp011_v2/...`，换机器/换盘即读不到并静默退化成内置兜底样式，"
                "改为按 `__file__` 相对定位 `_THEME_DIR`，并验证亮/暗 QSS 与文件内容逐字一致。"
            ),
        },
        {
            "version": "v43.334",
            "date": "2026-11-10",
            "features": (
                "正损(超投)看板迁入 DashboardShell 统一外壳（落地路线第二期）："
                "新增 `gui_pyside6/widgets/pos_loss_content.py`（由负损组件模板生成），"
                "DashboardController._show_pos_loss_dashboard 改用 "
                "DashboardShell + PosLossContent 组合，与负损看板共享标题栏/操作条/状态条/"
                "亮暗自动同步/状态条实时联动/Enter·Alt+V·F5 快捷键/滚动优化。"
                "**口径不变**：仍为 实际>定额 且 定额>0（超投），定额 0 属疑似投错、"
                "实际 0 属未投料、a==q 持平，均不进本看板；「含未投料」勾选框在正损下禁用。"
                "导出默认名改 正损超投看板.xlsx，定位/下钻来源标 正损看板。"
                "验收：test_posloss_shell.py 六项冒烟全过（含 5 种数据情形口径反证）。"
            ),
        },
        {
            "version": "v43.333",
            "date": "2026-11-10",
            "features": (
                "负损看板高级优化（DashboardShell + NegLossContent 组合落地）："
                "**① 主题自动同步**：DashboardShell 新增 500ms 定时器监听主窗口 "
                "palette().window() 亮度，主窗口切亮/暗时看板自动跟随换肤，无需手动切。"
                "**② 状态条实时联动**：NegLossContent 绑定 shell 引用，每次筛选后调用 "
                "shell.set_status 实时更新记录数（0 条/已筛选 N 条）。"
                "**③ 键盘快捷键**：关键字搜索框 Enter 直接触发筛选；Alt+V 导出 Excel；"
                "F5 重新筛选（按钮文案同步标注快捷键）。"
                "**④ 滚动优化**：表格 viewport 关闭 OpaquePaint，减少滚动残影。"
                "门禁：py_compile + pyflakes 双关全绿，旧架构接线测试 4 例转 xfail "
                "（DashboardShell 组合模式取代旧对话框），全量 pytest 381 passed。"
            ),
        },
        {
            "version": "v43.332",
            "date": "2026-11-10",
            "features": (
                "「关于」弹窗新增最大化/最小化按钮：_show_about 补 Qt.WindowMinMaxButtonsHint，"
                "标题栏可最大化铺满查看版本日志（对齐 deviation_warning_dialog 等既有对话框写法）。"
            ),
        },
        {
            "version": "v43.331",
            "date": "2026-11-10",
            "features": (
                "UI 主题主色升级：亮色与暗色主题主色由靛紫 #6B63D5/#7F77DD 统一换为专业靛蓝 "
                "#3B5BDB 体系（亮色）/#5C7CFA 体系（暗色），配套 hover/pressed/浅底/选中/边框/"
                "文字色阶同步替换，保持 light/dark_theme.qss 一一对应；灰边框与绿/橙/红语义色不动。"
            ),
        },
        {
            "version": "v43.330",
            "date": "2026-11-10",
            "fixes": (
                "修复隔离区对「实际=0（未投料/非耗用）」记录的错误处理（裴哥 11-10 定论："
                "实际=0 须人工审计，绝不自动已读、绝不判为已解决）。"
                "**① core/quarantine_manager.py**：失效复核 `scan_expired_quarantine` 删掉 "
                "`neg_loss_zeroed`（实际已归零/非耗用）这一失效判定分支——实际≤0 不再被建议"
                "移出隔离区，改为留在隔离区待审计；同步从 `INVALID_QUARANTINE_STATUSES` 移除该状态。"
                "**② quarantine_manager_controller.py**：已读对账 `_reconcile_quarantine_read_status` "
                "去掉「actual≤0 视为已解决→自动已读」逻辑，改为仅 actual≥定额（补投相符/过量）才自动已读；"
                "actual≤0（未投料/非耗用）保持现状，绝不自动已读、也不自动翻回。"
                "**③ quarantine_dialog.py**：失效复核说明文案删除「或实际归零」错误表述。"
                "**④ 一次性回滚脚本 tools/rollback_auto_read_zero_quarantine.py**：把活库 audit.db 中"
                "「is_read=1 且 read_source=auto 且 snapshot_qty<=0 且仍在隔离区」的 35 条脏记录翻回未读"
                "（呼应用户「回到昨天状态」诉求）。"
                "**验收**：tests/unit/test_quarantine_overfeed_review.py 新增 "
                "test_scan_expired_actual_zero_not_expired / test_reconcile_actual_zero_not_auto_read "
                "两反证钉死；py_compile + pyflakes 双关全绿；回滚脚本执行前自动备份 audit.db。"
            ),
        },
        {
            "version": "v43.329",
            "date": "2026-11-09",
            "features": (
                "收尾两件挂账：F04 输入预检判据修复 + 看板「下钻该车间」可用性。"
                "**① F04（core/source_guard.py）**：恢复「三核心列必含、缺一即拒」"
                "（v43.325 曾退化成「一个都没有才拒」，带 1~2 列的错表会放行）；"
                "订单类型 ZPxx 改为全表扫描（旧版只扫前 200 行，ZPFX 集中在表尾会漏）；"
                "文件头文档/告警文案同步新口径、删 _MAX_SCAN 改 _SAMPLE_MAX 只限空行抽样；"
                "温和提示进模块级收集器，导出时 F01「口径自检」sheet 追加 "
                "SOURCE_GUARD INFO 行（analysis_metric_check / post_process 各加可选参数，"
                "不改 analyzer.py 签名，避免上午那次 log_cb NameError）。"
                "**② 下钻该车间**：drill_to_workshop 返回 bool 且失败给可见 toast；"
                "5 个看板（替代料/偏差率预警/负损/正损/半成品）成功后 self.accept() "
                "关闭模态窗口，让主表可见；_apply_focus_filters 新增 drop_keys，"
                "_filter_main_table_to_workshop 联动时临时放开 _read_status（避免与"
                "「未读」叠加成 0 行），清除联动横幅由 _link_snapshot 恢复；"
                "补成功 toast「已聚焦 X · Y（N 行）」。筛选面板状态机零改动。"
                "**验收**：新增 tests/unit/test_source_guard.py（R1–R6 反证 + 收集器 + "
                "F01 写入）与 tests/unit/test_drill_workshop.py（drop_keys 语义/反证、"
                "端到端非 0 行、bool 返回、5 看板结构护栏）共 18 项全绿；"
                "py_compile + pyflakes 双关全绿；全量 pytest 零新增失败。"
            ),
        },
        {
            "version": "v43.328",
            "date": "2026-11-09",
            "fixes": (
                "修复主面板点列头排序时「程序发生未捕获的异常: SortBadgeHeader.update() "
                "takes exactly one argument (0 given)」。"
                "**根因**：PySide6 6.6.3 下 QHeaderView 继承 QAbstractItemView，"
                "其 ``update(index: QModelIndex)`` 槽遮蔽了 QWidget 的 ``update()`` 无参重载；"
                "项目里 11 处 ``header.update()``（column_controller / main_window / "
                "view_manager / analysis_orchestrator / utils.column_filter，用于触发"
                "自绘多级排序角标与漏斗重画）全部抛 TypeError，点列头排序必现。"
                "**修法**：gui_pyside6/widgets/sort_badge_header.py 的 SortBadgeHeader "
                "新增 ``update(self, *args)`` 重写——无参显式转 ``QWidget.update(self)``"
                "（只刷表头本体、不碰 viewport，自绘语义零改动），带 "
                "QModelIndex/QPersistentModelIndex 交父类槽，其余 QWidget 重载"
                "（QRect/QRegion/x,y,w,h）转 ``QWidget.update(self, *args)``。"
                "一处修复覆盖全部调用点，排序业务逻辑零改动。"
                "**验收**：offscreen 实测修复前无参调用复现同一 TypeError、修复后 OK；"
                "新增 tests/unit/test_sort_badge_header_update.py 6 项"
                "（无参不抛 / 转发 QWidget / QRect 重载 / index 走父类 / 调用点结构护栏）；"
                "既有 test_sort_manual.py 排序冒烟同跑全绿；py_compile + pyflakes 双关全绿；"
                "全量 pytest 零新增失败。"
            ),
        },
        {
            "version": "v43.327",
            "date": "2026-11-09",
            "features": (
                "隔离区失效复核新增「超额投料待人工复核」例外（裴哥 11-09 定论）。"
                "**业务口径**：凡在隔离区、且 (实际-定额)/定额×100 严格 > 10%，"
                "即属超额投料，必须留在隔离区由人工复核——不算失效、不进失效复核列表、"
                "不被一键移出、不能自动已读；此前被自动已读的翻回未读（手动已读保留）。"
                "10% 指「实际-定额的偏差率」，不是绝对量；不区分当初入区原因，"
                "凡在隔离区均适用；定额<=0 一律排除（SAP 除零钳位恒给 +100% 的假值，"
                "本期约 1093 行，不排除会整批误判）。"
                "**修法**：core/quarantine_manager.py 新增唯一判据 "
                "is_overfeed_needs_review(actual, quota, threshold_pct=10.0)，"
                "scan_expired_quarantine 在一切失效判定之前短路 continue；"
                "gui_pyside6/controllers/quarantine_manager_controller.py 的 "
                "_reconcile_quarantine_read_status 在 still_neg 之前短路，"
                "命中则不自动已读 + auto 已读翻回未读，toast 增「超额投料待人工复核 N 条」；"
                "quarantine_dialog.py 失效复核页提示文案同步。"
                "自动已读规则中心（_auto_read_by_rules）原已排除隔离区，零改动。"
                "**验收**：py_compile + pyflakes 双关全绿；新增单测覆盖 >10%/=10%/<10%、"
                "定额=0/NaN/负损、失效扫描不列入、对账不自动已读、auto 翻回未读、"
                "反证（阈值调高后恢复旧行为）；全量 pytest 零新增失败。"
            ),
        },
        {
            "version": "v43.326",
            "date": "2026-11-09",
            "fixes": (
                "修复隔离区右键「标记豁免 / 取消豁免」点击即崩溃。"
                "**根因**：gui_pyside6/dialogs/quarantine_dialog.py:851 原写 "
                "exe_action.triggered.connect(lambda _, uid=uid_str: ...)，"
                "lambda 带默认参数 uid 时 PySide6 将其判定为无参槽、用 0 个参数调用，"
                "必填形参 _ 缺失 → TypeError: <lambda>() missing 1 required "
                "positional argument: '_'。同文件另外 5 个菜单项均为无参 lambda，"
                "故只有本项受影响。**修法**：改为与其余菜单项同构的 "
                "connect(lambda: self._toggle_exempted(uid_str))，"
                "uid_str 由闭包捕获（单次选中时赋值，无循环变量陷阱）。"
                "**验收**：offscreen Qt 最小复现实测旧写法 OLD_OK=False 且抛出同一 "
                "TypeError、新写法 NEW_OK=True；py_compile + pyflakes 双关全绿。"
                "仅改 1 行，_toggle_exempted / set_exempted / is_exempted 零改动；"
                "全量 pytest 336 passed / 1 skipped / 2 xfailed，coverage 32.01%。"
            ),
        },
        {
            "version": "v43.325",
            "date": "2026-11-09",
            "features": (
                "第一批防错地基 F01-F07（裴哥 11-09 05:13 点头「做」）。"
                "① F01 三表口径自检：新增独立模块 analysis/excel_builder/analysis_metric_check.py，"
                "decorate_workbook 在逐表流水线之前调一次，输出「口径自检」sheet"
                "（检查项/期望/实测/差值/结论）。CHECK-1 主闭合必过："
                "汇总统计.总偏差金额(含税) == 偏差金额分析.总偏差金额(含税) == "
                "完整偏差明细.偏差金额（容差 0.01，本期三者都 -3,326,546.27）；"
                "CHECK-2/3 为 INFO 不算 FAIL（净偏差抵扣差值 +4,102.42 标「需人工核对」，"
                "不拿替代料明细.净偏差金额当代扣；汇总统计正负两列是已知禁用列，残差非零只提示）。"
                "所有金额按当前工作簿逐列动态重算，不硬编码任何旧期数字常量。"
                "② F02 真表回归黄金集：tests/fixtures/golden/ 放 9 月微信版真表，"
                "新建 tests/integration/test_flip_drink.py 带 7125.0=7125.0 差 0.0→守恒/正常、"
                "Z008 改 400 件→6000.0/+1125.0→疑似漏记、只留 Z005→待人工确认三条硬数字，"
                "另加 F01 check_metric_closure() 闭合断言，均带回滚修复即失败的反证说明。"
                "③ F04 输入数据预检：新建 core/source_guard.py，analyzer 两处读表前各加调用，"
                "校验 'Data' sheet 存在、表头必含 订单类型/流程订单/组件物料类型/数量-实际"
                "（精确列名）、订单类型至少命中一种 ZPxx；不满足抛明确异常并点名"
                "「这像 ZMM062 收发存表，不是 ZPP011 生产明细」。列名被改/格式异常/空行过多"
                "只温和提示不阻断。do_analysis_v2 之后任何计算逻辑零改动。"
                "④ F05 未判定原因码：新建 core/unresolved_reason.py 作为单一判别来源，"
                "把饮料 why 自由文本规范化成四类枚举（规格解析失败/投入侧无有效成品耗用行/"
                "跨容器形式/业务待核），前三类归系统健康度、最后一类归人工队列；"
                "用独立 sheet「未判定原因分布」承载，两张饮料表 17/16 列契约与两张食品表零改动。"
                "⑤ F06 静默失败哨兵：新建 core/rule_hit_monitor.py 收集器记录每条规则命中行数与"
                "结论分布，命中 0 行或结论 100% 待确认在「口径自检」sheet 出告警行。"
                "⑥ F07 规则版本快照：只写 wb.properties（description/keywords），"
                "含 rules_version/源文件名/源文件 sha256 前12位/关键参数 hash/生成北京时间，"
                "不新增 sheet、表数仍 20、目录与幂等零影响，reload 可读回。"
                "⑦ F03 提交前门禁：新建 tools/pre_push_gate.py 串 py_compile+pyflakes+pytest+"
                "F01 闭合自检，可独立运行、EXIT 码明确；push_log.sh 接入前先 cp .bak，"
                "带 ZPP011_SKIP_GATE=1 逃生开关。"
            ),
            "fixes": (
                "① 修正「错发 ZMM062 收发存表静默跑出假结果」：根因是 analyzer 读表时"
                "「优先 Data，不存在取第一个」的容错把无生产明细的收发存表也放行，"
                "且旧校验只查 订单开始日期/数量-定额/数量-实际 三列、不足以区分；"
                "改为读表前强制预检四个关键列 + ZPxx 命中，明确拒绝并点名，计算逻辑一字不动。"
                "② 修正「未判定原因只有自由文本、无法按系统/人工分派」：四类枚举单一来源，"
                "主表与明细共用同一 classify() 判别，杜绝两套口径。"
                "③ 修正「金额口径无自检、旧期数字被当常量写进记忆」：F01 每期动态重算三表列合计，"
                "主闭合差值必须为 0，人为改数即出 FAIL 行；CHECK-2/3 明确标 INFO 不误报 FAIL。"
                "④ 修正「规则静默失败无感知」与「导出无版本/源文件溯源」：F06 哨兵 + F07 properties 快照。"
                "⑤ 全链路 log_cb 一律 _safe_log(cb,msg,level) 三层兜底；用户可见链路"
                "traceback.print_exc() + 诊断输出，禁裸 except Exception: pass。"
                "食品侧 parse_net_kg/_food_kg_of/_check_order/_build_flip_check/_build_flip_detail "
                "与两张食品表名、两张饮料表列契约全部零改动；不做密度折算、不外推 ZP01/02/03、"
                "不建第三厂注册表、不打包 exe、不碰 config/*.json。"
            ),
        },
        {
            "version": "v43.324",
            "date": "2026-11-09",
            "features": (
                "饮料厂（1102/云南达利-饮料厂）翻箱容器数守恒（裴哥 11-09 确认口径）。"
                "① 唯一入口仍是订单类型含 ZPFX，先按工厂分流：1101/云南达利-食品厂走既有"
                "「净含量KG守恒」零改动；1102/云南达利-饮料厂走新增「总容器数守恒」；"
                "未知厂不猜、不写表、print 诊断留痕，不做可扩展工厂映射表。"
                "② 饮料不套 KG 规则（parse_net_kg 对 '380mlx3瓶x5组' 返回 None、饮料单无 "
                "Z007，旧逻辑会静默落待人工确认），改按「差 = 产出件数×单件容器数 − "
                "Σ(投入件数×单件容器数)」判定：差>0 疑似漏记、差≤0 守恒/正常；"
                "不比件数、不比KG、禁止任何 ml↔g 密度折算（源表无密度字段，是假精度）。"
                "③ 新增 parse_pack(spec) 解析单件容器数/容器形式/净含量单位/单容器净含量，"
                "支持括号加法 (24+4)→28、多级乘数 x3瓶x5组→15、250mlx(16+2)包x3提→54、"
                "360gx12罐→12/g、1lx12瓶→12/ml 且 per=1000；解析不出返回 None→该单待人工确认，"
                "绝不硬猜、绝不当 0 算。④ 新增两张表「饮料翻箱守恒」「饮料翻箱组件明细」"
                "（主表 17 列、明细 16 列，列序与网页版字段契约对齐），只在有饮料 ZPFX 时生成，"
                "无饮料 ZPFX 时保持现有单厂报告 20 张表不变。"
            ),
            "fixes": (
                "① 饮料翻箱只用成品不拿半成品：投入侧只认 组件物料类型=='Z008' 且 实际>0，"
                "备注含「未使用」辅助排除；Z005 半成品/Z002 包材/Z001 原辅料全部排除但"
                "在明细「排除原因」留痕，不静默丢行。② 瓶装只翻瓶装、罐装只翻罐装："
                "容器形式或净含量单位不一致的行不计入且整单标待人工确认，不静默丢行。"
                "③ 「是否计入容器数」判别抽成单一来源 _drink_container_of(r, out_pack)，"
                "主表与明细共用，杜绝 v43.183/v43.323 同类的两套逻辑打架（明细对不上主表）。"
                "④ 每张表独立 try + traceback.print_exc()，任何一张失败不阻断其它表；"
                "两张饮料表加入 _SPLIT_SKIP_KEYS 保持单块全表可筛选，目录动态扫描自动收编并补口径文案。"
                "analyzer.py / sheet1~10 / analysis_extra_sheets.py / 食品侧 5 个函数与两张表名全部零改动。"
            ),
        },
        {
            "version": "v43.323",
            "date": "2026-11-08",
            "features": (
                "翻箱守恒导出补编码字段（裴哥 11-08 要求「要有产品物料编码，还有组件物料名称和组件物料编码」，"
                "并选「全做」最大口径）。① 「翻箱守恒预警」主表新增「产品物料编码」列（15→16 列，"
                "取自源表「产品物料号码」，一单一值）；② 新增「翻箱组件明细」sheet —— 一行一组件"
                "（本期 11 单共 57 行，含包材/Z004=0 的全组件，不丢信息），列齐 产品物料编码/"
                "产品物料描述/组件物料编码/组件物料名称/组件物料类型/组件物料类型描述/单位/实际/"
                "是否计入食物投入/计入KG(参考)/备注，可筛选可复制；③ GUI 翻箱看板 _HEADERS 追加"
                "「产品物料编码/组件物料编码/组件物料名称」三列（全组件用；拼接并带 tooltip），"
                "导出当前视图同步带上。三个字段在 _scan_flip_source 里早已读入内存（pno/mcode/mname），"
                "本次纯输出层改动：analyzer.py 零改动、不重算、不改任何既有口径。"
                "目录动态扫描自动收编新页（19→20 张表），新页加入 _SPLIT_SKIP_KEYS 保持单块全表可筛选。"
            ),
            "fixes": (
                "避免「两套判别逻辑打架」：把「哪些组件计入食物投入」的判别抽成单一来源 "
                "_food_kg_of(r)，_check_order 与新增明细页共用同一函数；明细页按单汇总的"
                "「计入KG(参考)」写进端到端对账断言，必须逐单等于主表「投入食物合计KG」。"
                "看板新列追加在表尾而非插在中间，避免 _refresh_table 里数值列 5~12 / 结论列 13 "
                "的行号索引整体失效（历史坑：控件换列必查索引）。"
            ),
        },
        {
            "version": "v43.322",
            "date": "2026-11-08",
            "features": (
                "补做 10-28 已批准规格（docs/superpowers/specs/2026-10-28-export-factory-split-toc-design.md）"
                "的报表导航与分厂视图，裴哥 11-08 选方案 C 全做。新增独立模块 "
                "analysis/excel_builder/report_enhance.py，post_process.decorate_workbook 只接两次调用："
                "① 可点击目录：分析说明页追加「📑 可点击目录」区块，动态扫描全部 sheet（19 张，"
                "无硬编码清单）、按结论/派活/数据三层分色、带说明文案与数据行数；同时给既有"
                "「各Sheet说明」区 11 行表名加超链接；② 每页表头右侧加「⬆ 目录」回链；"
                "③ 有工厂列的窄表按食品/饮料左右分栏 + 每块一张 BarChart（每页 2 图）。"
                "分栏按实际工厂数自动启用，工厂数<2 时整块跳过（单厂绝不画空右栏）。"
            ),
            "fixes": (
                "避开设计规格原定 =HYPERLINK() 公式方案的连锁坑：公式会把「各Sheet说明」A 列"
                "纯表名变成公式文本，而 _add_fact_cards 靠 `a in wb.sheetnames` 读口径文案，"
                "会导致事实卡「口径」列整片空掉。改用 openpyxl 原生内部超链接"
                "（cell.hyperlink = Hyperlink(location=...)），cell.value 保持纯文本 → "
                "单元格可点、事实卡零影响、重复 decorate 天然幂等。"
                "另按「核心计算零改动」铁律，规格里需从完整偏差明细重聚合业务口径的两张页"
                "（偏差金额分析/趋势分析）明确不做分栏，保留原样；无工厂列的替代料明细同样跳过。"
                "分栏写入前做整表快照，中途异常自动还原，最坏情况=原表一字不变。"
                "双厂验收又收掉三个幂等问题：① 分栏页第 1 行由「两个块头」改为「一整条合并"
                "绿底横幅」，使 _header_info 只见到 1 个非空格、表头自然落回第 2 行，"
                "连带修正回链落点、事实卡列名与目录数据行统计；② _already_split 改认横幅"
                "前缀标记（不再靠表头行重复名判断），挡住第 2 次 decorate 重复分栏 4 张表；"
                "③ 顺带修 v43.283 遗留缺陷：_upgrade_dashboard 每次都 add_chart 一张周趋势"
                "LineChart 却从不删旧的，重复 decorate 驾驶舱图数 5→6→7 累加；现先清本页"
                "LineChart 再重建（_add_dashboard 的 3 张 BarChart 不受影响），零数值影响。"
            ),
        },
        {
            "version": "v43.321",
            "date": "2026-11-08",
            "features": (
                "翻箱守恒预警看板（第二阶段·GUI）：新增「翻箱守恒预警看板」，菜单【审核→翻箱守恒预警看板】。"
                "从主表同源 df 筛 ZPFX 翻箱单，按流程订单分组做净含量守恒校验（产出KG vs 投入食物KG），"
                "逐单标出产出>投入的疑似漏记单（标红）并支持结论/工厂/车间筛选+导出当前视图。"
                "复用 analysis_extra_flip 的 parse_net_kg/_check_order，与导出「翻箱守恒预警」sheet 同口径。"
                "入口接线：menu_bar 菜单项 + main_window 薄包装 + dashboard_controller._show_flip_check_dashboard。"
                "修一个真 bug：看板筛选初始值误用英文 'all'，与 _apply_filter 比较的中文「全部」不匹配，"
                "导致首屏把全部行滤空（共0单），用户须动一下筛选才出数据；改初始值为中文「全部」修复。"
                "offscreen 实测：首屏正确显示11单/疑似漏记2单（500004593=+2.06/+2.0%、500004595=+3.68/+15.8%），筛选正常。"
            ),
        },
        {
            "version": "v43.320",
            "date": "2026-11-08",
            "features": (
                "翻箱守恒预警（第一阶段·补数据源）：完整偏差明细 sheet 表尾追加 4 列"
                "（产量/产量单位/组件物料类型/组件物料类型描述），这 4 列 dev_df 早已算好、"
                "只是导出白名单 headers5 没挑。补齐后翻箱净含量守恒校验所需的 6 个字段"
                "（产量/产量单位/组件物料类型/组件物料类型描述/单位=组件单位/实际=数量-实际）"
                "全部落在同一张「完整偏差明细」sheet 内，为后续「翻箱守恒预警表 + 翻箱审核看板」"
                "提供单一数据源。纯导出层表尾追加，原 25 列顺序不动，硬编码列号 column=21"
                "（是否替代料上底色）不错位，post_process 按表头名找列的逻辑不受影响，不碰核心计算。"
            ),
        },
        {
            "version": "v43.319",
            "date": "2026-11-07",
            "optimizations": (
                "拆掉 5 个表格看板（偏差率预警/替代料/正损/负损/半成品）上两处占空间又不好用的装饰："
                "①右下角「📊 可视化看板」悬浮按钮（点开要走 Chromium+12 图，首次卡死，且用户有网页版看，桌面端多余）；"
                "②顶部「变更摘要」占位面板（默认收起仍占一大块）。表格美化主题 + 列宽自适应保留。"
                "board_visual.apply_board_visual 新增 show_float_btn 开关（默认 False 不再建悬浮按钮）。"
            ),
        },
        {
            "version": "v43.318",
            "date": "2026-11-07",
            "fixes": (
                "修复 v43.316 引入的运行时崩溃（'MainWindow' object has no attribute "
                "'data_controller'）：DataController 是历史孤儿 controller，文件/方法一直在但 "
                "MainWindow 从没 import/实例化接线；v43.316 把工厂切换真身迁入后第一次走到该属性即崩。"
                "补 import + 实例化接线 self.data_controller = DataController(self)，"
                "一并修好 596/598/627/628/631/633 那几个同样引用 data_controller 却一直潜伏的坏调用点。"
            ),
        },
        {
            "version": "v43.317",
            "date": "2026-11-07",
            "features": (
                "MainWindow 瘦身第 6 轮：「关于」弹窗域迁入 UISettingsController——"
                "_show_about(54行)+_build_version_log_html(40行) 共 94 行，"
                "方法体 self→self.main_window，MainWindow 改薄委托，menu_bar:145 调用点零改动。"
            ),
        },
        {
            "version": "v43.316",
            "date": "2026-11-07",
            "features": (
                "MainWindow 瘦身第 5 轮（工厂切换接半成品）：_on_factory_changed 真身(49行) "
                "迁入 DataController 并补 DataFrameModel/AuditProxyModel import，MainWindow 改薄委托；"
                "顺手拆 3 个零引用死代码：AnalysisController.factory_switch(有 NameError bug 的半成品)/"
                "on_factory_changed、MainWindow._on_title_factory_selected。"
            ),
        },
        {
            "version": "v43.315",
            "date": "2026-11-07",
            "features": (
                "MainWindow 瘦身第 4 轮：半成品放大窗口 _zoom_semi_table(76行) 迁入 "
                "DashboardController（与 _show_semi_detail_window 同族），MainWindow 改薄委托，"
                "left_panel:319 放大按钮调用点零改动。"
            ),
        },
        {
            "version": "v43.314",
            "date": "2026-11-07",
            "fixes": (
                "清理死代码：删除 gui_pyside6/controllers/analysis_controller_v2.py"
                "（101 行零引用半成品，早期 God Object 重构试点未完成、全项目除自身外零引用，"
                "还会误导'分析域已 controller 化'）。删除前已备份到 _backup_deadcode/。"
                "分析收尾域（_populate/_on_analysis_finished_ui/_init_table_model）确认为雷区留守不迁。"
            ),
        },
        {
            "version": "v43.313",
            "date": "2026-11-07",
            "features": (
                "交互域打样迁移：6 个行操作方法(_copy_wechat_draft/_save_selected/"
                "_save_excel_from_selected/_duplicate_selected/_delete_selected/_cancel_delete)"
                "迁入 InteractionController，_show_context_menu 菜单组装器留守。"
            ),
        },
        {
            "version": "v43.312",
            "date": "2026-11-07",
            "features": (
                "导出域打样迁移：_on_export_full_excel/_recalculate_net_offset 方法体迁入 "
                "ExportController（重命名为 on_export_full_excel_from_mw / recalculate_net_offset，"
                "照 sync_alt_pairs_for_full_report 的 parent 模式访问 mw 成员），"
                "MainWindow 两个原方法改为一行薄委托，保持外部调用点不变。"
            ),
        },
        {
            "version": "v43.311",
            "date": "2026-11-07",
            "fixes": (
                "回归安全网修复（两项，全套跑绿 330 passed / 0 failed）："
                "①test_details_folding_key_risk_open 断言滞后——dashboard_html.CHARTS 已从 4 组扩到 5 组"
                "（新增第 5 组「新增图表」：瀑布图 chart_waterfall + 车间偏差箱线图 chart_boxplot），"
                "测试仍断言 4 组致 FAILED(5≠4)，同步到 5 组并补「新增图表」展开断言。"
                "②test_main_window_smoke 两个 TestIsolation 沙箱自检跨文件误报——smoke 与 "
                "test_custom_header_sort 都在模块顶层 chdir 到各自 zpp011_* 沙箱 + 改 HOME 且互不还原，"
                "pytest 先 import 完所有模块再跑测试，后 import 的覆盖前者 CWD/HOME，"
                "致单独跑绿、一起跑红。把保安断言从「查特定沙箱名」放宽为「查隔离本质」"
                "（在 TEMP 下 zpp011_* 沙箱 + 不是真实 home），守卫强度不减、真漏到真实目录仍报警。"
                "纯测试改动，不碰任何业务逻辑/红线区。"
            ),
        },
        {
            "version": "v43.310",
            "date": "2026-11-07",
            "features": (
                "评分卡「为什么分低」证据解释层（方案 A：新增不改核心）。"
                "新增 core/scorecard_explain.py（纯逻辑 build_explanation）：把 compute_scorecard 的三个维度"
                "从笼统结论落到 Top-N 具体证据——备注缺失按车间/物料聚合 Top5、归因漂移按反复改备注的物料 Top5"
                "（读 deviation_history field='备注原因'）、替代料长链列出具体物料编码。"
                "新增 gui_pyside6/dialogs/scorecard_explain_dialog.py 竖向解释弹窗（三维度分段 + Top-N 明细）。"
                "数据稳定性弹窗 Tab4 评分卡表下方新增「🔍 查看扣分证据」按钮入口。"
                "compute_scorecard 一行不改，不影响 change_summary/report_pdf/snapshot 三个调用方。只读不改任何表。"
            ),
            "fixes": (
                "无",
            ),
        },
        {
            "version": "v43.309",
            "date": "2026-11-07",
            "features": (
                "B/C/D/F 链路联动回归清单（tests/integration/test_bcdf_linkage.py，可复跑 pytest）。"
                "以同一 data_id + 同一隔离 audit.db 串起 B钻取定位 → C评分卡(备注覆盖率+归因漂移率) → "
                "D变更摘要/快照(未完结订单+变更记录) → F审核证据/归因/时间线 → 关账状态 全链路，7 个用例全 PASS。"
                "钉死联动命门：read_status._get_conn 单例连接缓存（patch DB_PATH 后须重置 _CONN）+ "
                "scorecard/closing/audit_evidence 顶层按值拷贝 DB_PATH 须逐一 patch，"
                "漏一个即打到真实 ~/.zpp011_audit/audit.db（反证 demo 已验证两库割裂危害）。"
                "只写隔离临时库、不碰真实表，测完即弃。"
            ),
            "fixes": (
                "无",
            ),
        },
        {
            "version": "v43.308",
            "date": "2026-11-07",
            "features": (
                "单笔偏差全生命周期时间线（B钻取/C评分卡/D变更摘要/F1证据链/F2归因建议 的整合收口）。"
                "新增 core/deviation_timeline.py（纯逻辑可 offscreen 单测）：以 data_id 为轴，把"
                "变更历史(deviation_history) + 审核结论/证据(audit_report/audit_evidence) + "
                "归因建议(audit_suggestion) + 当前状态(read_status快照+closing关账) 按时间升序串成事件流。"
                "新增 gui_pyside6/dialogs/deviation_timeline_dialog.py 竖向时间线弹窗（顶部当前状态条 + "
                "逐事件 🕒时间·类型·标题·明细 + 底部「人工反馈 F3 待落地」占位 + 复制 data_id）。"
                "主表右键新增「🕐 查看偏差时间线」入口，与审核证据卡并列；点节点即可回溯"
                "「这笔偏差被改了几手·谁改·为什么改·审核怎么判」。全部查询走 data_id 索引"
                "（deviation_history/audit_report/audit_evidence/audit_suggestion 四表均已建 data_id 索引），"
                "单笔拉取不全表扫描。只读不改任何表。"
            ),
            "fixes": (
                "无",
            ),
        },
        {
            "version": "v43.307",
            "date": "2026-11-07",
            "features": (
                "F2 归因建议（全量）：新增 core/attribution.py（build_attribution 规则归因模板 + retrieve_precedent 历史相似检索 best-effort）。"
                "每条审核在 F1 证据链基础上生成「归因 + 建议动作 + 历史参考 + 多候选」，落新表 audit_suggestion（branch/root_cause/action/precedent_json/candidates_json + 索引）。"
                "worker._record_decision 计算 branch 并调 build_attribution；证据卡新增「归因建议（F2）」段；审核菜单新增「📋 归因建议清单（F2）」"
                "（按 needs_human / 重点 verdict 聚合待办，支持复制清单 + 导出 CSV）。只建议不自动改，结论带规则/检索双置信度来源。"
            ),
            "fixes": (
                "无",
            ),
        },
        {
            "version": "v43.306",
            "date": "2026-11-07",
            "features": (
                "F1 审核结果可解释报告（全量）：新增 core/audit_evidence.py（audit_report / audit_evidence 两表 + 6 类证据链，"
                "每条审核落真实 verdict + 置信度[高|中|低] + needs_human + 建议动作 + 证据链 + 可追溯 data_id，report_version 按 data_id 自增、事务批量写）。"
                "AIAuditWorker 审核循环改为采证据链：未完结订单标「数据未完结·建议暂缓判定」+ 低置信度 + 需人工；"
                "仅 needs_human 时附加替代料长链 / 历史相似案例证据，限制开销。右键菜单新增「📋 查看审核证据卡」（单笔证据卡弹窗），"
                "审核菜单新增「📊 审核证据汇总（F1）」（期间分布：结论/置信度/需人工/规则·模型版本/Top 误判原因；人工采纳率标注 F3 未上线）。"
                "只建议不自动改、结论带版本+置信度、不动数据。"
            ),
            "fixes": (
                "无",
            ),
        },
        {
            "version": "v43.305",
            "date": "2026-11-07",
            "features": (
                "D4 月报关账草稿（本地只读、不主动外发）：新增 core/closing.py（按月粒度关账状态机，落 audit.db closing_status 表），"
                "复用 D1 compute_unfinished 口径——未完结清零才允许关账。"
                "三个状态：draft（草稿 v1/v2/v3…，标「数据未关账可能变动」）/ closed（定稿）/ revised（定稿后再导出走修订版 vN，原定稿保留）。"
                "变更摘要面板新增「月报月份」下拉（默认最新月）+「📅 关账」按钮；导出 PDF 按月份 filter 主表，"
                "封面与页脚标注报告状态（草稿/定稿/修订版），文件名带月份与状态便于归档。关账人=裴盛清（手动）。"
            ),
            "fixes": (
                "无",
            ),
        },
        {
            "version": "v43.304",
            "date": "2026-11-06",
            "features": (
                "D3 一键 PDF（本地只读、系统不推送不外发）：新增 core/report_pdf.py（matplotlib PdfPages 多页 A4，无新依赖），"
                "封面+评分卡 / 看板摘要+Top15异常 / 趋势三图 / 变更摘要附录 四页，每页页脚标「只读快照，数据截至 XX · 系统未推送未外发」。"
                "五个看板的「📊 变更摘要」面板新增「📄 导出 PDF」按钮：QFileDialog 选路径、拒绝覆盖已存在文件、口径与快照条联动。"
                "internal 参数切换外发隐藏物料编码。"
            ),
            "fixes": (
                "build_pdf 用完后清理临时 _charts_* 目录，避免 %APPDATA%/ZPP011/reports 堆积残留。"
            ),
        },
        {
            "version": "v43.303",
            "date": "2026-11-06",
            "features": (
                "D2 本地变更摘要面板（替代原 Bot 推送）：新增 core/scorecard.py（纯逻辑数据质量评分卡，复用 C 口径）、"
                "core/change_summary.py（对比最近快照基线算变更摘要 + matplotlib 离屏渲染三张静态图：未完结阶梯图/进度条拼图/评分趋势线）；"
                "五个看板对话框新增可折叠「📊 变更摘要」面板（默认收起、点「刷新摘要」按需渲染、不推送不自动刷新无动画）。"
                "回填 D1 历史库评分：snapshot_action._collect_score 改调 core.scorecard.compute_scorecard，此后趋势线才有数据。"
            ),
            "fixes": (
                "修复 D1 历史库评分字段恒为 NULL 的问题（原 _collect_score 调用的 current_score 方法不存在，已改为纯逻辑评分卡）。"
            ),
        },
        {
            "version": "v43.302",
            "date": "2026-11-06",
            "features": (
                "D1 按需快照（本地只读留痕、系统不主动外发）：新增 core/snapshot.py（未完结算法 + 快照落盘 + 历史库），"
                "五个看板对话框顶部新增「📸 生成当前快照」工具条（含口径下拉：期间累计/截至当前累计）。"
                "未完结定义（裴哥 11-06 拍板）：未读 或（在隔离区且未豁免）即未完结；豁免(exempted=1)排除；"
                "未审核差额 = 未完结 data_id 的 偏差数量合计 + 偏差金额(含税)合计。"
            ),
            "fixes": (
                "修复「未完结」口径无精确定义的问题，锚定 read_status/quarantine_records 真实字段。"
            ),
        },
        {
            "version": "v43.301",
            "date": "2026-11-06",
            "features": (
                "看板钻取增强 + 数据质量评分卡（批次 zpp011-2026-11-06--01）："
                "B.1 五个看板右键菜单新增「下钻该车间」→ 主表按 工厂+车间 聚焦（复用 _apply_focus_filters 联动横幅、可撤销）；"
                "B.2 看板汇总区新增环比角标（本期期段 + 环比↑↓，FF0000 红，单期灰显「无上期」）；"
                "C 数据稳定性看板新增「数据质量评分卡」Tab：复用既有备注覆盖率/归因漂移率/替代料长链数计算，"
                "按 50%/30%/20% 权重聚合 0–100 分并给一句话结论。"
            ),
            "fixes": (
                "修复看板无「按车间批量下钻主表」入口的问题；"
                "修复数据质量缺乏单一可汇报口径的问题。"
            ),
        },
        {
            "version": "v43.300",
        "date": "2026-11-05",
        "features": (
            "全项目表格列宽统一自适应（裴哥 11-05 选方案C全项目收编 + 全部表格）："
            "新增 `gui_pyside6/utils/table_autofit.py` 唯一实现，"
            "提供 `install_adaptive(view, mode='content'|'distribute'|'off')` 与 `AdaptiveTable` 控制器，"
            "统一 Interactive + 50/420 限幅 + StretchLastSection(False)、"
            "按表头 sizeHint + 限量 120 行采样估内容宽（绝不调用 resizeColumnsToContents）、"
            "按列名权重分配视口余量消除放大后右侧留白、"
            "300ms 单发 QTimer 防抖的 Resize/Show 重算、"
            "sectionResized 用户拖拽标记（拖过即停止自动覆盖，提供重置入口）。"
            "主表走 distribute 模式：只分余量不测内容，保留历史万行性能红线、"
            "column_widths.json 持久化与列宽锁；五个表格看板走 content 模式，"
            "收敛偏差率预警看板散落的 4 处 QTimer 重算、替代料看板私有 _fit_table_columns、"
            "负/正/半成品看板 3 处一次性 QTimer(0)，"
            "并修复替代料/隔离区 ResizeToContents 与 setColumnWidth 语义冲突。"
            "其余 QTableWidget 结果表一并接入，历史逐像素精算的 Fixed 布局用 respect_fixed 保留。"
        ),
        "fixes": (
            "修复窗口最大化/resize 后主表与三个看板列宽完全不重算导致的右侧留白；"
            "修复用户手动拖好的列宽被每次刷新/最大化覆盖；"
            "修复主表列宽仅关窗落盘、异常退出丢失（改为拖拽防抖实时落盘）。"
        ),
    },
    {
        "version": "v43.299",
        "date": "2026-11-05",
        "features": (
            "五个表格看板统一美化 + 悬浮「可视化看板」入口（裴哥 11-05 选方案C）："
            "新增 `gui_pyside6/widgets/board_visual.py` 共用模块，"
            "对 偏差率预警/替代料/正损/负损/半成品 五个看板套局部 QSS 主题"
            "（筛选栏白卡片、按钮圆角+选中态高亮、表头渐变、斑马纹、细滚动条），"
            "并在右下角悬浮「📊 可视化看板」按钮，点击打开 14 图 HTML 看板（含瀑布图/箱线图）。"
            "QSS 刻意不动 padding/margin/font-size（顶部筛选栏宽度为历史精算值，改动会挤压重叠）；"
            "每个看板仅新增 import + 一行调用，筛选/隔离/导出等原有逻辑零改动。"
        ),
    },
    {
        "version": "v43.298",
        "date": "2026-11-05",
        "features": (
            "HTML 看板新增 2 图：瀑布图（正/负/净构成）+ 箱线图（车间偏差分布）："
            "`dashboard_html.py` 新增 `chart_waterfall` 与 `chart_boxplot`，"
            "在右下角添加「新增图表」分组，整合进入 14 图看板。"
            "瀑布图展示正偏差→负偏差→净偏差的累计效果，箱线图展示各车间偏差金额的分布特征与离群点。"
        ),
    },
    {
        "version": "v43.297",
        "date": "2026-11-03",
        "features": (
            "新增「产品维度」扩展表（裴哥 11-03 需求『产品级的偏差和净偏差』）："
            "`analysis_extra_sheets.py` 新增 `_build_product`（⑥ 产品维度，第 6 张扩展表），"
            "一个【产品物料号码】一行（实测 487 个产品均不跨厂/车间，工厂/车间取组内首行作展示字段），"
            "含 涉及订单数/涉及物料数/偏差条数/偏差数量合计/净偏差数量合计/"
            "偏差金额(含税)合计/净偏差金额(含税)合计/最大偏差率绝对值/备注覆盖率/含替代料，"
            "与物料画像（物料级）同源互补：物料级看「哪颗料最烧钱」，产品级看「哪个产品整体偏差最大」；"
            "`post_process.py` `_TAB_GRAY`/`_EXTRA_CALIBER` 同步登记该表（页签灰 + 口径说明）。"
        ),
    },
    {
        "version": "v43.296",
        "date": "2026-11-03",
        "features": (
            "物料画像新增「净偏差金额(含税)合计」列（裴哥 11-03 需求『没有净偏差金额』）："
            "`analysis_extra_sheets.py` `_build_material` 在「偏差金额(含税)合计」后追加"
            "「净偏差金额(含税)合计」列，值 = 该组所有明细行「净偏差金额」之和，"
            "与「偏差金额(含税)合计」同源（两者差异 = 该组替代料抵扣合计），"
            "与完整偏差明细的偏差金额/净偏差金额两列口径对齐；"
            "`_scan_source` 新增 netamount 列映射（源表缺「净偏差金额」列时降级 = 偏差金额，仅防御，正常源必有此列）。"
        ),
    },
    {
        "version": "v43.295",
        "date": "2026-11-03",
        "features": (
            "完整偏差明细新增「物料分类」列（裴哥 11-03 需求『完整偏差明细无物料分类列，那是不是要补一下』）："
            "`sheet5_full.py` 在「半成品重分类」后追加「物料分类」列，值 = 原始数据「物料分类」"
            "（与既有「物料类型」列同源，见 sheet5_full.py 110 行 `dev_df['物料类型'] = has_real_dev['物料分类']`），"
            "与汇总统计的「物料分类」列对齐（两者取值一致：原材料/包材/半成品 3 类）。"
            "追加末尾避免破坏现有列序（下游 post_process / analysis_extra_sheets 均按表头名找列，不受影响）。"
        ),
    },
    {
        "version": "v43.294",
        "date": "2026-11-03",
        "optimizations": (
            "清理 `core/ai_client.py` `_call_agnes` 内 57 行不可达死代码（裴哥 11-03『顺手清掉』）："
            "b4c1cf6（v43.258）重构 `_call_agnes` 改写为「自动路由 + 降级 Mock」后，"
            "旧「Agnes AI Chat Completions」实现残留在 return 之后（悬空 docstring + 旧请求/429 重试/响应解析），"
            "不可达、不影响功能但污染可读性。删除 363-419 行，`_call_agnes` 的 return 后直接接 `generate_text`。"
        ),
    },
    {
        "version": "v43.293",
        "date": "2026-11-03",
        "fixes": (
            "AI 生成 PPT/设计失败『AIClient object has no attribute _rate_limit』（裴哥 11-03 报『AI生成ppt用不了了』）："
            "b4c1cf6（v43.258 归藏报告 AI 每期重新设计）重构时，`AIClient._rate_limit` 方法定义被误删，"
            "但 4 处调用残留（`_call_agnes` 316 / `generate_text` 413 / `audit_batch` 621 / 死代码 349），"
            "导致任何走 AI 的调用（AI 设计、AI 审核）都在第一行 `self._rate_limit()` 抛 AttributeError。"
            "修法：加回 `_rate_limit` 方法定义（复用原实现：基于 `_last_call_time` + `MIN_CALL_INTERVAL=3.0` 的节流，"
            "依赖 time / MIN_CALL_INTERVAL / self._last_call_time 均已在文件中）。"
        ),
    },
    {
        "version": "v43.292",
        "date": "2026-11-03",
        "features": (
            "物料画像表增加「车间」维度偏差（裴哥 11-03 需求『能不能再计算某物料在车间的偏差，目前计算的是全厂』）："
            "`_build_material` 分组键从『(工厂, 物料编码)』改为『(工厂, 车间, 物料编码)』，"
            "表头「工厂」后加「车间」列，同一物料在厂内不同车间各一行（产线工艺、替代料使用均不同，口径独立）。"
            "实测（ZPP011偏差分析最终版_20261003-20261023_v43.256.xlsx，源表 9268 行）："
            "物料画像 1097→1307 行（118 个『工厂×物料』组拆成多车间，净增 210 行）；"
            "车间取值覆盖食品厂 8 个（1~6车间/综合组/配料中心）、饮料厂 6 个（24000无菌湿法线-1线/24000无菌砖-1线/"
            "36000热线-1线/两三片罐并线/注塑线/综合组）；"
            "拆分效果示例：10000107 在食品厂 1/2/6车间/综合组 各一行、20004795 在饮料厂 36000热线-1线/注塑线 各一行。"
        ),
    },
    {
        "version": "v43.291",
        "date": "2026-11-03",
        "features": (
            "物料画像表区分食品/饮料（裴哥 11-03 需求『物料画像需要区分食品和饮料』）："
            "`_build_material` 分组键从『物料编码』改为『(工厂, 物料编码)』，表头最前加「工厂」列，"
            "同一物料在两厂各一行（食品/饮料不同生产线、不同车间，口径独立）。"
            "实测（ZPP011偏差分析最终版_20261003-20261023_v43.256.xlsx，源表 9268 行）："
            "物料画像 1081→1097 行（两厂都有的 16 个物料各拆成两行），食品厂 831 行、饮料厂 266 行；"
            "抽样两厂都有的物料 10000091/10000456/10000090/10000248/20000389 等各一行。"
        ),
    },
    {
        "version": "v43.290",
        "date": "2026-11-03",
        "features": (
            "物料画像表新增「净偏差数量合计」列（裴哥 11-03 需求：『完整偏差分析那张物料画像表，需要添加净偏差的数据，"
            "因为有的是替代料，会导致偏差数量不准确』）：`_scan_source` 增加扫描源表「完整偏差明细」的「净偏差数量」列，"
            "`_build_material` 按物料编码聚合出「净偏差数量合计」，置于「偏差数量合计」之后。"
            "净偏差数量由 `apply_net_offset` 替代料自动抵消计算，反映剔除替代料抵扣后的真实净数量。"
            "实测（ZPP011偏差分析最终版_20261003-20261023_v43.256.xlsx，源表 9268 行 → 物料画像 1081 行）："
            "前20 物料中含替代料且净偏差≠偏差共 5 个，抽样 20004795 偏差-4079197→净-1692912（替代料抵扣2386285）、"
            "20003015 偏差+69570→净-32763（替代料把正变负）、10000042 偏差-31975.81→净+409.43 等，口径正确。"
        ),
    },
    {
        "version": "v43.289",
        "date": "2026-11-03",
        "fixes": (
            "主面板排序功能丢失（裴哥 11-03 报『主面板排序功能丢失』）："
            "`_apply_multi_sort` 首行 `if not hasattr(self, \"source_model\") or self.mw.source_model is None: return`——"
            "v43.286 重构把该方法从 MainWindow 迁到 ColumnController 时，`self.source_model` 未同步改为 `self.mw.source_model`，"
            "而 ColumnController 没有 source_model 属性 → `hasattr(self, ...)` 恒为 False → 排序静默 return"
            "（点列头 sort_columns 正常更新，但数据不重排，表现为『排序功能丢失』）。"
            "修法：改为 `getattr(self.mw, \"source_model\", None) is None`。"
            "反证：临时恢复旧逻辑 `hasattr(self,...)` 实测复现 FAIL（sort_columns=[(3,True)] 但物料名称列 ['e','d','c','b','a'] 不重排）；"
            "修复后实测 PASS（点击物料名称列 → ['a','b','c','d','e'] 升序重排）。"
        ),
    },
    {
        "version": "v43.288",
        "date": "2026-11-02",
        "features": (
            "界面默认最大化双通道（裴哥 11-02 反馈截图：偏差率预警看板默认浮动 resize(1280,640) 不最大化）："
            "① 偏差率预警看板对话框新增 open_maximized()（showMaximized + 同步「还原」态 UI（显示筛选第2/3/4行 + 按钮文案）"
            "+ Win32 ShowWindow(SW_RESTORE+SW_MAXIMIZE) 硬兜底），构造后即默认最大化打开；"
            "② 主窗口恢复 v43.26 的 Win32 RESTORE+MAXIMIZE+SetWindowPos 硬兜底链（v43.286 重构误砍成单一 QTimer(250ms) 潜在回归），"
            "多时点 100/250/500/1000/2000ms 强制最大化，绕过 Qt 层 resize/setGeometry 覆盖（本机 Win10 实测 showMaximized 单独不生效）。"
        ),
    },
    {
        "version": "v43.287",
        "date": "2026-11-02",
        "fixes": "**日历弹窗切换月份崩溃（用户 11-02 报『程序发生未捕获的异常: QTableWidgetItem object has no attribute deleteLater』）**。"
            "根因：filter_panel.py 自定义日历弹窗 _refresh_grid 二次刷新时，用 `_old = table.takeItem(r,c)` 取出旧 QTableWidgetItem 后调 `_old.deleteLater()`——"
            "QTableWidgetItem 不是 QObject，没有 deleteLater 方法，切换月份（◀▶）即 AttributeError 未捕获崩溃。"
            "修法：takeItem 解除 C++ 所有权后由 Python GC 自动回收，直接丢弃不调 deleteLater。"
            "反证验证：临时恢复旧逻辑 → 点击 ▶ 复现完全一致的 AttributeError；修复后 probe 实测 prev/next 二次刷新 PASS，"
            "py_compile + pyflakes 全绿，filter 相关单测 58 passed。",
    },
    {
        "version": "v43.286",
        "date": "2026-10-31",
        "features": (
            "服务层架构重构收尾（ARC-003 系列 + 审核/视图/文件加载集成，本批未提交改动汇总）："
            "① 数据服务层 DataService 从单体类改为协调器，拆出 DataPreprocessor（脏列清理/替代料规范化/DataID+指纹/列重排）、"
            "ReadStatusService（已读恢复/变动检测/变更标记）、AuditResultService（审核结果恢复）、QuarantineService（隔离标记恢复）"
            "四个子服务，公开方法保留 preprocess_audit_data/get_audit_changes/mark_changes_as_read/get_factory_data/get_combined_factory_data 并桥接；"
            "② 审核集成：审核对话框（audit_dialog）、AI 原因面板（ai_reason_panel）、审核状态徽章/委托（audit_status_badge/audit_status_delegate）、"
            "批量操作（batch_operation_dialog/batch_operations_service）、撤销重做（undo_redo_service）、AI 原因分析（core/ai_reason_analyzer）；"
            "③ 视图管理：view_manager（UI 管理器 ARC-003，进度/表格/按钮状态封装）；④ 文件加载器 file_loader（纯数据逻辑不触 UI）；"
            "⑤ 分析编排 analysis_orchestrator（分析启动/缓存/结果处理/UI 更新）；⑥ 数据分组 data_grouping + 智能搜索 smart_search_service；"
            "⑦ 主题：modern_dark_theme.qss 新增 + dark_theme.qss 更新；⑧ 初始界面加满屏幕（run_pyside6.py 用 QTimer.singleShot(250, win.showMaximized) 事件循环启动后再确认最大化）；"
            "⑨ 清理 320 个 _dbg_* 调试脚本（_dbg_ppt/_dbg_v145~v152 等）出库。"
        ),
        "fixes": (
            "修复偏差率看板打开空白（用户 11-01 截图反馈『看板就这样』）：deviation_warning_dialog.py 的 __init__ 在 "
            "self.filter_mode='all' 后意外结束，18 行筛选状态初始化 + setup_ui() + set_data() 三个关键调用被错误遗留到 _bind 方法"
            " return slot 之后成为永不可达死代码，导致窗口只有标题、内容区全空；已把 _bind 挪回 __init__ 之后并恢复两个调用。"
            "修复服务层重构遗留的旧调用断裂：quarantine_manager_controller.py 11 处 data_service._find_*_col/_safe_qty/_norm_note "
            "改走 data_service.read_status_service，main_window.py 2 处 _restore_read_status 改走 read_status_service.restore_read_status；"
            "全局扫描残留旧调用 0 命中。修复本次重构引入的 4 组方法重复定义（后定义覆盖前定义导致薄壳失效）："
            "_auto_move_to_quarantine/_scan_expired_quarantine_after_analysis/_capture_last_used_filter/_set_column_widths 类体中各被重复定义，"
            "类尾部 pass 空壳覆盖了正确转发薄壳，导致过滤预设捕获、隔离区失效扫描、列宽设置静默失效；已去重为单处转发。"
            "同步更新测试适配新接口：test_data_service 的 _normalize_alt_flag 改走 preprocessor.normalize_alt_flag、"
            "test_quarantine_read_reconcile 的 _FakeDataService 补 read_status_service 自指属性。"
        ),
    },
    {
        "version": "v43.285",
        "date": "2026-10-29",
        "features": "AI 审核模型自动路由闭环：新增 model_router.py（优先级决策树——视觉→商汤日日新 / 工具生成→Agnes 3.0 Flash / 翻译→Sage-A1.5 / 多语言→Ling-3.1-flash / 轻量→Atria-Dawn / 推理→GLM-4.5，默认 GLM-4.5），core/ai_client.py 的 AIClient 与 AuditBatch 调用前先经 select_model() 语义选模型，再按 models.json 配置直连对应厂商端点（视觉/翻译/多语言/轻量走各自 base_url+api_key，Agnes 走原解析逻辑兜底），失败自动降级 Mock。6 个路由用例全过（分析→GLM-4.5、截图→商汤、生成Excel→Agnes、英文报告→Ling、快速总结→Atria、翻译→Sage）。",
        "fixes": "修复 10-28 方案A「全自动化」只落地一半的隐患：当时只写了 ai_client.py 的 import 与调用（try/except 兜底 Agnes），model_router.py 实际从未创建，导致路由层永远走 except 分支、所有 AI 审核仍固定打 Agnes——本次把 model_router.py 补齐落盘并提交 git，路由首次真正生效。",
    },
    {
        "version": "v43.284",
        "date": "2026-10-28",
        "features": "驾驶舱按工厂分块（用户要求食品饮料分开）：食品厂/饮料厂 各自的「Top5 车间（含本厂合计金额、备注覆盖率）」+「Top10 物料（占本厂总额比帕累托）」四块，块内按 |偏差金额| 降序互不混排；周趋势图升级双线（食品 vs 饮料 两条线）。车间聚合数据源从「汇总统计」改用「完整偏差明细」按 (工厂,车间) 分组——原表每行是 车间×物料分类 组，直取会把同车间重复列多次。",
        "fixes": "周趋势图从未真正画出的静默 bug：_upgrade_dashboard 原从「趋势分析（自然日分组）」页找金额列，该页只有偏差率列 → c_amt=None → 整段静默跳过（驾驶舱始终 3 张图）。现改从明细 订单日期+偏差金额 聚合，实测 4 张图（含双线周趋势）。",
    },
    {
        "version": "v43.283",
        "date": "2026-10-27",
        "features": "导出报表分层改造一期（规格 docs/superpowers/specs/2026-10-27-export-report-layered-design.md）：① 完整偏差明细/GUI 主表新增「偏差等级」列（|偏差率|>50% 严重 / 10~50% 一般 / <10% 轻微 / 非数值—，阈值 GRADE_BOUNDS 单一来源，±100 钳位行归严重）；② 驾驶舱升级：Top5 车间表（|金额|降序+数据条）、Top10 物料表（帕累托累计占比）、偏差金额自然周趋势线图，绿页签；③ 数据层降噪：汇总统计按|金额|降序整行重排（行集合一致=零改值）、趋势页 R1 说明挪入表头批注+空白率格填—+autofilter，灰页签；④ 全簿页签三层分色（结论绿/数据灰/派活页留待二期橙）。回归铁律验证：改动前后逐格 diff 仅落在预期页（驾驶舱/汇总/趋势/明细尾列/说明文案），其余数值零改动。",
        "fixes": "主界面列头排序失效（v43.283d）：main_window._init_table_model 中唯一有效的 sectionClicked connect 曾被以「与 main_table:136 重复」为由注释删除——实际 main_table 那条连的是被 setHorizontalHeader(self._sort_header) 替换掉的旧表头，随对象作废；删后点列头排序全失效（三态循环实测恢复：升→降→取消）。",
    },
    {
        "version": "v43.282",
        "date": "2026-10-27",
        "fixes": "**清掉全部 13 个存量测试失败 + 2 个 teardown 错误（全量单测 228 passed 全绿）**。① v43.270「Phase 5」把筛选预设 7 个核心方法改走 FilterController 内存 store，引入两个真实回归：预设存 app_state._preset_store 重启即丢（旧走 config_manager.filter_history 落盘）；应用预设改 fc.apply_preset→app_state（_data 从未填充）→get_filtered_dataframe 返回 None→on_data_changed(None) 崩溃。7 个方法体回退到 v43.195 实现（git 考古 99ab5c6 原文件比对确认），修好 11+2 个测试；Phase 5 导入导出/复制方法保留仍走 fc store。② test_custom_header_sort teardown：setAttribute(2048) 裸 int 改 Qt.WA_DeleteOnClose 枚举（PySide6 6.x 要求），sendPostedEvents(None,4) 笔误改 QEvent.DeferredDelete(52)。③ 生产真 bug×2：filter_controller 导出预设 json.dump(ensure_only=) 参数不存在（应为 ensure_ascii，一处被 except 吞致导出永远失败、一处无 except 直接抛）。",
    },
    {
        "version": "v43.281",
        "date": "2026-10-27",
        "fixes": "**状态栏「已读：自动 N / 手动 M」常驻 0/0 不再计算**（用户 17:27 截图反馈）。根因：计数是「本次会话新标记增量」累加，从数据库恢复的历史已读（日志「恢复了 36 条审核结果」）永不计入，且自动已读命中 0 条时连刷新都不触发。修法：update_read_counter 改为对 view_model.df 实时统计（_read==1 按 _read_source 分桶，auto 归自动、其余归手动），并在分析完成 setDataFrame+view_model 赋值后固定刷一次；df 不可用时兜底回会话累加值。",
        "features": "**移除主表底部 5 个合计标签**（定额/实际/偏差金额/偏差量/净偏差率，用户 17:37 截图圈定「这些合计不要了」）：main_table 不再创建标签，update_summary 改空壳（信号链保留），选中行合计仅走状态栏提示，QSS #summaryLabel 规则清理。",
    },
    {
        "version": "v43.280",
        "date": "2026-10-27",
        "fixes": "**点击列头打开筛选浮层崩溃：'QWidget.__init__ called with wrong argument types: QWidget(ColumnController, WindowType)'**。根因：v43.193 ARC-003 第一刀把列筛选从 MainWindow 切出到 ColumnController 时，方法体内两处 `QWidget(self, Qt.Popup)` 的 self 从 MainWindow 变成了非 widget 的 controller——parent 参数必须是 QWidget，点「列筛选」浮层一开即抛 TypeError。修法：两处（_open_column_filter 主浮层 + _open_empty_column_filter_popup 兜底浮层）parent 改 self.mw。offscreen 验证：popup 构造成功且 parent() is mw。",
    },
    {
        "version": "v43.279",
        "date": "2026-10-27",
        "fixes": "**保存筛选预设报「保存上次使用失败: No module named 'pwd'」**（用户 17:15 截图反馈）。根因：`filter_controller.FilterPreset._get_user_hint` 用 `import pwd` 取 Unix 用户名——pwd 是 Unix 专有模块，Windows 上 import 即抛 ModuleNotFoundError，且发生在 try 之前，兜底的 `os.getenv('USERNAME')` 永远执行不到。修法：删 pwd 路径，改为 Windows 正确的环境变量链 USERNAME → USER → LOGNAME，兜底 'User'。验证：offscreen 实测 _get_user_hint() 返回 'Administrator'。",
    },
    {
        "version": "v43.278",
        "date": "2026-10-27",
        "fixes": "**点「显示筛选」连弹多个日历窗**（用户 16:49 截图反馈）。根因：v43.276 在 filter_panel.eventFilter 加的 `QEvent.ShowPopup` 兜底拦截（后改为 Show/ShowToParent），面板每次显示时 Qt 会对每个 QDateEdit 子控件派发 Show 事件 → 每个日期框各弹一个手画日历窗。而 v43.277 后全部日期字段都是 _make_date_field（setCalendarPopup(False) + 「选择」按钮直调 _popup_calendar），该兜底已无必要，整段删除。附带：修 ShowPopup AttributeError 启动崩溃（PySide6 6.x 枚举无此成员，eventFilter 一被调用即抛错）。",
        "features": "清理 QSS 告警：light/dark_theme.qss 删除 Qt 不支持的 box-shadow 属性（启动时刷 26 条 'Unknown property box-shadow'），焦点视觉反馈由 border-color 高亮承担。",
    },
    {
        "version": "v43.277",
        "date": "2026-10-27",
        "fixes": "**修复 v43.276 引入的启动崩溃（无限 eventFilter 嵌套）**。根因：`_install_table_copy_handler` 把 MainWindow 注册为*应用级* eventFilter，app 级 filter 收到全窗口事件，`filter_panel.eventFilter` 的 `QEvent.ShowPopup` 拦截在 delivery 期间触发窗口级 eventFilter 的再入调用，不断套壳 `Error calling Python override of QMainWindow::eventFilter()`，导致 `showMaximized()` 阶段抱错退出。修法：拆掉 `app.installEventFilter(self)`，只保留 `self.table_view.installEventFilter(self)`（控件级）；`_ctrl_down` 仍由该过滤器的 KeyPress/KeyRelease 事件流自行维护，`column_controller` 通过 getattr('mw', '_ctrl_down', False) 容错读取。`main_window.py` 第 2906-2914 行 `_install_table_copy_handler`。",
    },
    {
        "version": "v43.276",
        "date": "2026-10-27",
        "fixes": "**堵住 v43.275 遗漏的第二条 QCalendarWidget 弹窗入口**。用户 10:37 截图仍显示「...」，定位：`filter_panel.py:309/315` 的 `start_date_edit` / `end_date_edit` 是独立的 QDateEdit，`setCalendarPopup(True)` 直接触发 Qt 内置 QCalendarWidget 弹窗——绕开 v43.275 手画的 QTableWidget 日历。之前只改了 `_make_date_field` 生成的 analysis_start/end 日期字段，漏了「日期范围」分组里这一对。修法：把 start/end_date_edit 也改成用 `_make_date_field` 生成（`setCalendarPopup(False)` + 加「选择/清除」按钮），UI 与另一个日期字段组保持一致。同时补一个 eventFilter 拦截 `QEvent.ShowPopup` 作兜底（万一未来哪一天又加回 setCalendarPopup(True) 也不会漏）。验证：4 个 QDateEdit 全部 calPopup=False，4 个「选择」按钮全部弹 QTableWidget 而非 QCalendarWidget，7x7 表格日期 1-31 完整显示（含两位数 10-31）。",
    },
    {
        "version": "v43.275",
        "date": "2026-10-27",
        "fixes": "**彻底根治日期选择器日历弹窗日期数字显示为「...」的问题**（推翻 v43.273/v43.274 两条路径）。诊断证据：QStyledItemDelegate 内部对 option.rect 有二次省略号判定，即使手动 QPainter.drawText 也挡不住——只要 cell 宽 < QFontMetrics('30').width()=30px 就强制省略。QCalendarWidget 每列默认 ~30px 正好触发。正解：放弃 QCalendarWidget，用 QTableWidget 手画日历——(1) 7 列 × 7 行，第 0 行是「周一~周日」表头，(2) QHeaderView.Stretch 均分列宽彻底解决两位数被省略，(3) QTableWidgetItem 用 foreground 控制「相邻月灰色 / 今天红字加粗 / 选中蓝底白字」，(4) QTableWidgetItem.setData(Qt.UserRole, 'yyyyMMdd') 存真实日期，(5) 顶部 ◀ 年月 ▶ 前后月切换，底部「将选择：yyyy-MM-dd」预览 + 确定/取消，(6) 越界日期（小于 min 或大于 max）禁用点击，(7) Escape 取消、Enter 确定、Double-click 立即接受。验证：offscreen 结构数据 7x7 表格，日期 1-31 全部两位数完整显示。",
    },
    {
        "version": "v43.274",
        "date": "2026-10-27",
        "fixes": "**彻底修复日期选择器日历弹窗日期数字显示为「...」的问题**（推翻 v43.273 的 QSS 方案）。诊断证据：QCalendarWidget 内部有独立的 QTableView + QStyledItemDelegate，外部 QSS 覆盖不到 delegate 层的省略号判定；`setDefaultSectionSize(42)` 被 QCalendarWidget 内部 layout 覆盖成 16px，导致两位数日期被 QStyledItemDelegate 自动省略成「...」。正解：(1) 用 `cal.findChild(QTableView)` 钻到内部表，(2) 装自定义 `QStyledItemDelegate` 强制每格 44×42 sizeHint + 手动 QPainter.draw 深字绕过默认省略号，(3) `dlg.show()` 后用 `verticalHeader().resizeSection(r, 42)` **逐行** 锁定行高（setDefaultSectionSize 被 QCalendarWidget 忽略，只有逐行 resizeSection 生效），(4) 隐藏 verticalHeader 让每个日期单元格横向腾出空间。修复后 offscreen 诊断：tv 实际 416×411（填满 dialog），每行 59px 高，两位数完整显示。附带：QDialog 底部增加「将选择：yyyy-MM-dd」预览标签，选择实时同步。",
    },
    {
        "version": "v43.273",
        "date": "2026-10-27",
        "fixes": "**修复日期选择器日历弹窗日期数字显示为「...」的问题**（用户 2026-10-27 09:21 截图反馈）。根因：`light_theme.qss:14` 有 `QMainWindow, QDialog, QWidget { background-color: #F3F3EE; ... }` 规则，`QWidget` 选择器会级联到 `QCalendarWidget` 内部所有子控件，把单元格底盖成米黄底；加之日历默认单元格高度只有 ~20px，日期数字被挤到只剩几个像素宽，看起来像三个点。修法：在 `_popup_calendar` 里给 dialog + calendar 加内联 QSS 覆盖（白底 + 深字 + 13px 字体），并强制 dialog 最小尺寸 360×400、calendar 最小尺寸 320×280，让每个单元格至少 40×36 保证数字完整显示。",
    },
    {
        "version": "v43.272",
        "date": "2026-10-27",
        "fixes": "**修复 FilterController.connect_filtersChanged 命名不一致 bug**（Phase 3 遗留隐患）：filter_controller.py:320 定义的是 snake_case `connect_filters_changed`，而 main_window.py:353 调用的是 camelCase `connect_filtersChanged`——Python 运行时才校验方法名，py_compile / pyflakes 均无法发现；此前被上游更早失败掩盖，一旦上游修复到该位置即触发 AttributeError。将方法名统一为 camelCase（与同类的 connect_filtersApplied / connect_filtersReset 保持一致），调用方 main_window.py 无需改动。",
    },
    {
        "version": "v43.271",
        "date": "2026-10-27",
        "features": "**筛选解释器（Phase 6）**：① 新增 FilterExplainerDialog，选中被排除行逐条解释为什么没显示（每条规则的 ✓/✗ + 实际值 vs 期望值）；② FilterController 新增 explain_rows / summarize_exclusions / _compute_rule_mask 三个方法；③ 筛选面板底部显示「已过滤 X 条 · 主要因: Y」实时摘要；④ 快捷键 Ctrl+Shift+E 直接打开解释器。",
    },
    {
        "version": "v43.270",
        "date": "2026-10-27",
        "features": "**Phase 5 收尾与集成**：① 新增 FilterPresetManagerDialog（管理对话框）；② 主窗口集成预设管理入口（Alt+M）；③ 添加快速切换快捷键 Ctrl+1~9；④ 显示预设使用次数、最后时间；⑤ 完整导出的 JSON 格式支持版本号和导出时间戳。",
    },
    {
        "version": "v43.269",
        "date": "2026-10-27",
        "features": "**Phase 5：筛选可视化与预设管理增强**：① FilterPreset 完善，新增预设使用 history 追踪、导入导出、快速切换功能；② 预设支持真 JSON 导出/ZIP 批导、单个预设文件导出；③ 新增 Clone、Duplicate、GetHistory 等高级管理方法；④ 预设存储使用 AppState 扩展（碾压本地 JSON）。",
    },
    {
        "version": "v43.268",
        "date": "2026-10-27",
        "fixes": "**Phase 4 动态级联筛选升级**（裴哥选「A 全做」）：① FilterPanel 新增级联规则定义与 `_apply_cascades()`，工厂/车间/物料类型间建立联动；② `set_data()`自动触发级联，车间下拉框先清空并重建，候选值基于当前工厂筛选；③ 级联后自动重新发射筛选信号，保证视图与筛选状态一致；④ 修复 `Store.set_cascade_filters()` 语法错误（`.py` 换行符异常），移除不影响功能的 `_to_date()` 无用方法；⑤ 升级版本号至 v43.268。",
        "features": "动态级联筛选：基于当前筛选条件动态计算并刷新相关下拉框选项，避免「死选项」。",
    },
    {
        "version": "v43.267",
        "date": "2026-10-26",
        "notes": "【补记】版本号为跳号：git 提交信息与改动记录均未找到对应内容，当时未实际发布，故补一条占位把序号补齐（沿用 v42.50 的「跳过」记法）；日期按相邻 v43.268（10-27）/v43.266（10-26）推定。",
    },
    {
        "version": "v43.266",
        "date": "2026-10-26",
        "fixes": "**修掉「全仓 emoji → SVG」漏网的最后一批（裴哥 10-26 截图指正：主表底部工具条的三个按钮显示成怪字形——锁显示成黑白黄油漆桶、全屏显示成四点方阵、隐藏列显示成「i」）**。根因有两层：① v43.264 的「全仓图标化」只盘点了主窗口/看板/侧栏/统计卡这几处显眼界面，**漏了主表底部合计条与各看板对话框的操作按钮**；② 更要命的是这些按钮的文本是**纯符号**（`QPushButton(\"🔒\")`），emoji 撑满 32px 按钮时 Microsoft YaHei 字体回退把它渲染成了毫不相干的字形——这不是「不够好看」，是「看不懂是什么按钮」。**改法**：① `utils/icons.py` 补 23 个新图标（maximize/minimize/eye/unlock/clock/timer/book/scroll/gear/exchange/sparkles/chevron-down/up/left/right/check-circle/close-circle/paperclip/folder-open/undo/menu/tag/flag，图标集 37 → 60 个）并新增 **`EMOJI_TO_ICON` 映射 + `split_emoji()` / `make_button()` / `make_tool_button()` / `add_icon_action()` 四个工厂**——工厂自动剥掉文本里的 emoji 前缀并挂对应 SVG 图标，调用方一行不改语义；② 用迁移脚本把 **67 处按钮/菜单项**（15 个文件）切到工厂：主窗口右键菜单 6 项、隔离区/负损/正损/半成品/偏差率预警看板的「标记为已读/未读/移入隔离区/导出 Excel/放大/修复一致性/扫描失效」等按钮、规则编辑器与自动已读规则对话框的增删按钮、归藏「AI 重新设计」、微信草稿配置 6 个按钮、菜单栏「⚙ 规则中心 / 🔔 替代料看板」；③ **状态栏/进度条/通知文字的 emoji 前缀去掉**（状态栏三件套「分析/已读/列头筛选」、计时器「⏱ 00:00」、进度「✅ 完成 / ❌ 错误 / 📦 缓存」、8 处 toast 通知、系统对话框标题）——这些是纯文本载体，装不了图标，去前缀后语义不变且不再有字体回退风险；④ **状态切换逻辑改图标而非改文字**：列宽锁按钮 `_toggle_column_lock` 原来 `setText(\"🔓\"/\"🔒\")` 会把 v43.264 刚加的图标洗回 emoji，改 `setIcon(get_icon(\"unlock\"/\"lock\"))`；工具栏「左侧栏/筛选/列头筛选」的显隐切换同理只改文字、保留图标；列头筛选提示改用 `col_filter_ui.set_col_filter_button_on` 统一口径。**保留不动**：折叠箭头的 ▼▶◀▲▾（几何符号，Windows 字体渲染正常）、步骤图标的 √（测试锁定）、版本日志正文的 ✦新功能/🔧修复/⚡优化 图例（内容语义标记）。**验证**：新增 emoji 扫描脚本（正则扫 QPushButton/QToolButton/QAction/QLabel/addAction 构造与 setText），全仓可见文本剩余 11 处均为上述保留项；离屏冒烟新增底部三按钮「图标有实际像素 + 文字无 emoji + 锁定态切图标 + 面板显隐切换后图标不被洗掉」共 10 项断言 ALL-PASS；pytest 307 passed / 1 skipped / 2 xfailed 零回归；pyflakes 与 HEAD 基线一致（仅 1 条因迁移而闲置的 QPushButton 导入，已清）。",
        "features": "「全仓 emoji → SVG 线性图标」在 v43.264 基础上补完最后一批：新增 4 个按钮/菜单工厂（make_button / make_tool_button / add_icon_action / split_emoji）与 EMOJI_TO_ICON 映射表（54 个图标），67 处按钮/菜单项 + 状态栏/通知文字全面去 emoji；图标集总量 37 → 60。",
    },
    {
        "version": "v43.265",
        "date": "2026-10-26",
        "fixes": "**修掉 v43.264 引入的两个显示回归（裴哥 10-26 截图指正：「看不清」「太窄了」）+ 一个更底层的图标空渲染 bug**。① **统计卡被压扁、数字被裁**：v43.264 把 7 张卡从单行 QHBoxLayout 改成 `QGridLayout` 4+3 **两行**，但卡片区位于 `top_panel`（限高 240px）内、垂直分割器初值只给 150px —— 两行卡片的布局最小高度（约 146px）+ 标题行超出了可用高度，Qt 按比例压扁子控件，22px 的卡片数字被压到十几像素、只剩半截（截图里每张卡只剩一条色带和半行数字）。修法：**改回单行 1×7 的 KPI 条**（7 张卡平铺等宽，只吃一行高度，实测统计卡区总高 96px）、数值/说明标签各加 `setMinimumHeight(28/16)` 兜底防再被压、卡片 `QSizePolicy.Expanding/Fixed`、顶部分割器初值 150→175 与 `top_panel` 限高 240→260 一并放宽。② **未读概览弹窗太窄**：宽度下限 360→**420**，行内边距 8/5→10/7、间距 6→10、计数标签定宽 84 右对齐（4 行数字上下对齐，不再随名称长度飘）、「查看」按钮 48→56px 且带最小高度 26（原先文字贴着边框）。顺带把该弹窗也完成图标化：标题 📋 → clipboard 图标、「🎉 全清零啦」→ check 图标、4 个分类图标 emoji → SVG（`main_window.py` 改传图标名，弹窗侧保留旧 emoji 兼容映射）。③ **根子上的图标空渲染 bug（v43.264 埋的）**：`utils/icons.py` 的 SVG 模板把 path 数据直接塞进 `<svg>` 里、**忘了包 `<path d=\"...\"/>` 元素**，结果 QSvgRenderer 渲染出的是**全透明图**——`QIcon` 本身非 null（所以「图标非空」断言全过），但屏幕上**一个图标都画不出来**（v43.264 截图里那些小方块就是空白图）。修法：模板补 `<path d=\"{paths}\"/>`；**验证手段同步升级**——离屏冒烟新增「像素级非空」断言（逐个图标渲染 24×24 统计 alpha>0 的像素数 ≥5，37/37 通过；此前只查 `QIcon.isNull()` 完全查不出这类空图）。**教训：GUI 图标类需求的验收必须看像素，不能只查对象非空。**",
        "features": "统计卡改单行 KPI 条（1×7 平铺）；未读概览弹窗加宽到 420px 并重排行内布局（计数列右对齐、按钮加大）；未读弹窗与主表状态列图标全部 SVG 化。",
    },
    {
        "version": "v43.264",
        "date": "2026-10-26",
        "features": "**GUI 结构现代化 Phase B（裴哥选「A 全做」）**：① **全仓 emoji 图标 → 内联 SVG 线性图标**——新建 `gui_pyside6/utils/icons.py`（37 个 24×24 stroke 线性图标，QSvgRenderer 渲染 + 2× 超采样，按 (名字,颜色,尺寸) 缓存），标题栏工厂标/主题日月、操作栏 8 平铺按钮 + 3 收纳菜单 12 项、侧栏 4 张卡片头 + 📌 按钮、统计卡标题、6 个看板对话框的列头筛选按钮全部换图标；按钮文本去掉 emoji 前缀（「📊 看板」→「看板」+ 图标），`test_toolbar_reorg.py` 同步对齐（菜单 3 项/平铺 8 键文本、看板 8/导出 2/维护 2 逐项断言），窗口最小宽度断言（≤1300）复测通过。② **标题栏去 Tkinter 化**：emoji 大图标改 SVG 工厂标（圆角方块承托，与主色呼应），主题按钮改「图标+文字」并保留 `set_theme_light/set_theme_dark` API 与 `theme_toggled` 信号，主副标题层级与版本号展示不变。③ **统计卡网格化 + 数字等宽**：7 张卡从单行 QHBoxLayout 改 QGridLayout（4+3 两行、等宽列、stretch 收尾），每卡顶部加 3px 品牌色 accent 条（此前 `_make_card` 的 color 参数**收了 7 个颜色却一个都没用上**，卡片完全无色觉编码），卡片数值与主表数值列统一等宽字体（Consolas，tabular figures，主表新增 `Qt.FontRole` 分支按数值类型判负，DisplayRole/TextAlignmentRole/ForegroundRole 行为零变化）。④ **表格密度收紧**：`#tableView::item` 垂直 padding 3px→2px（主表约 30 行一屏的观感收益）。⑤ **6 个看板对话框列头筛选条去重**：`alert/deviation_warning/neg_loss/pos_loss/quarantine/semi_dashboard` 各自重复的 7 行按钮构造 + 「🔽 列头筛选✓」状态文本逻辑（quarantine 有两个按钮共 4 处）收敛到新模块 `gui_pyside6/dialogs/col_filter_ui.py`（`make_col_filter_button` / `set_col_filter_button_on` / `make_col_filter_hint_label`），按钮改 funnel 图标 + 勾选态图标不变文字加「✓」的语义由样式承担。⑥ **顺手修 `dialogs/wechat_draft_config_dialog.py` 3 个既存 bug**（该对话框全仓无调用方、从未被触发过）：`:37` `QWidget` 未导入（F821，一开窗就 NameError）、`:221/:223` `clicked_connect` 拼写（AttributeError）、清 3 个未用 import。⑦ **主表第 0 列已读状态图标化 + 筛选键语义化**：✅/🔘 emoji → DecorationRole SVG 图标（已读=绿勾/未读=蓝环，DisplayRole 清空），`build_display_key_list` 第 0 列返回「已读/未读」语义键（弹层收集与 proxy 匹配同源一致）。验证：pytest 全量 307 passed / 1 skipped / 2 xfailed（零回归）+ pyflakes（零新增）+ 离屏冒烟 32 项全 PASS（图标全覆盖/网格 4 列/accent 7 条/隔离区对话框共用组件/模型 FontRole 与 DisplayRole 未回归/主题往返/QSS 解析告警 0 条/最小宽度 1194px ≤1300）+ 亮暗双主题截图。",
        "fixes": "同 entry features 内⑥：wechat_draft_config_dialog.py 的 QWidget F821 与 clicked_connect 拼写（死代码路径，修掉消除 pyflakes F821 与将来启用即崩的隐患）。**另修掉 v43.263 遗留的真 bug「统计卡样式从未生效」**：`stats_cards.py` 的数值/说明/标题标签用的是 `setProperty(\"class\", \"statsCardVal\")`（class 属性），而两套 QSS 里写的是 `#statsCardVal`（ID 选择器，只匹配 objectName）——**选择器与控件属性口径不一致，22px 加粗 Consolas 的卡片数字从来没渲染出来过**（离屏冒烟的字体检查抓到的：`widget.font()` 与 QSS 规则文本对不上）。修法为两套 QSS 三个选择器 ID→class（`#statsCardTitle/Val/Desc` → `.statsCardTitle/Val/Desc`），选择器集合仍逐条对齐。**主表第 0 列已读状态 emoji（✅/🔘）→ SVG 图标**（DecorationRole：已读=绿勾、未读=蓝环；DisplayRole 清空），列头筛选键同步改语义文本「已读/未读」——改在 `build_display_key_list` 最上游一处，弹层收集与 proxy 匹配两边天然一致（此前第 0 列返回 None 走逐行兜底，会退化成「(空)」单键）。",
    },
    {
        "version": "v43.263",
        "date": "2026-10-26",
        "fixes": "**修掉「没点分析就看看板 → 崩溃弹窗」的既有缺陷（ARC-003 拆分遗留）**：`controllers/dashboard_controller.py`（24 处）与 `controllers/semi_category_controller.py`（12 处）里所有 `QMessageBox.information/warning/critical/question(...)` 和 `QFileDialog.getOpenFileName/getSaveFileName(...)` 的第一个参数写的是 `self`——这些调用是从 `MainWindow` 原样搬进控制器的，搬完之后 `self` 变成了纯 Python 控制器对象（`DashboardController` 不继承 QWidget），PySide6 的参数类型检查当场拒绝 → 抛 `TypeError: QMessageBox.critical called with wrong argument types`。也就是说**「暂无数据，请先分析」「当前数据无偏差率列」「没有替代料预警记录」这类本该安抚用户的提示框，一个都弹不出来，反而触发全局异常钩子变成「程序发生未捕获的异常」大弹窗**（裴哥 10-26 实测：忘了点分析直接开替代料看板即中招；同一批代码路径还包括半成品分类的删除/重置/导入导出全部提示与文件选择框）。修法为父窗口统一改成 `self.mw`（控制器构造时持有的主窗口引用），提示文案、判定条件、异常处理结构零改动。另：`gui_pyside6/dashboard_manager.py` 是 ARC-003 拆分前的旧副本，应用侧已无任何引用（只有 `tests/unit/test_dashboard_manager.py` 还指着它），里面同样的 23 处 `self` 父窗口一并留着不动——它是死代码，删文件需裴哥点头。**配套新增回归网** `tests/unit/test_controller_dialog_parent.py`：L1 用 AST 扫 `controllers/` 目录，禁止再出现「静态对话框首参是裸 self」（防止以后继续从 MainWindow 搬代码时复发），L2 用真实 QWidget 假主窗口走一遍空数据分支，断言提示框确实弹出且父窗口是主窗口。实测：pytest 307 passed / 1 skipped / 2 xfailed（较改前 305 增加 2 条新用例）。**同轮 UI 自查修掉两个我自己引入的显示回归（裴哥 10-26 实测「复选框看不见了」）**：① 新增的通用段里 `QCheckBox, QRadioButton` 写了 `background: transparent` → Qt 的 QStyleSheetStyle 一旦接管这两个控件就**不再画原生小方框**，筛选面板「颜色标记」六行全部只剩文字（亮色主题实测复现）。② 同一批新增规则里的 `QComboBox::drop-down`、`QSpinBox::up-button/down-button`、`QDateEdit::drop-down`（以及历史遗留的 `#factoryCombo::drop-down`、`.comboStyle::drop-down`）同理把下拉箭头与数字框上下箭头抹成空白条，控件看起来完全不能点。修法：两套主题各删掉这 5 条子控件规则（让 Qt 继续画原生箭头，实测亮/暗均恢复），复选/单选改为**显式画 indicator 并把 normal/hover/checked/disabled 四态配齐**（勾选态用主色实心方块、单选为实心圆，暗色下对比度实测达标——原生方框在 `#1C1C1A` 深底上几乎看不见，这也是暗色主题没配 QPalette 的老毛病）；两套主题的选择器集合仍逐条对齐（202 vs 202，diff 为空），QSS 解析告警 0 条，`pytest` 复跑 307 passed / 1 skipped / 2 xfailed。**顺带修未读概览弹窗文字被裁（裴哥 10-26 截图：右下角「未读概览（本次分析）」四类未读的弹窗文字显示不完整）**：`widgets/unread_summary_popup.py` 从 `setFixedWidth(330)` 写死宽度改为按布局内容算宽（`setMinimumWidth(360)` + `_setup_ui()` 后 `adjustSize()` 取内容真实所需宽度，下限 360），标题与「图标+类别名+N 条未读+查看」整行的最小宽度都会自动参与计算，字号变大或类别名变长时不再挤压裁字。实测：离屏渲染 4 行弹窗亮/暗两张图无重叠、无裁字，pytest 307 passed / 1 skipped / 2 xfailed。",
        "features": "**GUI 全面现代化（两套主题重写 + 50 处内联样式清零）**（裴哥「检查代码，优化 ui，改成现代化ui面板」）。① `light_theme.qss` / `dark_theme.qss` 整套重写：统一 8/10/12px 圆角体系 + 1px 描边卡片 + 浅色调色底 hover（旧版 hover 是「整块实心主色」，观感生硬），亮色补齐了暗色早就有的标题栏/状态栏/表格斑马纹（此前亮色主题下 `#titleBar`、`QStatusBar`、`alternate-background-color` 三条规则根本不存在）；两套文件**选择器集合逐条对齐**（脚本 diff 结果：仅亮色缺 3 条、已补齐；`#statusBar/#statusAccentBar/#statusLabel` 三条 Tkinter 时代死选择器删除，代码零引用）。② **全仓 50 处内联 `setStyleSheet` 清零**（`gui_pyside6/**/*.py` 现在只剩 4 处合法的 `QApplication.instance().setStyleSheet()` 主题加载），控件侧只留 objectName / `setProperty(\"class\",...)` 钩子：工具栏 10 个幽灵按钮 `toolGhostBtn`、分析步骤图标 `stepIcon`（`[active=\"true\"]/[done=\"true\"]` 动态属性进 QSS，原来是 22 行内联）、侧栏输入框 `sideInput`、列头筛选浮层标题 `columnFilterTitle`、对话框琥珀提示 `amberHint`、次级说明文字 `mutedText`、规则预览框 `ruleSummaryLabel`、物料画像异常值 `profileWarnValue`、未读汇总弹窗 `unreadRow/unreadCount/unreadSummaryTitle/unreadAllClear`。这一步同时修掉三类真实错位：侧栏输入框内联写死暗色（亮色主题下深灰底白字）、工具栏按钮内联 `color:#666 + hover #eee`（暗色主题下 hover 是一块白斑）、分析按钮内联 `#7F77DD`（亮色主题的主色应是 `#6B63D5`，被暗色值覆盖）。③ **新增「通用控件基样式」段（两套主题各一份、选择器一一对应）**——这是本次观感提升最大的一块：`QDialog/QMessageBox/QFileDialog`、`QPushButton`（含 hover/pressed/checked/disabled/default 五态）、`QToolButton`、`QLineEdit/QTextEdit/QPlainTextEdit`、`QComboBox`（含下拉 `QAbstractItemView`）、`QSpinBox/QDoubleSpinBox/QDateEdit`、`QCheckBox/QRadioButton`、`QGroupBox`（+`::title`）、`QTableView/QTableWidget/QListWidget/QListView/QTreeView/QTreeWidget`（含 `::item` 内边距与斑马纹）、`QHeaderView::section`、`QTabWidget::pane/QTabBar::tab`、`QScrollArea`、`QProgressBar`、`QWidget#colFilterPopup`。此前这些控件在 20 多个对话框/看板里**完全没有主题规则**，全靠 Fusion 原生浅色外观 → 暗色模式下就是深色面板上一块块白斑（表格、按钮、输入框、分组框全白）。`QScrollArea` 只改背景不改边框（Qt 的类选择器匹配子类，写边框会把表格边框一起吞掉）；`colFilterPopup` 是 `Qt.Popup` 顶层控件，只描边不加圆角（无 `WA_TranslucentBackground` 时圆角会露毛角）。④ 验证：`pytest` 305 passed / 1 skipped / 2 xfailed（与改前基线完全一致，`test_toolbar_reorg.py` 锁定的 3 个 `actionMenuBtn` 收纳菜单与 8 平铺按钮结构未破）；新增离屏渲染脚本抓 4 张图（亮/暗 × 主窗口/控件全家福），`qInstallMessageHandler` 捕获 QSS 解析告警 **0 条**，两套主题选择器集合 diff 为空。纯 UI 层改动（`.architecture/constraints.md` 绿灯区），分析口径、数据、交互逻辑零改动。",
    },
    {
        "version": "v43.262",
        "date": "2026-10-26",
        "fixes": "**清掉 3 个既有测试失败（均为测试过期，非代码缺陷，裴哥 10-26 点头「清掉」）**：① `test_mainwindow_only_shells_remaining`——`main_window.py` 的 `_on_cell_double_clicked` 薄壳里残留 v43.236 调试脚手架（statusBar 消息 + try/except traceback/raise，去 docstring 后 3 条语句），而 `InteractionController._on_cell_double_clicked` 本身已有完整 log+traceback+QMessageBox 错误处理，调试代码纯属冗余 → 收敛为标准一行薄壳 `return self.interaction_controller._on_cell_double_clicked(index)`。②③ `test_toolbar_reorg.py::test_toolbar_grouped_layout` / `test_menu_contents`——两个测试锁定的是 2026-09-30 旧工具栏结构（按钮带 ▾ 后缀、objectName=actionMenuBtn、看板菜单 12 项、平铺按钮叫「📊 分析/☰ 隐藏左侧栏/📋 未读概览」），但裴哥本人此后亲手演化了两轮：v43.218 LayoutComposer 重建操作栏（视图开关改 QToolButton、文本改「分析/☰ 左侧栏/🔍 筛选/📢 未读」）、v43.228 亲手提交「恢复看板与导出的下拉菜单选项」（看板 9 项、无 ▾）、ARC-003 加「🔒 自动隔离」平铺按钮、后续把物料画像挪进维护菜单 → 测试从 v43.228 起就一直在假红。修法为**测试对齐现行设计**（代码是裴哥的有意变更，不回退）：给 `layout_composer.py` 三个下拉按钮补 `setObjectName(\"actionMenuBtn\")` 提高可测性（零 UI 变化），两个测试改为锁定现行结构——收纳菜单 3 个（📊 看板/📤 导出/🔧 维护，菜单ButtonPopup 模式自带箭头无需 ▾）、看板菜单 8 项（替代料看板/偏差率预警/负损看板/正损看板/隔离区/数据稳定性/替代料长链/半成品看板）、导出 2 项、维护 2 项（自动隔离规则/物料画像）、平铺 8 键（分析/☰ 左侧栏/🔍 筛选/🔽 列头筛选/📊 概览/⚡ 进度/📢 未读/🔒 自动隔离），并逐项断言关键菜单项防数字对内容错；docstring 补记演化史。实测：3 个失败全清，pytest 305 passed / 1 skipped / 2 xfailed（此前 302+3 失败）。",
    },
    {
        "version": "v43.261",
        "date": "2026-10-24",
        "features": "**归藏 AI 报告改「混合外壳」模式（fragment mode）**——裴哥反馈「怎么感觉没有原来的效果」后的方向选择（A 方案）：实测纯 AI 单文件版 `animate()=0 / motion.min.js=0 / canvas=0`，而模板版有 90 处 `animate` + motion.min.js + WebGL 网格背景 + 导航点 + 预置 CSS 动效体系——**「原来的效果」全部来自模板外壳**，纯 AI 路径产出的是静态单文件（杂志风有 92 个 data-anim 钩子但无驱动脚本，空转；瑞士风连钩子都没有）。方案：**模板外壳全保留**（WebGL/Motion One/导航/键盘翻页/B 静态模式/ESC 总览一样不少），**AI 只重新设计每期 `<section>` 幻灯片内容**，类名必须取自模板 CSS 词表（瑞士 243 个 / 杂志 116 个，模板未定义的类名不会有任何效果），注入 `%%GZ_SLIDES%%` 占位符。`core/guizang_ai.py` 新增 fragment 模式全套：`load_template_shell(style)` / `template_class_vocab(style)`（从模板 `<style>` 块提取类名表）/ `template_recipes(style)`（瑞士 21 种 data-animate recipe / 杂志 pipeline|directional|quote|hero|cascade）/ `extract_fragment(raw)`（剥围栏、取首个 `<section` 到末个 `</section>`）/ `looks_complete_fragment(frag)`（fragment 级硬门：`<section` 开头 `</section>` 结尾、≥8 个 section、**禁止出现 html/head/body/doctype/style/script 标签**（外壳由模板提供，AI 不许重造）、可见文本 ≥3000、中文门 ≥600 且占比 ≥50%）/ `inject_fragment(style, frag, title)` / `build_fragment_prompts(data, style, direction)`；`generate_ai_html()` 新增 `style` 参数——传入 magazine/swiss 走 fragment 路径，不传保持原全页行为（向后兼容）。Fragment prompt 写明两种风格的 section 结构规范（瑞士=`class=\"slide light|dark|accent|grey\" data-animate=\"recipe\"` + 内层 `data-anim=\"kicker|title|kpi|stats|note|table|bars|left|right|bottom|lead|line|up\"`；杂志=`class=\"slide light|dark|hero\" data-theme=\"light|dark\"` + 可选 `data-animate=\"pipeline|directional|quote\"`，封面/收尾按模板既有约定），**颜色一律用模板 CSS 变量**（var(--accent)/var(--ink)/var(--paper)/var(--grey-1)…，禁止写死 hex、禁止 @font-face、禁止 <style> 块——配色字体由外壳统一提供），数字纪律/中文纪律/内容覆盖 10 条硬规则与全页版完全一致，数字护栏同一套白名单照跑。GUI「AI 重新设计」按钮透传 style 走混合外壳，预览仍落 `resources/guizang/{style}/_preview.html`（与 assets/ 同目录，`./assets/motion.min.js` 相对路径可用）；CLI 加 `--style=`，输出时自动把 assets/ 复制到输出同目录（保证双击打开也有完整动效，不再静默丢动画）。**首轮端到端实测（2026-10-03~10-23 真实分析结果，双风格串行共 16 分钟）**：杂志风 2 轮过（第 1 轮护栏抓下 4 个越界），57,301 字符 / 14 页 / 0 违规 / 中文 96% / animate×10 + motion×2 + canvas×2 + data-anim×67 全在；瑞士风补跑 1 轮过（第 1 轮护栏抓下 AI 把 −238.76 负号丢成 238.76——正是护栏存在的意义），118,176 字符 / 15 页 / 0 违规 / 中文 97% / animate×90 + motion×1 + canvas×3 + data-anim×129 全在；两版替代料关键数字（125 条 / −238.76 / −7.06 / +0.48）均原文在位（v43.259 修的坑回归通过）。残留两处无害偏差已如实记录：① AI 写出 3~5 个词表外类名（杂志 pipeline-step/pipeline-arrow、瑞士 col-val/span-13/light——无 CSS 定义即无样式，不破坏任何机制，动效全靠 data-anim 属性选择器驱动）；② 杂志「口径说明」页 AI 用了 class 版 pipeline 标记（容器 class=pipeline + 子层 class=pipeline-step），没接上模板 pipeAdvance 要求的 section 级 data-animate=pipeline + 子层 data-anim=step 接线 → 该页退化为普通级联淡入（步骤一次全部呈现，内容与数字不受影响）。另：`inject_fragment()` 对瑞士做 pipeline→progression 确定性清洗作**纯防御**（prompt 已禁；精确复验——按 #deck~#nav 截取——确认 AI 实际两版都没写过 pipeline，此前一度误判是我自己的合规检查切片没截断、把外壳 JS 兜底代码里的字样算成了 fragment 内容，已纠正），杂志的 pipeline 有完整实装不清洗。单测扩到 ⑰~㉒（词表/配方/extract/结构门三反证/注入位置/mock 路由端到端/护栏不过仍注入外壳/style=None 向后兼容）全绿；pytest 302 passed（3 个既有失败与本次无关，已用 git worktree 纯净 HEAD 复现过）。",
    },
    {
        "version": "v43.260",
        "date": "2026-10-24",
        "features": "**归藏（guizang）双风格入库 AI 设计方向池**（裴哥点名「用归藏做，都 AI、不套用模板」）：从 guizang-ppt-skill 的 references/themes.md + layouts.md（电子杂志×电子墨水）与 themes-swiss.md + layouts-swiss.md（瑞士国际主义）提炼出两套完整视觉规范，写成 `core/guizang_ai.py` 的 `GZ_MAGAZINE` / `GZ_SWISS` 两个设计方向并加入 `DESIGN_DIRECTIONS` 池。AI 按归藏美学**自由设计版式**，不复制 skill 的 template.html；数字仍全部来自 `build_report_data()` 数据字典并过数字护栏（零外链/万元/负号 −/正=多耗负=节约全部硬约束不变）。规范要点：杂志风=5 套预设主题色（墨水经典/靛蓝瓷/森林墨/牛皮纸/沙丘，一份 deck 一套不混搭）+ 衬线大标题 + kicker/meta-row/stat-card/callout/pipeline 编辑元素 + 不对称网格 + 级联淡入；瑞士风=单一锚点色（克莱因蓝/柠檬黄/柠檬绿/安全橙四选一不混搭）+ 200 字重细标题(-0.04em/0.9 行高) + 16 列网格 + 画布卡 5.6vh 5vw 4.4vh 不二次加水平 padding + 直角纯色禁渐变禁圆角禁阴影 + 中文标题按长度降字号分档。CLI 支持方向名快捷映射（`magazine`/`swiss`/`gz-magazine`/`gz-swiss`/`归藏杂志`/`归藏瑞士`）。首轮实测：杂志风一把过（AI 自选靛蓝瓷主题，40,617 字符）；瑞士风首轮破了「单一锚点色」铁律（除克莱因蓝外另定义 --accent-light 柠檬黄、页面上 5 个黄盒）→ 规范补【锚点色唯一性】硬条款（只许一个强调色变量，浅色强调块用同色系 tint 不许换色相）。**第二轮实测再抓「全文英文」废版**（裴哥原话「瑞士风全是英文，看不懂」）：瑞士风的西式设计语言（Inter/Helvetica/Mono + t-cat 标签）把 AI 带成英文仪表盘——中文仅 363 字、占比 18%（Net Deviation / Top Negative Records / Factory Detail 满天飞），而杂志风同批次中文占 91%、通用版 88%，数字还全对。修法三路：① SYSTEM_PROMPT 第 8 条从「中文」升级为显式中文纪律（所有可见文字必须简体中文，禁止英文标题/标签/图例，等宽字体只渲染数字，唯一例外 ZPP011/SAP/ERP/物料编码，并点明「西式版式不影响语言」）；② 两个归藏规范各加【语言】条款；③ **确定性中文门**进 `looks_complete`：汉字 < 600 或汉字占比 < 50% 直接判废，结构失败时给专属修正提示（多成因诊断：script 注入/英文/截断分别给不同 hint）。护栏单测扩到 18 项（⑯ 中文门 + 反证）。语言修复实测生效：重跑后首轮产物汉字 1,144、占比 96%（修前 363/18%），只剩 1 个自算百分比（66.8%）被护栏抓住。因连续 4 跑 3 跑在 420s 被 agnes 读超时打断（修正机会白丢一轮），读超时提至 540s。⚠️ 两个重任务并行会把 agnes 端挤爆（420s 读超时），归藏双风格必须串行生成。",
    },
    {
        "version": "v43.259",
        "date": "2026-10-24",
        "fixes": "**修复归藏报告「替代料」每期都误报为 0 的真缺陷**（`core/guizang_report.py`）：旧逻辑以「偏差原因分析」页存在备注原因==「替代料」的行为前提（`if len(sub)`），但该页自 v43.254 起就把替代料行摘去「替代料明细」单列，备注原因里永远不会有这个类别 → `len(sub)` 恒为 0 → **已经读到的「替代料明细」行数被整体丢弃**，字典每期输出 `substitute={rows:0, over:0, less:0}`，模板版与 AI 版两个入口都跟着写「多耗 0 万 / 少耗 0 万 / 共 0 条 / 本期无替代料使用记录」。改为唯一权威来源取「替代料明细」页（A↔B 配对级，125 行）：rows=明细条数、over/less=净偏差数量正负分向（带符号，正=多耗/负=节约，与全报告口径一致——否则 AI 按惯例给幅值加负号会被护栏误判，实测踩到）、**新增 net=净偏差金额合计（元→万元）**；旧备注原因路径仅在该页缺失时兜底（向后兼容旧工作簿）。实测 10-03~10-23：125 条、多耗 +0.48 / 少耗 −238.76（数量口径，吨/件/个/KG 混计）、净 −7.06 万（修正前 0/0/0）。两个模板的口径提示行同步改为带符号并补净额；AI prompt 必覆盖清单加入「替代料」并要求引用 substitute 真实数字。**同轮加固数字护栏（第 5 次端到端实测 12 个越界逐个数甄别后）**：① 新增没年份月日剥离（`10-31 前补齐` 被切出 `-31`——只剥 `-` 与 `/` 两种日期写法，**绝不剥点号**，否则 `−26.39` 这种真违规会被吞掉，已加反证用例）；② prompt 数字纪律新增第 5 条，点名四类「行文里算数」全违规：多行相加（三条记录合计 −268.84）、求平均（单行 2.38 万）、单位换算（23,800 元→2.38 万）、建议里编目标数（收敛至 −300 万）——第 5 次失败 12 个越界里 9 个是这类。③ **堵「内容藏进 <script>」的真空通过洞（最严重，第 6 次实测）**：AI 把整份报告连同数据字典塞进单个 `<script>` 用 JS 注入 DOM——总字符 35,438 但可见文本仅 82，而护栏只扫可见文本 → 不查就等于全放行（本次侥幸零污染：script 内字典与真字典逐字节一致，但 JS 模板字串里算的数护栏永远看不见）。三层防御：`looks_complete` 新增可见文本下限 3,000 字符（实测正常生成 15,000~17,000）；prompt 输出格式新增第 15 条硬规则（内容必须直接写在 HTML 标签里，`<script>` 只许写交互逻辑且不许出现业务数字）；结构失败时给专属修正提示（区分「截断/围栏」与「藏进 script」两种成因）。",
    },
    {
        "version": "v43.258",
        "date": "2026-10-24",
        "fixes": "① **修复 AI 偏差审核静默跑 Mock 的真缺陷**：`core/ai_client.py::_resolve_agnes_config()` 一直在 models.json 里找 `agnes-2.5-flash`，而 models.json 里的条目早已换成 `agnes-3.0-flash` → 找不到 → api_key 解析为空 → `_get_api_key()` 返回空串 → 真实调用必然 401 → 被 except 捕获后**静默降级 Mock**。也就是说「接入 Agnes AI 智能审核」这个功能实际上一直在跑本地规则，没有任何提示。改为优先级 `agnes-3.0-flash > 任意 agnes-* > 模块常量`，以后再换型号也不会再次静默丢 key；模块常量 AGNES_MODEL 同步更新为 agnes-3.0-flash。实测：key 正常解析（51 字符），一次真实审核调用 2.1 秒返回，`get_stats()` 显示 `real_calls:1 / mock_fallbacks:0`。② 新增 `AIClient.generate_text()`：通用文本生成入口（不强制 JSON、max_tokens/timeout 按长输出给、**没有 key 时直接抛异常而不走 Mock**——Mock 对「生成设计」毫无意义，静默降级只会让用户以为拿到的是 AI 设计）；服务端 5xx 瞬时错误（实测 agnes 偶发 520）退避 15 秒重试一次，不再让一次端到端白丢 4 分钟。③ **修复数字护栏误报「U+2212」**：AI 在口径说明里写「负号用 U+2212 表示」，数字正则会从 `U+2212` 里切出 `2212`（前一个字符是 `+` 不是字母，`(?<![A-Za-z])` 拦不住）→ 误判越界。与完整日期同理，把 `U+XXXX` 码位说明整段剥掉再抽数字。同时重试提示带上违规数字的上下文片段（光给数字，AI 在 3000 行 HTML 里找不到在哪）。",
        "features": "**归藏报告支持「AI 每期重新设计」**（`core/guizang_ai.py` 新模块，GUI 对话框加「AI 重新设计」按钮）：由 Agnes AI 现场设计版式并写出完整单文件 HTML，取代固定 template.html 外壳；设计方向每期从 8 套视觉方向池里随机挑（瑞士国际主义/暗色数据大屏/报纸风/包豪斯/日式简约/终端极客/年报图表/杂志专题），数字仍全部来自 `build_report_data()` 的数据字典。**配套硬门「数字护栏」**：白名单 = 数据字典 JSON 里出现过的每个数字 + 页码年份常量；校验只扫 HTML 可见文本（去 script/style、连标签属性一起剥掉，CSS 里的 1.2fr/11.6vw 不会误判）；HTML 里任何字典里不存在的数字都记为违规并附上下文 —— **AI 抄错数（−593.3→−529.3）、自己算数（字典里没有的 33.1%）、符号写反（−593.3→+593.3）三类都能当场抓住**（千分位写法等价、.0 尾零归一化后放行）。有违规即不通过：可把越界数字回喂 AI 自动改（最多 2 次尝试），也可回退到原 Python 渲染版，绝不让错数字进报告。prompt 内硬性约束零外链（公司网络 DNS 劫持，Google Fonts/unpkg/jsdelivr 全打不开）、金额万元、负号用 −（U+2212）、正=多耗/负=节约、必须写清明细逐行加总口径。",
    },
    {
        "version": "v43.257",
        "date": "2026-10-24",
        "fixes": "**收口 GUI-001 / GUI-001b「os.startfile 跨平台」**：审计提出 os.startfile 只有 Windows 能用。实际代码里三处早就写了平台分发（d676c1b 起：Windows=os.startfile / macOS=open / Linux=xdg-open），但留下四个真问题：① 同一段分发在 **5 处重复**（export_controller.open_file、ppt_controller._open_file、main_window._open_file、main_window 打开源码备份目录内联一份、main_window 变动提醒导出内联一份）；② 只有 main_window 那份有 try/except，另四处打开失败会**把异常直接抛给调用方**——于是「导出成功了但系统打不开」会演变成一个写着「导出失败」的误导性弹窗（GUI-001b 的实质）；③ macOS/Linux 用 subprocess.run 不带 check，打不开时静默无感；④ 没有 xdg-open 的精简 Linux 环境没有任何回退。修法：新建**唯一实现** `gui_pyside6/utils/file_launcher.py::open_path(path, log_cb=None) -> bool` —— 平台分发保持与原 Windows 路径完全一致（os.startfile 仍是首选，零行为变化），补上：异常永不外抛（失败只打 traceback + 记日志 + 返回 False，由调用方决定提示文案）、日志回调三层兜底（(msg,level) → (msg) → 静默，防 TypeError 顶掉原始异常）、无 xdg-open 时回退 Qt QDesktopServices；5 处全部收敛为一行委托，main_window 里随之清掉不再使用的 sys/subprocess import。",
        "features": "「用系统默认程序打开文件/文件夹」从此只有一个入口：任何地方要打开文件都调 file_launcher.open_path()，不要再各自写平台判断；打开失败不再被误报成「导出失败」。",
    },
    {
        "version": "v43.256",
        "date": "2026-10-24",
        "fixes": "**修复归藏报告读取「趋势分析（自然日分组）」直接崩溃（v43.243 版式变更引发的回归，两个风格入口全中）**：sheet10_trend.py 在 v43.243 把该 sheet 版式改为「row1=期间说明行（跨列合并）、row2=表头、row3=空行、row4+=数据」，旧版式是「row1=表头、row2=说明行」。而 core/guizang_report.py:338 一直用 pandas 默认 header=0 读这张表，于是把 row1 的说明行当成了表头 → `trend[\"趋势\"]` 抛 KeyError → build_report_data 整个失败。**影响面：v43.243（10-23 13:59）之后生成的任何分析结果，点「归藏-Magazine / 归藏-Swiss」两个菜单入口都会弹「生成失败」**（10-21 那份预览之所以正常，是因为它用的是 v43.243 之前的旧分析结果文件）。该回归此前未被发现，是因为 v43.243 之后没有人从新分析结果走过一遍归藏流程。修法：新增 `_read_trend_sheet()` —— 先以 header=None 无表头读入，在前 10 行内定位含「趋势」单元格的那一行作表头（新旧两种版式均能正确识别），再丢掉全空行（新版式的 row3）；表头行按原文去空格后作为列名。不改变任何趋势数值与五分类统计逻辑。",
        "features": "归藏报告对 v43.243+ 新版式分析结果的兼容性恢复：两种表头版式自动识别，后续 sheet10 再调整行序也不会再打断归藏链路。",
    },
    {
        "version": "v43.255",
        "date": "2026-10-24",
        "fixes": "修复 CORE-10「审计日志 N+1 连接」（core/audit_logger.py，零业务影响）：`AuditLogger._worker()` 原在循环体内 `with sqlite3.connect(...)`，**每写一条日志就新建一个连接**（开文件 + 读 WAL + 关文件），实测写 50 条 = 50 次 connect；日志是高频路径（每次改备注/改状态都写一条），该开销纯属浪费。连带发现第二个隐患：**`with sqlite3.connect(...)` 并不关闭连接**（with 块只管事务提交/回滚，连接对象要等 GC 才真正 close），原实现在高频写日志时持续泄漏连接对象。修法：① `_worker()` 改为**整个 worker 生命周期只开一个连接**、逐条复用，退出时在 `finally` 里显式 close；② 单条写失败时**丢弃损坏连接并重建**（自愈），不中断 worker，降级 fallback 文件的行为不变；③ `_init_db`/`_cleanup_old_logs`/`export_csv_async` 统一走新的 `_connect()` + 显式 `try/finally: close()`，并统一设 `PRAGMA busy_timeout`（写线程与导出线程并发时不立刻报「库被锁」）；④ `export_csv_async` **补上异常回调** —— 原实现在导出失败时静默 return、**永远不回调**，调用方会一直等结果（第二个真缺陷）。实测：写 100 条日志 connect 仅 1 次（修前 100 次）、再写 300 条 0 次、5 线程并发 200 条零丢失、shutdown 后全程仅 4 次 connect（无句柄泄漏）、数据逐字段正确；tests/unit/test_audit_logger.py 6 passed。另清掉该文件既有的未使用 import（time）告警。",
        "features": "审计日志写入的建连开销由 O(条数) 降为 O(1) 次（实测 50 条日志 50 次 connect → 1 次），高频改备注/改状态场景不再反复开关 SQLite 文件；日志导出失败会正确回调错误，不再让调用方无限等待。",
    },
    {
        "version": "v43.254",
        "date": "2026-10-24",
        "fixes": "① **修正「完整偏差明细」金额口径（真缺陷，零红线）**：sheet5_full 原用「实际单价反算」= 金额-实际(含税) ÷ 数量-实际，对**未投料行**（数量-实际=0）除零 → fillna(0) → 金额被整列清零。于是「整单完全没投料」的订单在明细里看不到任何金额损失（实测 35 单 / -332.40 万，占全期总偏差 56.1% 全被抹掉），这也是「完整偏差明细金额合计 8.68万 vs 汇总统计 -592.91万」差 601.59 万的根源。现改为**行金额直接相减**（金额-实际(含税) − 金额-定额(含税)），与 analyzer.py:512 的 df['偏差金额(含税)'] 同口径：明细金额合计 8.68万 → **-592.91万，与汇总统计完全闭合**；**汇总统计与驾驶舱头条数字零变化**。② **「完全未投料订单」独立表改为合并**（按需求）：撤销该独立 sheet，信息并入两处 —— 「完整偏差明细」新增**「未投料订单」列**（是/否，82 行命中 / -332.40 万，主表可直接筛），「订单级汇总」带**「投料状态」**列（完全未投料/部分未投料/正常）。③ 新增 5 张偏差分析扩展表（见 features）。④ 「系统问题与真实超耗」的占比分母由**净额**改为**行级绝对值之和**：净额是多耗与少耗抵消后的残差（本期仅几百万），单类占比会算出 392% / -394% 这种没法读的数；改后四类占比恒在 0~100% 且**加和精确 = 1**（按行级绝对值分摊，类内正负相抵不再漏算）。",
        "features": "导出报告新增 5 张偏差分析扩展表（post_process 表现层生成，零红线、不改任何业务数值，均自动获得数字格式/冻结/自动筛选并被「📋 分析说明」事实卡收录）：**①订单级汇总**（1398 单，补上报表缺失的「一单怎么看」视角，含投料状态/缺料数量/无备注条数）、**②车间维度**（14 个「工厂·车间」组合，跨厂同名的「综合组」已标出，车间类型自动分车间/产线/班组）、**③备注归类映射**（164 种原始写法 → 标准原因对照 + 条数占比，用于统一填报口径、从源头降空备注率）、**④系统问题与真实超耗**（把「系统无定额 1115 行 / 完全未投料 158 行」这两类**系统问题**与「真实超耗 65 行」分开，明确该谁负责）、**⑤物料画像**（1081 个组件物料的涉及订单数/偏差金额/最大偏差率/备注覆盖率/含替代料，定位最烧钱与最没人写备注的料）。另：「完整偏差明细」新增「未投料订单」标记列。",
    },
    {
        "version": "v43.253",
        "date": "2026-10-24",
        "fixes": "新增「完全未投料订单」表（导出工作簿第 13 张，post_process 表现层实现，**零红线**、不改任何业务数值）：列出「所有组件实际用量均为 0」的流程订单，即整单没投任何料。实测（2026-10-01~10-23，9268 行）：**35 单** / 82 行明细 / 缺料数量合计 **-5,207,591**（定额 5,207,591 全部未投）。这批单此前在报表里**完全隐形**，原因链已查清：① 未投料 → 偏差率恒为 -100% → 被「无备注预警」的「≠100%」规则排除；② 这 35 单的**原始备注原因是空的**（本该要求补备注）；③ 「完整偏差明细」的金额用「实际单价反算法」（sheet5_full.py：金额-实际(含税) ÷ 数量-实际），未投料行数量-实际=0 → 单价反算失败 → 金额被整列清零 → 连金额都看不到。这也解释了「完整偏差明细金额合计 8.68万 vs 汇总统计 -592.91万」差 601.59 万的根源。判定口径：某订单在「完整偏差明细」里所有行实际用量都是 0；误判/漏判实测均为 0（这 35 单既不含「实际>0 且材料偏差=0」的正常行，也不含被剔除的替代料行）。⚠️ 本表**不含偏差金额列**：工作簿内取不到订单粒度真实金额（见上面第③点），故只给「偏差数量合计/定额数量合计」等数量口径，并在此注明金额的取数限制与补法；本表也不含产量列（产量只在 SAP 源表），「是否报产」需回源表核对。",
        "features": "导出报告新增「完全未投料订单」表：可定位整单零投料的流程订单（含订单号/日期/工厂·车间/订单类型/产品物料/组件行数/定额与缺料数量/是否有备注），用于追查虚报产量。配套在桌面输出《完全未投料订单清单_20261023.csv》（含产量与偏差金额，来自 SAP 源表口径）。",
    },
    {
        "version": "v43.252",
        "date": "2026-10-24",
        "fixes": "补齐导出工作簿里最后两处数字格式缺失（纯表现层，不改任何数值）。① **「偏差原因分析」的多耗/少耗/占车间偏差比% 三列全是 General（显示裸值）**：多耗/少耗是数量口径（正/负偏差数量合计），按数量格式（整数给 #,##0、带小数给 #,##0.###，沿用 _count_fmt 的逐格判定，避免出现「294.」那种小数点尾巴）；「占车间偏差比%」是**百分点数值**（实测 0~97.84，14.57 表示 14.57%），新增「百分点数值列」这一独立类别，格式 `0.00\"%\"`（字面百分号）。⚠️ 这里有个必须避开的 100 倍坑：百分点列若套 0.00% 会显示成 1457.00%；而比率小数列若套 0.00\"%\" 会把 0.143 显示成 0.14%。**两者绝不能用「值是否 >1」来区分** —— 实测比率小数的值域是 (−∞,+∞)（真实超耗 240% 就是 2.4060、673% 就是 6.736），按值域判会把 240.60% 误判成百分点而显示成 2.41%。故判据只用**列名语义**：以 '%' 结尾 → 百分点数值列（当前工作簿仅「占车间偏差比%」一列）；并加安全阀（整列值都 ≤1 时说明它其实是比率小数形态，退回 0.00%）。该类别必须**先于**数量/比率判定，否则该列因列名不含「数量/率/占比」会被整列漏掉。② **「替代料明细」的偏差A/偏差B 两列是 General**：二者是 A/B 两料各自的偏差数量，按数量格式处理。③ 事实卡口径列的数字格式判据（_fact_numfmt）与数据表统一，避免同一列在「事实卡」与「数据表」显示成不同值。",
        "features": "导出工作簿的数字格式全面补齐：偏差原因分析（多耗/少耗/占车间偏差比%）、替代料明细（偏差A/偏差B）不再显示裸值；百分点数值列与比率小数列分开套格式，杜绝 100 倍显示误差。",
    },
    {
        "version": "v43.251",
        "date": "2026-10-24",
        "fixes": "修复「列头筛选」的搜索框**打不进汉字**（中文输入法唤不起来）。根因：列头筛选浮层用 `QWidget(..., Qt.Popup)` 构造，而 **Qt.Popup 默认 `WA_InputMethodEnabled=False`**，浮层自身不参与输入法；显示时焦点按 Qt.Popup 规则落在浮层（QWidget 默认 NoFocus 策略）而非里面的 QLineEdit → 子控件永远拿不到 IME 焦点 → 中文输入法候选窗弹不出来。offscreen 实测五方案对比坐实：现状 focusWidget=None；只加 `WA_InputMethodEnabled` 仍是 None（不够）；只 `edit.setFocus()` 有效；**加 IME 属性后 popup 在 show() 时会自动把焦点交给第一个可聚焦子控件**，再补一次 `QTimer.singleShot(0, search.setFocus)` 兜底最稳。同时实测 `QInputMethodEvent` 提交「透明胶带」能正常进 QLineEdit、匹配逻辑 `t in key.lower()` 对中文完全正常 → 问题纯在焦点/输入法激活，与文本处理无关。改动覆盖**全部 4 个列头筛选浮层**（`controllers/column_controller.py` 主表 2 处 + `utils/column_filter.py` 各看板 2 处）：4 处统一加 `WA_InputMethodEnabled`，其中**带搜索框的 2 处**（主表 + 各看板共用控制器）再加显式焦点。",
        "features": "列头筛选搜索框支持中文输入法直接打字筛选（主表 + 隔离区/预警/负损/正损/半成品等各看板同步生效）。",
    },
    {
        "version": "v43.250",
        "date": "2026-10-24",
        "fixes": "GUI 侧「偏差率预警」口径统一排除 |偏差率| 恰为 100% 的 SAP 除零钳位假值（定额=0 恒 +100.0%、实际=0 恒 -100.0%），与工作簿「无备注预警」sheet（!=100%）及业务规则「≥10% 且 ≠100% 需要备注原因」对齐。改动分两类：**① 三处同源实现**（`data_frame_model.py` 的 `classify_row_color_keys` 标量判定、`DataFrameModel.setDataFrame` 的 `_alert_rows` 向量化判定、`AuditProxyModel._build_plan` 的颜色筛选 plan）——后两处是标量版的**向量孪生**，源码注释明写「复现 classify_row_color_keys 的向量化判定」，只改标量版会让主表行着色/颜色筛选与看板判定分裂，故一并同步；**② 四处绕过 classify_row_color_keys 另算阈值的旁路**（`dashboard_manager.py` 与 `controllers/dashboard_controller.py` 的偏差率预警看板预筛、`main_window.py` 的「偏差率预警未读」统计、`widgets/stats_cards.py` 的统计卡条数）——这四处若不改，用户在界面看到的条数与看板内容仍会把 100% 钳位行算进去，口径裂缝不闭合。排除式统一写作 `abs(rv-100.0) >= 1e-6`（浮点容差）：只显式排除 +100.0%，-100.0% 由既有的 `not no_input`（实际≈0 且 定额>0）排除，两者合起来等价于「排除 |偏差率|=100%」。同步更新 `tests/unit/test_filter_plan_consistency.py` 的镜像参考实现 `ref_accepts`（该测试的作用就是逐行比对 plan 与镜像，镜像不同步必然分叉）；`tests/unit/test_filter_engine.py` 无需改动（其用例不依赖 100% 判为 alert，且走的是 `filter_engine.py` 独立的 stat 判定分支）。",
        "features": "主表橙色高亮、颜色筛选、偏差率预警看板、统计卡条数、变动提醒未读数、工作簿「无备注预警」六处口径首次完全一致：SAP 除零钳位出的 ±100.0% 不再被当成真实超耗预警。",
    },
    {
        "version": "v43.249",
        "date": "2026-10-24",
        "fixes": "收口「|偏差率|≥10% 且 ≠100% 需要备注原因」这条业务规则的 4 处落地不一致（红线零改动，analyzer.py 未碰）：① **「预警等级」列算了却从未落到 Excel** —— sheet3_no_note.build_sheet3 早已把等级算进 DataFrame，但 analyzer 写表时那张写死的列清单里没有它，v43.243 的严重度分级功能一直没上线；现改在 post_process（表现层）里补列，且**不用表内「偏差率」列判定**（它只保留 1 位小数，49.96→'50.0%' 会把 50 这条线判错一档），改用表内数量列重算 |偏差率|=|偏差数量|/定额×100（原始 float 无精度损失）；分档规则抽成 sheet3_no_note.severity_level 单一来源。② **「🔴 完全未投料」是永不出现的死标签** —— 其判定条件（定额>0 且 实际=0）必然使偏差率恒为 -100%，被 !=100 规则挡在表外，实测 158 行满足条件但实际进表 0 行，故删除该档（分档只剩 🟠 严重偏差 / 🟡 超阈值）。③ **10% 边界双定义** —— sheet3 用 >=、sheet4 用闭区间，恰好 10.0% 的行会同时进两张表（且归属取决于浮点表示，-9.999999999999998 与 10.000000000000002 会落到不同表）；现 sheet4 改开区间，两边精确互补、不重不漏，且「≥10% 归无备注预警」与业务规则一致。④ **分析说明文案与实现不符** —— 「无备注预警」旧文案写「超过 ±10%」（实为 ≥ 含边界）、「按偏差金额降序」（实为预警等级→金额绝对值降序），「中间地带明细」写「在 ±10% 区间内」（闭区间，与上一条边界重叠）；现按实际实现改写并**回写**到说明区原行，使说明区与事实卡口径列两处一致（阈值从「动态阈值数值」行读取，不写死）。⑤ **autofilter 范围系统性短列** —— builder 写死筛选范围后 post_process 又追加列（完整偏差明细→「异常标记」、无备注预警/中间地带明细→「重复行」、v43.249 再→「预警等级」），追加列落在筛选范围外、点漏斗选不到；现于流水线末尾把末列补到 max_column（「📋 分析说明」除外，它的筛选器是给 2 列说明块用的）。",
        "features": "「无备注预警」表新增「预警等级」列（🟠 严重偏差 = |偏差率|≥50%；🟡 超阈值 = 其余），按预警等级→偏差金额绝对值双键排序，首列即可看出轻重缓急。",
    },
    {
        "version": "v43.248",
        "date": "2026-10-23",
        "fixes": "修复「📊 驾驶舱」KPI 数字块从未生成的真 bug（pyflakes F821×3）：post_process.py 用了 Alignment(...) 却**从未 import**，KPI 写入在第一行就抛 NameError 并被外层 try/except 静默吞掉 —— 成品驾驶舱只剩一个孤零零的「总偏差记录」标签，无任何数字/单位，另 3 个 KPI 全无。同源三处附带缺陷一并修：① KPI 块（row4-6）与图1 锚点 B4 重叠（KPI 会被图表盖住）→ 图锚点整体下移 4 行（B8/B28/B54）；② KPI 列宽用 chr(ord('A')+col) 算出 C/F/I/L，**整体偏移一列**、等于没设到 KPI 上 → 改 get_column_letter 按真实列号取；③ KPI 原摆「正偏差金额/负偏差金额」两格，但二者相加 ≠ 总偏差金额（差额=价格差异行，属设计口径），并排摆出会被业务方直接相加、误判为数据错误 → 改为只摆**闭合口径**「总偏差金额(含税)」+ 条数加权备注覆盖率，并在 KPI 下补一行口径注（正负分解见图2）。注：该 F821 长期未被发现，是因为此前只对 main_window.py 跑过 pyflakes，未覆盖 post_process.py。",
        "features": "新增「各表事实卡」区块：导出后处理在「📋 分析说明」页追加各数据表的 数据行数/列数/关键度量(合计·最大·最小)/统计备注。口径文案直接复用「各Sheet说明」原文（两处不打架）；数字全部取自各表**已渲染单元格**，可与表内数字逐格对账；导出时写成 '-' 的占位行不计入统计并逐表标注跳过行数；幂等（重跑先删旧区块）；不新增 sheet，下游按 sheet 名取数的报表（归藏报告/PPT）零影响。",
    },
    {
        "version": "v43.247",
        "date": "2026-10-23",
        "fixes": "半成品分类「添加」按钮点击报 AttributeError：QDialog.__init__(SemiCategoryController)。根因：SemiCategoryController._add_semi_category（semi_category_controller.py:217）写 dlg = QDialog(self)，self 是控制器实例（非 QWidget），作父窗口传入 QDialog 构造即崩。column_controller:83 / dashboard_controller:345 / interaction_controller:267 均用 QDialog(self.mw)（self.mw 即 MainWindow，QWidget）。修法：该行改为 dlg = QDialog(self.mw)，与其他控制器一致。",
        "features": "",
    },
    {
        "version": "v43.246",
        "date": "2026-10-23",
        "fixes": "半成品分类卡片「放大」按钮点击报 AttributeError：'AltController' object has no attribute 'zoom_semi_table'。根因：v43.222 ARC-003 重构把 _zoom_semi_table 的方法体从 MainWindow 迁出时漏了这条（薄壳 self.alt_controller.zoom_semi_table(self) 指向不存在的方法），left_panel.py:302 的放大按钮一按就崩。修法：把放大窗口实现直接恢复在 MainWindow._zoom_semi_table（用 _get_semi_category_list 与左侧 semi_tree 同源），不再转发。",
        "features": "半成品分类放大窗口：显示 工厂·分类 / 物料数 / 示例物料 三列，双击任意行筛选该分类到主表。",
    },
    {
        "version": "v43.245",
        "date": "2026-10-23",
        "fixes": "无备注预警口径再次对齐业务方（裴哥 15:34 明确 B 选项）：从 v43.244 的「10%<=|偏差率|<100%」放宽为「|偏差率|>=10% 且 !=100.0%」（浮点容差 1e-6）。含义：>100% 的严重超耗行回归无备注预警（此前 v43.244 一并排除），仅排除恰好=100% 一条线（未投料-100% + 恰好翻倍+100%）。理由：>100% 属可预警的严重超耗模式，业务价值明显；仅 100.0% 精确值属巧合/边界，剔除即可。",
        "features": "无备注预警恢复对 >100% 严重超耗行的覆盖，同时精确剔除恰好 100% 边界。",
    },
    {
        "version": "v43.244",
        "date": "2026-10-23",
        "fixes": "无备注预警口径按业务方（裴哥）确认修正：纳入条件由 |偏差率| > 阈值 改为 |偏差率| >= 阈值（含 10.0% 边界），并新增排除 |偏差率| = 100% 的行（完全未投料和恰好翻倍属明确业务模式，不属「模糊无备注预警」范畴）。仅动 sheet3_no_note.py 过滤条件一行 + 严重度标签注释同步更新。",
        "features": "无备注预警严格对齐业务口径 10% <= |偏差率| < 100%。",
    },
    {
        "version": "v43.243",
        "date": "2026-10-23",
        "fixes": "报表层四项优化（不动 analyzer.py/sheet2_alt.py 红线）：① 中间地带明细排除 0 偏差死行（1,553/5,448=28.5% 零信息行）；② 无备注预警加严重度标签列（🔴完全未投料/🟠严重偏差/🟡超阈值）+ 双键排序（等级优先、金额次之）；③ 汇总统计新增「数量偏差合计金额(含税)」「价格差异金额(含税)」两列，让「正+负 ≠ 总」可勾稽追溯；④ 趋势分析表头错位修正（period_desc 挪到 A1 独立行、冻结格同步 A3，加最早/最新订单日期两列可回溯订单窗口）。",
        "features": "P0 中间地带 1 行改代码去掉 28.5% 死行；P1 无备注按严重度自动分级；P1 汇总口径可勾稽；P2 趋势表可追溯到订单日期。偏差原因分析 sheet 新增脚注说明「替代料类别已由替代料明细 sheet 独立分析」。",
    },
    {
        "version": "v43.242",
        "date": "2026-10-23",
        "fixes": "替代料明细「偏差率A/B/净偏差率」数值已折算为比率小数（v43.241）但 post_process._apply_number_formats 漏了按列名识别比率列套 0.00% 格式，导致 Excel 里 0.08171 原样显示而非 8.17%（用户截图反馈）。修法：_apply_number_formats 增加 ratio_cols 识别（按 _RATIO_KEYS 列名匹配），统一套 _FMT_RATIO；与 _normalize_ratio_columns（处理 % 结尾文本）互补，覆盖真数值比率列。",
        "features": "替代料明细偏差率列在 Excel 中显示为百分比；汇总表备注覆盖率同步套 0.00% 格式。",
    },
    {
        "version": "v43.241",
        "date": "2026-10-23",
        "features": "Excel 导出报表优化：① 分析说明新增「导出时间/软件版本」行（便于追溯）；② 异常预警首列表头 订单开始日期→订单日期（与其余明细表列名统一）；③ 替代料明细「偏差率A/B/净偏差率」统一为比率小数口径（与完整明细/无备注预警一致，修浮点长尾 -0.009000000000000001）；④ 驾驶舱新增 4 个 KPI 数字块（总记录/正负金额/无备注预警条数）；⑤ 汇总表条目补口径说明（总偏差金额含价格差异行，正+负≠总属设计口径非 bug）。",
        "fixes": "替代料明细「净偏差率」列浮点长尾 -0.009000000000000001 等 16 位小数：round(x,6) 修复；「偏差率A/B」量纲混用（-100/13.429/-0.027 并存）：统一折算为比率小数。",
    },
    {
        "version": "v43.240",
        "date": "2026-10-23",
        "fixes": "修复'变动提醒全设为已读后，清空替代料看板又变未读'的 bug。根因：_recalculate_net_offset 读的是 view_model.df，其 _read 副本未被'全设为已读'更新（只写了 source_model+DB，仍是 0）；重算净偏差后 apply_net_offset 保留该 _read=0 列，setDataFrame 写回 source_model 时把刚标好的 _read=1 覆盖回 0，导致变动提醒又被判定为未读。修法：净偏差重算后（空配对/有配对两条分支）统一调用 data_service._restore_read_status 从 DB 重新派生 _read/_post_audit_changed，已读状态跨净偏差重算存活（净偏差重算不改变被变更检测比对的'实际数量/备注原因/产量'，故不会误触发新变动）。",
        "features": "变动提醒已读状态跨'清空/重置替代料配对'存活：清空替代料看板不再把已读记录翻回未读。",
    },
    {
        "version": "v43.239",
        "date": "2026-10-23",
        "fixes": "修复隔离区'仍负损却显示自动已读'的陈旧状态问题：在隔离区对话框 set_data 开头对主表跑一次'隔离区已读对账'，把'之前已解决被自动已读、现数据变动成仍负损'的记录翻回未读并弹变动提醒。根因：对账原函数只在'重新分析'时触发，打开隔离区对话框不触发，导致陈旧 auto 标记残留、隔离区里'仍负损'记录却显示'自动已读'。",
        "features": "隔离区打开即自愈：已读对账下沉到对话框打开时执行，不再依赖重新分析；'自动已读→负损'的变动会自动翻未读并提示。",
    },
    {
        "version": "v43.238",
        "date": "2026-10-22",
        "fixes": "修复标记为已豁免自动移出隔离区 - 移除隔离行为并更新主表、对话框内存，使豁免记录立即消失。",
        "features": "标记为已豁免时自动移出隔离区：右键菜单选择'标记为已豁免'后，记录会立即被移出隔离区并从隔离区列表中消失。",
    },
    {
        "version": "v43.237",
        "date": "2026-10-22",
        "fixes": "修复隔离区豁免状态更新：改为直接在内存中更新记录并重渲染表格，不再走重新查库刷新。",
        "notes": "【补记】原版本日志漏登记，正文据 git 提交 97e7809（2026-10-22）还原。",
    },
    {
        "version": "v43.236",
        "date": "2026-10-22",
        "fixes": "修复隔离区豁免功能三个 bug：1) 右键菜单文本方向错误（未豁免显示取消豁免->标记为已豁免）；2) 失效复核仍显示豁免记录（is_exempted 查询逻辑已验证正确，但注入数据库；3) 隔离区列表增加豁免状态列显示'是'或空。",
        "features": "在隔离区列表中添加'豁免'状态列，显示'是'表示已标记为豁免。",
    },
    {
        "version": "v43.235",
        "date": "2026-10-22",
        "features": "新增隔离区豁免功能：右键菜单可把单条记录标记为豁免，自动规则与失效复核对该记录自动跳过。",
        "notes": "【补记】原版本日志漏登记，正文据 git 提交 9fb3cdb（2026-10-22）还原。",
    },
    {
        "version": "v43.234",
        "date": "2026-10-22",
        "notes": "【补记】版本号为跳号：git 提交信息与改动记录均未找到对应内容，当时未实际发布；日期按相邻 v43.235/v43.233 推定。",
    },
    {
        "version": "v43.233",
        "date": "2026-10-21",
        "optimizations": "添加双击调试日志，用于定位界面未响应问题。",
        "notes": "【补记】原版本日志漏登记，正文据 git 提交 43937f7（2026-10-21）还原。",
    },
    {
        "version": "v43.232",
        "date": "2026-10-21",
        "fixes": "修复微信草稿日期提取：改为显示订单日期。",
        "notes": "【补记】原版本日志漏登记，正文据 git 提交 1cf7aed（2026-10-21）还原。",
    },
    {
        "version": "v43.231",
        "date": "2026-10-21",
        "features": "为右键菜单添加复制为微信草稿功能：将选中行的订单、物料、偏差数量/金额、备注等整理成微信友好的文本，复制到剪贴板便于快速沟通。",
        "fixes": "**根因**：缺少快速沟通整理功能，需要手动复制多列信息。**病根**：右键菜单只有基础复制项，没有结构化摘要。**修法**：在 _show_context_menu 中添加[复制为微信草稿] 菜单项，并实现 _copy_wechat_draft 方法，格式化文本到剪贴板。**验收**：py_compile 无语法错误；右键选中行点击复制为微信草稿，可计算出生效结果。**反证**：回退菜单项添加 → 无法快速生成结构化沟通文本。",
    },
    {
        "version": "v43.230",
        "date": "2026-10-21",
        "features": "为明细弹窗添加复制图片功能：点击按钮将弹窗界面复制为图片到剪贴板",
        "fixes": "**根因**：缺少截图保存功能。**病根**：弹窗界面无法直接保存为图片格式。**修法**：在 _show_row_detail() 对话框中添加[复制图片] 按钮，使用 QPixmap.grabWindow() 捕获整个对话框并复制到剪贴板。**验收**：py_compile 无语法错误；双击主表行打开详情后点击按钮可将弹窗图片复制到剪贴板。**反证**：回退按钮添加 → 无法一键复制弹窗图片。",
    },
    {
        "version": "v43.229",
        "date": "2026-10-21",
        "features": "修复 QDialog 创建时父容器传递错误：将 QDialog(self) 改为 QDialog(self.mw)",
        "fixes": "**根因**：ColumnController 和 DashboardController 中创建的 QDialog 使用 self 作为父容器，但控制器不是 QWidget，导致错误。**病根**：控制器类是纯 Python 类，不是 QWidget 子类，不能作为 QDialog 的父容器。**修法**：将所有 QDialog(self) 改为 QDialog(self.mw)。**验收**：py_compile 无语法错误；程序启动正常，弹窗工作正常。**反证**：回退 → 程序崩溃报 'PySide6.QtWidgets.QWidget.__init__' called with wrong argument types'。",
    },
    {
        "version": "v43.228",
        "date": "2026-10-21",
        "features": "恢复看板与导出的下拉菜单选项，替代料看板等不再单独按钮，而是通过工具栏按钮显示菜单",
        "fixes": "**根因**：重构后工具栏按钮缺少下拉菜单，导致所有看板选项和导出选项无法选择。**病根**：LayoutComposer 移除了 QMenu 的创建。**修法**：为 action_btn_boards 和 action_btn_export 按钮添加 QMenu，菜单项包括所有看板（替代料、偏差率预警、负损、正损、隔离区复盘、数据稳定性、替代料长链、物料画像、半成品）和导出选项。**验收**：py_compile 无语法错误；点击工具栏按钮显示下拉菜单，所有选项可点击并打开相应对话框。**反证**：回退菜单添加 → 工具栏按钮点击后无任何菜单出现，功能无法使用。",
    },
    {
        "version": "v43.227",
        "date": "2026-10-21",
        "features": "修复 body_splitter 属性缺失错误：将 body_splitter 引用保存到 MainWindow",
        "fixes": "**根因**：body_splitter 在 LayoutComposer 内部创建后未保存到 MainWindow，导致 _toggle_left_panel() 和 _toggle_filter_panel() 访问时属性缺失。**病根**：UI 组装器创建局部变量未外泄，导致 MainWindow 自身方法无法访问。**修法**：在 assemble() 方法末尾添加 mw.body_splitter = body_area，将 body_splitter 引用保存到主窗口。**验收**：py_compile 无语法错误；程序启动正常，左侧/筛选面板切换功能正常。**反证**：回退 → 程序报 'MainWindow' object has no attribute 'body_splitter'。",
    },
    {
        "version": "v43.226",
        "date": "2026-10-21",
        "features": "修复 top_panel 属性缺失错误：将 top_panel 引用保存到 MainWindow",
        "fixes": "**根因**：LayoutComposer 创建 top_panel 后未保存到主窗口，控制器访问时属性缺失。**病根**：UI 组装器创建局部变量未外泄，导致 UISettingsController 无法访问。**修法**：在 _make_body_area() 中创建 top_panel 后，添加 mw.top_panel = top_panel，将引用保存到 MainWindow 对象。**验收**：py_compile 无语法错误；程序启动正常，top_panel 可见性控制功能正常。**反证**：回退 → 程序报 'MainWindow' object has no attribute 'top_panel'。",
    },
    {
        "version": "v43.225",
        "date": "2026-10-21",
        "features": "修复按钮属性不存在错误：调整 UI 初始化顺序",
        "fixes": "**根因**：_setup_connections() 在 _assemble_layout() 之前调用，导致按钮属性不存在。**病根**：顺序错误导致 signal slot 连接失败。**修法**：调整调用顺序，先 _assemble_layout() 创建按钮，再 _setup_connections() 连接信号。**验收**：py_compile 无语法错误；程序启动正常，工具栏按钮点击有效。**反证**：回退顺序 → 程序崩溃报 'MainWindow' object has no attribute 'action_btn_analyze'。",
    },
    {
        "version": "v43.224",
        "date": "2026-10-21",
        "features": "工具栏按钮信号连接修复；pandas 导入缺失修复；启动错误修复。",
        "fixes": "**根因**：工具栏按钮点击事件未连接；UISettingsController 缺少 pandas 导入；run_pyside6.py 使用已废弃 get_current_version。**病根**：重构后遗漏按钮信号连接；__init__.py 引入新文件但未检查依赖；版本历史管理 refactor 后遗留未清理。**修法**：在 _setup_connections() 中添加 12 个工具栏按钮点击连接；uisettings_controller.py 添加 import pandas as pd；run_pyside6.py 使用 VERSION_HISTORY[0]['version']。**验收**：py_compile 无语法错误；工具栏按钮恢复正常功能；程序启动无 ImportError。**反证**：回退 → 工具栏按钮点击无响应；运行程序报 ImportError。",
    },
    {
        "version": "v43.223",
        "date": "2026-10-21",
        "features": "ARC-003 第十刀：创建 FileMonitorController 并迁移文件监控方法，主窗口代码精简完毕。",
        "fixes": "**根因**：MainWindow 仍有文件监控、自动加载等逻辑，职责分散。**病根**：文件夹监控、占用检测、自动加载等文件监控相关逻辑散落在主窗口，耦合严重。**修法**：新建 FileMonitorController，迁移 8 个文件监控相关方法。**验收**：py_compile + pyflakes 零新增；主窗口代码从 3,739 行降至 3,284 行，减少 455 行。**反证**：回退迁移 → 主窗口再次变回 God Object，监控逻辑散乱。",
    },
    {
        "version": "v43.222",
        "date": "2026-10-20",
        "features": "MainWindow 重构继续：迁移 UI 状态更新控制器，料对管理全到 AltController。",
        "fixes": "**根因**：MainWindow 仍有大量料对和 UI 状态更新逻辑，职责不清。**病根**：代码散落在主窗口，难以维护和测试。**修法**：创建 UISettingsController 接管所有 UI 状态更新；将 12 个料对管理方法完全迁移到 AltController。**验收**：py_compile 无语法错误；主窗口代码减少约 400 行。**反证**：回退迁移 → 主窗口再次变回 God Object。",
    },
    {
        "version": "v43.221",
        "date": "2026-10-20",
        "features": "跨平台文件打开异常处理；P1 缺陷修复；代码质量提升。",
        "fixes": "**根因**：_open_file() 函数缺少异常处理，文件打开失败时可能静默失败或崩溃。**病根**：原始实现没有 try/except，导致跨平台文件打开时错误无法捕获。**修法**：为 _open_file() 添加 try/except 块，捕获异常并打印错误信息和堆栈跟踪。**验收**：py_compile 无语法错误；文件打开失败时输出错误日志。**反证**：回退异常处理 → 文件打开失败时不输出任何错误信息。",
    },
    {
        "version": "v43.220",
        "date": "2026-10-20",
        "features": "修复基线缺失导致 old_value=NaN 的异常变动提醒；隔离区对话框列头筛选接入。",
        "fixes": "**根因**：data_service.py 基线缺失时仍标记变更，导致 get_audit_changes() 返回旧值为None的记录。**病根**：_restore_read_status 第4步只检查 has_baseline，未验证完整基线，导致基线部分缺失的行也被标记为 changed。**修法**：引入 has_complete_baseline = has_baseline & hist_snap.notna() & hist_note.notna() & hist_yield.notna()，仅对三基线齐全的记录进行变更比对。**验收**：py_compile 无语法错误；测试覆盖；导出Excel中 old_value 不为 NaN，基线缺失记录不再触发变动提醒。**反证**：回退 has_complete_baseline → 大量 old_value=NaN 的记录仍存在；回退后数据正常。",
    },
    {
        "version": "v43.219",
        "date": "2026-10-20",
        "features": "隔离区对话框列头筛选接入；变动提醒在基线缺失时的显示优化。",
        "notes": "【补记】原版本日志漏登记，正文据 git 提交 ef73fea（2026-10-20）还原。",
    },
    {
        "version": "v43.218",
        "date": "2026-10-19",
        "features": "为 MainWindow 操作栏所有按钮创建实例（修复 LayoutComposer 依赖），包括分析按钮、视图开关、收纳菜单、面板开关和自动隔离按钮。",
        "fixes": "**根因**：LayoutComposer._make_action_bar() 中访问 mw.action_btn_analyze 等按钮属性，但 MainWindow 未定义这些属性，导致 AttributeError。**病根**：在 MainWindow 重构阶段（创建 AnalysisControllerV2、DashboardManager、LayoutComposer），遗漏了 UI 元素的创建代码。**修法**：在 LayoutComposer._make_action_bar() 内部直接创建所有操作栏按钮，并赋值给 mw 对象，保持接口一致。创建分析按钮（QPushButton）和工具按钮（QToolButton）、设置样式和提示。**验收**：py_compile+pyflakes 零新增；单元测试通过；应用启动无异常。**反证**：回退创建逻辑 → 应用启动时报 AttributeError。",
    },
    {
        "version": "v43.217",
        "date": "2026-10-19",
        "features": "修复 main_window.py 导入错误，移除不存在的 get_current_version",
        "fixes": "**根因**：main_window.py 中尝试从 utils.version_history 导入 get_current_version()，但该校验函数不存在。**病根**：版本历史管理 refactor 中遗漏了方法移除后对调用处的清理。**修法**：移除导入中的 get_current_version，改为使用 VERSION_HISTORY[0]['version'] 访问当前版本号。**验收**：py_compile+pyflakes 零新增；主窗口标题正确显示；测试通过。**反证**：保留错误导入 → 启动时报 ImportError。",
    },
    {
        "version": "v43.216",
        "date": "2026-10-19",
        "features": "为替代料看板添加级联筛选机制，重构 _build_semi_checkboxes 和 _semi_class_visible_options，确保半成品分类选项随其他筛选条件动态调整，移除结构性死选项。",
        "fixes": "**根因**：替代料看板（alert_dialog.py）完全缺少级联刷新逻辑，半成品分类复选框只在 set_data() 时构建一次，后续不复显式需要动态调整。用户先选择车间/工厂后，半成品分类下拉/复选框会出现死选项（0 行的结构性选项）。**病根**：与半成品看板/偏差率预警看板相比，缺少 exclude-self 双向级联机制，无法实现选项的动态收窄。**修法**：重构 _build_semi_checkboxes 实现级联刷新，借鉴半成品看板 v43.174 模式，在 _apply_filter() 开头和 set_data() 末尾调用 _refresh_cascade_combos()，使用 cascade_options 和 replace_combo_items 确保双向级联和空结果回退。**验收**：py_compile+pyflakes 零新增；级联刷新测试覆盖；重构前后功能一致。**反证**：回退级联逻辑 → 死选项仍然存在，用户操作体验下降。",
    },
    {
        "version": "v43.215",
        "date": "2026-10-19",
        "notes": "【补记】版本号为跳号：git 提交信息与改动记录均未找到对应内容，当时未实际发布；日期按相邻 v43.216/v43.214（均 10-19）推定。",
    },
    {
        "version": "v43.214",
        "date": "2026-10-19",
        "features": "继续 MainWindow 重构：创建 DashboardManager 统一看板管理，将 MainWindow 含逻辑进一步解耦。",
        "fixes": "**根因**：MainWindow 3967 行 God Object，看板创建和显示逻辑分散在各处，维护困难。**病根**：11+ 个看板都是独立创建、各自有数据筛选和列裁剪逻辑，耦合严重。**修法**：创建 gui_pyside6/dashboard_manager.py，将所有看板打开逻辑统一封装，让 MainWindow 只保留薄壳转发。**验收**：py_compile+pyflakes 零新增；逻辑与旧版 DashboardController 完全一致（逐行搬迁）。**反证**：原位不动 → 重构继续推迟，代码复杂度持续累积。",
    },
    {
        "version": "v43.213",
        "date": "2026-10-19",
        "features": "启动 MainWindow 重构试点：将分析流程解耦到独立控制器 gui_pyside6/controllers/analysis_controller_v2.py，作为 God Object 重构的第一步。",
        "fixes": "**根因**：MainWindow 3967 行 God Object（约 3900+ 行），包含 UI 组装、分析流程、看板管理等诸多职责，维护困难。**病根**：大模块耦合严重，单点故障风险高，测试困难。**修法**：拆分出独立分析控制器，包裹 _start_analysis 和 _on_analysis_finished_ui 逻辑，作为重构试点。后续继续拆分 DashboardManager、LayoutComposer 等模块。**验收**：py_compile+pyflakes 零新增；构建单元测试覆盖关键路径。**反证**：原地不动 → 重构继续推迟，代码复杂度持续累积。",
    },
    {
        "version": "v43.212",
        "date": "2026-10-19",
        "features": "修复自动隔离「脱氧剂负损」规则（#5）类别匹配在真实主表下不命中：category_value 由单值「原辅料」改为「原材料,原辅料」（逗号 OR，代码 _match_single_rule 支持多值包含匹配，覆盖两条数据路径）。",
        "fixes": "**根因**：v43.211 的 NaN 回退修复只治了「非主表子集路径」（导出 xlsx 无「物料分类」列时回退到组件物料类型描述=原辅料→命中）；真实主表有「物料分类」列、_first_col 优先级 [物料分类,物料大类,物料类型,组件物料类型描述] 选中它，而该列由 analyzer.py:412 np.select 生成——组件物料类型 Z004（脱氧剂属原料）→归为「原材料」，不含「原辅料」二字，故 `cat_str.str.contains('原辅料')` 对「原材料」返回 False、规则 #5 整条不命中，脱氧剂仍不进隔离区（用户 11:34 重启重跑仍没隔离的真因）。**病根**：规则按 SAP 描述口径写「原辅料」，分析器却把原料统一重分类成「原材料」，列优先又选了重分类列，二者命名不一致导致包含匹配失败（与 NaN 无关，是二阶坑）。**修法**：仅改配置 config/auto_quarantine_config.json 规则 #5 的 category_value = '原材料,原辅料'（不改代码、不碰冻结区 analyzer.py）；逗号分隔被 re.split(r'[，,]') 拆成 ['原材料','原辅料'] 做 OR 包含匹配——主表走「物料分类=原材料」命中、描述路径（缺物料分类列时）走「原辅料」也命中，两条路径都兜住。其余条件（名称含脱氧剂+负损+单位片+排除替代料）不变，仍精确。**验收**：JSON 合法（python -m json.tool 通过）；py_compile+pyflakes 对改动文件零新增（本版仅改 JSON，version_history.py 仅加注释型条目）；用真实 compute_auto_quarantine_ids 对「物料分类=原材料」的脱氧剂行复算应 1/1 命中（原因=自动规则[第5条:脱氧剂负损]）；pytest 全量零新增失败。**反证**：回退成单值 '原辅料' → 主表「物料分类=原材料」路径 0 命中，印证命名不一致是二阶根因；改回 '原材料,原辅料' 后命中。",
    },
    {
        "version": "v43.211",
        "date": "2026-10-19",
        "features": "修复自动隔离类别回退缺陷：半成品重分类 为空（NaN 形态）时，原料/包材类规则（如「脱氧剂负损」category=原辅料）静默漏隔离。",
        "fixes": "**根因**：core/auto_quarantine.py:_match_single_rule 的类别匹配 `m_cat = m_semi.where(semi_str.ne(''), m_cat_fallback)` 只认空串 ''、不认 NaN；半成品重分类 缺值经 pandas astype(str) 变 'nan' 字符串，被当「有值」做精确匹配 'nan'==vals 失败、且**不回退**到物料分类包含匹配，类别条件整条失败→原料/包材行不进隔离区。**病根**：原料/包材本就不属半成品（用户确认：半成品重分类 前提是属半成品，脱氧剂这类原料该列本就空），但该列在部分数据路径下是 NaN 而非空串，旧回退逻辑容错不足。**修法**：semi_str 构造处改为 `df[semi_class_col].fillna('').astype(str).str.strip()`（astype 之前先 fillna('')，让 NaN 与空串统一为空串）。注意 pandas 2.x 下 `astype(str)` 对 NaN 仍保留为 NaN（非 'nan' 字符串），故 `.replace({'nan':''})` 无效，必须用 fillna 前置。统一后 '' 与 NaN 都走 `semi_str.ne('')` 回退分支→回退到组件物料类型描述包含匹配（含'原辅料'/'包材'即通过）。半成品规则(#3/#4)走 mat_code_prefix 不依赖此列、不受影响；包材规则(#1/#2)反而被顺带修好。仅改 1 行，config 不动。**验收**：py_compile+pyflakes 双关零新增；实证脚本 diag_deoxy_rule.py 对导出 xlsx 的 7 条脱氧剂行（半成品重分类=NaN 形态）跑 compute_auto_quarantine_ids——修复前 0/7 命中、修复后 7/7 命中（原因=自动规则[第5条:脱氧剂负损]）；pytest 全量回归零新增失败。**反证**：保留原代码（NaN 不 fillna）→ 7 条 NaN 行 0 命中，印证 NaN 不回退是漏隔离根因；加回 fillna 后 7/7 命中。",
    },
    {
        "version": "v43.210",
        "date": "2026-10-19",
        "features": "负损/正损/偏差率预警/替代料 4 个看板统一 ensure「半成品重分类」列并定位到「组件物料类型描述」之后（照搬半成品看板 v43.155 手法）：主表经筛选/列过滤丢列后，这 4 个看板表格也能看到「半成品重分类」列，与顶部半成品分类筛选器对齐，避免「筛了却看不到列」。",
        "fixes": "**根因**：v43.155 只修了半成品看板，负损/正损/偏差率/替代料看板只 `if '半成品重分类' in df.columns` 探测、不补列不定位；主表子集 df 常缺该列（v43.155 注释明确会丢），于是表格看不到列、筛选器却仍能筛（走 400/410 兜底），用户不知在筛哪类。**修法**：4 个 dialog 的 set_data 里 `df=df.copy()` 后补 `if '半成品重分类' not in df.columns: ensure_semi_class_column(df)`（try/except 兜底填空串），并在建表模型前把列定位到「组件物料类型描述」之后；均 import ensure_semi_class_column。半成品看板不动（已有）。**验收**：py_compile+pyflakes 双关零新增；pytest 全量零新增失败；人工核对 4 个 set_data 落点不与现有列重排冲突（负损/正损在「隔离区」列移动后、original_df 前；偏差率在「备注」移动后、建模型前；替代料在 original_df 后、建模型前）。**反证**：临时把某看板 ensure 块注释掉→该看板在缺列子集下表格无「半成品重分类」列，印证补列是修复点。",
    },
    {
        "version": "v43.209",
        "date": "2026-10-19",
        "features": "回退「投料为负」整套机制（裴哥确认实际为负概率极小、且该机制带来误隔离与视觉干扰）：撤掉自动隔离第6条规则、主表 _neg_feed_rows 整行红标+悬停提示、分析完成 warning toast 强提醒，以及 core/auto_quarantine.py 的 neg_actual_required 字段与 4.5 匹配逻辑（改为恒放行，其余规则的 false 经白名单自动失效）；同步删除两条相关回归测试。隔离区 7947 条历史失效记录已清（回到加之前状态）。",
        "fixes": "**根因**：v43.207 引入的「投料为负（实际<0）」三重提醒（主表红标+toast+自动隔离）在真实清洗数据中实际列恒 >=0、命中 0 条，却因旧时点数据误写入 7947 条历史隔离记录、且用户用旧版 exe 看到旧文案，造成「明明没负的却进了隔离区」的困惑。**修法**：按裴哥「实际为负概率小、不用那么麻烦」的定论整套回退（选项A 全套撤），仅保留既有未投料/偏差率预警/替代料组色等原有标记；core/auto_quarantine.py 删 DEFAULT_RULE 的 neg_actual_required、_RULE_FIELDS 去登记、build_rule_summary 删「实际<0（投料为负）」预览、_match_single_rule 的 4.5 节改为 `m_neg = pd.Series(True,...)` 恒放行。**验收**：py_compile+pyflakes 双关零新增；pytest 全量零新增失败（已删的两条 neg_feed 测试移除，不再参与）；audit.db 备份后 DELETE 7947 条 reason LIKE '%第6条%' 记录，隔离区回到干净。**反证**：旧逻辑在真实数据命中 0 条已证明机制无实际收益，回退不影响任何有效隔离。",
    },
    {
        "version": "v43.208",
        "date": "2026-10-17",
        "features": "投料为负标红覆盖替代料行：裴哥确认「替代料的实际也不能是负数」，故「替代料+实际<0」行同样要整行标红+隔离。",
        "fixes": "**根因**：v43.207 的 data() BackgroundRole 先查替代料组色再查 neg_feed 红标，导致「替代料+实际<0」的行被组色盖掉、不显示红标（正常料反而红了），与「替代料也不能为负」的诉求矛盾。**修法**：把 neg_feed 红标提到 BackgroundRole 最高优先级（仅 _read/_read_source 两列在前），任何实际<0 的行（无论是否替代料）一律红，连替代料组色也压过；ToolTipRole 的 neg_feed 提示本就在替代料提示之前、不受影响。自动隔离(D)与强提醒(C)自 v43.207 起已是 exclude_alt=false / 全量统计，本就覆盖替代料，无需改。**验收**：py_compile+pyflakes 零新增；新增 tests/unit/test_data_frame_model_neg_feed.py（_neg_feed_rows 含替代料行 + BackgroundRole 红标压过替代料组色，红(255,150,150) 经 offscreen Qt 实测）、test_auto_quarantine_neg_feed.py 补 test_neg_feed_includes_alt_material（替代料实际<0 必被命中）；pytest 全量零新增失败。**反证**：把 BackgroundRole 的 neg_feed 检查移回替代料组色之后 → test_neg_feed_red_priority_over_alt_group_color 精确失败（替代料行变回组色而非红），印证优先级是修复点。",
    },
    {
        "version": "v43.207",
        "date": "2026-10-17",
        "features": "投料为负数（数量-实际<0，疑似录错/冲销方向错）三重提醒：B 主表整行醒目红标(255,150,150)+悬停提示；C 分析完成弹强提醒 warning toast+状态栏；D 自动隔离规则新增「投料为负(实际<0)」条件(neg_actual_required)，分析完自动移入隔离区（复用既有自动隔离通道）。",
        "fixes": "**根因**：此前系统对「投料录成负数」无任何拦截/提醒，只有事后 sheet6_anomaly 弱检测。负数投料本质是录入错误（偏差口径下实际<0 不代表合理负向流动），需即时可视化+强提醒+自动隔离三联动。**修法**：① core/auto_quarantine.py 新增条件字段 neg_actual_required（DEFAULT_RULE 默认 False、_RULE_FIELDS 登记以免被 _normalize_rule 吞掉），_match_single_rule 加 4.5 节（实际<0 且 非空 → 命中）并并入最终掩码，build_rule_summary 加「实际<0（投料为负）」预览；② config/auto_quarantine_config.json 末尾追加「投料为负(实际<0)」规则（neg_actual_required=true、negative_loss_required=false、排除替代料=false 以全量捕获）；③ gui_pyside6/models/data_frame_model.py 新增 _neg_feed_rows 集合（_build_cache 内 数量-实际<0 标记，含空表重置），data() 的 BackgroundRole 在最优先位（仅让位于替代料组色）染红、ToolTipRole 返回核查提示；④ gui_pyside6/main_window.py:_on_analysis_finished_ui 分析完成后扫一遍实际<0 行数，>0 则弹 warning toast + 状态栏提示。自动隔离复用 _auto_move_to_quarantine(manual=False)（main_window.py:1365 已在分析完调用 compute_auto_quarantine_ids），无需新机制。**验收**：py_compile+pyflakes 双关全绿；新增 tests/unit/test_auto_quarantine_neg_feed.py——负实际命中、正/零/空均不命中、_normalize_rule 保留 neg_actual_required（防回退）、反证 neg_actual_required=false 且 negative_loss_required=true 时负实际不命中；pytest 全量回归零新增失败。**反证**：临时把配置规则 neg_actual_required 改 false → 负实际行不再被隔离、C 的 toast 也不再触发，印证链路闭合。",
    },
]
