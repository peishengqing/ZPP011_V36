# -*- coding: utf-8 -*-
"""进程生命周期：关主窗口必退出 + 单实例握手（v44.35）。

报障（裴哥 2026-12-12）：run_pyside6.bat 闪退——双击后控制台一闪就没，窗口不出。

取证
----
双击启动时有一个残留进程还占着单实例管道 ``ZPP011-single-instance``，但它的主窗口
早已关闭。单实例保护的设计是「新进程连上旧实例、发一个 ACTIVATE 就自行退出」，
旧实例却没有窗口可弹 → 用户只看到控制台闪一下。

残留进程的成因（真窗口平台 + 纯 Qt 小实验均已复现）：替代料看板是无父窗口的
独立窗口。它开着时关主窗口，Qt 不认为「最后一个窗口已关」；再关看板时 Qt 发出
lastWindowClosed 并请求退出，但看板的调用方（未读概览的 _open_board）紧接着把未读
概览小窗重新显示出来——这次退出被 Qt 取消。结果主窗口、看板都没了，事件循环
继续跑，屏幕上只剩右下角一个很容易被忽略的小窗。

三层防线
--------
1. ``begin_process_exit`` —— 主窗口 closeEvent 被接受后由启动入口调用：
   ``quit()`` 关掉全部窗口并退出事件循环（含无父窗口弹窗的嵌套模态循环）；
   Qt 6 的 ``quit()`` 是「请求」，有窗口拒绝关闭时会被放弃 → 2 秒后循环还在就
   ``exit(0)`` 强制退出；再留一个退出看门狗兜底（非守护线程收尾、原生弹窗卡住）。
2. ``install_activation_handler`` —— 旧实例侧收到 ACTIVATE：主窗口可见就提到前台；
   主窗口已不可见（关窗后残留）就回 QUIT 并让位退出。
3. ``notify_existing_instance`` —— 新实例侧发 ACTIVATE 并等回话：只有旧实例明确回
   QUIT 时本进程才接着启动，否则照旧退出（兼容不回话的旧版本）。

握手时序注意（Windows 命名管道实测）：写完立刻关闭自己这一端，对方有概率读不到
这条数据（3 次丢 2 次）。所以**发完消息的一端要保持连接，直到对端读完并断开**。

环境变量 ``ZPP011_SINGLE_INSTANCE_NAME`` 可改管道名（测试 / 沙箱用，免得占真实锁）。
"""
import logging
import os
import threading
import time

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalSocket

DEFAULT_LOCK_NAME = "ZPP011-single-instance"

REQUEST_ACTIVATE = b"ACTIVATE"
NO_INSTANCE = None       # 没有实例在监听：本进程应当启动为主实例
REPLY_KEEP = "KEEP"      # 旧实例已把窗口提到前台
REPLY_QUIT = "QUIT"      # 旧实例主窗口已关（残留进程），它会让位退出
REPLY_NONE = "NO_REPLY"  # 旧实例没回话：正在启动 / 正忙 / 旧版本不回话

# 旧实例回 QUIT 后，最多等新实例这么久断开连接；超时也照常让位
# （新实例一直在阻塞等回话，读到即断开，正常用不到这个兜底）。
_YIELD_GRACE_MS = 1000
WATCHDOG_NAME = "zpp011-exit-watchdog"
# quit() 被放弃（有窗口拒绝关闭）时，这么久之后直接退出事件循环
_FORCE_EXIT_DELAY_MS = 2000

_watchdog = None


def _logger():
    return logging.getLogger("ZPP011")


def lock_name():
    return os.environ.get("ZPP011_SINGLE_INSTANCE_NAME") or DEFAULT_LOCK_NAME


# ---------------------------------------------------------------------------
# 3. 新实例侧：通知已有实例
# ---------------------------------------------------------------------------

def notify_existing_instance(name, wait_ms=1500):
    """已有实例在跑 → 发 ACTIVATE 并等回话。

    返回 ``NO_INSTANCE`` / ``REPLY_KEEP`` / ``REPLY_QUIT`` / ``REPLY_NONE``。
    """
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(300):
        return NO_INSTANCE
    # 发完不急着断开：等回话期间保持连接，对端才一定读得到 ACTIVATE
    sock.write(REQUEST_ACTIVATE)
    sock.waitForBytesWritten(300)
    data = bytearray()
    if sock.waitForReadyRead(wait_ms):
        data += bytes(sock.readAll())
    sock.disconnectFromServer()
    text = bytes(data).strip().decode("ascii", "replace")
    if text in (REPLY_KEEP, REPLY_QUIT):
        return text
    return REPLY_NONE


def wait_lock_released(name, timeout=5.0):
    """等旧实例释放管道（它回 QUIT 后随即让位退出）。连不上 = 已释放。"""
    deadline = time.monotonic() + timeout
    while True:
        probe = QLocalSocket()
        probe.connectToServer(name)
        held = probe.waitForConnected(100)
        probe.disconnectFromServer()
        if not held:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


# ---------------------------------------------------------------------------
# 2. 旧实例侧：响应 ACTIVATE
# ---------------------------------------------------------------------------

def _once(fn):
    """包一层：无论触发几次只执行一次。"""
    done = []

    def _run():
        if not done:
            done.append(True)
            fn()
    return _run


def _call_quietly(fn):
    try:
        fn()
    except Exception:
        _logger().exception("残留实例让位退出失败")


def _reply(conn, payload):
    """写回话。连接保持到对端断开再销毁——提前关会让没被读走的回话丢失。"""
    if conn.state() != QLocalSocket.ConnectedState:
        conn.deleteLater()
        return
    conn.write(payload)
    conn.waitForBytesWritten(300)
    conn.disconnected.connect(conn.deleteLater)


def install_activation_handler(server, window, on_yield):
    """给主实例装上「被再次启动」的处理，返回处理函数。

    * 主窗口可见（含最小化）→ 提到前台，回 ``KEEP``；
    * 主窗口已不可见 → 这是关窗后没退干净的残留进程：回 ``QUIT``，等新实例断开
      连接后调用 ``on_yield()`` 让位（由入口负责真正退出进程）。
    """
    def _handle():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        try:
            if conn.waitForReadyRead(300):
                conn.readAll()        # 目前只有 ACTIVATE 一种请求，内容不参与分支
            try:
                shown = window.isVisible()
            except RuntimeError:
                shown = False          # C++ 对象已销毁，视同主窗口不存在
            if shown:
                if window.isMinimized():
                    window.showNormal()
                window.raise_()
                window.activateWindow()
                _reply(conn, REPLY_KEEP.encode("ascii"))
                return
            _logger().warning(
                "[warning] 收到新实例的启动请求，但主窗口已关闭——本进程是残留实例，让位退出")
            _reply(conn, REPLY_QUIT.encode("ascii"))
            yield_now = _once(lambda: _call_quietly(on_yield))
            conn.disconnected.connect(yield_now)
            QTimer.singleShot(_YIELD_GRACE_MS, yield_now)
        except Exception:
            _logger().exception("处理新实例的激活请求失败")

    server.newConnection.connect(_handle)
    return _handle


# ---------------------------------------------------------------------------
# 1. 关主窗口 → 进程退出
# ---------------------------------------------------------------------------

def begin_process_exit(app, watchdog_seconds=10.0, force_after_ms=_FORCE_EXIT_DELAY_MS):
    """主窗口已关：退出整个进程。

    1. ``quit()``：关掉全部窗口并退出本线程的事件循环——包括无父窗口弹窗
       （替代料看板等）的嵌套模态循环。此时就退出，后面谁再 show() 窗口也拦不住。
    2. Qt 6 的 ``quit()`` 只是「请求」，有两种失效：有窗口拒绝关闭时被放弃；
       ``app.exec()`` 没在跑时是空操作。``force_after_ms`` 之后循环还在，
       就 ``exit(0)`` 强制退出。
    3. 退出看门狗：正常退出被卡住（原生弹窗、非守护线程收尾）时到点硬退。

    可重复调用。返回看门狗定时器。
    """
    app.quit()
    if force_after_ms is not None:
        QTimer.singleShot(force_after_ms, lambda: _force_loop_exit(app))
    return arm_exit_watchdog(watchdog_seconds)


def _force_loop_exit(app):
    try:
        _logger().warning("[warning] 关窗后仍有窗口未随主窗口关闭，直接退出事件循环")
        app.exit(0)
    except RuntimeError:
        pass                   # QApplication 已销毁，进程本来就在退出


def arm_exit_watchdog(delay_seconds=10.0, exit_code=0):
    """上退出看门狗：``delay_seconds`` 秒后进程若还活着就硬退。

    看门狗是守护线程——正常退出时随解释器一起结束，不会反过来拖住退出。
    返回定时器，可用 ``cancel_exit_watchdog`` 撤销。
    """
    global _watchdog
    cancel_exit_watchdog()

    def _force():
        try:
            _logger().warning(
                "[warning] 关窗后 %.0f 秒仍未退出，强制结束进程", delay_seconds)
        except Exception:
            pass
        os._exit(exit_code)

    timer = threading.Timer(delay_seconds, _force)
    timer.daemon = True
    timer.name = WATCHDOG_NAME
    timer.start()
    _watchdog = timer
    return timer


def cancel_exit_watchdog():
    """撤销看门狗（测试用，避免它落在后面的测试上）。"""
    global _watchdog
    timer, _watchdog = _watchdog, None
    if timer is not None:
        timer.cancel()
