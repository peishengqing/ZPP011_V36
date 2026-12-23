# -*- coding: utf-8 -*-
"""
文件监控控制器（ARC-003 第十刀，v43.206）

负责：文件夹监控、文件自动加载、占用检测等文件监控相关逻辑从 MainWindow 切出，
避免 God Object 持续膨胀。

模式：组合式。本控制器持有 MainWindow 引用（self.mw），方法体从 MainWindow
原样搬迁、逻辑零改动；MainWindow 侧保留同名薄壳转发，保证外部既有调用
（如工具栏按钮、菜单）签名不变。

import 来源说明：原方法体依赖 main_window.py 顶部的 os / QTimer 等，
本模块自行 import 同名对象，行为完全一致。
"""

import json
import logging
import os
from PySide6.QtCore import QTimer
from config.paths import get_data_dir

logger = logging.getLogger(__name__)

#: 跨会话「已加载」记忆最多保留的指纹数（按文件 mtime 取最近 N 个）
_MONITOR_STATE_MAX = 50

#: v44.60：监控自动加载遇「分析进行中」时的最多重试次数（×3s）。
#: 旧实现无限重试，且从不检查等待期间文件是否已被别的路径加载 ——
#: 2026-12-23 日志实锤：启动恢复上次导入在 09:17:01 开始分析同一文件，
#: 监控的 3 秒重试一直等到 09:17:35 分析结束，又触发了一次完整分析
#: （15602 行白跑一遍）。现在重试前先看「当前已加载的就是这个文件版本」，
#: 是的话直接放弃；重试 10 次（30 秒）仍在忙也放弃，等下一轮扫描重来。
_AUTO_LOAD_BUSY_MAX_RETRY = 10


class FileMonitorController:
    """文件监控控制器（文件夹监控、自动加载、占用检测）"""

    def __init__(self, mw):
        self.mw = mw
        # 监控配置（与 MainWindow 中的值保持一致）
        self._monitor_dir = get_data_dir()
        self._monitor_enabled = True
        self._monitor_timer = QTimer(self.mw)
        self._monitor_timer.setInterval(2000)  # 每 2 秒扫描一次
        # v44.55：此前定时器创建了却没接 timeout（扫描实际靠 MainWindow 另一只
        # 定时器），菜单开关启停的是这只死定时器。现统一由本控制器驱动。
        self._monitor_timer.timeout.connect(self._scan_monitor_dir)
        self._monitor_last_size = {}  # path -> 上次文件大小
        self._monitor_loaded = set()  # (path, mtime, size) 已自动加载的文件指纹
        self._monitor_pending = set()  # (path, mtime, size) 已排队等待加载
        self._monitor_current_key = None  # 当前正在自动加载的文件指纹
        self._monitor_auto_loading = False  # 是否正在由监控触发自动加载
        self._monitor_delay_ms = 5000  # 延迟加载毫秒数
        self._monitor_busy_retry = 6  # 重试次数
        self._monitor_busy_interval = 3000  # 重试间隔(ms)
        # v44.55：已加载指纹跨会话落盘（与 last_import.json 同目录约定）
        self._monitor_state_path = os.path.join(
            os.path.expanduser("~"), ".zpp011_audit", "monitor_state.json")

    # ═══════════════ 工具方法 ═══════════════

    def _is_monitor_accepted_file(self, fname):
        """判断文件名是否被监控接受（基于后缀和名称模式）"""
        # v44.28：跳过 Excel/WPS 打开文件时的 owner 锁文件（~$xxx.xlsx）。
        # 它与正主文件同名同后缀、且打开期间 mtime 最新，旧逻辑会把它当
        # 「目录里最新的文件」排队加载 → 被占用重试 6 次 → 放弃 → 下一轮
        # 再来，每 ~24 秒刷一轮「监控到新文件 / 被占用」日志（实测
        # 2026-12-11 日志 78 次），且正主文件被锁文件遮住、永远排不上。
        # owner 锁文件固定以 ~$ 开头，跳过即可；正主文件仍走占用重试逻辑。
        if fname.startswith("~$"):
            return False
        fn, ext = os.path.splitext(fname)
        if ext.lower() not in (".xlsx", ".xls"):
            return False
        return True

    # ═══════════════ 监控开关 ═══════════════

    def _toggle_folder_monitor(self, checked):
        """工具栏/菜单开关：监控 E:/ZPP011导出文件原数据 目录，发现新 Excel 自动加载。"""
        self._monitor_enabled = checked
        if checked:
            # 开始监控：重置稳定性缓存，保留已加载指纹（同名文件重新导出仍可识别）
            self._monitor_last_size = {}
            if not os.path.isdir(self._monitor_dir):
                self.mw.log(f"⚠️ 监控目录不存在：{self._monitor_dir}", "warning")
            else:
                self.mw.log(f"👁 已开始监控文件夹：{self._monitor_dir}", "info")
            self._monitor_timer.start()
        else:
            self._monitor_timer.stop()
            self.mw.log("⏹ 已停止监控文件夹", "info")

    # ═══════════════ 跨会话「已加载」记忆（v44.55） ═══════════════

    def _load_monitor_state(self):
        """恢复上次会话登记过的文件指纹；缺失/损坏一律按首次运行处理（不阻塞启动）。"""
        try:
            with open(self._monitor_state_path, encoding="utf-8") as f:
                data = json.load(f)
            for path, mtime, size in data.get("loaded", []):
                self._monitor_loaded.add(
                    (os.path.normpath(str(path)), int(mtime), int(size)))
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.debug("监控状态读取失败（按首次运行处理）: %s", e, exc_info=True)

    def _save_monitor_state(self):
        """把已加载指纹落盘（只留最近 _MONITOR_STATE_MAX 条，按文件 mtime）。失败不影响监控。"""
        try:
            os.makedirs(os.path.dirname(self._monitor_state_path), exist_ok=True)
            items = sorted(self._monitor_loaded, key=lambda k: k[1], reverse=True)
            with open(self._monitor_state_path, "w", encoding="utf-8") as f:
                json.dump({"loaded": [list(k) for k in items[:_MONITOR_STATE_MAX]]},
                          f, ensure_ascii=False)
        except Exception as e:
            logger.debug("监控状态落盘失败: %s", e, exc_info=True)

    def forget_fingerprint(self, key):
        """分析失败回滚：撤销登记并落盘，让下次扫描重新尝试该文件。

        不落盘的话，失败的文件会留在跨会话记忆里，重启后被当成「已处理」跳过。
        """
        if key is None:
            return
        self._monitor_loaded.discard(key)
        self._monitor_pending.discard(key)
        self._save_monitor_state()

    def refresh_monitor_dir(self):
        """设置面板改了数据目录后调用：热更新监控目录并重置稳定性缓存。"""
        self._monitor_dir = get_data_dir()
        self._monitor_last_size = {}
        self.mw.log(f"👁 监控目录已切换：{self._monitor_dir}", "info")

    # ═══════════════ 基线设置 ═══════════════

    def _seed_monitor_baseline(self):
        """启动时调用：恢复跨会话「已加载」记忆，作为监控基线。

        v44.55：此前每次启动都把目录里最新文件无条件登记为已加载、且记忆只在
        内存，结果「导出 → 启动程序」永远不自动加载（2026-12-18 实测：08:48
        导出、08:50 启动，什么都没加载）。现在指纹落盘：最新文件与上次会话
        处理过的相同 → 静默跳过；不同（新导出/重新导出）→ 交给扫描按原有
        5 秒延迟自动加载。首次运行（无落盘状态）仍以最新文件为基线，避免
        首次启动就触发一次分析。
        """
        self._load_monitor_state()
        if self._monitor_loaded:
            return
        d = self._monitor_dir
        if not os.path.isdir(d):
            return
        try:
            files = [os.path.join(d, f) for f in os.listdir(d)
                     if f.lower().endswith((".xlsx", ".xls")) and self._is_monitor_accepted_file(f)]
        except Exception:
            return
        if not files:
            return
        def _mtime(fp):
            try:
                return os.stat(fp).st_mtime
            except Exception:
                return 0
        files.sort(key=_mtime, reverse=True)
        fp = os.path.normpath(files[0])
        try:
            st = os.stat(fp)
        except Exception:
            return
        self._monitor_last_size[fp] = st.st_size
        self._monitor_loaded.add((fp, int(st.st_mtime), st.st_size))
        self._save_monitor_state()

    # ═══════════════ 已加载登记（v43.388） ═══════════════

    def mark_file_loaded(self, fp):
        """把文件按「已加载」登记（v43.388）。

        无论手动选择还是监控自动加载，只要应用开始使用某个文件，就记录其
        指纹（路径+修改时间+大小）。之后监控扫描发现同一指纹时直接跳过，
        不再反复排队/提示/尝试加载。修复的问题：用户手动加载文件后，监控
        仍把同一文件当新文件，遇文件被 Excel/WPS 占用就每 ~24 秒循环刷
        「监控到新文件 / 被占用」日志。文件被重新导出（指纹变化）时仍会
        照常触发自动加载，自动重载能力不受影响。
        """
        try:
            fp = os.path.normpath(fp)
            st = os.stat(fp)
            self._monitor_loaded.add((fp, int(st.st_mtime), st.st_size))
            self._save_monitor_state()
        except Exception:
            pass

    # ═══════════════ 目录扫描 ═══════════════

    def _scan_monitor_dir(self):
        """扫描监控目录，发现新文件后延迟加载。"""
        if not self._monitor_enabled:
            return
        # v44.59：窗口正在关闭 / 已关闭 → 不再扫目录、不再排队加载
        if getattr(self.mw, "_is_closing", False):
            return
        d = self._monitor_dir
        if not os.path.isdir(d):
            return
        try:
            files = [os.path.join(d, f) for f in os.listdir(d)
                     if f.lower().endswith((".xlsx", ".xls")) and self._is_monitor_accepted_file(f)]
        except Exception:
            return
        if not files:
            return
        # 只盯「最新」文件：按 mtime 降序取第一个，避免 NTFS 下列出顺序不定导致加载到旧文件
        def _mtime(fp):
            try:
                return os.stat(fp).st_mtime
            except Exception:
                return 0
        files.sort(key=_mtime, reverse=True)
        fp = os.path.normpath(files[0])
        try:
            st = os.stat(fp)
        except Exception:
            return
        # 稳定性判定：与上次的 size 比较，连续两次相同且 >0 视为写完，避免读半截文件
        prev = self._monitor_last_size.get(fp)
        if prev is None:
            self._monitor_last_size[fp] = st.st_size
            return
        if prev != st.st_size:
            self._monitor_last_size[fp] = st.st_size
            return
        key = (fp, int(st.st_mtime), st.st_size)
        if key in self._monitor_loaded:
            return
        # 已在等待加载队列中，避免重复排队
        if key in self._monitor_pending:
            return
        # 新稳定文件（且是当前目录最新）-> 延迟加载
        self._monitor_pending.add(key)
        self.mw.log(f"📥 监控到新文件，{self._monitor_delay_ms // 1000} 秒后自动加载：{os.path.basename(fp)}（若已自动打开请先关闭）", "info")
        QTimer.singleShot(self._monitor_delay_ms, lambda: self._monitor_try_load(fp, key))

    # ═══════════════ 文件占用检测 ═══════════════

    def _monitor_file_busy(self, fp):
        """检测文件是否被占用（与 analyzer 的占用判定一致：以 r+b 方式打开尝试）。"""
        try:
            with open(fp, "r+b"):
                pass
            return False
        except PermissionError:
            return True
        except Exception:
            return False

    # ═══════════════ 加载重试 ═══════════════

    def _monitor_try_load(self, fp, key, attempt=0):
        """延迟后真正加载：若文件仍被占用（预览窗口未关闭），自动重试若干次；
        重试耗尽则放弃本次，等下次扫描重新触发，避免直接报「被占用」。"""
        if not self._monitor_enabled:
            self._monitor_pending.discard(key)
            return
        # v44.59：窗口已关闭（延迟 singleShot 回调仍可能触发）→ 放弃，不拉起分析线程
        if getattr(self.mw, "_is_closing", False):
            self._monitor_pending.discard(key)
            return
        if self._monitor_file_busy(fp):
            if attempt < self._monitor_busy_retry:
                QTimer.singleShot(self._monitor_busy_interval,
                                  lambda: self._monitor_try_load(fp, key, attempt + 1))
                return
            # 重试耗尽：移除排队标记，下次扫描会重新检测到该文件并再次尝试
            self._monitor_pending.discard(key)
            self.mw.log(f"⚠️ 文件仍被占用，暂未加载：{os.path.basename(fp)}（关闭预览后将被自动重新检测）", "warning")
            return
        # 文件可用 -> 正式加载（记录指纹 + 移除排队 + 标记为监控自动加载）
        self._monitor_pending.discard(key)
        self._monitor_loaded.add(key)
        self._save_monitor_state()  # 跨会话记忆：重启后同一文件不再重复自动加载
        self._monitor_current_key = key
        self._monitor_auto_loading = True
        self._auto_load_from_monitor(fp, key)

    # ═══════════════ 自动加载 ═══════════════

    def _auto_load_from_monitor(self, fp, key=None, attempt=0):
        """监控到新文件：写入当前输入文件并触发分析加载（复用主流程）。

        v44.60：key/attempt 由 busy 重试链传递；每次重试前先确认这个文件版本
        还没被别的路径加载（启动恢复上次导入 / 手动选择 / 上一轮自动加载），
        已加载就放弃 —— 否则分析一结束又把同一文件完整分析第二遍。
        """
        if getattr(self.mw, "_is_closing", False):
            return
        fp = os.path.normpath(fp)
        if key is None:
            key = self._fingerprint_of(fp)
        if key is not None and self._is_current_loaded(fp, key):
            self._monitor_pending.discard(key)
            logger.debug("监控自动加载放弃：%s 已是当前加载的文件版本", os.path.basename(fp))
            return
        # 若分析/缓存/导出等重型操作正在进行，稍后重试（避免并发 do_analysis_v2 卡死 UI）
        if self.mw._heavy_busy or (self.mw.analysis_controller.worker and self.mw.analysis_controller.worker.isRunning()):
            if attempt < _AUTO_LOAD_BUSY_MAX_RETRY:
                QTimer.singleShot(self._monitor_busy_interval,
                                  lambda: self._auto_load_from_monitor(fp, key, attempt + 1))
                return
            # 重试耗尽（长报告导出等）：放弃本次，等下一轮扫描重新触发
            self._monitor_pending.discard(key)
            self.mw.log(f"⚠️ 监控自动加载等待超时，稍后扫描会重试：{os.path.basename(fp)}", "warning")
            return
        self.mw.current_input_file = fp
        if hasattr(self.mw, "input_file_edit") and self.mw.input_file_edit:
            self.mw.input_file_edit.setText(os.path.basename(fp))
            self.mw.input_file_edit.setToolTip(fp)
        self.mw.log(f"📥 监控到新文件，自动加载：{os.path.basename(fp)}", "info")
        self._monitor_auto_loading = True
        self.mw._start_analysis()

    def _fingerprint_of(self, fp):
        """取文件当前指纹 (path, mtime, size)；读不到返回 None。"""
        try:
            st = os.stat(fp)
        except OSError:
            return None
        return (os.path.normpath(fp), int(st.st_mtime), st.st_size)

    def _is_current_loaded(self, fp, key):
        """fp 是不是「程序当前正用着 / 已加载」的那个文件版本。

        判据：当前输入文件路径相同，且该版本指纹已登记进 _monitor_loaded
        （_start_analysis 开头会 mark_file_loaded；文件被重新导出会换指纹，
        换了就不算同一版本，监控照常自动重载）。
        """
        cur = getattr(self.mw, "current_input_file", None)
        if not cur or os.path.normpath(str(cur)) != fp:
            return False
        return key in self._monitor_loaded
