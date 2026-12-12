# -*- coding: utf-8 -*-
"""
ZPP011 PySide6 启动入口
裴哥 | 2026-06-04
"""
import sys
import os
import traceback

# 将项目根目录加入 sys.path，确保 gui_pyside6 可以正常导入
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ========== Windows 控制台环境优化（防卡死）==========
# 元凶1：快速编辑模式 —— 鼠标在控制台点一下就冻结所有 print 线程，按任意键才解
# 元凶2：后台限流 —— 窗口失焦时 Windows 降优先级 + 限制 CPU 频率
# 仅 Windows 生效，非 Windows / 无控制台环境静默跳过
if sys.platform == 'win32':
    try:
        import ctypes
        from ctypes import wintypes

        _k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        _k32.GetCurrentProcess.restype = wintypes.HANDLE

        # --- 1. 关闭控制台「快速编辑模式」 ---
        STD_INPUT_HANDLE = -10
        ENABLE_QUICK_EDIT_MODE = 0x0040
        ENABLE_EXTENDED_FLAGS = 0x0080

        _k32.GetStdHandle.restype = wintypes.HANDLE
        _k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        _k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]

        _h_stdin = _k32.GetStdHandle(STD_INPUT_HANDLE)
        _mode = wintypes.DWORD()
        if _k32.GetConsoleMode(_h_stdin, ctypes.byref(_mode)):
            # 去掉 QUICK_EDIT，保留其余标志；必须同时设 EXTENDED_FLAGS 才能真正禁用
            _new_mode = (_mode.value & ~ENABLE_QUICK_EDIT_MODE) | ENABLE_EXTENDED_FLAGS
            _k32.SetConsoleMode(_h_stdin, _new_mode)

        # --- 2. 提高进程优先级（ABOVE_NORMAL，不抢实时优先级但高于普通） ---
        ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
        _k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        _k32.SetPriorityClass.restype = wintypes.BOOL
        _k32.SetPriorityClass(_k32.GetCurrentProcess(), ABOVE_NORMAL_PRIORITY_CLASS)

        # --- 3. 关闭电源限流（强制全速，Win8+） ---
        class _PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
            _fields_ = [
                ('Version', wintypes.ULONG),
                ('ControlMask', wintypes.ULONG),
                ('StateMask', wintypes.ULONG),
            ]

        _ppt = _PROCESS_POWER_THROTTLING_STATE()
        _ppt.Version = 1      # PROCESS_POWER_THROTTLING_CURRENT_VERSION
        _ppt.ControlMask = 0x1  # PROCESS_POWER_THROTTLING_EXECUTION_SPEED
        _ppt.StateMask = 0    # 0 = 关闭限速 → 全速运行

        _k32.SetProcessInformation.argtypes = [
            wintypes.HANDLE, wintypes.DWORD,
            ctypes.c_void_p, wintypes.ULONG,
        ]
        _k32.SetProcessInformation.restype = wintypes.BOOL
        _k32.SetProcessInformation(
            _k32.GetCurrentProcess(),
            4,                       # ProcessPowerThrottling（PROCESS_INFORMATION_CLASS 枚举值=4，实测 1 会报 87 参数错误）
            ctypes.byref(_ppt),
            ctypes.sizeof(_ppt),
        )
    except Exception:
        pass  # 环境优化失败不影响程序启动
# ========== 控制台环境优化结束 ==========

# ========== faulthandler：捕获原生崩溃（segfault）的 Python 堆栈 ==========
import faulthandler
# --windowed（无控制台）打包下 sys.stderr 会被置为 None，faulthandler.enable() 与
# traceback.print_exception 都会抛 RuntimeError: sys.stderr is None，导致启动即崩溃。
# 检测到无控制台时把 sys.stderr/stdout 重定向到日志文件后再启用 faulthandler 规避。
if sys.stderr is None:
    try:
        _err_log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zpp011_stderr.log")
        sys.stderr = open(_err_log, "w", buffering=1)
        if sys.stdout is None:
            sys.stdout = sys.stderr
    except Exception:
        pass
faulthandler.enable()

# ========== 全局异常捕获 ==========
def global_exception_hook(exc_type, exc_value, exc_tb):
    """捕获未处理的异常，同时输出到控制台和弹窗"""
    # 1. 打印详细堆栈到控制台
    traceback.print_exception(exc_type, exc_value, exc_tb)

    # 2. 弹出错误对话框
    try:
        from PySide6.QtWidgets import QMessageBox, QApplication
        # 获取当前活跃的 QApplication 实例
        app = QApplication.instance()
        if app is not None:
            QMessageBox.critical(
                None,
                "严重错误",
                f"程序发生未捕获的异常:\n\n{str(exc_value)}\n\n详细错误信息已输出到日志文件 zpp011_stderr.log。"
            )
    except Exception:
        pass  # 如果弹窗失败，至少控制台已经有输出了

# 设置全局异常钩子
sys.excepthook = global_exception_hook
# ========== 全局异常捕获结束 ==========

from PySide6.QtWidgets import QApplication, QStyleFactory
from PySide6.QtGui import QFont
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtNetwork import QLocalServer

from gui_pyside6.main_window import MainWindow
from utils import app_lifecycle


def main():
    # 高 DPI 支持（PySide6 >= 6.5 自动处理，无需手动设置）
    # 保留这两行是为了兼容旧版本，在新版本中无效果也不会报错
    # QCoreApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)  # Qt 6 已默认支持
    # QCoreApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)  # Qt 6 已默认支持

    app = QApplication(sys.argv)
    app.setApplicationName("ZPP011")
    from utils.version_history import VERSION_HISTORY
    app.setApplicationVersion(VERSION_HISTORY[0]['version'])
    app.setOrganizationName("云南达利食品有限公司")

    # 设置字体（中文友好）
    font = QFont("Microsoft YaHei", 9)
    app.setFont(font)

    # Fusion 样式 + 自定义 QSS 样式表
    if "Fusion" in QStyleFactory.keys():
        app.setStyle(QStyleFactory.create("Fusion"))

    # app 级别不设全局 QSS：两套主题（light_theme.qss / dark_theme.qss）由
    # MainWindow 按当前主题加载，看板外壳 QSS 由 themes.tokens 现生成。

    # ========== 单实例保护 ==========
    # 已有实例在跑：把激活请求发过去，让它提到前台，本进程直接退出。
    # 否则每双击一次就多一个进程、多一扇窗（裴哥实测桌面被几十个窗口铺满）。
    # v44.35：改为握手。旧实例主窗口已关（关窗后残留的进程）时它回 QUIT 并让位
    # 退出，本进程接着启动——此前这种残留会让每次双击都只闪一下控制台
    # （run_pyside6.bat 闪退）。握手与退出逻辑见 utils/app_lifecycle.py。
    _lock_name = app_lifecycle.lock_name()
    _existing = app_lifecycle.notify_existing_instance(_lock_name)
    if _existing in (app_lifecycle.REPLY_KEEP, app_lifecycle.REPLY_NONE):
        return 0
    if _existing == app_lifecycle.REPLY_QUIT:
        app_lifecycle.wait_lock_released(_lock_name)
    _server = QLocalServer()
    QLocalServer.removeServer(_lock_name)   # 上次异常退出可能留下残骸
    if not _server.listen(_lock_name):
        print(f"[错误] 单实例锁 {_lock_name} 仍被占用：有残留进程没有退出。"
              "请在任务管理器结束残留的 python.exe / ZPP011 进程后重试。")
        return 2
    app._single_instance_server = _server  # 保活，避免被回收

    win = MainWindow()
    # 最小尺寸：防止窗口被拖成 286px 宽的一条，表格只剩两列常量
    win.setMinimumSize(1280, 800)

    # ========== 窗口几何持久化 ==========
    # 记住上次的位置/大小，下次原样恢复；没有记录才走最大化兜底。
    _settings = QSettings()
    _saved_geo = _settings.value("main_window/geometry")
    if _saved_geo:
        win.restoreGeometry(_saved_geo)
        win.show()
        app.aboutToQuit.connect(
            lambda: _settings.setValue("main_window/geometry", win.saveGeometry()))
    else:
        win.showMaximized()

    # v44.35：关主窗口 = 进程退出。不再交给 Qt「最后一个窗口关闭」去判断——替代料
    # 看板等无父窗口弹窗开着时它不会当场退出，之后又可能被撤销，进程残留并占住单实例锁。
    win.close_accepted.connect(lambda: app_lifecycle.begin_process_exit(app))

    # 第二个实例发来激活请求：主窗口可见就提到前台（新实例随后自行退出）；
    # 主窗口已关则是残留进程——回话让位，让新实例能启动。
    def _yield_to_new_instance():
        # 主窗口已经关过（closeEvent 的收尾都做过了）：存一下窗口几何就立即让位
        try:
            _settings.setValue("main_window/geometry", win.saveGeometry())
            _settings.sync()
        except Exception:
            pass
        os._exit(0)
    app_lifecycle.install_activation_handler(_server, win, _yield_to_new_instance)

    # 初始界面最大化（v43.288 恢复 v43.26 硬兜底链，v43.286 误砍成单一 QTimer 致潜在回归）：
    # Qt 完成初始布局约 50-150ms 后可能把窗口修正到 sizeHint（如 1833x851）→ 显示为"正常窗口"。
    # 本机 Win10 实测 showMaximized 单独不生效，需 Win32 ShowWindow(SW_RESTORE+SW_MAXIMIZE)+SetWindowPos
    # 多时点硬兜底，绕过 Qt 层所有 resize/setGeometry 覆盖。
    if sys.platform == 'win32' and not _saved_geo:
        def _force_maximize():
            try:
                _hwnd = int(win.winId())
                if not _hwnd:
                    return
                # 先 RESTORE 再 MAXIMIZE：绕过 Windows「已是 MAXIMIZED 则 ShowWindow 无操作」的坑
                # （数据加载后 Qt 按 sizeHint 自动 resize，showCmd 仍为 MAXIMIZED，单调 MAXIMIZE 不重执行）
                ctypes.windll.user32.ShowWindow(_hwnd, 9)   # SW_RESTORE = 9
                ctypes.windll.user32.ShowWindow(_hwnd, 3)   # SW_MAXIMIZE = 3
                SWP_FRAMECHANGED = 0x0020
                SWP_NOZORDER = 0x0004
                SWP_NOMOVE = 0x0002
                SWP_NOSIZE = 0x0001
                ctypes.windll.user32.SetWindowPos(
                    _hwnd, None, 0, 0, 0, 0,
                    SWP_FRAMECHANGED | SWP_NOZORDER | SWP_NOMOVE | SWP_NOSIZE
                )
            except Exception:
                pass
        _force_maximize()
        QTimer.singleShot(100, _force_maximize)
        QTimer.singleShot(250, _force_maximize)
        QTimer.singleShot(500, _force_maximize)
        QTimer.singleShot(1000, _force_maximize)
        QTimer.singleShot(2000, _force_maximize)
    elif not _saved_geo:
        try:
            QTimer.singleShot(250, win.showMaximized)
        except Exception:
            pass

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
