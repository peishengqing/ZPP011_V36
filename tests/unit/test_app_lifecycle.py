# -*- coding: utf-8 -*-
"""v44.35 回归：关主窗口后进程必须退出 + 单实例握手。

报障（裴哥 2026-12-12）：run_pyside6.bat 闪退——双击后控制台一闪就没，窗口不出。

取证：有一个残留进程还占着单实例管道 ZPP011-single-instance，但它的主窗口早已关闭。
新启动的进程连上旧实例、发一个 ACTIVATE 就自行退出（单实例保护的设计），旧实例却
没有窗口可弹 → 用户只看到控制台闪一下。

成因（真窗口平台 + 纯 Qt 小实验均已复现）：替代料看板是无父窗口的独立窗口。它开着时
关主窗口，Qt 不认为「最后一个窗口已关」；再关看板时 Qt 发出 lastWindowClosed 并请求
退出，但未读概览的 _open_board 紧接着把弹窗重新显示回来——这次退出被 Qt 取消。

覆盖三层防线，端到端用例走的是真实启动入口 run_pyside6.main()（子进程）：
  · 关主窗口 → 进程退出（zombie）；
  · 残留实例收到新实例的启动请求 → 让位退出（leftover + client）；
  · 正常运行的实例收到启动请求 → 窗口提到前台、自己不退（running + client）。

握手用例不用线程模拟新实例：PySide 的 QLocalSocket.waitFor* 不释放 GIL，同进程里
一个线程等回话会把主线程（服务端）卡住，与真实的多进程场景不是一回事。
"""
import json
import os
import subprocess
import sys
import time
import uuid

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from utils import app_lifecycle as al  # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
_E2E = os.path.join(_HERE, "_app_lifecycle_e2e.py")


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

@pytest.fixture
def pipe_name():
    name = "zpp011-test-%s" % uuid.uuid4().hex
    yield name
    from PySide6.QtNetwork import QLocalServer
    QLocalServer.removeServer(name)


def _pump(predicate, timeout=3.0):
    """测试里没有常驻事件循环：手动泵事件直到 predicate 为真或超时。返回 predicate()。"""
    from PySide6.QtCore import QEventLoop
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        app.processEvents(QEventLoop.AllEvents, 50)
        time.sleep(0.01)
    return predicate()


class _Client:
    """测试用「新实例」。只负责连接和写请求；读回话放在服务端处理之后。"""

    def __init__(self, name):
        from PySide6.QtNetwork import QLocalSocket
        self.sock = QLocalSocket()
        self.sock.connectToServer(name)
        assert self.sock.waitForConnected(1000), "连不上测试管道"

    def request(self):
        self.sock.write(b"ACTIVATE")
        self.sock.waitForBytesWritten(300)

    def reply(self, wait_ms=1500):
        ok = self.sock.waitForReadyRead(wait_ms)
        return bytes(self.sock.readAll()) if ok else b""

    def disconnect(self):
        self.sock.disconnectFromServer()


def _serve(name, window, on_yield):
    from PySide6.QtNetwork import QLocalServer
    server = QLocalServer()
    assert server.listen(name), server.errorString()
    handle = al.install_activation_handler(server, window, on_yield)
    return server, handle


def _accept(server, handle):
    assert server.waitForNewConnection(2000), "没收到连接"
    handle()          # 没有事件循环，newConnection 不会被投递：手动调一次处理函数


# ---------------------------------------------------------------------------
# 3. 新实例侧：notify_existing_instance
# ---------------------------------------------------------------------------

def test_notify_without_running_instance_returns_NO_INSTANCE(pipe_name):
    assert al.notify_existing_instance(pipe_name) is al.NO_INSTANCE


def test_notify_when_old_instance_does_not_answer_returns_NO_REPLY(qapp, pipe_name):
    """旧实例正在启动 / 正忙 / 是不回话的旧版本：只监听、不处理。"""
    from PySide6.QtNetwork import QLocalServer
    server = QLocalServer()
    assert server.listen(pipe_name)
    started = time.monotonic()
    assert al.notify_existing_instance(pipe_name, wait_ms=300) == al.REPLY_NONE
    assert time.monotonic() - started >= 0.25, "没等满就下结论会把慢的旧实例当成不存在"
    server.close()


# ---------------------------------------------------------------------------
# 2. 旧实例侧：install_activation_handler
# ---------------------------------------------------------------------------

def test_visible_window_is_raised_and_answers_KEEP(qapp, pipe_name):
    from PySide6.QtWidgets import QWidget
    win = QWidget()
    win.show()
    yielded = []
    server, handle = _serve(pipe_name, win, lambda: yielded.append(1))
    client = _Client(pipe_name)
    client.request()
    _accept(server, handle)
    assert client.reply() == b"KEEP"
    client.disconnect()
    _pump(lambda: False, 0.05)
    assert yielded == [], "主窗口还在，不该让位"


def test_minimized_window_is_restored_and_answers_KEEP(qapp, pipe_name):
    from PySide6.QtWidgets import QWidget
    win = QWidget()
    win.show()
    win.showMinimized()
    assert win.isMinimized()
    server, handle = _serve(pipe_name, win, lambda: pytest.fail("主窗口最小化不等于已关闭"))
    client = _Client(pipe_name)
    client.request()
    _accept(server, handle)
    assert client.reply() == b"KEEP"
    client.disconnect()
    assert win.isVisible() and not win.isMinimized()


def test_closed_window_answers_QUIT_then_yields(qapp, pipe_name):
    from PySide6.QtWidgets import QWidget
    win = QWidget()
    win.show()
    win.close()                              # 主窗口已关 = 关窗后残留的进程
    assert not win.isVisible()
    yielded = []
    server, handle = _serve(pipe_name, win, lambda: yielded.append(1))
    client = _Client(pipe_name)
    client.request()
    _accept(server, handle)
    assert client.reply() == b"QUIT"
    client.disconnect()
    assert _pump(lambda: len(yielded) == 1, timeout=2.0), "新实例断开后没让位"
    assert yielded == [1]


def test_yields_even_if_new_instance_never_disconnects(qapp, pipe_name, monkeypatch):
    monkeypatch.setattr(al, "_YIELD_GRACE_MS", 150)
    from PySide6.QtWidgets import QWidget
    win = QWidget()                          # 从没 show 过：不可见
    yielded = []
    server, handle = _serve(pipe_name, win, lambda: yielded.append(1))
    client = _Client(pipe_name)
    client.request()
    _accept(server, handle)
    assert client.reply() == b"QUIT"
    assert _pump(lambda: len(yielded) == 1, timeout=2.0), "对端不断开也必须到点让位"
    client.disconnect()


def test_yield_runs_exactly_once(qapp, pipe_name, monkeypatch):
    """断开信号和超时兜底都会触发，让位只能执行一次。"""
    monkeypatch.setattr(al, "_YIELD_GRACE_MS", 150)
    from PySide6.QtWidgets import QWidget
    win = QWidget()
    yielded = []
    server, handle = _serve(pipe_name, win, lambda: yielded.append(1))
    client = _Client(pipe_name)
    client.request()
    _accept(server, handle)
    assert client.reply() == b"QUIT"
    client.disconnect()
    _pump(lambda: False, 0.6)
    assert yielded == [1]


def test_lock_name_follows_environment(monkeypatch):
    monkeypatch.delenv("ZPP011_SINGLE_INSTANCE_NAME", raising=False)
    assert al.lock_name() == al.DEFAULT_LOCK_NAME
    monkeypatch.setenv("ZPP011_SINGLE_INSTANCE_NAME", "zpp011-sandbox")
    assert al.lock_name() == "zpp011-sandbox"


# ---------------------------------------------------------------------------
# 1. 关主窗口 → begin_process_exit
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _no_watchdog_left_behind():
    yield
    al.cancel_exit_watchdog()


def _exit_in_nested_loop(qapp, force_after_ms):
    """在嵌套事件循环里调用 begin_process_exit，返回循环实际跑了多少秒。"""
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    started = time.monotonic()
    QTimer.singleShot(8000, loop.quit)       # 安全网：正常不该走到
    QTimer.singleShot(50, lambda: al.begin_process_exit(
        qapp, watchdog_seconds=120, force_after_ms=force_after_ms))
    loop.exec()
    return time.monotonic() - started


def test_force_exit_ends_the_loop_when_quit_does_nothing(qapp):
    """第 2 步：quit() 没起作用时，到点强制退出事件循环。

    Qt 6 的 quit() 有两种失效：app.exec() 没在跑时是空操作（本测试进程就是这种；
    真实应用不会），以及有窗口拒绝关闭时被放弃。两者在进程内表现相同，这里只验证
    「循环仍被结束」；quit() 正常生效、以及窗口拒绝关闭这两条路，由端到端用例在真实
    app.exec() 下验证。
    """
    from PySide6.QtWidgets import QDialog
    board = QDialog()
    board.setModal(True)
    board.show()
    elapsed = _exit_in_nested_loop(qapp, force_after_ms=300)
    assert elapsed < 3, "强制退出没生效，循环 %.1f 秒后才结束" % elapsed
    board.close()


def test_exit_watchdog_is_a_daemon_thread_and_can_be_cancelled():
    timer = al.arm_exit_watchdog(30)
    try:
        assert timer.daemon is True, "非守护线程会反过来拖住正常退出"
        assert timer.name == al.WATCHDOG_NAME
        assert timer.is_alive()
    finally:
        al.cancel_exit_watchdog()
    timer.join(2)
    assert not timer.is_alive()
    assert al._watchdog is None


def _run_py(code, timeout):
    root = os.path.dirname(os.path.dirname(_HERE))
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-c", code], cwd=root, env=env,
                          capture_output=True, text=True, timeout=timeout)


def test_exit_watchdog_hard_exits_a_stuck_process():
    r = _run_py(
        "import time\n"
        "from utils.app_lifecycle import arm_exit_watchdog\n"
        "arm_exit_watchdog(0.5)\n"
        "time.sleep(60)\n"
        "print('NOT REACHED')\n", timeout=40)
    assert r.returncode == 0
    assert "NOT REACHED" not in r.stdout


def test_exit_watchdog_does_not_hold_up_a_normal_exit():
    started = time.monotonic()
    r = _run_py(
        "from utils.app_lifecycle import arm_exit_watchdog\n"
        "arm_exit_watchdog(120)\n", timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    assert time.monotonic() - started < 45, "看门狗把正常退出拖住了"


# ---------------------------------------------------------------------------
# MainWindow / 未读概览的接线
# ---------------------------------------------------------------------------

@pytest.fixture
def main_window(qapp, tmp_path, monkeypatch):
    """真实 MainWindow；已读库 / 配对持久化 / 「上次看的厂」全部指到临时目录。"""
    import core.alert_monitor as am
    import core.read_status as rsc
    from domain.alt_material import alt_manager

    monkeypatch.setattr(rsc, "DB_PATH", str(tmp_path / "audit.db"))
    monkeypatch.setattr(rsc, "_CONN", None)
    monkeypatch.setattr(rsc, "_DDL_DONE", False)
    # 配对增删会写 %APPDATA%\ZPP011\config\alt_pairs.json——测试里一律不落盘
    monkeypatch.setattr(alt_manager, "_get_config_path", lambda: str(tmp_path / "alt_pairs.json"))
    monkeypatch.setattr(am.AlertMonitor, "start", lambda self: None)
    from gui_pyside6.main_window import MainWindow
    mw = MainWindow()
    mw.alt_controller.alt_pairs = []
    for attr in ("_monitor_timer", "_countdown_timer"):
        obj = getattr(mw, attr, None)
        if obj is not None:
            obj.stop()
    yield mw
    mw.deleteLater()


def test_main_window_emits_close_accepted_when_closed(main_window):
    got = []
    main_window.close_accepted.connect(lambda: got.append(1))
    main_window.close()
    assert got == [1], "启动入口靠这个信号决定退出进程"


def _popup(owner):
    from gui_pyside6.widgets.unread_summary_popup import UnreadSummaryPopup
    return UnreadSummaryPopup(
        [{"label": "替代料", "icon": "", "count": 1, "callback": lambda: None}], owner)


def test_unread_popup_comes_back_after_board_closes(qapp):
    from PySide6.QtWidgets import QWidget
    owner = QWidget()
    owner.show()
    popup = _popup(owner)
    popup.show()
    popup._open_board(lambda: None, "替代料看板")
    assert popup.isVisible(), "主窗口还在：看板关了要恢复显示（没清零就挂着）"
    popup.close()
    owner.close()


def test_unread_popup_stays_hidden_if_main_window_was_closed(qapp):
    """v44.35 触发点：看板一关 Qt 就请求退出，这里再 show() 会把那次退出取消掉。"""
    from PySide6.QtWidgets import QWidget
    owner = QWidget()
    owner.show()
    popup = _popup(owner)
    popup.show()

    def _board():
        owner.close()          # 看板开着期间，用户把主窗口关了

    popup._open_board(_board, "替代料看板")
    assert not owner.isVisible()
    assert not popup.isVisible(), "主窗口都没了，未读概览不该再冒出来"
    popup.close()


# ---------------------------------------------------------------------------
# 端到端：真实启动入口（子进程）
# ---------------------------------------------------------------------------

def _e2e_env(sandbox, name):
    appdata = os.path.join(sandbox, "AppData", "Roaming")
    local = os.path.join(sandbox, "AppData", "Local")
    temp = os.path.join(sandbox, "Temp")
    for d in (appdata, local, temp):
        os.makedirs(d, exist_ok=True)
    env = dict(os.environ)
    env.update({
        "HOME": sandbox, "USERPROFILE": sandbox, "APPDATA": appdata, "LOCALAPPDATA": local,
        "TEMP": temp, "TMP": temp, "QT_QPA_PLATFORM": "offscreen",
        "ZPP011_SINGLE_INSTANCE_NAME": name, "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    env.pop("ZPP011_E2E_READY", None)
    return env


def _wait_for_file(path, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not os.path.exists(path):
        time.sleep(0.2)
    return os.path.exists(path)


def test_e2e_closing_main_window_with_modal_board_open_exits(tmp_path):
    sandbox = str(tmp_path / "home")
    os.makedirs(sandbox)
    env = _e2e_env(sandbox, "zpp011-e2e-%s" % uuid.uuid4().hex)
    r = subprocess.run([sys.executable, _E2E, "zombie"], cwd=sandbox, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=150)
    assert "E2E BOARD CLOSED" in r.stdout, r.stdout[-1500:] + r.stderr[-2500:]
    assert "E2E ZOMBIE" not in r.stdout, "关主窗口后进程残留"
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-2500:]


def test_e2e_window_refusing_to_close_does_not_leave_a_leftover(tmp_path):
    """第 2 步强制退出：quit() 被拒绝关闭的窗口挡住，2 秒后 exit(0)。

    如果只靠 10 秒看门狗硬退，说明第 2 步没生效——这里从关主窗口起计时卡上限。
    """
    sandbox = str(tmp_path / "home")
    os.makedirs(sandbox)
    env = _e2e_env(sandbox, "zpp011-e2e-%s" % uuid.uuid4().hex)
    ready = os.path.join(sandbox, "stubborn_ready")
    env["ZPP011_E2E_READY"] = ready
    old = subprocess.Popen([sys.executable, _E2E, "stubborn"], cwd=sandbox, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
    try:
        assert _wait_for_file(ready), "旧实例没起来"
        closed_at = time.monotonic()
        out = old.communicate(timeout=60)[0]
        assert "E2E ZOMBIE" not in out, out[-2000:]
        assert old.returncode == 0, out[-2000:]
        assert time.monotonic() - closed_at < 8, "关主窗口后拖了很久才退出，2 秒强制退出没生效"
    finally:
        if old.poll() is None:
            old.kill()
            old.wait(timeout=10)


def test_e2e_leftover_instance_yields_to_the_new_launch(tmp_path):
    sandbox = str(tmp_path / "home")
    os.makedirs(sandbox)
    name = "zpp011-e2e-%s" % uuid.uuid4().hex
    env = _e2e_env(sandbox, name)
    ready = os.path.join(sandbox, "leftover_ready")
    env["ZPP011_E2E_READY"] = ready
    old = subprocess.Popen([sys.executable, _E2E, "leftover"], cwd=sandbox, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
    try:
        assert _wait_for_file(ready), "旧实例没进入「主窗口已隐藏」状态"
        client = subprocess.run([sys.executable, _E2E, "client"], cwd=sandbox, env=env,
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=60)
        lines = [ln for ln in client.stdout.splitlines() if ln.startswith("E2E CLIENT ")]
        assert lines, client.stdout[-1500:] + client.stderr[-2500:]
        answer = json.loads(lines[-1][len("E2E CLIENT "):])
        assert answer["reply"] == "QUIT", "旧实例主窗口已关，应当让位而不是装作已激活"
        assert answer["released"] is True, "旧实例回话后没有放开单实例锁"
        assert old.wait(timeout=30) == 0
    finally:
        if old.poll() is None:
            old.kill()
            old.wait(timeout=10)


def test_e2e_running_instance_is_raised_not_replaced(tmp_path):
    sandbox = str(tmp_path / "home")
    os.makedirs(sandbox)
    name = "zpp011-e2e-%s" % uuid.uuid4().hex
    env = _e2e_env(sandbox, name)
    ready = os.path.join(sandbox, "running_ready")
    env["ZPP011_E2E_READY"] = ready
    old = subprocess.Popen([sys.executable, _E2E, "running"], cwd=sandbox, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
    try:
        assert _wait_for_file(ready), "旧实例没起来"
        client = subprocess.run([sys.executable, _E2E, "client"], cwd=sandbox, env=env,
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=60)
        lines = [ln for ln in client.stdout.splitlines() if ln.startswith("E2E CLIENT ")]
        assert lines, client.stdout[-1500:] + client.stderr[-2500:]
        answer = json.loads(lines[-1][len("E2E CLIENT "):])
        assert answer == {"reply": "KEEP"}, "旧实例正常显示着，不该回 QUIT"
        assert old.wait(timeout=60) == 0
    finally:
        if old.poll() is None:
            old.kill()
            old.wait(timeout=10)
