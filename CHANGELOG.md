# ZPP011 生产偏差分析器 — 版本日志

**制作人：裴盛清**

---

## v44.60 — UI 未响应治理三件（启动双分析 / 140 秒全量回填 / 标记统计逐行扫描）

**发布日期：2026-12-23**

- **① 监控自动加载 busy 重试去重 + 上限**：2026-12-23 运行日志实锤——启动后同一文件被**完整分析了两次**（09:17:01 与 09:17:35，15602 行白跑一遍）。根因：`_auto_load_from_monitor` 的 3 秒 busy 重试链从不检查「等待期间文件是否已被别的路径加载」（启动恢复/手动选择/上一轮自动加载），分析一结束就又触发一遍全量分析。修：每次重试先看「当前输入文件 + 指纹」是否已是该版本（是则立即放弃）；连续重试 10 次（30 秒）仍在忙也放弃并提示，不再无限重试。重新导出（指纹变化）不受影响，照常自动加载。
- **② 跨月归档回填改真·单文件增量**：旧版「增量」是整目录全有全无——数据目录每天多一个当天导出，指纹集必然不等，**每天首次启动都全量重扫 137 个 Excel**（12-21/12-22 日志实锤 140+ 秒，后台线程全程与主界面抢 CPU）。`monthly_archive_store` 新增 `archive_file_rows` 文件级明细表（每文件按 工厂×物料×业务月 的偏差合计）；`backfill` 只 parse 新增/改动/消失的文件，聚合改从明细库重建（毫秒级）；解析失败的文件不更新指纹、下轮自动重试；归档表重建前先清空，删掉的源文件不留残行。趋势看板「回填归档」完成提示区分增量/全量；自动回填线程降 `LowestPriority`。老库（v44.59 只有整表指纹）首次升级仍会全量一次写入明细，之后按文件走增量。
- **③ 标记统计性能**（`uisettings_controller.update_mark_stats`）：旧实现逐可见代理行 `mapToSource` 全表扫一遍（「全部」下 15602 行 × 每行一次 `QModelIndex` 创建+映射，一次约 150~300ms），且挂在 `dataChanged`/`layoutChanged`/`dataRefreshed`/`modelReset` **四个信号**上——标已读 / 切厂 / 筛选每动一下就整表重算，是「点表格/切厂卡一下」的主因。改：按「集合里的源行问代理可见吗」遍历（O(|集合|) 而非 O(可见行数)，口径与逐行全扫描逐位一致）；`MainWindow` 新增 `_mark_stats_timer(0)` 合并同一事件循环轮内的多次重算请求（`setDataFrame` 一次连发 3 个信号只算 1 遍）。
- **验证**：`py_compile` + `pyflakes` 改动文件 0 issues；新增回归：`test_file_monitor_controller` v44.60 四例（已加载版本放弃 / 重试上限放弃 / 空闲照常加载 / 重新导出不受影响）、`test_monthly_overview` 增量回填四例（只重读新文件并跳过旧文件 / 删除文件清残行 / 单文件变化与 force 全量重建结果逐位一致 / 坏文件不记忆指纹下轮重试）、`test_mark_stats_perf` 四例（新算法与逐行扫描口径一致 / 统计数字正确 / 无模型容错）。全量门禁与全量 pytest 见提交记录。

---

## v44.59 — 数据深挖六件：月度总览 + 归档增量自动回填 + 审核操作记录 + 行级快捷键 + 画像联动 + Word 报告

**发布日期：2026-12-18**

- **① 跨月偏差月度总览**（新 `dialogs/monthly_overview_dialog.py`）：从 `monthly_archive.db` 按业务月看全部物料排行（本月峰值/期末、上月峰值、环比变化）+ 趋势标签（新增/扩大/收敛/持平/消失），双击行可跳该物料趋势；核心纯函数 `core.monthly_archive.monthly_overview` / `overview_months`（主键 factory+material_code 分厂列，不混算）。分析菜单加「跨月偏差总览」，趋势看板顶栏也加「月度总览」按钮；`TrendDialog` 支持 `initial_material` 带码进入。
- **② 月度归档增量回填 + 分析后自动回填**：store 新增 `archive_file_state` 表记每个源文件 `(mtime_ns, size)`；`builder.backfill` 文件集与指纹都没变且归档有行时 `unchanged=True` 直接跳过（`force=True` 强制全量），回填后写指纹。新增 `utils/monthly_auto_backfill.py`：分析完成后后台 QThread 自动 `backfill`（增量秒回；有变化才 log info；关窗 `closeEvent` 协作取消）。
- **③ 审核操作记录/审核进度**（新 `core/audit_activity.py` + `dialogs/audit_activity_dialog.py`）：只读聚合 `audit.db` 的 `read_status` / `quarantine_records` / `deviation_history` 三表时间 → 倒序活动流（已读/未读/隔离/放回/变更）+ 进度计数（已读/未读/隔离中/已放回/变更笔数），可按类型/关键字过滤并导出 CSV；审核菜单加「审核操作记录」。
- **④ 审核行级快捷键**（仅主表聚焦时生效，`QShortcut` WidgetWithChildrenShortcut）：`Alt+J` / `Alt+K` 上/下移当前行、`Alt+R` 切换选中行已读/未读（全已读→未读，否则→已读）、`Alt+Q` 切换选中行移入/取消隔离。
- **⑤ 物料画像联动**：底部加「查看跨月趋势」（带物料码打开 `TrendDialog`）与「查看最近一笔时间线」（取该物料最近一条 data_id 开偏差时间线；无记录时置灰）。
- **⑥ Word 报告导出**（新 `core/report_docx.py`，零新依赖：zipfile + WordprocessingML）：与 D3 一键 PDF 同源 —— 摘要（`report_pdf._summary_lines`：未完结/变更/评分卡）+ Top15 异常表；文件菜单加「导出 Word 报告（.docx）…」，可传 `internal=False` 隐藏物料编码、`month` 过滤。
- **⑦ 测试稳定（全量 pytest 热机原生崩溃根因修复）**：定位泄漏源 —— `MainWindow.__init__` 会把监控 2s 定时器指向真实数据目录，测试只 patch MainWindow 薄壳拦不住控制器的定时器/延迟 singleShot → 5 秒后 `_auto_load_from_monitor` → `_start_analysis` 拉起 AnalysisWorker 泄漏 QThread。修：`tests/conftest.py` 加 autouse fixture 禁真实目录监控自动加载（`test_file_monitor_controller` 放行，它自己用 tmp 目录）；product 侧 `closeEvent` 停监控定时器 + 置 `_is_closing`，`_scan_monitor_dir` / `_monitor_try_load` / `_auto_load_from_monitor` 见到 `_is_closing` 直接放弃；`kick_auto_backfill` 只对数据目录内的源文件生效。
- **验证**：`py_compile` + `pyflakes` 0 issues；新增 `test_monthly_overview` 5/5、`test_audit_activity` 4/4、`test_report_docx` 3/3、`test_v4459_wiring` 6/6；全量 pytest 1116 passed / 2 skipped / 2 xfailed / 4 xpassed（修复泄漏后 0 原生崩溃）；`test_dialog_chrome_phase3`、`test_design_tokens`、`test_ai_audit_entry_removed` 全绿；全量门禁 5/5 `EXIT=0`。

---

## v44.58 — 现成能力接线四件：数据体检入口 + 月报关账/PDF/变更摘要入口 + F3 反馈闭环 + 微信草稿格式入口

**发布日期：2026-12-18**

- **① 导入前数据体检弹窗**：`analysis/data_health.py` 早已完成（体检分 / 逐项问题 / HTML 单页 + 单测），但 `gui_pyside6` 零引用、只能 CLI。新增 `dialogs/data_health_dialog.py`（选 Excel 体检、看体检分与逐项问题、导出 HTML 体检单、可一键体检当前文件），工具菜单加「导入前数据体检…」。
- **② 月报关账 / 一键 PDF / 变更摘要入口**：`core.closing`（D4 关账状态机）+ `core.report_pdf`（D3 只读 PDF）+ `core.change_summary`（D2）+ `utils/change_summary_panel.py` 都在，但 v43.319 拆掉看板顶部面板后 `attach_change_summary` 全仓零调用。新增 `dialogs/change_summary_dialog.py` 独立弹窗（月份下拉 / 刷新摘要+三图 / 导出 PDF / 关账），分析菜单加「月报关账与变更摘要…」。
- **③ F3 反馈闭环**：`audit_evidence` 新增 `audit_feedback` 表 + `write_feedback/get_feedback/get_latest_feedback/feedback_stats`；证据卡加「采纳此建议 / 驳回此建议」（驳回可填原因）；时间线追加 `kind=feedback` 事件、`feedback_available` 翻 True、底部显采纳/驳回计数；审核证据汇总弹窗去掉「F3 未上线」占位，改为真实显示反馈总数 / 人工采纳率 / 驳回原因分布。
- **④ 微信草稿格式配置窗入口**：`dialogs/wechat_draft_config_dialog.py` 定义完整但零引用；工具菜单加「微信草稿格式…」。顺带修 3 个必崩 bug：对话框先 `_init_ui` 后 load 配置导致字段列表永远空；`DEFAULT_CONFIG` 带 lambda `format_func` 导致 `json.dump` 必失败（新增 `_json_safe_config` 剥离 callable）；`_copy_wechat_draft` 现在真的读配置（默认字段未改→原排版零变化；改过字段才按配置逐字段渲染）。
- **验证**：`py_compile` + `pyflakes`（改动文件 0 issues）；新增 `test_audit_feedback` 7/7、`test_v4458_wiring` 6/6；`test_bcdf_linkage`（`feedback_available` 断言改 True）、`test_interaction_controller`、`test_dialog_chrome_phase3`、`test_design_tokens`、`test_ai_audit_entry_removed`、`test_stray_windows` 全绿。全量门禁 ①②④⑤ 绿；③全量 pytest 本轮热机触发预存原生 Qt 崩溃（`EXIT=3221225477`，点 `test_row_action_lane` 构造控件；单跑 9/9、与新增测试合跑 22/22 全过，与本次改动无关），如实记录待冷机复跑。

---

## v44.57 — 修十字准星点格崩溃（CrosshairVHeader 无参 update() 遮蔽）

**发布日期：2026-12-18**

- **① 现象**：v44.56 单元格十字准星上线后，启用准星一选格即报「程序发生未捕获的异常：`CrosshairVHeader.update() takes exactly one argument (0 given)`」。
- **② 根因**：本 PySide6 构建里 `QHeaderView` 子类的 `QWidget.update()` 无参重载被 `QAbstractItemView.update(QModelIndex)` 遮蔽，无参 `self.update()` 直接抛 `TypeError`。v43.328 已在 `SortBadgeHeader`、`RowCheckHeader` 各自 `override` 修好，唯独 v44.56 新增的 `CrosshairVHeader` 漏了。
- **③ 修复**：给 `CrosshairVHeader` 补同款 `update(*args)` override（无参→`QWidget.update(self)`、带 `QModelIndex`→交父类、其余→`QWidget` 重载），行为与另两个表头一致，零新增逻辑。
- **为何旧单测没抓到**：`test_cell_crosshair` 的准星走 `selectionModel().currentChanged` 信号槽，槽内 throw 会被 PySide 吞掉、断言照过；故新增 `test_crosshair_vheader_noarg_update_does_not_throw` **直接**调 `vh.update()` / `set_crosshair_row()` 暴露异常（修复前必红）。回归 `test_cell_crosshair` 6/6。
- **验证**：offscreen 探针直调无参 `update()` 修复前抛、修复后 OK；`test_cell_crosshair` 6/6；**冷机全量门禁 5/5 绿（`EXIT=0`）**；热机重跑 ③ 偶发预存原生 flake（`_pytest/main.py:384` teardown、`EXIT=3221225477`，offscreen-Qt worker vs GC，与本次改动无关），①②④⑤ 两轮全绿。

---

## v44.56 — 单元格十字准星（表头 + 行号高亮）

**发布日期：2026-12-18**

- **① 现象**：裴哥 2026-12-18（替代料看板）反馈「点了个格子却不知它是哪一列、还容易看错行」。选定样式＝**表头 + 行号十字高亮**（沿用表格软件老习惯的十字准星）：当前格所在列的列头、所在行的行号道各画一条随当前格移动的半透明主色准星带。不新增任何列、不改单元格级选中（仍 `SelectItems`），只在表头 / 行号道两层叠加，零回归风险。
- **② 收口三处、不逐看板接**：列头准星画在 `SortBadgeHeader`（主表与全部看板共用），`set_crosshair_section` + `paintEvent` 叠一条准星带（画在排序角标 / 漏斗之下）；行号准星画在新 `CrosshairVHeader`（`enable_row_numbers` 装到看板垂直表头），`set_crosshair_row` + `paintEvent` 叠带并重描被盖住的行号；驱动接 `selectionModel().currentChanged`（本 PySide6 构建 view 层 `currentChanged` / `cellEntered` 等接不上，`selectionModel` 稳），由表头 `setModel` 钩子在模型挂上时自疗接线（看板 `enable_row_numbers` 先于 `setModel`），另挂 viewport 事件过滤器兜底（延迟一拍现读 `currentIndex`）。`enable_row_numbers` 是所有看板行号栏唯一真源，装上即全看板生效；主表走 `RowCheckHeader`，在 `main_table` 显式接一次。
- **③ 行高保护**：`enable_row_numbers` 换新表头会丢掉原垂直表头的 `defaultSectionSize`（各看板靠它设 28/36 行高），现换新头前记下、换后搬回，行号道不改行高（`test_row_number_gutter` 行高例回归）。
- **回归**：`tests/unit/test_cell_crosshair.py` 新增 5 例（装表头+幂等、准星随当前格走、失效清零、容错普通表头、同值不重画）。
- **验证**：`py_compile` + `pyflakes` 通过；`test_cell_crosshair` 5/5、`test_row_number_gutter` 全绿；全量门禁 EXIT=0。

---

## v44.55 — 文件夹监控自动加载修复 + ARC-003 收口

**发布日期：2026-12-18**

- **① 根因：基线策略把「新导出」当「已处理」**：`_seed_monitor_baseline` 此前每次启动都无条件把监控目录里**最新**文件登记为已加载，且「已加载」指纹只在内存、不落盘——结果是 2026-12-18 实测「08:48 导出、08:50 启动，什么都没加载」。现改为**跨会话指纹落盘**（`~/.zpp011_audit/monitor_state.json`，与 `last_import.json` 同目录约定，最多留 50 条按 mtime 去旧）：启动 `_load_monitor_state` 恢复，最新文件与上次会话处理过的相同 → 静默跳过；不同（新导出/重导出）→ 交给原有扫描逻辑按 5 秒延迟自动加载；首次运行（无落盘）仍按最新文件为基线，避免首次启动即触发一次分析。缺失/损坏一律按首次运行处理（不阻塞启动）。
- **② ARC-003 收口：删掉 MainWindow/DataController 的同名监控副本**：拆分前迁到 `FileMonitorController` 后没清旧副本，`MainWindow`/`DataController` 各留一套 `_monitor_*`（`_monitor_dir` 还写错了、中间多了个空格），导致消费方（分析完成/失败路径、`view_manager`）读到的「自动」标记/回滚集合与扫描逻辑**不是同一份**。现全删，`MainWindow` 加 5 组**属性代理**统一指向控制器；构造时自建的死定时器（设了 `interval` 从没接 `timeout`，菜单开关启停的正是它）现接 `timeout→_scan_monitor_dir`，扫描统一由本控制器驱动。
- **③ 失败回滚落盘**：`main_window` / `view_manager` 分析失败路径原来的 `_monitor_loaded/pending.discard` 改走控制器 `forget_fingerprint(key)`（撤销并落盘），否则失败文件会留在跨会话记忆里、重启后被当成「已处理」跳过。
- **④ 数据目录热更新**：设置面板保存目录后调控制器 `refresh_monitor_dir()`（重取 `get_data_dir` + 清稳定性缓存），下个扫描周期即用新目录——旧行为弹窗承诺「下周期生效」实际要重启才生效；`select_input_file` 的默认目录也统一改走 `get_data_dir`（原硬编码带空格的错误路径）。
- **回归**：`tests/unit/test_file_monitor_controller.py` 新增 4 例（落盘/恢复/失败回滚落盘/热更新重置缓存），现 14/14。
- **验证**：`py_compile` + `pyflakes` 通过；file_monitor 测试 14/14；全量门禁（克隆叠放）EXIT=0。

---

## v44.54 — 完整报告后台导出接线 + 依赖声明纠偏

**发布日期：2026-12-18**

- **① 完整报告导出真正后台化**：`export_controller.export_full_analysis_background` 此前把 `do_analysis_v2` 直接在 UI 线程同步跑、只靠 `processEvents` 维持重绘（大文件时界面明显卡顿，取消也只在 `processEvents` 间隙才生效），而同仓库 `gui_pyside6/workers/report_workers.py` 的 `_FullReportWorker` 早就写好却**零使用**。现接上：分析跑在独立 `QThread`，`progress`/`finished_ok`/`failed` 走信号回主线程；取消按钮接 `request_cancel`（协作式取消）；开工置 `_heavy_busy`、线程 `finished`（成功/失败/取消都发）时复位，防与再次分析并发抢 GIL；对话框 `setAutoClose/AutoReset(False)` 避免 100% 先自动关闭；`QProgressDialog.closeEvent` 会内部触发 `canceled`，用 `done` 标志吞掉结果关闭时的误报。
- **口径差异一处**：净偏差开关从硬编码 `True` 改读 `get_net_offset_enabled()`（默认开），与主分析一致——关掉开关后重导出的报告不再与主分析口径不一致。
- **② 回归**：`tests/unit/test_export_full_background.py` 新增 3 例（假 worker 替真线程）：成功路径（worker 参数、完成后回调 `on_full_report_done`、`_heavy_busy` 复位、引用释放）、取消路径（只记 warning 不弹错误框）、失败路径（错误框带 detail + 日志 error）。
- **③ 测试白名单清空**：`test_dialog_chrome_phase3` 的 `APPLY_TODO` 原列的三个「待删副本」弹窗文件早已删除，清空白名单。
- **④ 依赖声明纠偏**：`requirements.txt` / `tests/requirements-test.txt`：pandas 加上限 `<4`（3.0 改过 DataFrame 迭代语义与 `astype(errors)` 签名，v44.42/v44.50 各踩过一次）；numpy 下限 1.21→1.26（pandas 3 要求）；README 的 Python 3.13 改为 3.11+（本机实测 3.11.9，pyproject 下限 3.10）。
- **验证**：`py_compile` + `pyflakes` 通过；新测试 3/3；全量门禁（克隆叠放）EXIT=0。

---

## v44.53 — 工程治理收尾：死模块归档 + 看板入口去重

**发布日期：2026-12-16**

- **① 死模块归档**：4 个**零功能引用**模块移出仓库、本地保留在 `_archive/`（保目录结构，可恢复）——`utils/data_inspection.py`（137 行，全仓库零引用）、`gui_pyside6/services/undo_redo_service.py` 与 `smart_search_service.py`（各约 180 行，仅有自身模块级单例、无任何调用方）、`core/scheduled_report.py`（159 行，`ScheduledReportScheduler` 无实例化点）。核实链：全仓库 import 引用 + `tests/` 引用 + `importlib`/`getattr` 动态引用 + `__init__.py` 再导出 + config 启用项，**五项全空**才归档；主窗口链 import 冒烟通过。
- **② 看板入口去重**：`dashboard_controller.py` 的 `_show_neg_loss_dashboard` 与 `_show_pos_loss_dashboard` 原为 93% 相同的复制件（各约 50 行：取数 + 27 列白名单**逐字一致** + `DashboardShell` 组装）。抽两个公共方法收敛：`_prepare_board_sub(extra_cols)` 取数裁列（未读看板同源白名单 +3 状态列，一并复用）、`_assemble_shell_board(...)` 统一组装顺序（`attach_shell` 必须在 `set_content` 之前的控件位置契约保留在注释里）。两方法各剩 `try` + 两次调用；**口径判定仍在各自 Content 类里**（`NegLossContent._core_mask` / `PosLossContent._core_mask`），零行为改动。`_BOARD_CANDIDATES` 收口为类常量，并同步修正文件头的白名单纪律注释（原注释「刻意不抽」的顾虑在白名单逐字一致的三者间不成立，已在注释中写明边界）。
- **③ 数据卫生（不进代码）**：`~/.zpp011_audit/` 10 份手工备份留最近 3 份，删 7 份 9-19~11-7 旧备份（约 92MB）+ 9-6 的 `_recovery_needed.flag`（全仓库零代码引用）。
- **验证**：`py_compile` + `pyflakes` + 主窗口/控制器 import 冒烟通过；全量门禁（克隆叠放）EXIT=0。

---

## v44.52 — 工程健康小件：README 刷新 + .gitattributes + 忽略运行时 UI 状态

**发布日期：2026-12-16**

- **① README 刷新**：「当前版本」从 `v44.10`（2026-11-20）更新到 `v44.51`；业务看板由 8 类改 9 类，第 7 节看板表补「自动包偏差看板」一行（偏差数量绝对值 > 10kg 口径，v44.42 起）；「近期版本摘录」表补 v44.37 / v44.39 / v44.41 / v44.42~v44.50 / v44.51；「开发与测试」一节补上 v44.41 起测试与门禁自动把用户目录重定向到临时沙箱的说明。
- **② 新增 `.gitattributes`**：`* text=auto`（文本入库归一 LF、签出仍按平台 `core.autocrlf`），防止协作者关掉 autocrlf 后 CRLF 混进提交；`*.bat`/`*.cmd`/`*.ps1` 保持 CRLF，`png`/`jpg`/`ico`/`db` 声明二进制。**刻意没用 `eol=lf`**：仓库 blob 本就是 LF、工作树 351 个 `.py` 是 CRLF（`autocrlf=true` 转换），强制 `eol=lf` 会让这些文件在 `git status` 里全部显示为已修改（phantom diff）。加完后 `git status` 验证无 phantom diff。
- **③ `.gitignore`**：`config/ui_state.json`（运行时 UI 状态：`last_viewed_factory` 等，每台机器不同）加入忽略，`git status` 不再一直挂着它。

---

## v44.51 — 工程治理：静默吞错留痕 + pyflakes 还债 + 修复版本史

**发布日期：2026-12-14**

- **① 静默吞错治理**：`gui_pyside6/main_window.py` 共 34 处 `except ...: pass` 静默吞错，按《静默吞错治理清单_20261115.md》纪律改走模块级 `_log_swallow`：P1（数据处理/界面刷新/配置导入/待人工归因——可吞但必须留痕）记 `warning`，P2（状态推断/日志输出/清理收尾——无害路径）记 `debug`，一律 `exc_info=True` 带栈。纪律：只改 except 块体（`pass` → `_log_swallow(...)`），不动块外逻辑与原有行内注释；清单 30 处之外新出现的 4 处（`_record_cache_elapsed` / `_on_factory_changed` / `_startup_factory` ×2）一并按同规则治理；helper 自身的 guard 保留静默 `pass`（日志绝不能成为新的失败源）。改后 AST 验证：除该 guard 外无残留静默吞错。
- **② pyflakes 还债**：全量消息从 168 条降到 13 条——清掉约 60 个文件的未使用 import（含 `analysis/analyzer.py` 的 15 个）、3 个无占位符 f-string、lint 工具自身的缺失 import。剩余 13 条全是「local variable assigned but never used」判断项（`analyzer.py` 10 个 style 局部变量被同模块另一函数按名引用、`audit_status_delegate` 的 `badge`、`sap_pull` 的 `label`、测试里的 `result`），删除会引入运行时 `NameError`，按纪律保留不删。
- **③ 修复版本史**：`v44.42` 条目字符串里混进裸换行（`d75c486` 提交时带进去的），`import utils.version_history` 即 `SyntaxError`、程序启动崩溃；本次恢复 `\n` 转义并把该条目移回列表头（「最新版本在索引 0」的约定）。另 `v44.43~v44.50` 六个提交漏登记版本史，本次一并补齐。
- **教训**：本版本的两项工程改动曾因未及时提交，被中间另一会话的选择性 `add` + `checkout` 连带吞掉（stash/reflog/悬存 object 均无踪迹），已按原始治理清单重做；工程改动应及时提交落盘。
- **验证**：`py_compile` + `pyflakes` 全绿（`main_window.py` / `analyzer.py` 单文件 0 消息）；相关测试 + 全量门禁（克隆叠放）EXIT=0。

---

## v44.50 — 自动包偏差看板加净偏差两列

**发布日期：2026-12-14**

- **需求**：自动包也可能配替代料，看板加「净偏差数量(kg)」，「净偏差率(%)」也加。
- **改动**：`_HEADERS`/`_TABLE_WIDTHS`/`_COL_CANDIDATES` 加「净偏差数量(kg)」「净偏差率(%)」，插在「偏差数量(kg)」后（v44.10 列位惯例：净口径列贴毛口径列）；数据取主表 analyzer 净偏差抵消结果（未配对时=偏差数量本身），看板只展示不重算，缺列显示空白、不影响筛选口径；`_HEADER_ALIAS` 补「净偏差数量(kg)」→「净偏差数量」映射（v44.44 同款坑：表头带单位、主表列名不带，不映射取不到键整列空）；列顺序记忆（`board_layouts.json`）自带容错——老顺序的新列自动殿后，无需迁移。
- **回归**：自动包看板测试列下标 +2，新增 3 例（两列展示/缺列空白/导出映射）。

---

## v44.49 — 未读概览「偏差超10kg」改未读口径

**发布日期：2026-12-14**

- **问题**：用户实测「标完已读自动包偏差行，未读概览数字纹丝不动」——未读概览前 6 行都是未读口径，唯独这行数全部偏差>10kg 行。
- **改动**：`_auto_package_deviation_stats` 计数改只数 `_read==0` 行；缺 `_read` 列（旧数据路径）退回总数；合计仍按全部入选行（不随已读变动）。`_count_unread_items` 第 7 行标注「偏差超10kg」→「未读·偏差超10kg」。
- **回归**：新增 `tests/unit/test_auto_package_unread_stats.py` 6 例（未读数/全已读归零/缺列退回/合计不随已读/空表/标注文案）。

---

## v44.48 — link_stash_accept 抽共用，6 个模态看板接入联动登记

**发布日期：2026-12-14**

- **改动**：`gui_pyside6/utils/locate.py` 加 `link_stash_accept(dialog, main_window)`——登记 `_link_return_board` 再 `accept()`（从 v44.47 自动包专用的 `_accept_with_recall` 抽出的共用版）；自动包看板改调共用函数；替代料 ×2、偏差率预警 ×2、隔离区、未投料共 6 个入口接入 `link_stash_accept`；双击入口语义改「定位成功才登记+关窗」（定位失败留在看板看 toast，与自动包 v44.47 同款）。
- **回归**：`test_drill_workshop` 结构护栏断言更新并扩到 5 个模态看板全入口。

---

## v44.47 — 修复：联动清除后弹回看板

**发布日期：2026-12-14**

- **问题**：用户实测——从自动包看板双击定位/右键下钻到主表后，点横幅「清除」只还原了主表筛选，看板不会回来。
- **根因**：召回机制靠主窗口 `mw._link_return_board`——非模态看板让位时经 `handoff_to_main`→`_stash_board` 登记；自动包看板是模态 `exec()`+`accept()`，关窗前从没登记过，`_recall_stashed_board` 读到 `None`。
- **修复**：新增 `_accept_with_recall()`——`locate_row`/`drill_to_workshop` 成功后先登记 `self` 到 `main_window._link_return_board` 再 `accept()` 关窗；清除联动时 `_clear_link_drilldown`→`_recall_stashed_board` `show()` 弹回，看板内的筛选/排序/已读状态原样保留（关窗只是隐藏不销毁）。双击定位与右键下钻两个入口都改走该方法；`main_window` 为 `None`（测试）时跳过登记不崩。
- **回归**：新增 `test_link_recall_stash`（定位成功后 `_link_return_board` 是本看板）。

---

## v44.46 — 自动包偏差看板加「已读」列 + 状态筛选（默认未读）

**发布日期：2026-12-14**

- **需求**：用户反馈「没有已读未读，我不知道状态」。
- **改动**：表格新增「已读」列（已读/未读，插在「是否自动包」前，导出同源；显示由内部列 `_read` 的 0/1 转中文，缺失按未读）；顶部加「状态」下拉（未读/已读/全部），**默认未读**——看板就是看还没有看的，标记已读后该行被筛走，切「已读/全部」可回看；标记已读/未读后 `_sync_read_to_all_rows` 把 `_read` 同步进 `_all_rows`（`_all_rows` 是加载时的独立副本，主表改 `_read` 不会自动跟过来，不同步则「已读」列与状态筛选在标记后仍是旧值）；修 `_fill_table` 筛空不重置 `rowCount` 的残留（切状态筛选会看到旧行）。
- **回归**：新增 3 例（默认未读显示/状态筛选/标记后同步），列下标常量随表头更新。

---

## v44.45 — 修复：关掉列头假排序改数据层预排 + 修批量多选只读一行

**发布日期：2026-12-14**

- **问题（用户实测两条，同源：表格物理行与数据源脱钩）**：
  1. **点列头排序乱套**：`setSortingEnabled(True)` 只挪物理行、`self._rows` 不动，后续标记已读（`iloc[r]`）/双击定位/右键下钻全作用错行。关掉，改数据层预排：新增「排序」下拉（默认 |偏差数量| 降序，另有 升序/订单日期 新→旧），排完再填表，行号映射永远正确（与主表 v44.13 真排序同款思路）。
  2. **选中多行只能已读一行**：缺 `ExtendedSelection`（Ctrl/Shift 多选无效，默认 `SingleSelection`）+ 右键 `idx.row()==row` 把选区过滤成点击那行。补 `setSelectionMode(ExtendedSelection)`，右键改为：点在选区里→标记全部选中行，点在选区外→只标记该行为选中。
- **回归**：新增 4 例（关假排序/默认降序/三种排序序/多选批量已读 3 行全生效），调 1 例（负偏差默认序改 |值| 降序）。

---

## v44.44 — 修复：导出偏差数量整列空白

**发布日期：2026-12-14**

- **根因**：记录键是主表列名「偏差数量」，导出按表头名「偏差数量(kg)」取值，`_HEADERS` 别名映射只在显示时用，导出漏掉 → pandas 取不到键整列 NaN。
- **改动**：新增 `build_export_rows()` 统一映射（表头名→记录键），显示/导出同源；`_on_export` 改用该函数。
- **回归**：导出「偏差数量(kg)」必须为 10.19 而非 NaN。
- **顺带核对**：偏差率未动——逐行核对 72 行，53 个正常行与公式完全吻合，19 行 SAP 钳位假值属系统既定口径。

---

## v44.43 — 自动包偏差看板接入主表联动（双击定位 + 右键下钻）并修复标记已读报错

**发布日期：2026-12-14**

- **改动**：双击看板行 → `locate_row` 定位主表 + 联动钻取（`link_source=自动包偏差`），成功后关窗；右键菜单新增「下钻该车间」，复用 `drill_to_workshop`，与偏差率预警看板同款。
- **修复**：批量/右键标记已读未读抛 `'list' object has no attribute 'columns'`——`self._rows`（`list[dict]`）经 `_rows_as_df()` 转 DataFrame 后再传 `build_data_id`/`snapshot_*`；controller 保列补齐 `data_id`/`原表行号`/`_read`/`fingerprint`/`净偏差数量`（联动定位+快照所需）。
- **回归**：新增 2 用例（双击联动/标记已读不崩）。

---

## v44.42 — 新增：自动包偏差看板（自动包物料偏差数量绝对值 > 10kg）

**发布日期：2026-12-13**

- **口径**：自动包 = 物料名称含「自动包」的散货食物类物料；偏差数量由主表 `bias_calculator` 统一算出；只看**偏差数量绝对值 > 10kg**（正负偏差都算）。与翻箱守恒看板无关——翻箱看的是「投入产出」净含量守恒差额KG，本视图看物料自身偏差数量。阈值固定 `AUTO_PKG_DEVIATION_LIMIT_KG = 10.0`。
- **改动**：
  1. 新增 `gui_pyside6/dialogs/auto_package_deviation_dialog.py`：自动包偏差看板——口径说明 + 车间筛选 + 行级表格 + 导出 + 列顺序持久化；纯函数 `compute_auto_package_deviation_rows` 供看板与左栏计数共用（单一口径来源，避免数与板对不上）。主表列与表头名对齐（主表「偏差数量」显示为表头「偏差数量(kg)」）。
  2. `gui_pyside6/controllers/dashboard_controller.py`：加 `_show_auto_package_deviation_dialog`（只裁列 + 传主表同源 df）与 `_auto_package_deviation_stats`（与看板同口径的计数/合计）。
  3. `gui_pyside6/main_window.py`：加委托方法 `_show_auto_package_deviation_dialog`，以及左栏「自动包偏差」条目（计数 = 自动包且偏差数量绝对值 > 10kg 的行数，点「查看」打开看板）。
- **工程注意（本环境实测）**：pandas 3.0.2 的 DataFrame 迭代会 yield 列名而非行、PySide6 下 `QTableWidget.setItem` 不会自动增加行、pandas 3.0 的 `astype` 要求显式 `errors` 参数——看板按同款做法显式转记录、先 `setRowCount`、`astype(errors="ignore")`，与既有看板一致。
- **回归**：`tests/unit/test_auto_package_deviation_dialog.py` 7 例——正/负偏差绝对值口径、边界 10、车间筛选、空数据/缺列、看板行数与纯函数口径一致；`tests/unit/test_audit_queue_badge.py` 的条目集合同步补上「自动包偏差」。

---

## v44.41 — 修复：测试不再触碰真实用户目录（conftest 统一重定向 + 日志目录开关 + 冒烟/门禁自带隔离 + 回归测试）

**发布日期：2026-12-13**

- **问题**：在仓库根目录直接跑测试、或单独运行 `tools/gui_smoke_offscreen.py`，会触碰真实用户目录——`core/read_status.py`、`core/audit_evidence.py`、`core/quarantine_manager.py` 等十几处都在 **import 期** 把数据库/配置路径定死成 `~/.zpp011_audit/audit.db`、`%APPDATA%\ZPP011\...`；其中多个模块是 `from core.read_status import DB_PATH` 按值抄的路径，单个测试 patch 单个 `DB_PATH` 挡不住。2026-12-12 实证：一个只在 fixture 里 patch 了 `core.read_status.DB_PATH` 的测试照样连上了真实审核库（未写入数据，但连接与日志污染发生）。
- **改动**：
  1. `tests/conftest.py`：import 期**无条件覆盖** `HOME`/`USERPROFILE`/`APPDATA`/`LOCALAPPDATA` 到 TEMP 下的一次性沙箱（`zpp011_pytest_home_*`），`ZPP011_LOG_DIR` 默认指到沙箱日志目录；会话结束释放沙箱内的日志 handler 与审核库连接、删除沙箱并清理超期残留。无条件覆盖而非 setdefault：调用方传来的用户目录一律不信任。
  2. `core/logger.py`：支持 `ZPP011_LOG_DIR`（默认仍为相对路径 `logs`，行为完全不变），测试/门禁用它把日志指到沙箱，不再混进真实的 `logs/<日期>.log`。
  3. `tools/gui_smoke_offscreen.py`：脚本自身隔离用户目录与日志目录（README 允许单独运行它，不依赖门禁或调用方），结束清理沙箱。
  4. `tools/pre_push_gate.py`：给 ③pytest ④F01 ⑤GUI 冒烟三个子进程套同一层用户目录隔离，门禁本身不依赖每个子环节记得做。
  5. 新增 `tests/unit/test_profile_isolation.py`（3 例）：①全仓库用户目录推导出的路径常量（语法树扫描 + 手工登记的间接推导/按值抄送项 + 调用时解析函数）都落在系统临时目录内；②子进程验证调用方指到的诱饵目录不会被写入。
- **验证**：仓库工作树与沙箱克隆各跑新测试 3 例全绿；克隆上改动前/改动后对照（同一诱饵目录）：改动前 2 例失败且诱饵目录被写入（真实审核库、ZPP011 配置目录），改动后 3 例全绿、诱饵目录无新增。

---

## v44.40 — 下线：取消「AI 审核」入口（浅取消，代码与历史数据全部保留）

**发布日期：2026-12-12**

- **背景**：裴哥问「我的 AI 审核是不是并没有生效」，查证后确认：
  1. 「AI 审核」按钮实际只跑**本地规则分级**（`AIAuditWorker`），从不调用模型——`ai_client` 实例化后从未被调用。
  2. `ai_client` 本身是通的（Agnes 免费额度，实测单条调用成功并给出具体建议），但**批量审核经 `model_router` 路由到 `glm-4.5`**，而本机 `models.json` 里没有该模型（只有 `GLM-5.3-Flash` / `agnes-3.0-flash`），抛「模型未配置」后**静默降级为本地 Mock**——日志只写「批量审核异常，降级逐条 Mock」，界面看不出来。这正是「看着能跑、实际没效果」的原因。
  3. 结论：与其保留一个不调模型却叫 AI 的按钮，不如直接下掉。裴哥确认「直接把ai审核给他取消了」，并补充日常工作已由「自动隔离区 + 自动已读 + 手动已读/移入隔离区」覆盖。
- **改动**（浅取消——只下线两个入口，一行业务代码、一行数据都不删）：
  1. 审核菜单去掉「AI 审核」动作（`gui_pyside6/components/menu_bar.py`，接线注释保留备查）。
  2. 左栏去掉「AI审核结果」导航行（`gui_pyside6/components/left_panel.py`）。
  3. `audit_controller` / `AIAuditWorker` / 结果弹窗方法 / 证据三表 /「审核结果 + 归因 3 列」**全部保留**——历史 6494 行审核结果与 3 万条归因照常在各看板显示，凭据卡（F1 证据汇总）与归因清单（F2）也能继续查历史。
- **为什么不深取消**：深清要动数据预处理（恢复已读/隔离区/审核结果）与两个看板的列布局，且会让历史审核数据不再显示；收益为零。
- **同步**：`tools/gui_smoke_offscreen.py` 左栏导航 10→9 行；`tests/unit/test_stray_windows.py` 去掉「AI 审核结果」入口（它已不是入口）。
- **新增回归测试**：`tests/unit/test_ai_audit_entry_removed.py` 4 例——审核菜单无「AI 审核」、左栏无「AI审核结果」、方法与 F1/F2 入口仍在、历史审核结果列经数据预处理照常恢复到主表。
- **验证**：4 例通过；沙箱全量门禁见提交记录。

---

## v44.39 — 新增：分析耗时显示 + 分析耗时趋势；顺带修好「重置筛选」的既有隐患

**发布日期：2026-12-12**

- **需求**（裴哥 2026-12-12）：分析耗时显示一下，然后添加个（耗时）趋势分析。确认要看的是「分析耗时趋势」——每次分析的耗时与数据量走势，是变快还是变慢、和数据量是什么关系。
- **改动一 · 耗时显示**：状态栏常驻「分析」标签从「分析：手动 12-12 16:19」扩成「分析：手动 12-12 16:19 · 耗时 2.6 秒」。取 0.1 秒精度，不足一分钟不取整秒（分析通常两三秒，取整就全挤成「2 秒 / 3 秒」，看不出快慢）。分析结束时的 toast 与进度标签也换成同一套格式；进度条旁的计时仍保留 mm:ss（那是给长时间运行看的）。
- **改动二 · 趋势看板**（新增 `core/analysis_run_history.py`、`gui_pyside6/dialogs/analysis_time_dialog.py`、`gui_pyside6/widgets/clickable_label.py`）：
  1. 每次分析自动记一笔（耗时 / 行数 / 触发方式 / 来源文件 / 版本）到 `~/.zpp011_audit/analysis_runs.json`，最多 500 条，先写临时文件再原子替换，断电不会留半个文件；完整报告缓存（Sheet6~10 + Excel）那一段单独计时，跑完补到同一条记录上。
  2. 看板内容：顶部一行摘要（最新耗时、比上次快/慢多少、近期均值与走势）→ 走势图（柱 = 分析耗时左轴、最后一条换色；线 = 行数右轴；虚线 = 平均）→ 明细表（旧 → 新，可切最近 20 / 50 次 / 全部；每万行耗时换算后，不同数据量的分析也能直接比快慢）。
  3. 两个入口：点状态栏那个「分析」标签（换成 `ClickableLabel`，只保留 objectName，主题 QSS 照旧生效）、「分析」菜单 →「分析耗时趋势」。
  4. 出图沿用项目惯例（matplotlib），但走 `Figure` + `Agg` 的面向对象接口、在后台 `QThread` 里画：不用 pyplot、不改全局后端——GUI 线程那边可能正挂着 qtagg。
  5. 耗时记录是纯附属信息：读、写、出图任何一步失败都吞掉，绝不影响分析本身。
- **改动三 · 重置筛选**（裴哥问要不要一起修——修）：原实现把 DataFrame 推给 `data_controller.on_data_changed()`，而那是 Phase-3 遗留路径——它会把主表模型换成裸 `DataFrameModel`，绕过排序 / 列头筛选 / 行颜色；分析过一批之后 `_cached_input_df` 为 None，还会走进 `on_data_changed(None)` 里「先置 None 再访问 `.data_loaded`」的 AttributeError。主表实际由 `source_model` + `proxy_model` 驱动，「恢复原表」= 清掉 proxy 上的残留筛选（`clearHeaderFilters`），不需要换模型。
- **顺手修两处**：`format_seconds(59.96)` 原会显示「60.0 秒」，按分钟进位为「1 分 00 秒」；走势图横轴末位标签会与倒数第二个叠在一起、平均线标注被折线与柱顶数字压住，一并调整（标注挪到左上并加同底色衬底、柱顶数字上移 2pt、末位刻度独占）。
- **新增回归测试**：`tests/unit/test_analysis_time_trend.py` 24 例——耗时格式化边界（含 59.96 进位）、记录落盘与上限截断、缓存耗时只回填本次那条、汇总走势、出图是合法 PNG（6 点 / 40 点两种规模）、看板明细与空态、可点标签、状态栏耗时文案、菜单入口、点标签打开看板、记录失败不影响分析，以及重置筛选不换模型 / 分析后不抛 AttributeError。红绿双向确认：把重置筛选的旧实现放回去，两个用例立刻红（含真实 `AttributeError: 'NoneType' object has no attribute 'data_loaded'`）。
- **验证**：相关测试 41 例通过；沙箱全量门禁见提交记录。

---

## v44.38 — 修复：变动提醒「旧值」全是（无旧值）——启动后首次分析把审核基线刷成当前值

**发布日期：2026-12-12**

- **报障**（裴哥 2026-12-12）：变动提醒 39 行，旧值列全是「（无旧值）」，净偏差数量「前 / 后」还一模一样。
- **取证**：审核库副本（只读）里，这 39 行对应的 `deviation_history` 明明记着真实旧值（实际数量 400→401、净偏差数量 0→1），读时间停在 12-10（至今没确认）；可 `read_status` 里它们的基线已经等于新值，备注基线更是 5 万多行全是 NULL。
- **根因**：①`init_db` 每次程序启动都把「空备注」基线统一改成 NULL（2026-07-30 的旧逻辑）；②`restore_read_status` 的「老记录没基线就静默建基线」把「备注基线为 NULL」也算成没基线，于是每次启动后的第一次分析都用**当前值**把整条基线重写一遍。变动在内存里检测到了、历史表也记下了真实旧值，可库里的基线同时变成了新值；变动提醒显示时重新读库比对，已经比不出差异。更糟的是这些没确认的变动再分析一次 / 重启一次就直接消失（副本里这类「检测到、没确认、基线却已是新值」的记录累计两千多条）。
- **改动**（`gui_pyside6/services/read_status_service.py`）：
  1. **建基线只补确实缺的项**：数量 / 产量 / 净偏差基线原样写回，不再用当前值整条覆盖。备注基线分两种——从未建过基线的老记录取当前备注（与旧行为一致）；有数量基线、只是备注为空的，空本身就是它的基线，补成空串，不用当前备注顶掉。
  2. **旧值只读回落**：基线已经比不出差异的存量行，变动提醒从 `deviation_history` 取同一行同一字段最近一次的真实旧值补上——只读，不写库、不改基线。
  3. 顺手把重复计算的历史基线序列提到前面共用。
- **新增回归测试**：`tests/unit/test_baseline_wipe_on_launch.py` 6 例，真实临时库、不打桩，按「上次审核 → 程序重启（空备注基线被改成 NULL）→ 新数据进来」的真实顺序走。先红后绿：未修复代码上库里的基线被刷成 401 / 1（就是报障现场），备注变动也被吞掉。
- **验证**：相关测试 46 例通过。

---

## v44.37 — 修复：任务栏里那几个「ZPP011」小窗口——偏差率预警看板里没父窗口的筛选行

**发布日期：2026-12-12**

- **报障**（裴哥 2026-12-12）：这个小窗口还是有——任务栏缩略图里除了主窗口，还有白色空窗带竖线、「车间」小控件、「全部 ▾」下拉、「组件物料类型：」行、「半成品分类：」行，标题都是 ZPP011。
- **取证**：只读枚举运行中进程的顶层窗口，这 5 个都没有 owner（各占一个任务栏按钮），尺寸 656×519 / 136×55 / 169×67 / 216×67 / 292×67，内容正是车间分隔线、车间标签、车间下拉、料别 + 组件物料类型行、半成品分类行。全量测试挂探针再抓，偏差率预警看板一打开就冒这 5 个，与报障截图一一对应。
- **根因**：偏差率预警看板从 v43.397 起有一批筛选行「只创建、不进可见布局」，它们根本没有父窗口；`set_data` 又按数据列存在性对它们调 `setVisible(True)`——对没有父窗口的控件来说，这就是 `show()` 一个独立顶层窗口，标题取程序名「ZPP011」。与 v44.17 / v44.22 / v44.32 修的 `setParent(None)` 不是同一条路径：那些是「把可见控件摘离父窗口」，这里是「给从未有过父窗口的控件调 show」。
- **改动**：
  1. 看板里给未摆放的筛选行一个隐藏停放容器 `_unplaced`（挂在看板下），孤儿布局装进承载控件再挂进去；它们怎么 `setVisible` 都只在容器里面，不可能再漏成窗口（`gui_pyside6/dialogs/deviation_warning_dialog.py`）。
  2. 主窗口状态栏「列头筛选」标签：原来先 `show` 再挂进状态栏，中间那一瞬也是独立窗口；改成先挂后 `show`（`gui_pyside6/main_window.py`）。
  3. 结论条副标题：同样先入布局再定显隐（`gui_pyside6/components/dialog_chrome.py`）。
- **新增回归测试**：`tests/unit/test_stray_windows.py` 6 例——真实主窗口 + 全局事件过滤器，把「没有父窗口、带标题栏的普通控件窗口」当游离窗口抓，连一闪就被收回的瞬时窗口也算；覆盖偏差率预警看板（列全 / 列缺两种形态）、主窗口 30 个看板 / 弹窗入口逐个打开（每个入口前重灌数据、必须真的开出窗口）、主窗口启动本身、结论条副标题。先红后绿：未修复代码上偏差率预警看板冒出的正是报障那 5 个，6 例全红；修复后 6 例全绿。
- **验证**：相关测试 46 例通过。

---

## v44.36 — 修复：变动提醒双击跳不到主表；新增「显示完整订单」

**发布日期：2026-12-12**

- **报障**（裴哥 2026-12-12）：变动提醒跳转主看板或者显示完整订单。
- **根因**：主表 `data_id` 是四段式「工厂|订单日期|流程订单|物料编码」，变动提醒弹窗双击却拿表格里的「日期|流程订单|物料编码」三段拼回去找主表，永远对不上 → 每次都提示「主表中未找到该记录」。即使对上，主表当前筛选把这一行挡住时也只是关掉弹窗，主表里什么也看不到。
- **改动**（`gui_pyside6/main_window.py`）：
  1. **跳转主表**（双击 / 右键「定位到主表对应行」）：用变动记录里完整的 `data_id`，走与其它看板同款的定位 + 联动钻取链路（`locate_row` + `_apply_link_drilldown`，横幅可清除），主表筛到「该订单的该物料」。保证跳过去一定看得见这一行：联动前挂着的「未读/已读」筛选挡住它时本次放开（同车间下钻的做法），仍被别的条件挡住时只按订单 + 工厂 + 物料重建；筛选落定后再把这一行选中。清除联动横幅后原筛选条件原样恢复。
  2. **显示完整订单**（新增按钮 + 右键菜单）：按该条的流程订单打开完整订单视图，数据取该工厂的整片（`live_full_df`），不受主表当前视图与筛选影响；变动提醒弹窗不关闭，看完接着处理下一条。
  3. `_apply_link_drilldown` 新增可选参数 `drop_keys`（缺省不剔除，其它看板行为不变）。
- **新增回归测试**：`tests/unit/test_audit_change_jump.py` 11 例——记录还原（四段 / 三段）、跳转后该行可见且被选中、被「未读/已读」或别的条件挡住时也能跳过去且清除联动后原条件恢复、主表没有该行时的失败反馈、完整订单取该工厂整片数据，以及驱动真实弹窗的双击 / 「显示完整订单」按钮 / 右键菜单。先红后绿：未修复代码上双击后弹窗不关、弹窗里没有完整订单按钮。
- **验证**：相关旧测试 106 例通过；沙箱全量门禁 EXIT=0。

---

## v44.35 — 修复：run_pyside6.bat 闪退——关主窗口后进程残留、占着单实例锁

**发布日期：2026-12-12**

- **报障**（裴哥 2026-12-12）：双击 `run_pyside6.bat`，控制台一闪就没，窗口不出。
- **取证**：有一个残留进程还占着单实例管道 `ZPP011-single-instance`，但它的主窗口早已关闭。新进程连上旧实例、发一个 `ACTIVATE` 后就自行退出（单实例保护的设计），旧实例却无窗可弹。
- **根因**：替代料看板是**无父窗口的独立窗口**。它开着时关主窗口，Qt 不认「最后一个窗口已关」；再关看板时 Qt 发出 `lastWindowClosed` 并请求退出，但未读概览的 `_open_board`（看板的调用方）紧接着把弹窗重新显示出来——这次退出被 Qt 取消。结果主窗口、看板都没了，事件循环继续跑，屏幕上只剩右下角一个很容易被忽略的小窗。真窗口平台与纯 Qt 小实验均已复现；离屏平台此前没测到「看板关后弹窗复活」这一步，所以一开始没抓到。
- **改动**（新增 `utils/app_lifecycle.py`，启动入口 `run_pyside6.py` 接线）：
  1. **关主窗口 = 进程退出**。`MainWindow.closeEvent` 走完发出 `close_accepted`，入口调用 `begin_process_exit`：`quit()` 关掉全部窗口并退出事件循环（含看板的嵌套模态循环）；Qt 6 的 `quit()` 只是「请求」，有窗口拒绝关闭、或 `app.exec()` 没在跑时会失效 → 2 秒后循环还在就 `exit(0)`；再留一个 10 秒退出看门狗（守护线程）兜底。
  2. **单实例改握手**。旧实例收到 `ACTIVATE`：主窗口可见（含最小化）就提到前台并回 `KEEP`；主窗口已不可见（关窗后残留）就回 `QUIT` 并让位退出。新实例只有收到 `QUIT` 才接着启动，否则照旧退出（兼容不回话的旧版本）。`listen` 失败不再静默，报错并以错误码退出（`.bat` 会停住显示原因）。
  3. **去掉触发点**。未读概览 `_open_board`：主窗口已关时不再把自己显示回来。
  4. 管道名可用环境变量 `ZPP011_SINGLE_INSTANCE_NAME` 改写（测试 / 沙箱用，免得占真实锁）。
- **握手时序**：Windows 命名管道里，写完立刻关闭自己这一端，对端有概率读不到这条数据（实测 3 次丢 2 次）。所以发完消息的一端保持连接，直到对端读完并断开——否则「旧实例回 `QUIT` 再退出」的回话会丢，新实例照样白闪。
- **新增回归测试**：`tests/unit/test_app_lifecycle.py` 19 例——新实例侧通知（无实例 / 不回话）、旧实例侧响应（可见回 `KEEP`、最小化还原、已关回 `QUIT` 后让位、对端不断开也到点让位、让位只执行一次）、强制退出与看门狗（守护线程、可撤销、硬退、不拖住正常退出）、`MainWindow.close_accepted`、未读概览恢复显示 / 不复活，以及 4 例走真实启动入口的端到端（看板开着关主窗口、窗口拒绝关闭、残留实例让位、正常运行实例被提到前台）。先红后绿：未修复代码上端到端 `zombie` 场景进程残留（exit 97）。
- **验证**：真窗口平台（沙箱 + 真实启动入口）——报障路径（未读概览 → 查看看板 → 关主窗口 → 关看板）关主窗口当场退出（修复前 6 秒后进程仍在）；残留实例遇新启动回 `QUIT` 并释放锁；沙箱全量门禁 EXIT=0。

---

## v44.34 — 修复：替代料按「净偏差率 + 10% 阈值」判预警——配对后不再被原始偏差率钉在预警/看板里

**发布日期：2026-12-12**

- **报障**（裴哥 2026-12-12）：添加为替代料后不会重算。切工厂把重算结果打回旧快照已由 v44.33 修复；本条是同一次报障里剩下的判据问题。
- **口径**（裴哥 2026-12-12 拍板）：替代料行按**组净偏差率**判偏差率预警；替代料看板只列组净偏差率绝对值 ≥ 阈值的替代料行；其余行照旧看原始偏差率。
- **根因**：判据只看单行原始偏差率。替代料一正一负互相顶替后，原始偏差率不反映订单的真实偏差——实测两种面粉 `−52.87% / +127.29%`，配对后组净偏差率只有 `7.18%`。旧规则下配对后这两行仍计偏差率预警，还因「原始偏差率 > 阈值 或 净偏差数量非零」新进替代料看板（同一对料出现在 27 个订单，一次多出 54 行）。
- **改动**：
  1. `core/threshold_config.py`：新增 `effective_rate_series`（替代料行取组净偏差率，其余取原始偏差率），`dev_alert_mask` 改用它；SAP 除零钳位排除只作用于原始偏差率。
  2. `core/alert_monitor.py`：`filter_alt_alerts` 改为 `|组净偏差率| ≥ 阈值`（阈值留空则读配置）；定时监控的非仅替代料模式同口径。
  3. `gui_pyside6/models/data_frame_model.py`：颜色筛选计划不再手抄一份判据，直接调 `dev_alert_mask`；`classify_row_color_keys` 逐行版同口径。

  主表橙色、KPI、偏差率预警看板、替代料看板、未读队列随之同变。缺「净偏差率(%)」列（裁过列的子表 / 旧数据）时退回原始偏差率，旧行为不变。
- **新增回归测试**：`tests/unit/test_alt_net_rate_criteria.py` 14 例——判据本体、边界（恰好 10%、净偏差率恰为 100% 不当钳位假值、未投料排除仍按行生效）、缺列退回、颜色筛选三方一致、真实 MainWindow 加配对前后预警/看板/橙色行一起变。先红后绿：改口径前 12 例失败，改后全过。
- **验证**：真实数据（`ZPP011_20261201-20261211.xlsx`，7212 行，当前配对）——订单 300557699 偏差率预警 4 → 2 行、替代料看板 2 → 0 行；全表偏差率预警 1002 → 966、替代料看板 255 → 50。退出替代料看板的 205 行分属 100 个组，净偏差率最大 9.26%、中位 1.96%。另有 13 行开始计偏差率预警：它们的组净偏差率确在 10% 以上（多为定额为 0、原始偏差率被钳成 +100% 的行），旧规则只报了组里的另一行。py_compile + pyflakes 零新增；沙箱全量门禁 EXIT=0。

---

## v44.33 — 修复：添加为替代料后「不会重算」——切工厂把重算结果打回旧快照

**发布日期：2026-12-12**

- **报障**（裴哥 2026-12-12）：添加为替代料后不会重算。
- **取证**：12:31:58 配对落盘且主表已算出净偏差（`10000042 ↔ 10000000` 在订单 300557699 内两行均为 `212.46 / 是`）；12:33:38 切了一次工厂（`config/ui_state.json` 被改写）；随后两行被打回添加前的 `-1043.21 / 1255.67 / 否`。
- **根因**：`analysis_controller.factory_data` 是「分析完成那一刻」按工厂切好的快照。替代料重算（`recalculate_net_offset`）只改主表当前显示的那一片、不回写缓存；切工厂（`data_controller._on_factory_changed`）又从缓存回填主表——刚算好的结果被旧快照覆盖。同一根因连带两处：
  - 看着单厂视图加配对，其他厂订单里的同一组料根本没重算；
  - 快照切在自动已读之前，之后落在主表上的已读标记切一次工厂即丢失。
- **改动**（口径：主表这一份数据永远是它所显示范围的最新状态）：
  1. `data_controller` 新增 `_sync_factory_cache` / `live_full_df` / `commit_full_df`，切工厂前先把主表当前这一份写回按工厂缓存；
  2. 替代料重算一律按**全量**算（主表是单厂切片时补齐其他厂），算完按工厂重新切分缓存（空配对分支同）；
  3. 分析收尾把整份 `processed_df` 铺到主表时置 `_view_factory = None`，收尾切厂以它为准重新切分缓存。

  切工厂本身仍不做任何规则重算（v44.05「切厂 = 换视图」口径不变）。
- **新增回归测试**：`tests/unit/test_factory_cache_sync.py` 8 例——加配对后切三个工厂结果不回退、单厂视图加配对覆盖其他厂、删配对各视图一致、「全部」里删光的行不被切厂复活、就地已读标记跨切厂存活、分析收尾的规则标记进单厂视图、重算读全量并回写缓存的契约。先红后绿：修复前即失败，修复后全过。
- **验证**：真实数据探针（`ZPP011_20261201-20261211.xlsx`，7212 行，真实 MainWindow 走核对弹窗添加流程）——添加后切「全部 / 食品厂 / 饮料厂」，两行均保持 `212.46 / 是`，切厂后已读标记不再丢；py_compile + pyflakes 相对基线零新增；沙箱全量门禁 EXIT=0。
- **顺带纠正**：v44.32 条目此前误排在 v44.31 之后，`VERSION_HISTORY[0]` 实为 v44.31（窗口标题、标题栏、报告与审核证据记的版本号因此停在 v44.31）；自本次起恢复「最新版本在索引 0」，本文件同步调整为最新在前。

---

## v44.32 — 修复：任务栏刷出大量 ZPP011 小窗口（控件重建泄漏）

**发布日期：2026-12-12**

- **报障**：点击 ZPP011 后小窗口一个叠一个，任务栏 160×28 级小窗口堆满（12 个可见顶层窗口、无 owner）。
- **根因**：筛选 / 半成品分类 / 参数 / 导入预览等控件在**高频重建**时走 `takeAt→setParent(None)→deleteLater`。`setParent(None)` 立刻让旧控件变成独立顶层窗口（默认标题 ZPP011、进任务栏），`deleteLater()` 延迟到下一事件循环才销毁——每批重建一拍内这批顶层窗口就堆满任务栏；v44.22 已修 filter_panel/semi_content/tag_multi_select/rule_preview_widget，但 `auto_read_rule_dialog`（_clear_params）与 `import_wizard_dialog`（mapping_widgets）残留裸 `deleteLater()` 未一并清理，构成残余泄漏点。
- **改动**：统一纪律——所有高频重建点改为 `setParent(None) → hide() → deleteLater()`；其余保持 v43.147 / v44.17 原写法。
- **验证**：py_compile + pyflakes + pytest 全量（942 passed）+ F01 闭合自检 + GUI 冒烟（offscreen 16 项）端到端 PASS；沙箱干净克隆中完整门禁 EXIT=0，修复前后未破坏既有行为。
- **补记**：提交 `ed2be31` 时本版本的 `version_history.py` 条目漏了收尾引号（未闭合字符串），导致 `main_window` 导入即崩、程序无法启动；`392aa4a` 已修正，并对全树 348 个 `.py` 重新 `py_compile` 确认 0 处语法错误。当时门禁跑在写该条目之前，并未覆盖到这个错误。

---

## v44.31 — 修复：未读概览数字不实时/回跳（主表两份数据分叉根治）

**发布日期：2026-12-12**

- **报障**（裴哥 2026-12-12）：未读概览没有实时更新。
- **根因**：主表存在两份数据——`source_model`（实际显示）与 `view_model.df`。标记已读的两类管道各改各的：
  - A 类（`mark_rows_read_by_ids` / 变动提醒弹窗 `_sync_main_read_status` / `audit_controller.batch_mark_read`）：只改 `source_model`，不回写 `view_model.df`；
  - B 类（替代料/偏差率预警看板的 `_sync_main_df`）：读 `view_model.df`、改完整表 `setDataFrame` 推回 `source_model`。

  offscreen 探针实测：A 标 5 行后 B 一推，A 的标记被旧副本整体冲掉——概览数字回跳/不实时。这正是 `_get_master_df` 注释里记载过的「两份分叉」隐患的写入侧。
- **改动**（两端堵口）：
  1. A 类三处标记后同步回写 `view_model.df`；
  2. B 类两处（`alert_dialog` / `deviation_warning_dialog` 的 `_sync_main_df`）改读唯一权威副本 `_get_master_df()`（source_model 优先）。
- **新增回归测试**：`tests/unit/test_master_df_sync.py` 2 例——A 标记 → B 推回 → 标记存活 + 弹窗计数就地刷新（含 v44.06 变动提醒掩码排除隔离区行的口径断言）；AI 审核标记 → 看板推回不复活。
- 验证：py_compile + pyflakes 零新增；相关测试 11 例全过；全量门禁见提交说明。

---

## v44.30 — 修复：变动提醒把「已提醒未处理」当新变动，重复弹、重复写历史

**发布日期：2026-12-12**

- **口径**（裴哥 2026-12-12 拍板）：同 (data_id, field) 上一条历史 old/new 完全相同 → 「已提醒未处理」，行仍翻未读、仍在变动提醒看板，但不重复写历史、不重复计入提醒；old 或 new 任一不同 → 新变动，照常留痕并提醒。重新标已读后基线更新，行为不变。
- **取证**：`deviation_history` 50,555 条里 54%（27,416 条）是重复记录；同一行同一字段连续两次标记中 67% 前后值完全相同。根因三层：
  1. 翻未读不落库、库里基线停在旧值，每次分析都重新算出同一批差异，系统没有"这条已提醒过"的记忆；
  2. 旧去重实现（v43.x）被 `get_deviation_history_batch` 的查询层打断——`_chunked_load` 按第一列 data_id 折叠结果，每行最多留一条（且 DESC 遍历被覆盖，留下的还是最旧一条）；
  3. 落库 `str(None)` 把缺失旧值存成字符串 `'None'`，读回与 None 比对永远不等。
- **改动**：
  1. `core/read_status.py`：重写 `get_deviation_history_batch`（按 (data_id, field) 取 MAX(id) 那条）；`_norm_store` 落库 None→NULL；单条/批量落库带防重护栏（批量返回实际写入序号）。
  2. `read_status_service.py`：`restore_read_status` 与同会话重算两条路径都只对**新变动**发提醒/留痕；新增 `_post_audit_new` 列；无新变动时记 info 日志「变动提醒：无新变动（已提醒未处理 N 条）」。
  3. `get_audit_changes` 每条带 `is_new`；变动提醒弹窗表格加「状态」列（新变动 / 已提醒未处理）。
- **新增回归测试**：`tests/unit/test_change_alert_new_only.py` 9 例（core 去重 6 + 服务层 3：首报新变动 / 同数据二报不再计 / 继续变重新计）。
- 验证：变动检测相关测试 34 例全过；全量门禁见提交说明。真实库首次运行时，历史遗留的 `'None'` 旧值记录可能一次性补一条 NULL 形态记录，其后去重生效。

---

## v44.29 — 修复：提交通前门禁在本机不可运行（解释器硬编码）

**发布日期：2026-12-12**

- **现状**：`tools/pre_push_gate.py` 的 `PYFLAKES_PY`/`TEST_PY` 默认值硬编码两台旧机器的绝对路径（`.workbuddy envs/default` 与 `hermes-agent\venv`）。本机 hermes venv 已不存在 → ③pytest、④F01 闭合自检、⑤GUI 冒烟三个环节直接崩。这正是《ZPP011_优化方案_20261128.md》方向二点名的「换机即崩」隐患，本次落地修复。
- **改动**：两个解释器默认改为 `sys.executable`（当前解释器）；`ZPP011_PYFLAKES_PY` / `ZPP011_TEST_PY` 环境变量覆盖保留，多环境机器行为不变。
- **配套**：本机开发环境补装 `pytest-cov 7.1.0` / `pytest-mock 3.17.0`——此前 `pytest.ini` 的 `--cov` 参数让 `python -m pytest tests/` 直接报错，README 的测试命令在本机不可用。
- 验证：git 克隆沙箱（用户目录重定向）里跑修复后的完整门禁，五环节端到端 PASS。

---

## v44.28 — 修复：文件夹监控把 Excel/WPS 锁文件当数据文件，空转刷日志

**发布日期：2026-12-12**

- **报障**：正主文件在 Excel 里打开期间，日志每 ~24 秒重复一轮「📥 监控到新文件 → ⚠️ 文件仍被占用，暂未加载：`~$ZPP011_….xlsx`」（实测 2026-12-11 日志 78 次，09:55~10:26 不间断）。
- **根因**：`~$` 开头是 Excel/WPS 打开文件时的 owner 锁文件，与正主文件同名同后缀、且打开期间 mtime 最新。`_scan_monitor_dir` 只取「mtime 最新的一个」，锁文件永远排第一：排队 → 被占用重试 6 次 → 放弃 → 下一轮再来；正主文件被永久遮住排不上。
- **改动**（`gui_pyside6/controllers/file_monitor_controller.py`）：`_is_monitor_accepted_file` 对 `~$` 前缀直接返回 False；正主文件的占用重试逻辑不动。v43.388 的 `mark_file_loaded` 指纹机制管「同一文件重复提示」，管不到锁文件这个不同路径，两者互补。
- **新增回归测试**：`test_file_monitor_controller` 3 例（`~$` 被过滤器拒绝 / 锁文件永不排队不刷日志 / 锁文件存在时正主文件照常排队）。
- 验证：py_compile + pyflakes 0 issue；该测试文件 8/8 通过。

---

## v44.27 — 性能：替代料明细（Sheet2）构建提速约 230 倍，单次分析 25~70 秒 → 1 秒量级

**发布日期：2026-12-11**

- **取证**：应用日志 31 次分析记录里，「Sheet2-替代料明细」一步每次占总耗时 96%~99%（11-28：54.5s 中占 53.2s；12-11：24.7s 中占 24.1s）。数据量翻倍耗时也翻倍，但配对表运行时只有 74 条——瓶颈不在数据量，在循环结构。
- **根因**：v43.225/v43.233 两轮优化只缩小了订单集合，循环体仍是「每个订单 × 每个物料组 × 3 次 pandas 布尔过滤」。替代料物料多为常见料，目标订单几乎等于全量订单：实测 6,716 行 / 1,164 订单 / 74 组配对下 291 订单 × 64 组 = 18,624 次组合、5.6 万次 pandas 调用 ≈ 19.5 秒，全部耗在 pandas 调用开销上。
- **改动**（`analysis/excel_builder/sheet2_alt.py`）：匹配主循环改「反查表 + 逐订单一次线性扫描挂桶」。①建表阶段对每个**不同的**物料描述/编码一次性判定其精确/包含/编码包含的配对物料（`_exact_desc`/`_sub_desc`/`_sub_code` 三张反查表）；②每订单一次线性扫描把行号挂到 `{物料: (精确行, 包含行, 编码行)}` 桶；③取行按 精确→包含→编码 取第一个非空桶首行。语义逐条保持：三级匹配、组内 `iloc[0]`（df 行序）、自配对守卫（v43.168 原判据）、1 对多、净偏差口径、组号顺序全部不变。
- **等价性验证**：新旧实现（git HEAD 原版动态加载）对真实数据输出逐格一致（116 行 `alt_df.equals` + `alt_order_mat` 集合相等）；5 组边界用例（同订单重复行自配对、编码列 NaN、空串描述、三级降级、订单号 int/str 混型）全部一致。基准：19.51s → 0.085s（232 倍）。
- **兼容性细节**：pandas 3 起 `astype(str)` 对 NaN 保留缺失值不再转 `'nan'` 串，编码反查表只对 str 实例建键，与原 `.str.contains(na=False)` 行为一致（有专项等价用例覆盖）。
- **新增回归测试**：`test_sheet2_worst_case_pairing_performance`（100 订单 × 10 组全命中最坏情形 <2s，旧实现跑不进该阈值）。
- 验证：py_compile + pyflakes 零新增；全量 pytest 927 通过；F01 闭合自检通过；GUI 冒烟 25/25 通过（pytest/F01/冒烟在隔离副本环境执行）。

---

## v44.22 — 修复：任务栏堆满「ZPP011」小窗口（控件泄漏）

**发布日期：2026-12-02**

- **报障**（裴哥 2026-12-02 09:06）：任务栏一排 N 个 160×28 的 ZPP011 小窗口（枚举 PID 实测 12 个可见顶层窗口，类 `Qt663QWindowIcon`，默认标题 "ZPP011"，无 owner）。
- **根因**：多处筛选控件重建走 `takeAt → setParent(None) → deleteLater`：`setParent(None)` 立刻把旧控件变成独立顶层窗口（进任务栏），`deleteLater` 要等下一拍事件循环才销毁。半成品分类按钮在筛选/数据刷新时高频重建，每批放出一拍可见的顶层小窗口堆满任务栏。v44.17 已修 `filter_panel`/`semi_content` 两处，本次补齐其余 5 处同款写法。
- **改动**（均在 `setParent(None)` 与 `deleteLater()` 之间插 `hide()`，带 v44.22 注释）：
  1. `dialogs/alert_dialog.py:535` 半成品筛选复选框重建
  2. `dialogs/alert_dialog.py:678` 同类重建第二处
  3. `dialogs/deviation_warning_dialog.py:774` `_build_semi_buttons`（每次数据/筛选变化都重建，最高频）
  4. `widgets/tag_multi_select.py:362` `_clear_host` 清 chips
  5. `widgets/rule_preview_widget.py:106` `remove_row`
- 验证：py_compile + pyflakes + 全量门禁 + GUI 冒烟通过；已堆积的运行时残留重启程序即清掉。

---

## v44.21 — 修复：加替代料后已读记录被翻成未读（回归 bug）

**发布日期：2026-12-01**

- **报障**（裴哥 2026-12-01 20:09）：完整订单弹窗里加替代料配对（v44.20 入口）后，重算净偏差 → `restore_read_status` 的 v43.380 净偏差基线比对把「净偏差变了」误判为审核后数据被改动 → 已读替代料行翻成未读 + 进变动提醒。净偏变化是程序按替代料抵扣算的，不是源数据被改，不该翻未读。
- **改动**：
  1. `read_status_service.restore_read_status` 新增 `check_net_change` 参数（默认 `True`，**导入路径行为完全不变**：源数据重导入后净偏差真变了仍翻未读）；`False` 时跳过净偏差变更检测，实际数量/备注原因/产量三项检测不动。
  2. `export_controller.recalculate_net_offset` 两个分支（空配对 / 有配对）改传 `check_net_change=False`——重算只改净偏差列，已读保持已读。
- **新增回归测试**：`tests/unit/test_recalc_net_no_unread_flip.py` 3 例（默认口径钉死不变 / 重算路径保持已读 / 实际数量真改仍翻未读）。
- 验证：3 例回归 + 全量门禁通过。

---

## v44.20 — 完整订单弹窗：添加替代料入口 + 订单类型列

**发布日期：2026-12-01**

- **场景**：弹窗里对照出同订单的替代料两行（如 10000123 益海金融专用油脂 ↔ 10000147 欧洲混合植物油脂），就地建配对，不用回主表选两行右键。
- **改动**：
  1. `full_order_dialog` 底部加「➕ 添加为替代料配对（选中2行）」：本表选中恰好 2 行且物料编码不同 → 提取 (工厂, 编码, 名称)（候选兜底与主表右键入口同口径）；已在 `alt_pairs.json` 配对的 → 拦截不重复写；否则走 `alt_controller.show_add_from_rows_dialog` 既有核对弹窗（交换 A/B + 添加写库），成功 toast。
  2. 表格展示列新增「订单类型」（主表既有列名，ZPFX/ZPxx，行上如实展示，左对齐）。
- 验证：`test_full_order_dialog` 12 例（含新增 4 例）通过。

---

## v44.19 — 完整订单弹窗横幅显示物料名称（名称+编码）

**发布日期：2026-12-01**

- **改动**：`FullOrderDialog.__init__` 新增 `target_name` 参数——横幅有名称时显示「白砂糖（60000001）」式样，无名称回落纯编码；判定口径不变（仍按物料编码匹配）。`main_window._show_full_order` 取物料名称（候选兜底 物料名称/物料描述/物料）传入弹窗。
- 验证：`test_full_order_dialog` 8 例（新增横幅名称断言）+ offscreen GUI 冒烟 25 项通过。

---

## v44.18 — 主表右键「查看完整订单」（全组件口径，纯查看）

**发布日期：2026-12-01**

- **业务场景**：某订单+物料没有耗用数据时，分不清是"漏投"还是"本来就不用投"。SAP 导入的是订单全组件行，按「流程订单」拉出该订单全部物料行对照即可判定。
- **改动**：
  1. 新增 `dialogs/full_order_dialog.py`：`FullOrderDialog`（结论横幅 + 物料行表格 + 口径标注；目标物料命中行黄色高亮；按 `流程订单` 列分组，缺失时回退 `data_id` 4 段式；列名走 `data_frame_model` 同款候选兜底）。横幅判定：目标物料在清单且定额>0 → 漏投嫌疑（绿）；定额=0 或不在清单 → 不用投（蓝）。
  2. `main_window._show_context_menu` 查看区新增「📜 查看完整订单」条目 + `_show_full_order(row_data)` 转发。
- **口径边界**：本视图 = 本次 SAP 导入范围内该订单的物料行，导入范围外的行不显示（弹窗底部有标注）。
- 验证：py_compile + pyflakes 通过 + 新增 7 例单测 + offscreen GUI 冒烟 25 项通过。

---

## v44.17 — 变动提醒「旧值缺失」占位符（数据缺失 ≠ 故障）

**发布日期：2026-12-01**

- **背景**：净偏差基线（`snapshot_net_qty`）v43.380 才引入，本机 `audit.db` 中约 80% 历史已读记录无基线。无基线 / 首次录入的行走兜底分支 `old_value=None`，弹窗与导出显示空白，易被误读为程序故障。
- **改动（仅显示层，`main_window._show_audit_changes_dialog`）**：
  1. 弹窗填表：旧值为 `None` → 显示 `(无旧值)` 占位（新值保持空）。
  2. 导出 xlsx：旧值为 `None` → 写 `(无旧值)`，与弹窗同口径。
  3. 弹窗顶部提示语补一句：「旧值列显示"(无旧值)"表示该记录无基线快照或为首次录入，属数据缺失而非故障」。
- **数据源不动**：`get_audit_changes` 的 `old_value=None` 语义保持原样，排序 / 标记已读等下游逻辑不受影响。
- **连带清理**：`shells/unread_dashboard.py` 移除 e2bb73b 筛选迁移遗留的未用导入 `QGroupBox`/`QVBoxLayout`（gate 动态基线拦截项）。
- 验证：py_compile + pyflakes 通过 + offscreen GUI 冒烟 25 项通过 + 全量 pytest 912 passed。

---

## v44.16 — 看板「列顺序设置」对话框 + 两处 UI 体验修复

**发布日期：2026-11-28**

- **列顺序设置（方案 B）**：针对「列多时拖表头不准」，新增 `dialogs/column_order_dialog.py`（全部列 + 上移/下移/置顶/置底 + 恢复默认，确定后持久化）。看板侧 neg/pos 走 `BaseBoardContent`、semi 走 `SemiContent`，各挂「列顺序」按钮 + `board_layouts.json` 读-改-写；主表走 `column_controller._open_column_order_dialog`（复用既有 `__order__` 落盘，与隐藏/显示列对话框互不冲突）。
- **任务栏堆积修复**：回收看板 QDialog 的最小化按钮（v43.336 曾给 26 个顶层弹窗统一加 `WindowMinMaxButtonsHint`，Windows 上带最小化按钮的顶层窗口各占一个任务栏按钮；看板非模态多开导致任务栏被「ZPP011」刷屏）。`_present_board` 现只保留最大化。
- **筛选日志降噪**：`_on_filter_panel_changed` 加 `_last_filter_log` 去重，只在筛选条件真正变化时打 debug。
- 验证：列控制器 6 例、看板回归 75 例、弹窗门禁 69 例全绿 + offscreen GUI 冒烟 25 项通过。

---

## v44.15 — 看板架构去重 + 死代码清理（技术债专项）

**发布日期：2026-11-28**

### 🗑️ 死代码清理（-5127 行）
- **删除看板旧架构死代码簇**：`dashboard_manager.py`（ARC-003 拆分前旧副本，应用侧零引用）+ `NegLoss/PosLoss/Semi` 三个 `DashboardDialog`（自 v43.334/335 迁 `DashboardShell + Content` 后即零引用）+ 2 个死测试，共 4708 行。核验确认这些是应用侧零引用的死代码，整簇删除。
- **连带更新** 3 个按文件路径引用死代码的测试（`test_locate_row`/`test_drill_workshop`/`test_design_tokens`）+ `board_visual.py` 过时 docstring。
- **根目录残留清理**：归档 14 个一次性产物/调试脚本到 `_archive/`、删 `backups/` 快照 8.5MB、`nul` 残骸、pytest 生成物（htmlcov/.pytest_cache 等）与 7 天前旧日志。

### 🏗️ 看板 Content 去重（neg/pos 接入 BaseBoardContent）
- **新增 `widgets/base_board_content.py`**：把 neg/pos 两看板 45+ 共通方法（筛选 mask / 表格交互 / 已读与隔离同步 / 导出 / 列头筛选）上提基类，看板差异收口在唯一抽象点 `_core_mask(df)`。
- **`NegLossContent` 1320 → 62 行**、**`PosLossContent` 1343 → 95 行**，只保留各自核心口径（负损 实际<定额 / 正损 实际>定额且定额>0）+ 专属控件的钩子实现。
- **新增钩子**：`_extra_filter_terms`（额外筛选维度，承载 pos 偏差数量分档）、`_status_message`（状态条文案）、净偏差数量 300ms 防抖（`_schedule_apply`）。
- **semi 看板经评估保持独立**：与 neg/pos 差异本质性（投料状态主轴、不同级联公共件、不同状态条范式），强行统一是伪抽象。

### ✅ 验证
- 每阶段 `py -3.11` 全量 pytest 912-913 passed / 0 failed + GUI 冒烟 25 项通过。

## v44.14 — 修复变动提醒数值列排序错乱（负数/小数按字符串排）

**发布日期：2026-11-24**

### 🔧 修复
- **变动提醒「净偏差数量(后)」等数值列排序错乱**（裴哥 2026-11-24 截图：升序结果 `13.37 → -134.84 → -138.92 → -18.19 → -20.48 → -213.4 → 23.64 …`，负数正数混排）。根因：v44.13 加的列头排序走 QTableWidget 默认字典序，而 `_populate` 把数值写成字符串（`str(float)`），字典序下负号/小数点必然乱。
- **修法**：模块级新增 `_NumericSortItem(QTableWidgetItem)`，重写 `__lt__`——两边都能转 float 就按数值比，转不了（备注变动时「旧值/新值」是文字）回退字符串比；**显示文本原样保留**，不冒浮点长尾。`_populate` 的 4 个数值列（旧值/新值/净偏差前/净偏差后）改用该类，日期/车间/订单/物料/变更字段等文本列保持原样。v44.13 的排序 handler 无需改动（`sortItems` 自动走 item 的 `__lt__`）。
- 实测复刻截图数列与字符串排序逐位一致（确认根因）；自定义 `__lt__` 后数值列正确升序（`-213.4 → -138.92 → -134.84 → … → 13.37 → 23.64 → 256.0`），文本混合回退字符串，显示文本不变。

### ✅ 验证
- 新增 `tests/unit/test_audit_changes_num_sort.py` 回归用例。
- py_compile + pyflakes + 全量 pytest + GUI 冒烟 25 项通过。

## v44.13 — 修复变动提醒弹窗表格不能排序

**发布日期：2026-11-24**

### 🔧 修复
- **变动提醒弹窗点列头没有反应、表格不能排序**（裴哥 2026-11-24）。根因：本项目 PySide6/Qt6 下 `QTableWidget.setSortingEnabled(True)` 的内部「sectionClicked → 自动排序」连接不可靠——项目里其他表格（未读看板、替代料、偏差率预警、隔离区等）都靠显式连接绕过，唯独变动提醒弹窗只调了开关没接信号。
- **修法**（`gui_pyside6/main_window.py` 的 `_show_audit_changes_dialog`）：显式连接 `header.sectionClicked` → 自管 handler（同列切换升/降、换列重置升序 → `table.sortItems()` + `setSortIndicator` 画箭头）；排序状态存闭包，`_populate` 重填表后（标记已读刷新/筛选）恢复排序。`QTableWidget.sortItems` 整行移动，`Qt.UserRole` 存的 remaining 索引跟随 item，双击定位/标记已读不错位（offscreen 实测确认）。
- 数值列（旧值/新值/净偏差前后）按字符串排序，与项目其他表格一致。

### ✅ 验证
- py_compile + pyflakes + 全量 pytest + GUI 冒烟 25 项通过。
- offscreen 实测：显式连接后点击列头升降序切换正确、UserRole 跟随 item 移动。

## v44.12 — 修复所有浮层搜索框打不进中文（Qt.Popup 未激活）

**发布日期：2026-11-23**

### 🔧 修复
- **所有面板/浮层的搜索框一直只能打英文和拼音**（裴哥 2026-11-23 报障，源码版 `python run_pyside6.py`，一直如此）。根因：Windows 下 `Qt.Popup` 类型浮层默认**不被激活**，中文输入法候选框不弹出，键盘事件绕过 IME 直接落到 `QLineEdit`，于是只能敲出拼音字母/英文。
- v43.251 曾试图修这个问题，但只设了 `WA_InputMethodEnabled` + `setFocus`——属性对、焦点对，**唯独没激活窗口**，所以一直没真正生效。
- **修法**（Windows 下 Qt.Popup + QLineEdit 公认解法）：三处浮层在 `popup.show()` 后补 `popup.activateWindow()`；有搜索框的再连 `search.textEdited` → 激活一次，避免「删空后重新输入又打不进中文」。
  - `gui_pyside6/controllers/column_controller.py`：主表列头筛选浮层（含空值兜底浮层）。
  - `gui_pyside6/utils/column_filter.py`：各看板对话框共用的列头筛选浮层（含空值兜底浮层）。
  - `gui_pyside6/widgets/tag_multi_select.py`：多选下拉搜索浮层。
- 左侧筛选面板的内嵌 `QLineEdit`（流程订单号、备注关键词等）不是 Popup，本就不受此坑影响，未改。

### ⚠️ 验证边界
- py_compile + pyflakes + 全量 pytest + GUI 冒烟 25 项通过（代码层）。
- **真机 IME 效果无法在 offscreen 环境验证**（offscreen 不加载 Windows 输入法），需裴哥在真机搜索框敲中文、确认候选框能弹出并上屏。

## v44.11 — 修复变动提醒「净偏差数量(后)」虚高（重复计入变更增量）

**发布日期：2026-11-23**

### 🔧 修复
- **变动提醒的净偏差与主表不符**（裴哥 2026-11-23 报障，实测样例：杏仁片 2026-11-05 / 300525247 / 40000060，定额 196.632、旧实际 120→新实际 210）：主表净偏差数量 <code>13.37</code>（=210−196.632），变动提醒导出写 <code>103.37</code>，虚高 <code>90</code> = 变更增量 210−120。表头无错位，差异只在净偏差(后)一列。
- **根因**：`gui_pyside6/services/read_status_service.py` 两处 v43.401/402 补偿逻辑——实际数量变动时，在主表当前净偏差上再加「新实际−旧实际」。当年是为「SAP 重导后偏差数量源表列没跟着变」补增量；如今 analyzer 已重算净偏差列（主表值本就反映新实际），补偿变成**重复计入**。
- **修法**：净偏差(后)直接取主表当前净偏差（<code>cur_nq</code> / <code>_n_new</code>，唯一真源），不再加增量；净偏差(前)保留——有基线快照用快照（样例 −76.63，=120−196.632），老数据无基线且实际变动时用「当前净值−变更量」反推。<code>get_audit_changes</code>（弹窗/导出唯一数据源）与 <code>detect_and_notify_changes</code>（同会话重分析）两条路径口径统一。
- 修复后样例：前 −76.63 → 后 13.37，差值正好等于变更量 90，与主表一致。

### ✅ 验证
- 新增 `tests/unit/test_audit_changes_net_qty.py`：实际变动行后值=主表净偏差、前值反推、有基线用基线、净偏差单独变动、非实际变动字段不加增量等回归。
- 全量 pytest 通过；GUI 冒烟 25 项通过。

## v44.10 — 「无备注预警」「中间地带明细」补净偏差数量列

**发布日期：2026-11-20**

### ✨ 改进
- **两张逐行明细表补上「净偏差数量」列**（裴哥 2026-11-20：净偏差数量很重要，24 张导出表里只有这两张缺它）：列位置紧跟「偏差数量」之后、「偏差率」之前，列宽同步加宽。
- **口径与「异常预警 / 完整偏差明细」完全一致**：替代料组行按 (流程订单, 物料编码) 查同一张 <code>net_offset_map</code> 取组净偏差；非替代料行 = 偏差数量（毛口径）。分析管道内部用隐藏定位键列查表，写 Excel 时按表头白名单排除，不落表、不改行数、不改既有列顺序。
- **GUI 看板侧说明**：未读 / 负损 / 替代料 / 偏差率预警 / 未投料 / 半成品 / 正损 / 主表 / 隔离区等看板此前已全部带净偏差数量筛选，本次仅补齐导出表，GUI 无行为变化。

### ✅ 验证
- 新增 <code>tests/unit/test_sheet_net_qty.py</code> 4 例：builder 键列生成 / 查表命中取组净偏差 / 未命中回退毛口径 / 空表与缺键列兜底。
- 全量 pytest 通过；GUI 冒烟 25 项通过。

## v44.09 — 自动隔离「偏差数量」条件改按净偏差数量判定

**发布日期：2026-11-20**

### 🔧 修复
- **规则中心 · 自动隔离的「偏差数量」条件改用「净偏差数量」列**（裴哥 2026-11-20）：偏差数量是毛口径（实际 − 定额），替代料抵扣后净偏差数量可能转正——净值为正的行不该进隔离区。列探测优先级改为：净偏差数量 → 偏差数量 → 偏差量 → 差异数量；缺「净偏差数量」列的旧数据路径自动回退毛口径，行为不变。
- 规则编辑弹窗条件名、命中预览规则摘要、筛选器标签同步改为「净偏差数量」。
- 当前 5 条规则的该条件均未启用，本次改动不改变现有命中结果；启用后即按净口径判定。

### ✅ 验证
- 新增 2 例回归：净口径优先命中（毛口径 −5 / 净值 0.5 → 命中）/ 缺净列回退毛口径。
- 影子预览金矿 21 例全过；全量 pytest 通过；GUI 冒烟 25 项通过。

## v44.08 — 修复未读看板「筛未读混出已读行」

**发布日期：2026-11-20**

### 🔧 修复
- **未读看板首次打开默认筛选不生效**：筛选器显示「已读状态=未读」，表格却装入全量行（已读 ✓ 与未读 ○ 混杂）。根因是 <code>set_data</code> 在 <code>_initializing</code> 守卫期内调用 <code>_apply_default_filter</code>，而 <code>_apply_filter</code> 首行守卫直接 return，首次筛选成空操作。现改为先解除守卫再应用默认筛选；未读为 0 时按既有设计回退「全部」并在下拉中如实显示。
- **负损看板同款初始化次序问题**一并修复。
- **负损看板级联下拉静默失效**：<code>_replace_combo_items</code> 自 v43.175 起被按 6 参调用、定义只有 4 参，每次筛选后级联刷新抛 TypeError 被吞——表格能刷新，但物料类型/车间/单位下拉选项不级联。已对齐为 4 参调用。
- **负损看板构建筛选器崩溃隐患**：清空抽屉布局时 <code>child.widget()</code> 不判 None（布局含 spacer 即 AttributeError），已补判空（与未读看板同款保护）。

### ✅ 验证
- 新增 <code>tests/unit/test_board_default_filter.py</code> 3 例：未读默认只显未读行 / 全已读时回退「全部」且只显分类行 / 负损看板同款。
- <code>tests/unit</code> 全量通过；GUI 冒烟 25 项通过。

## v44.07 — 未读看板支持「标记已读」

**发布日期：2026-11-20**

### ✨ 改进
- **未读看板新增「选中标记已读」**：点行高亮选中（Ctrl/Shift 可多选），一键把选中行标为已读；未选行时状态条提示。
- **新增「全部标记已读」**：把当前筛选出的所有未读行一次标完，弹确认框防误触；点取消不动任何数据。
- **走既有已读管道**：<code>mark_read_batch</code> 写库（is_read=1 + 当前值快照基线，防止重导后被重新翻成变动提醒）→ 主表 <code>_read=1 / _read_source='manual'</code> 同步 → 未读概览弹窗与审核队列徽标实时刷新。
- **看板就地刷新**：标完 KPI 未读计数下降、未读视图下已标行消失、已读来源列记「手动」，不重置已设筛选条件。

### ✅ 验证
- 新增 <code>tests/unit/test_unread_board_mark_read.py</code> 7 例：主窗口标记管道 3 例（写库调用 / 主表同步 / 未命中返回 0）+ 看板交互 4 例（全标 / 取消 / 仅选中行 / 无选中不动作；data_service 打桩不写真库）。
- <code>tests/unit</code>：801 passed / 2 skipped / 4 xpassed。

## v44.06 — 变动提醒默认不含隔离区/替代料 + 导出表头修复

**发布日期：2026-11-20**

### ✨ 改进
- **变动提醒默认口径收窄**：已在隔离区（<code>_quarantined==1</code>）或替代料（<code>core.threshold_config.substitute_mask</code> 命中）的行，不再进入变动提醒弹窗与导出——这类行走隔离区 / 替代料流程，混在变动提醒里容易被误审核。典型场景：纸箱原本无负损，改产量后净偏差数量转负 → 应进隔离区，不再挂在变动提醒。
- **未读概览同步**：「变动提醒」未读计数与弹窗同源同口径（<code>dashboard_controller._unread_audit_masks</code> 同步排除），弹窗条数与概览数字一致。
- **KPI 不变**：「审核后变更」仍按 <code>_post_audit_changed</code> 原口径统计。

### 🔧 修复
- **变动提醒导出表头错位**：4 段 data_id（工厂|日期|流程订单|物料编码）下，导出表的「日期」列取到工厂名、「流程订单」列取到订单日期、「物料编码」列取到流程订单号（真正的物料编码丢失）。现与弹窗表格使用同一套拆段逻辑：4 段取第 2~4 段，3 段旧格式取第 1~3 段。

### ✅ 验证
- 新增 <code>tests/unit/test_audit_changes_scope.py</code> 4 例：隔离区/替代料行排除、已读行排除、缺判据列不误伤、未读概览掩码与弹窗同口径。
- <code>test_audit_queue_badge.py</code> 7 例按 v44.06 口径更新（隔离区行不再进变动提醒掩码）。
- <code>tests/unit</code>：794 passed / 2 skipped / 4 xpassed。

## v44.05 — 切工厂只换视图，不换规则、不重跑

**发布日期：2026-11-19**

### 🔧 修复
- **点一下分工厂就把规则换掉**：标题栏切换原先调 <code>remember_factory()</code> → 写 <code>config/factory.json</code>，等于把自动已读 / 自动隔离 / 阈值整套配置切到该厂那份。现在只写 <code>config/ui_state.json</code>（纯视图偏好），规则继续读共享配置——默认就是按「全部」规则跑一遍。
- **「上次看的厂」照旧恢复**：<code>pick_startup_factory</code> 改读视图偏好；选「全部」会清掉偏好，下次启动回到全部。
- **显式启用某厂配置仍然可用**：环境变量 <code>ZPP011_FACTORY</code> 或 <code>python -m core.factory_context --use 1101</code>；这才是真正换配置文件的操作。

### ✅ 验证
- <code>test_factory_context.py</code> 34 例：视图偏好与规则命名空间拆开的断言（切厂后 <code>current_factory()</code> 仍为 default、<code>resolve_config</code> 仍返回 None）。
- 新增 <code>test_factory_switch_no_rerun.py</code> 4 例：切厂函数中不含任何规则重算调用；工厂切片天然带 <code>_read</code>；自动已读只在分析收尾对整份 df 跑一次。
- <code>tests/unit</code>：790 passed / 2 skipped / 4 xpassed。

## v44.04 — 看板默认口径：非隔离区 + 非替代料

**发布日期：2026-11-19**

### ✨ 改进
- **偏差率预警看板**：<code>隔离区</code> / <code>替代料</code> 两个筛选默认从「全部」改为「否」，打开即默认不含隔离区、不含替代料的行；需要看全量点「全部」。
  - 替代料判定的 <code>no</code> 分支由 <code>==“否”</code> 改为 <code>!=“是”</code>：列值为空（旧数据、手工拼的 df）也属于非替代料，原写法会把这些行悄悄筛掉。
- **正损 / 负损看板**（DashboardShell + <code>PosLossContent</code> / <code>NegLossContent</code>）：新增「替代料」三态筛选（全部 / 是 / 否），默认「否」。此前这两块只能筛隔离区，替代料只能靠列头筛选，默认口径也没排除。
  - 判定统一调用 <code>core.threshold_config.substitute_mask</code>（先看是否替代料 / is_alt 标记列，再看 <code>_替代料组</code>），与主表色标、KPI 同源。
  - 数据里没有替代料列时，该筛选自动收起，不摆一个不起作用的「否」；抽屉徽章与「重置」也同步为默认口径。

### ✅ 验证
- 新增 <code>tests/unit/test_board_default_scope.py</code>：7 例覆盖两块看板的默认行数、切换「全部/是」的行为、无替代料列时自动收起、重置回默认口径。
- <code>tests/unit</code>：786 passed / 2 skipped / 4 xpassed。

## v44.03 — UI 收尾：列宽回收 / 行数胶囊 / 中文提示

**发布日期：2026-11-19**

### 🔧 修复
- **列宽总和略超市口时留下细滚动条**：<code>AdaptiveTable._distribute_extra</code> 原来只在有剩余宽度时分配，略微超出就留下一条无意义的横向滚动条和右侧空白。现在：轻微超出（≤ 视口 25%）按各列可压缩余量等比收回，并逐像素补齐取整误差，确保恰好铺满；超出过多（窄窗 / 列多）则保留自然宽度、宁可按列滚动，不把每列压成 50px 省略号。
- **窄窗口「共 N 条」被裁**：工具栏右侧行数胶囊加最小宽度 86px，@1280 实测不再被 F5/F11 提示挤成「共 12 条」。
- **启动提示中英文混排**：日志文案 <code>Table model initialized</code> 改为「主表模型已初始化」。

### ✅ 验证
- <code>tests/unit</code>：779 passed / 2 skipped / 4 xpassed。
- 离屏实测：1900 宽度下自适应后列宽合计 1494 / 视口 1516、横向滚动条消失；1280 下保留 10 列滚动、列宽不被压碎。

## v44.02 — UI 走查整改（状态栏叠字 / 工厂开关 / 行高）

**发布日期：2026-11-18**

### 🔧 修复
- **底部状态条文字重叠**：<code>QStatusBar.showMessage</code> 默认把提示文字画在常驻指标（共 N 行 / 未读 / 偏差合计）**上面**，实测两者叠成一团。现改为分时显示：有提示时隐藏指标行只显示提示，超时或 <code>clearMessage</code> 后指标行恢复。<code>log()</code> 的 debug 级消息只落盘，不再刷状态栏。
- **工厂三段开关位置与形态**：从「本次分析 —」旁边移到标题栏右端，用竖线分隔；三个按钮改成连续分段（首尾圆角、中间直角），不再像三个独立 chip。
- **暗色主题下开关白底**：样式在构造时按浅色主题写入，切换主题未重刷——已在 <code>set_theme_light/set_theme_dark</code> 里重调。
- **主题切换顺序**：<code>_toggle_theme</code> 原来是「先刷控件、后切主题令牌」，控件取到的还是旧配色（暗色下开关与图标都停在上一个主题）；现改为先 <code>Thm.set_dark</code> 再刷控件，截图复核已正确。
- **主表行高 36→32**：一屏多显示 2–3 行，接近对账场景的扫读密度。

### 📝 备注
- KPI 卡片的「每格右半空白」是数据稀疏（5 个指标为“--”）所致，试过封顶宽度 + 尾部留白，视觉上反而更碎，已回退保持设计稿的等宽平铺。
- 列宽自适应与数值右对齐未在本次改动：列宽是用户可持久化设置（<code>column_widths.json</code>），要改先定默认值与迁移策略。

### ✅ 验证
- <code>tests/unit/test_title_bar_factory_switch.py</code> + 主窗口冒烟：32 passed / 2 xfailed。
- 离屏渲染 1900×1000 前后对比（浅色 / 暗色 / 标题栏局部）。

## v44.01 — 食品厂 / 饮料厂分开看 + 导入前数据体检

**发布日期：2026-11-18**

### ✨ 新增
- **标题栏三段开关（全部 / 食品 / 饮料）**：标题栏早已定义了 <code>factory_selected</code> 信号却一直无人接线（死按钮）。现在接上：点「食品」主表、统计、筛选、看板全部切到 1101；点「饮料」切到 1102；点「全部」两厂合并显示。未分析出的工厂按钮置灰，选中态随启动恢复同步。
- **工厂选择记忆**：切换工厂后写入 <code>config/factory.json</code>，下次分析完成自动回到上次看的厂；选「全部」或认不出名称时不写。食品厂 / 饮料厂互不相干，不再每次手动重切。
- **每厂独立配置**：新增 <code>core/factory_context.py</code>。<code>config/factories/&lt;1101|1102&gt;/</code> 下存在同名文件即覆盖共享的自动已读 / 自动隔离 / 阈值配置，不存在则照旧共用；读写各自解析，切换工厂无需重启。`python -m core.factory_context --use 1101 --migrate auto_read_rules.json` 可把当前共享配置复制成该厂起点。
- **导入前数据体检**：新增 <code>analysis/data_health.py</code>（只读）。检查必需列 / 核心列 / 空行 / 完全重复行 / 关键列空值 / 数值列混入文本 / 日期解析失败 / 定额为 0 / 税率与含税系数两种写法 / 工厂分布，给出体检分与 HTML 单页；<code>python -m analysis.data_health &lt;xlsx&gt; --out 体检单.html</code>。

### 🔧 修复
- **配置路径可重定向**：<code>ZPP011_CONFIG_DIR</code> 生效（规则 / 隔离 / 阈值三类配置）。此前源码模式固定解析到项目 <code>config/</code>，测试保存配置会写到真实目录——本次由新用例暴露，已加隔离并回滚被误写的 <code>config/auto_read_rules.json</code>。
- **阈值用例钉住默认配置**：<code>test_filter_plan_consistency.py</code>、<code>test_threshold_config_phase4e.py</code> 的部分用例依赖现场阈值文件（alert=12.5%），改为显式使用默认值，避免环境相关失败。

### 🔍 核查
- 「规则影响预览」已存在：<code>gui_pyside6/widgets/rule_preview_widget.py</code>（规则中心第 ④ 页，逐条规则影子命中），本次未重复实现；金额 / 物料影响面留待后续。
- 工厂分组与主表切换原本已有（<code>DataController._on_factory_changed</code>）；本次只补“记住选择”与“规则/阈值随厂隔离”。

### ✅ 验证
- <code>tests/unit</code> + 黄金基线：773 passed / 2 skipped / 4 xpassed。
- pyflakes 无未定义名；真实 <code>config/</code> 未被测试改动。

## v43.409 — 推送门禁自愈

**发布日期：2026-11-18**

### 🔧 缺陷修复
- **pre_push_gate 把「已删除文件」当检查目标**：目标清单取自 <code>git diff --name-only &lt;baseline&gt;</code>，v43.406 删除的 <code>analysis_orchestrator.py</code>、<code>audit_integration.py</code> 也在清单里，py_compile/pyflakes 对不存在路径必然 FAIL——删死代码反而推不出去。现按工作区存在性过滤：diff 中出现但已被删除的路径不参与编译与静态检查。
- **main_window.py 残留未使用导入**：<code>_FullCacheWorker</code> 收口到 workers 后，主窗口顶部的 <code>QThread</code>、<code>Signal</code> 不再被引用，门禁「新增即红」真实命中。已从导入中移除。

### ✅ 验证
- py_compile + pyflakes 全绿；push_log 门禁 25/25 PASS 后推送（连同 v43.406 / v43.407+v43.408 两批整改 commit）。

---

## v43.408 — 门禁与基线自纠

**发布日期：2026-11-18**

### 🔧 缺陷修复
- **CI 门禁上线即红**：v43.406 新增的 <code>undefined name|redefinition of unused</code> 规则会命中仓库存量的 2 条 redefinition。选择**源码消除**而非 grep 豁免（豁免会掩盖后续新增）：
  - <code>analysis/analyzer.py</code>：删除函数内重复的 <code>from openpyxl import load_workbook</code>（模块顶部已导入，行为等价）。
  - <code>core/scheduled_report.py</code>：<code>from datetime import datetime, time, timedelta</code> 把模块级 <code>time</code> 覆盖成 <code>datetime.time</code>，导致 <code>__init__</code> 里 <code>sched.scheduler(time.time, time.sleep)</code> 一旦执行就 <code>AttributeError</code>——该模块当前全仓零引用，属潜伏缺陷。
- **黄金基线把配置变化误报为口径变化**：基线记录 <code>alt_pairs_sha256</code> 却比对时不校验。在 73 组生产配置下报出 8 处差异（是否替代料 49 行、净偏差金额 −99,575.23→−156,677.67 等），而四处容错修复本身逐行可证未改口径。

### 🛡️ 基线加固
- 工具新增 <code>--alt-pairs auto|none|&lt;JSON路径&gt;</code>；基线记录来源 / 组数 / sha256；**比对前先校验，不一致直接 exit 2** 并给出重建命令。
- 基线改用 73 组生产配置重建（来源 <code>auto</code>，指纹已记录）；换机器/换配置时比对会明确拒绝，不再伪装成回归。
- <code>tests/test_analyzer_golden.py</code>：exit 2（环境不匹配）改为 skip，只有 exit 1（真实差异）才报红。

### ✅ 验证
- pyflakes：redefinition <b>2 → 0</b>，undefined name 0；CI 门禁命令在本机模拟通过（exit 0）。
- 黄金基线：在 73 组配置下重建后 <code>--compare</code> 51/51 一致；清空 <code>APPDATA</code> 时正确拒绝（exit 2）。
- 用例口径统一：<code>tests/unit</code> 723 passed；含黄金基线用例共 724。

---

## v43.407 — analyzer 输入容错（红区外科手术）

**发布日期：2026-11-18**

### 🔧 缺陷修复（`analysis/analyzer.py`，+30 / −9）
- **脏数值不再炸在日志行**：`TRACE-1` 的 `.sum()` 在“强制转换数值列”之前执行，数量列混入 `abc`／空值时报 `TypeError: can only concatenate str (not "int") to str`，整份分析中断且不点名。改为先 `pd.to_numeric(..., errors='coerce')` 再求和。
- **`input_df` 缺列报错恢复点名**：缺列信息引用只在读文件分支赋值的 `_sheet`，走复用分支时变成 `cannot access local variable '_sheet'`。改为进入分支前预置 `(复用已读数据)`。
- **日期过滤不再静默失效**：条件解析失败原为 `except BaseException: pass`，用户选了区间却拿到全期报告（数字对、区间错）。改为 `_dprint` + `progress_callback` 明确告警。
- **顺带修掉同源第二处**：`date_min` 计算里又写了一遍 `pd.to_datetime(start_date)`，非法日期照样抛 `DateParseError`——只修过滤块等于白修。改为复用已解析的 `_sd_ok` / `_ed_ok`，失败回退到数据实际日期范围。

### 🛡️ 防回归设施（新增）
- `tools/analyzer_golden_baseline.py` + `tests/fixtures/golden/analysis_baseline.json`：分析口径黄金基线，快照行数、列清单、偏差率正负零、各金额／数量列合计、分组分布等 **51 个口径点**；`--write` 建立、`--compare` 比对，退出码 `0/1/2` 可接 CI。
- `tests/test_analyzer_golden.py`：基线比对封装为 pytest 用例，基线缺失自动 skip。
- `tests/unit/test_analyzer_input_contract.py`：**12 个输入契约用例**——文件不存在、`~$` 锁文件、缺列、`input_df` 缺列、空表、坏日期、千分位文本、零定额、脏数值、重复行、非法过滤条件、合法过滤条件。

### ✅ 验证
- **黄金基线对账**：改动前后 51 个口径点逐项一致，证明计算口径零变化。
- 全量单元回归：723 passed / 2 skipped / 4 xpassed（43.95s）。
- `compileall` 通过；pyflakes 未定义名 0 条（30 条既有未使用导入／变量不在本次范围）。

---

## v43.406 — 审核整改（止血批次）

**发布日期：2026-11-18**

### 🔧 缺陷修复
- **P0-1** `gui_pyside6/workers/report_workers.py`：补 `import os`。`_FullCacheWorker.__init__` 首行即 `os.path.normpath()`，缺失导入导致实例化必抛 `NameError`；此前因 `analysis_orchestrator` 从未被调用而未暴露。
- **P0-2** `gui_pyside6/dashboard_manager.py`：21 处 `QMessageBox.*(self, ...)` 的父窗口由 `self`（纯 Python 管理器对象）改为 `self.mw`（主窗口）。原写法在提示/异常分支可能二次抛 `TypeError`，把真实错误盖掉。
- **P0-3** `gui_pyside6/services/data_service.py` + `main_window.py`：预处理失败不再“返回半成品且无人知晓”。失败时置 `last_preprocess_error`、写 `df.attrs['preprocess_failed']`、发 `error` 级日志，主窗口弹 toast 提示“预处理降级”。
- **P1** `gui_pyside6/models/event_bus.py`：补 `List` 导入；`reset()` 由实例方法（误用 `cls`）改为 `classmethod`，类调用/实例调用/`reset_event_bus()` 三条路径均可用。
- **P1** `gui_pyside6/widgets/components/filter_title_bar.py`：补 `QPushButton` 导入（组件构造即崩，仅因零引用未暴露）。
- **P1** `_PptViewShim.log()`：原实现在非窗口对象上调 `statusBar()` 必然 `AttributeError` 并被吞掉，改为走跨线程日志信号。

### 🧹 死代码清理
- 删除 `gui_pyside6/analysis_orchestrator.py`（283 行）：模块级类被 `MainWindow.__init__` 实例化后从未调用，且其引用的 `_FullCacheWorker` 副本缺 `import os`。
- 删除 `gui_pyside6/integration/audit_integration.py`（84 行）：3 个菜单入口指向不存在的函数，全仓零引用。
- `_FullCacheWorker` 收口：`main_window.py` 内的同名副本删除，改为从 `workers/report_workers.py` 导入，消除“双胞胎类只有一份能用”的陷阱。

### ⚙️ 工程与 CI
- `ci.yml`：pyflakes 门禁原用 `grep "F821"` 判定——pyflakes 文本输出不含该编号（那是 flake8 的），门禁永远通过。改为匹配 `undefined name` / `redefinition of unused`。
- 删除 `test.yml`：与 `ci.yml` 功能重叠，且只装 `tests/requirements-test.txt`（不含 PySide6）却运行大量导入 PySide6 的单测。
- `pyproject.toml`：依赖补 `numpy>=1.21`（代码大量 `import numpy as np`，原声明缺失）。
- `README.md`：修正“SQLite 通过 peewee ORM”（实际原生 sqlite3）、不存在的 `api.views.data_view` 示例、入口点（`run_pyside6.py`）与版本表。

### ✅ 验证
- `python -m compileall` 全通过（exit 0）。
- `pyflakes`：未定义名 **8 → 0**，总告警 140 → 131。
- 新增 `tests/unit/test_dashboard_manager_parent.py`、`test_data_service_degrade.py`、`test_event_bus_reset.py`；与既有 `_FullCacheWorker` 取消点测试合计 13 个用例全绿。
- `main_window.py` 3,660 → 3,599 行（仍低于 4450 行护栏阈值）。

### 📌 备注
- 只动绿区（UI/工具/死代码/CI/文档）；**未触碰红区** `analysis/analyzer.py`、`excel_builder/sheet2_alt.py`、`net_offset.py` 的计算口径。
- 未做：看板合流（正/负损两套实现）、main_window 继续拆分、覆盖率门槛上调——均需独立回归与实测基线。

---

## v42.53 — 代码质量修复（语法隐患）

**发布日期：2026-08-05**

### 🔧 问题修复
- 修复 `core/dry_run_analyzer.py` try 块缩进错误（lines 44-50 未缩进，导致 `IndentationError`）。
- 修复 `gui_pyside6/components/_ui_refactor_notes.py` 两处中文引号语法错误（`"` 改为 `『』`），避免 `SyntaxError`。

### 📌 备注
- 零功能变更，仅修复语法隐患。

---

## v42.52 — 规则1默认豁免排除单位（最终版）

**发布日期：2026-08-05**

### ✨ 新增功能
- 自动已读规则1「偏差数量=0」默认豁免「排除指定单位」开关：该规则与规则2「物料600开头」行为一致，确保关键行（偏差=0）不受单位排除逻辑干扰。

### 🔧 问题修复
- 修复 v42.49-v42.51 规则1豁免逻辑的迭代偏差：runtime config `auto_read_rules.json` 与源码 `DEFAULT_RULES` 同步更新，确保「偏差数量=0」规则默认 `ignore_exclude_units=True`。

### 📌 备注
- 本次为同一需求（规则1豁免排除单位）第 4 个迭代版本（v42.49→v42.52），经实测验证逻辑正确。

---

## v42.51 — 规则1豁免排除单位（第二版）

**发布日期：2026-08-05**

### ✨ 新增功能
- 自动已读规则1「偏差数量=0」默认豁免「排除指定单位」开关。

### 📌 备注
- 与 v42.49 同功能，迭代修复配置同步问题。

---

## v42.50 —（跳过）

**发布日期：2026-08-05**

### 📌 备注
- 版本号为 git 提交冲突导致，未实际打包。

---

## v42.49 — 规则1豁免排除单位（初版）

**发布日期：2026-08-05**

### ✨ 新增功能
- 自动已读规则1「偏差数量=0」默认豁免「排除指定单位」开关。

### 📌 备注
- 本次为规则豁免功能的初次实现，后续 v42.51/v42.52 迭代修复配置同步问题。

---

## v42.48 — 替代料看板备注列前移

**发布日期：2026-08-05**

### ✨ 新增功能
- 替代料看板（实时替代料看板）新增「备注」「备注来源」列，并前移到物料信息之后（第5-6列），默认视图即可见，无需横向滚动。
- 删除看板中恒为空的「备注原因」列（主表 dev_df 无此列，analyzer 已将原数据「备注原因」内容并入「备注」列），避免误导。
- 自动弹窗（AlertMonitor 触发）与手动打开（菜单）两条路径的看板均同步生效。

### 🔧 问题修复
- 修复替代料看板「备注看不到」的问题：原备注列排在最后（第13-14列），被窄窗口挤出可视区。

---

## v42.47 — 系统无定额自动备注修复

**发布日期：2026-08-05**

### ✨ 新增功能
- 「系统无定额」自动备注规则重构：统一前置条件为 `产量>0 & 定额=0 & 实际>0 & 无备注`，精准排除「投了料但没填产量→SAP不推送定额(显示0)」的假象。
- 广宣自动备注由「物料号6开头」收窄为「600开头」，并统一受上述产量/实际条件约束。
- 透明胶带自动备注保留，同样受统一前置条件约束。
- 删除原「全部包材+定额0」宽泛自动备注规则：200开头包材不再自动填备注。

### 🔧 问题修复
- 修复系统自动生成的「系统无定额」备注来源被错误标记为「人工填写」的误导问题。
- 复现案例：`ZPP011_20260801-20260804.xlsx` 第346行(20000947)原数据无备注，旧逻辑误填「系统无定额」且来源标「人工填写」；现因产量=0 不满足新条件，正确保持无备注、来源「无」。

---

## v42.14 — 隔离区功能

**发布日期：2026-07-10**

### ✨ 新增功能
- 新增隔离区功能：疑难数据可右键「移入隔离区」暂存，主表行浅黄标
- 隔离区采用引用模式（仅存 data_id，不存副本）：主表数量被改后重新导入，隔离行自动同步，覆盖 500→550 场景
- 顶部统计卡片新增「⚠️ 隔离区 (X)」卡，点击一键过滤隔离行
- 工具栏新增「⚠️ 隔离区」按钮，打开隔离区弹窗（批量取消隔离 / 导出 / 双击定位主表）
- 审核后变更检测与隔离区复用同一卡片+过滤模式

### 🔧 问题修复
- 修复统计卡片点击失效隐患：原 _on_stats_card_clicked 重复定义导致「审核后变更」卡点击无效，已合并为统一实现并支持隔离区卡点击过滤

### ⚡ 优化
- 无

### 📌 备注
- 隔离区数据持久化于 ~/.zpp011_audit/audit.db 的 quarantine_records 表，与已读状态共用同一数据库

---

## v42.13 — 审核后变更检测 & 统计卡片复活

**发布日期：2026-07-10**

### ✨ 新增功能
- 复活顶部统计卡片（AI通过率/未读/真异常/替代料），并新增「🔴 审核后变更 (X)」卡片：点击可一键过滤出被私自修改过的数据行

### 🔧 问题修复
- 修复审核后数据被私自修改却无感知的漏洞：每次加载数据均比对已审核记录的指纹，若实际数量/偏差金额/率被改动，自动打回未读、表格行红标「审核后已变更」、写入 deviation_history 留痕（改前→改后），并弹出变动提醒

### ⚡ 优化
- 无

### 📌 备注
- 数据流：重新导入Excel→重新分析 即触发检测，覆盖主诉实际数量500→550被私自改动场景

---

## v42.12 — 替代料看板增强 & 净偏差率修复

**发布日期：2026-07-09**

### ✨ 新增功能
- 替代料看板改名：原「预警看板」全面更名为「替代料看板」（菜单项/窗口标题/README 统一）
- 替代料看板逻辑增强：替代料组内存在偏差差异（净偏差数量≠0）或偏差率超阈值，均进入看板，不再被单行偏差率阈值挡在门外

### 🔧 问题修复
- 修复净偏差率(%)跨订单聚合错误（核心计算模块 net_offset.py，红线区经授权修改）：替代料组净偏差率原按物料组全局聚合，同一替代料对跨多订单时净偏差率被压成≈0%；改为按「订单+组」维度计算，组_20004361@300402336 由 0.01% 修正为 -8.12%

### ⚡ 优化
- 无

### 📌 备注
- 本版本为替代料看板增强与净偏差率计算修复版
- net_offset.py 属核心计算冻结区，本次修改经用户明确授权执行

---

## v42.11 — 综合增强补丁（全屏修复/源码备份/审核卡片/PPT V3）

**发布日期：2026-06-28**

### ✨ 新增功能
- 打包前自动源码备份：build_pyside6.py 增加 281 个源文件自动 zip 备份（保留最近20份）
- 暗色主题默认：程序启动默认暗色主题，减少手动切换
- 审核统计桌面卡片 P3：4 张实时展示本批次核心指标（审核通过率/需关注/已读未读/备注填写率）的可视化卡片
- 历史频率推荐 P2：AI 审核时自动附加同物料+同工厂+同车间的高频备注原因
- 成本换算器增强：审核卡片内支持材料偏差列，统计卡片和 PPT 报告增加总偏差金额实物换算
- PPT 报告 V3（17页模板）：新增偏差率/预警等级分布/风险等级页面，支持偏差金额A/B双列分析、物料来源追溯、AI归因摘要
- 智能小结生成器：基于统计数据生成自然语言报告，一键复制，含免责声明
- 批量操作增强：多历史记录导出为多 Sheet Excel
- 管理看板增强：图表 PNG 导出（白底/高 DPI）+ 同比/环比（上月/去年同期）
- 视图管理：保存/加载/删除/刷新自定义筛选视图
- AI 归因分析：物料大类+车间双维度贡献度分析

### 🔧 问题修复
- 回退全屏模式控件可见性判断逻辑（导致按钮/快捷键全部失效），恢复原版
- 修复全屏模式状态不一致：基于控件可见性判断代替按钮 checked 状态
- 修复全屏合计行高度设置错误（移除 21 行限制，改用固定合计行高度）
- 修复全屏水平滚动条不可见 + F11 与按钮状态不一致
- 真异常卡片改为可点击，状态栏显示详情
- 删除旧版 gui/ Tkinter 目录（35 个文件/13907 行死代码）
- 打包前强制校验版本日志已填写，否则拒绝打包
- 修复审核来源列被备注来源覆盖
- 修复订单类型列显示错误（order_type_val 未被提取和插入）
- 修复 PPT 生成 advanced_ppt_generator_v2.py 三处 KeyError
- 修复侧边栏筛选失效（替代料列名探测+类型清洗）
- 修复预检报告窗口假死（改为非模态）
- 修复分析按钮锁泄漏（所有 return 路径释放锁）
- 修复 UTF-8 编码问题导致中文乱码

### ⚡ 优化
- 打包流程自动化：版本号验证 + 版本日志校验 + 源码备份 + 打包一步到位
- 暗色主题设为默认启动主题
- 列表头排序修复：补全 _COL_TO_DF 映射及排序方法，替代料筛选列名探测

### 📌 备注
- 本版本为 v42.10 的综合增强补丁，整合了全屏修复、源码备份、审核卡片、PPT V3 等功能
- 源码备份路径：C:\Users\Administrator\.zpp011_audit\source_backups\
- 历史频率推荐需 AI 审核完成后可用

---

## v42.10 — UI 优化与主题增强

**发布日期：2026-06-23**

### ✨ 新增功能
- 亮色主题支持：完整双主题系统（dark/light QSS），可切换明暗风格
- 选中行合计：鼠标选中表格行后，底部状态栏动态显示选中行的数值合计（金额/数量）
- 全屏模式保留状态栏：切换到全屏时选中合计依然可见

### 🔧 问题修复
- 删除标题栏物料搜索栏（减少冗余UI）
- 删除标题栏自定义窗口控制按钮（复用系统原生按钮，消除点击无反馈问题）
- 修复左侧工具栏遮挡右侧筛选面板的颜色问题
- 修复文件选择后文件名不显示问题：增加占位符显示和扩展策略
- 修复原表行号显示错乱：统一使用 openpyxl 真实行号映射
- 异常分析 Sheet6 增加「订单类型」「净偏差数量」「净偏差金额」三列（全链路：生成+导出一致）
- 全选选中合计显示为0：修复数值类型转换和求和数据源问题

### ⚡ 优化
- 主题系统从内联 setStyleSheet 迁移至外部 QSS 文件，~70 处硬编码样式统一收口到 dark_theme.qss / light_theme.qss
- 选择变更通过 selectionChanged 信号实时触发底部状态栏更新，无性能损耗

### 📌 备注
- 本版本为 UI 优化与主题增强版，零核心功能变更
- 亮色主题切换：菜单栏 → 视图 → 切换主题（亮色/暗色）
- 选中行合计：按住 Ctrl 可多选行查看合计，按 Ctrl+A 全选也可查看

---

## v42.9 — 项目健康度优化 & 技术债务清理

**发布日期：2026-06-12**

### ✨ 新增功能
- 打包前自动验证版本号不重复：dist 已有同版本 exe 则报错退出
- 版本号统一：删除 config/version.json，完全以 version_history.py 为准
- 打包 --clean 参数移除：dist 已有 exe 保留不被清空

### 🔧 问题修复
- 修复 .gitignore 引号包裹导致 dist/build/*.exe 忽略无效
- 修复 requirements.txt 缺少 PySide6/requests/matplotlib 导致安装后无法运行
- 修复 core/ai_client.py 硬编码 API Key 安全风险（改走环境变量/配置）
- 修复 audit_logger.py 默认 db_path 为相对路径导致 audit_log.db 出现在项目根目录
- 修复 version.json 版本号漂移（v42.5→v42.8）

### ⚡ 优化
- 项目清理：删除 services/ 整包（7 个无人调用的 Service 类，1013 行死代码）
- 项目清理：从 Git 历史彻底抹除 dist/build 大文件（200MB+）及所有 fix/patch 一次性脚本
- 项目清理：删除根目录 audit_log.db、config/version.json 等孤儿文件
- 创建 CHANGELOG.md：涵盖 v42.1~v42.9 完整版本日志

### 📌 备注
- 本版本为 v42.8 后的项目健康度优化版，零功能新增，仅清理和技术债务
- config/version.json 已删除，版本号仅由 utils/version_history.py 管理
- 打包需先更新 version_history.py 版本号，否则脚本会拒绝执行

---

## v42.8 — AI 批量审核 + 审核结果持久化 + 明细卡片

**发布日期：2026-06-11**

### ✨ 新增功能
- Agnes AI 批量审核：一次 API 调用处理 15 条，大幅提速
- 审核结果 SQLite 持久化：审核结果/AI建议/备注来源跨 session 记忆
- 双击主表格弹出明细卡片（三组信息，全部可复制）
- 主表格 Ctrl+C 复制选中区域（TSV 格式，可粘贴到 Excel）
- 筛选面板新增：审核结果（合格/需关注/需改进/需补备注）、备注来源（AI审核/人工填写）

### 🔧 问题修复
- 修复审核结果列名中英文混乱导致重复列/数据丢失
- 修复 _替代料组 与 替代料组 同时存在的空列问题
- 修复明细卡片列名模糊匹配（空格/别名）
- 修复 AI 审核进度卡在 0% 的问题
- 修复批量 API 超时后逐条重试浪费时间（改为直接 Mock 降级）
- 修复 config/constants.py 和 __init__.py 的 VERSION 引用残留
- 修复 workers.py try/except 缩进丢失
- 修复 _build_cache 重复索引导致 Series 判空崩溃

### ⚡ 优化
- AI 审核两阶段：本地分类（瞬间）→ 批量 API（15条/批），1000条从50分钟→3分钟
- HTTP 超时单条 15s→5s、批量 45s→20s，API 不通快速降级
- 列清理流程前置到 preprocess_audit_data 开头，防重复蔓延
- 明细卡片 _mk_label 统一创建可选中文案标签
- filter_panel 审核状态→审核结果，选项匹配 AI 输出值

### 📌 备注
- v42.8 基于 v42.7，重点完善 AI 审核流程和列数据完整性
- Agnes AI 国内网络可能不稳定，超时 5s 即降级 Mock，不影响基础功能
- 审核结果已持久化，重新分析后自动恢复历史审核数据

---

## v42.7 — Agnes AI 真模型接入 + 已读持久化 + 源码备份

**发布日期：2026-06-11**

### ✨ 新增功能
- Agnes AI 真模型接入：制造业偏差智能审核，自动生成可执行建议（免费，20 RPM）
- AI 审核上下文增强：传递物料编码/描述/大类/车间/工厂/偏差金额等完整信息
- 历史源码入口：菜单栏「历史 → 历史源码」打开源码备份目录
- 打包前自动备份源码：zip 备份全部源码，保留最近 20 份
- 已读/未读 SQLite 持久化（指纹比对 + 跨 session 记忆）
- 预警看板右键菜单支持多选批量标记已读/未读
- 预警看板标记已读后主表格实时同步刷新

### 🔧 问题修复
- 修复已读状态不持久化：DataService 类未导入/未实例化，预处理管线完全失效
- 修复 data_id 含工厂前缀与 DB 不匹配，统一为「订单日期|流程订单|物料编码」
- 修复 export_controller.py 多层 try/except 语法错误（重复块 + 缩进）
- 修复主表格右键批量标记 data_id KeyError（缺少列时动态生成）
- 修复 QMenu/QAction/QMessageBox 等类未导入 main_window.py
- 修复 SQLite is_read 列 numpy int64 存为 blob 导致读取失败
- 修复预警看板 _sync_main_df 修改后未刷新主表视图

### ⚡ 优化
- 版本号统一到 utils/version_history.py（get_current_version），消除 5 处硬编码
- ConfigManager tkinter API 加守卫：PySide6 环境静默跳过防崩
- 所有控制器 except 块增加 traceback.print_exc()，异常堆栈完整输出
- save_read_status 类型加固 int()/str() 强转，防止 blob 存储
- 删除 config/constants.py 僵尸 VERSION="v36"

### 📌 备注
- 本版本修复了 v42.0→v42.7 迁移期间累积的所有语法和持久化崩漏
- 源码备份需执行 build_pyside6_exe.py 打包时自动触发
- 版本号以后只需改 version_history.py 一处，所有界面自动跟随

---

## v42.1 — PySide6 界面优化与功能完善

**发布日期：2026-06-05**

### ✨ 新增功能

#### 1. 自定义标题栏
- 浅蓝色标题栏（#1976d2），替代原生 Windows 标题栏
- 左侧显示"制作人：裴盛清"
- 右侧窗口控制按钮（最小化/最大化/关闭）

#### 2. 替代料配对区域优化
- 表格紧凑显示三列（物料A ↔ 物料B）
- 每项显示"编码|名称"，鼠标悬停显示完整信息（工厂、编码、名称）
- 新增"🔍 放大"按钮，弹出独立大窗口查看所有配对

#### 3. 预警列颜色标注（双端同步）
- **B：GUI 表格** — 预警列（红色预警/黄色预警/绿色预警）自动显示对应背景色
- **A：Excel 导出** — 导出完整分析报告时，"汇总统计"工作表预警列自动填充颜色

#### 4. 完整多 Sheet Excel 导出
- 导出时可选「快速单Sheet」或「完整多Sheet」
- 完整模式包含 10+ 个工作表：分析说明、汇总统计、替代料明细、无备注预警、中间地带明细、完整偏差明细、异常预警、偏差金额分析、偏差原因汇总、趋势分析
- 汇总统计表预警列自动上色

#### 5. 行号顺序显示
- 垂直表头行号始终按 1,2,3... 顺序显示，不受排序/筛选影响

### 🔧 问题修复
| # | 问题 | 原因 | 解决方案 |
|---|------|------|----------|
| 1 | 运行日志无内容 | Worker 线程缺少 log 信号 | 添加 `log = Signal(str)` 并连接日志框 |
| 2 | 偏差率字符串导致 abs() 崩溃 | 偏差率列包含非数字字符 | `pd.to_numeric(errors='coerce')` 强制转数字 |
| 3 | 替代料筛选无数据 | 列值 `True`/`False` 不匹配 | 标准化为"是"/"否"字符串 |
| 4 | 侧边栏日期筛选无效 | 缺少 `if row_date > end_date:` 判断 | 补充条件判断 |
| 5 | 备注列为空 | 只从"备注原因"列取数 | 优先取原始"备注"列 |
| 6 | 净偏差计算异常 | `net_offset.py` 偏差金额获取逻辑不健壮 | 优化读取顺序，兼容多列名 |
| 7 | 偏差数量符号反了 | 多余的反转代码 | 删除 `df['偏差数量'] = -df['偏差数量']` |

### ⚡ 架构优化
- **分析流程简化**：分析后不自动保存 Excel，直接显示在表格，速度更快
- **导出功能独立**：`_export_full_excel` 直接导出 DataFrame，不再依赖文件路径
- **筛选面板增强**：侧边栏可折叠，新增日期范围筛选
- **内存优化**：减少不必要的 DataFrame 拷贝

### 📁 修改文件清单
| 文件 | 说明 |
|------|------|
| `gui_pyside6/main_window.py` | 主窗口：标题栏、侧边栏、导出、筛选集成 |
| `gui_pyside6/models/data_frame_model.py` | 行号顺序 + 预警列背景色 |
| `gui_pyside6/models/workers.py` | Worker 返回 DataFrame 而非文件路径 |
| `gui_pyside6/widgets/filter_panel.py` | 可折叠侧边栏 + 日期范围筛选 |
| `analysis/analyzer.py` | 可选不保存文件 + 预警列上色函数 |
| `analysis/net_offset.py` | 净偏差计算逻辑优化 |
| `analysis/excel_builder/sheet5_full.py` | 备注列优先取原始数据 |
| `analysis/excel_builder/sheet1_summary.py` | 预警值改为中文 + 导出颜色函数 |

---

### ⚙️ 技术栈
- **GUI 框架**：PySide6 (Qt for Python)
- **数据处理**：Pandas, NumPy
- **Excel 处理**：OpenPyXL
- **打包工具**：PyInstaller 6.20.0
- **运行环境**：Python 3.11.9 / 3.13

---

## 🔮 下一步优化建议
见 `ZPP011_PySide6_项目总结.md` 第四章"优化建议"。
