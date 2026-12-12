# -*- coding: utf-8 -*-
"""v44.35 端到端驱动：子进程里走真实启动入口 run_pyside6.main()。

由 tests/unit/test_app_lifecycle.py 调用，不单独跑。用法::

    python _app_lifecycle_e2e.py zombie     # 看板开着时关主窗口，进程必须退出
    python _app_lifecycle_e2e.py stubborn   # 有窗口拒绝关闭时，关主窗口后进程仍须退出
    python _app_lifecycle_e2e.py leftover   # 模拟残留实例（主窗口不可见），等新实例来握手
    python _app_lifecycle_e2e.py running    # 正常运行（主窗口可见），等新实例来握手
    python _app_lifecycle_e2e.py client     # 模拟「再次双击启动」的新进程

隔离（由调用方经环境变量提供）：HOME / APPDATA / TEMP 指向临时沙箱，cwd = 沙箱，
单实例管道名走 ZPP011_SINGLE_INSTANCE_NAME；窗口几何由本脚本换成沙箱 APPDATA 下的
ini，不碰真实注册表。

zombie 场景刻意不依赖 utils.app_lifecycle：这样同一份脚本在未修复的代码上也跑得起来，
先红后绿的红是「进程残留 8 秒后仍不退」（exit 97），不是导入失败。
"""
import json
import os
import sys

SCENARIO = sys.argv[1]
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, _ROOT)


def _say(msg):
    print(msg)
    sys.stdout.flush()


def _write_ready():
    ready = os.environ.get("ZPP011_E2E_READY")
    if ready:
        with open(ready, "w", encoding="utf-8") as fh:
            fh.write("ready\n")


def _report_zombie():
    _say("E2E ZOMBIE 主窗口已关，8 秒后进程仍在运行")
    os._exit(97)


def _client():
    from utils import app_lifecycle as al

    name = al.lock_name()
    reply = al.notify_existing_instance(name)
    out = {"reply": reply}
    if reply == al.REPLY_QUIT:
        out["released"] = al.wait_lock_released(name)
    _say("E2E CLIENT " + json.dumps(out))
    return 0


def _instance():
    import run_pyside6 as entry
    from PySide6.QtCore import QSettings, Qt, QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QWidget

    class _IniSettings(QSettings):
        def __init__(self, *a, **k):
            super().__init__(QSettings.IniFormat, QSettings.UserScope,
                             "zpp011-e2e-org", "zpp011-e2e")

    entry.QSettings = _IniSettings
    _orig = entry.MainWindow

    class _Window(_orig):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            # 不扫真实 SAP 导出目录：本测试只验证进程生命周期
            for attr in ("_monitor_timer", "_countdown_timer"):
                obj = getattr(self, attr, None)
                if obj is not None:
                    obj.stop()
            QTimer.singleShot(500, lambda: _drive(self))

    entry.MainWindow = _Window

    def _drive(win):
        if SCENARIO == "stubborn":
            # 第 2 步：有个无父窗口的窗口拒绝关闭，quit() 会被 Qt 放弃
            class _Stubborn(QWidget):
                def closeEvent(self, event):
                    event.ignore()

            stubborn = _Stubborn()
            stubborn.show()
            _write_ready()                            # 马上关主窗口：测试从这里开始计时
            win.close()
            QTimer.singleShot(20000, _report_zombie)
        elif SCENARIO == "zombie":
            # 裴哥的路径：未读概览先藏起来 → 开无父窗口的模态看板 → 看板开着时关主窗口
            # → 再关看板 → 调用方把未读概览重新显示回来
            popup = QWidget(win, Qt.Window | Qt.Tool | Qt.FramelessWindowHint)
            popup.show()
            board = QDialog()
            board.setModal(True)
            popup.hide()
            QTimer.singleShot(1500, win.close)      # 看板开着：关主窗口
            QTimer.singleShot(3000, board.reject)   # 再关看板
            board.exec()
            _say("E2E BOARD CLOSED")
            popup.show()                            # 未读概览 _open_board 的收尾动作
            # 回到这里说明事件循环还在转；进程若真是要退，早该退了
            QTimer.singleShot(8000, _report_zombie)
        elif SCENARIO == "leftover":
            # 残留实例：主窗口不可见、事件循环还在。真实残留是「退出请求被撤销」留下的，
            # 这里直接关掉「最后一个窗口关闭即退出」来稳定造出同一个状态，只验证握手。
            QApplication.setQuitOnLastWindowClosed(False)
            win.hide()
            _write_ready()
            QTimer.singleShot(120000, _report_zombie)
        elif SCENARIO == "running":
            _write_ready()
            QTimer.singleShot(2500, win.close)      # 新实例握手完，正常关窗
            QTimer.singleShot(60000, _report_zombie)
        else:
            raise SystemExit("unknown scenario " + SCENARIO)

    rc = entry.main()
    _say("E2E EXIT %r" % (rc,))
    return rc


if SCENARIO == "client":
    sys.exit(_client())
sys.exit(_instance())
