# -*- coding: utf-8 -*-
"""FileMonitorController「已加载登记」（v43.388）回归测试。

场景：文件已加载成功（手动选择或监控自动加载），但该文件随后被 Excel/WPS
占用（_monitor_file_busy=True）。修复前监控每轮扫描都把它当新文件排队、
占用重试、放弃、再排队，每 ~24 秒刷一轮日志、永不停止；修复后
mark_file_loaded 登记指纹，同一版本静默跳过；文件重新导出（指纹变化）
仍会照常触发自动加载。
"""
import json
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QObject  # noqa: E402

from gui_pyside6.controllers.file_monitor_controller import (  # noqa: E402
    _AUTO_LOAD_BUSY_MAX_RETRY,
    FileMonitorController,
)


class _FakeAnalysisController:
    """监控自动加载读 analysis_controller.worker 判断「分析是否在跑」。"""
    worker = None


class _FakeMW(QObject):
    """最小 MainWindow 替身：监控控制器只用到 current_input_file / log / QTimer 父对象。"""

    def __init__(self):
        super().__init__()
        self.current_input_file = None
        self._heavy_busy = False
        self.analysis_controller = _FakeAnalysisController()
        self.logs = []

    def log(self, msg, level="info"):
        self.logs.append((level, msg))


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def ctrl(qapp, tmp_path):
    mw = _FakeMW()
    c = FileMonitorController(mw)
    c._monitor_dir = str(tmp_path)      # 指向临时目录，绝不碰真实监控目录
    c._monitor_state_path = str(tmp_path / "monitor_state.json")  # 跨会话记忆也隔离
    c._monitor_delay_ms = 0             # 立即触发加载尝试（无事件循环则不会真跑）
    return c


def _write_excel_like(path, size=100):
    with open(path, "wb") as f:
        f.write(b"x" * size)
    return str(path)


def _key(fp):
    st = os.stat(fp)
    return (os.path.normpath(fp), int(st.st_mtime), st.st_size)


def test_mark_file_loaded_registers_fingerprint(ctrl, tmp_path):
    fp = _write_excel_like(tmp_path / "a.xlsx")
    ctrl.mark_file_loaded(fp)
    assert _key(fp) in ctrl._monitor_loaded


def test_loaded_file_not_requeued_even_if_busy(ctrl, tmp_path):
    """核心回归：已登记的文件即使被占用，扫描也不再排队/刷「监控到新文件」。"""
    fp = _write_excel_like(tmp_path / "b.xlsx")
    ctrl.mark_file_loaded(fp)
    ctrl._monitor_file_busy = lambda p: True   # 模拟被 Excel/WPS 占用
    ctrl._scan_monitor_dir()                   # 第 1 轮：建立 size 基线
    ctrl._scan_monitor_dir()                   # 第 2 轮：稳定 → 应命中已加载指纹直接跳过
    assert ctrl._monitor_pending == set()
    assert not any("监控到新文件" in m for _lvl, m in ctrl.mw.logs)
    assert not any("被占用" in m for _lvl, m in ctrl.mw.logs)


def test_new_file_still_triggers(ctrl, tmp_path):
    """未登记的新文件仍照常排队提示（监控主功能不回归）。"""
    _write_excel_like(tmp_path / "c.xlsx")
    ctrl._scan_monitor_dir()
    ctrl._scan_monitor_dir()
    assert any("监控到新文件" in m for _lvl, m in ctrl.mw.logs)
    assert len(ctrl._monitor_pending) == 1


def test_reexport_triggers_again(ctrl, tmp_path):
    """同名文件重新导出（大小/mtime 变化 → 指纹不同）仍会再次排队自动加载。"""
    fp = _write_excel_like(tmp_path / "d.xlsx", size=100)
    ctrl.mark_file_loaded(fp)
    _write_excel_like(tmp_path / "d.xlsx", size=200)      # 重新导出：内容变化
    os.utime(fp, (time.time() + 10, time.time() + 10))    # 确保 mtime 变化
    assert _key(fp) != next(iter(ctrl._monitor_loaded))   # 指纹确已不同
    ctrl._monitor_last_size.pop(os.path.normpath(fp), None)
    ctrl._scan_monitor_dir()
    ctrl._scan_monitor_dir()
    assert any("监控到新文件" in m for _lvl, m in ctrl.mw.logs)
    assert len(ctrl._monitor_pending) == 1


def test_mark_file_loaded_tolerates_bad_path(ctrl):
    """登记对无效路径静默容忍（不抛异常、不崩监控、不误登记）。"""
    ctrl.mark_file_loaded(None)
    ctrl.mark_file_loaded("Z:/不存在的目录/不存在.xlsx")
    assert ctrl._monitor_loaded == set()


# ═══════════ v44.28：Excel/WPS 锁文件（~$）跳过 ═══════════

def test_lockfile_rejected_by_filter(ctrl):
    """~$ 锁文件直接不进候选；正主文件与普通后缀过滤不受影响。"""
    assert ctrl._is_monitor_accepted_file("ZPP011_20261201-20261210.xlsx")
    assert not ctrl._is_monitor_accepted_file("~$ZPP011_20261201-20261210.xlsx")
    assert not ctrl._is_monitor_accepted_file("说明.txt")
    assert not ctrl._is_monitor_accepted_file("~$说明.docx")


def test_lockfile_never_queued(ctrl, tmp_path):
    """核心回归：正主文件被 Excel 打开时（锁文件 mtime 最新），监控不再
    反复排队锁文件、每 ~24s 刷「监控到新文件/被占用」。"""
    _write_excel_like(tmp_path / "~$ZPP011_20261201-20261210.xlsx")
    ctrl._scan_monitor_dir()
    ctrl._scan_monitor_dir()
    assert ctrl._monitor_pending == set()
    assert not any("监控到新文件" in m for _lvl, m in ctrl.mw.logs)
    assert not any("被占用" in m for _lvl, m in ctrl.mw.logs)


def test_lockfile_does_not_shadow_real_file(ctrl, tmp_path):
    """正主文件与锁文件并存：锁文件被跳过，正主文件照常排队自动加载。"""
    real = _write_excel_like(tmp_path / "ZPP011_20261201-20261210.xlsx")
    lock = _write_excel_like(tmp_path / "~$ZPP011_20261201-20261210.xlsx", size=1)
    os.utime(lock, (time.time() + 20, time.time() + 20))   # 锁文件 mtime 最新（旧逻辑会选中它）
    ctrl._scan_monitor_dir()
    ctrl._scan_monitor_dir()
    assert any(k[0] == os.path.normpath(real) for k in ctrl._monitor_pending), \
        "正主文件应照常排队: %s" % ctrl._monitor_pending
    assert not any(os.path.basename(k[0]).startswith("~$") for k in ctrl._monitor_pending)


# ═══════════ v44.55：跨会话「已加载」记忆（启动自动加载新导出） ═══════════

def _state_loaded(ctrl):
    with open(ctrl._monitor_state_path, encoding="utf-8") as f:
        return json.load(f).get("loaded", [])


def test_seed_first_run_marks_newest_as_baseline(ctrl, tmp_path):
    """首次运行（无落盘状态）：最新文件登记为基线并落盘，避免启动即分析。"""
    fp = _write_excel_like(tmp_path / "first.xlsx")
    ctrl._seed_monitor_baseline()
    assert _key(fp) in ctrl._monitor_loaded
    assert [os.path.normpath(str(p)) for p, _m, _s in _state_loaded(ctrl)] == \
        [os.path.normpath(fp)]


def test_seed_with_persisted_state_queues_new_export(ctrl, tmp_path):
    """核心回归（2026-12-18 实测事故）：导出新文件后启动程序 → 应自动加载。

    修复前每次启动都把目录最新文件无条件登记为基线且记忆只在内存，
    「导出 → 启动」永远不加载；修复后跨会话记忆里只有旧文件时，新导出的
    最新文件必须进排队。"""
    old = _write_excel_like(tmp_path / "old.xlsx")
    os.utime(old, (time.time() - 100, time.time() - 100))
    with open(ctrl._monitor_state_path, "w", encoding="utf-8") as f:
        json.dump({"loaded": [list(_key(old))]}, f)   # 上次会话只处理过旧文件
    new = _write_excel_like(tmp_path / "new.xlsx", size=200)
    os.utime(new, (time.time(), time.time()))
    ctrl._seed_monitor_baseline()
    ctrl._scan_monitor_dir()   # 第 1 轮：建立 size 基线
    ctrl._scan_monitor_dir()   # 第 2 轮：稳定 → 排队
    assert any(k[0] == os.path.normpath(new) for k in ctrl._monitor_pending), \
        "新导出文件应自动排队加载"
    assert any("监控到新文件" in m for _lvl, m in ctrl.mw.logs)


def test_seed_with_persisted_state_matching_newest_is_silent(ctrl, tmp_path):
    """重启但目录里没有新导出：最新文件与记忆一致 → 静默，不重复分析。"""
    fp = _write_excel_like(tmp_path / "same.xlsx")
    ctrl.mark_file_loaded(fp)      # 落盘：模拟上次会话已处理
    ctrl._monitor_loaded = set()
    ctrl._monitor_last_size = {}
    ctrl._seed_monitor_baseline()  # 恢复记忆
    ctrl._scan_monitor_dir()
    ctrl._scan_monitor_dir()
    assert ctrl._monitor_pending == set()
    assert not any("监控到新文件" in m for _lvl, m in ctrl.mw.logs)


def test_forget_fingerprint_removes_and_persists(ctrl, tmp_path):
    """分析失败回滚：撤销登记并落盘，重启后仍会重试该文件。"""
    fp = _write_excel_like(tmp_path / "retry.xlsx")
    ctrl.mark_file_loaded(fp)
    ctrl.forget_fingerprint(_key(fp))
    assert _key(fp) not in ctrl._monitor_loaded
    assert _state_loaded(ctrl) == []
    ctrl._monitor_loaded = set()
    ctrl._load_monitor_state()
    assert ctrl._monitor_loaded == set()


def test_timer_connected_to_scan(qapp, tmp_path, monkeypatch):
    """菜单开关启停的必须是真正驱动扫描的定时器（此前是没接 timeout 的死定时器）。

    在构造前替换 _scan_monitor_dir，定时器启动后必须在事件循环里调到它。
    """
    calls = []
    monkeypatch.setattr(FileMonitorController, "_scan_monitor_dir",
                        lambda self: calls.append(1))
    c = FileMonitorController(_FakeMW())
    c._monitor_dir = str(tmp_path)
    c._monitor_state_path = str(tmp_path / "monitor_state.json")
    c._monitor_timer.setInterval(10)
    c._monitor_timer.start()
    deadline = time.time() + 3
    while time.time() < deadline and not calls:
        qapp.processEvents()
        time.sleep(0.01)
    c._monitor_timer.stop()
    assert calls, "控制器定时器必须真正驱动 _scan_monitor_dir"


def test_refresh_monitor_dir_picks_up_config(ctrl, tmp_path, monkeypatch):
    """设置面板改数据目录后即时生效（此前控制器缓存旧目录，承诺即时生效实际要重启）。"""
    new_dir = tmp_path / "newdir"
    new_dir.mkdir()
    monkeypatch.setattr(
        "gui_pyside6.controllers.file_monitor_controller.get_data_dir",
        lambda: str(new_dir))
    ctrl.refresh_monitor_dir()
    assert ctrl._monitor_dir == str(new_dir)
    assert ctrl._monitor_last_size == {}


# ═══════════ v44.60：busy 重试去重 + 重试上限 ═══════════
# 2026-12-23 日志实锤：启动后同一文件被完整分析两次（09:17:01 / 09:17:35）——
# busy 重试链从不检查「等待期间文件是否已被别的路径加载」，也不封顶，
# 分析一结束就又触发一遍全量分析。


def test_busy_retry_gives_up_when_file_already_loaded(ctrl, tmp_path):
    """核心回归：等待期间该文件版本已被别的路径加载 → 立即放弃，不二次分析。"""
    fp = _write_excel_like(tmp_path / "e.xlsx")
    key = _key(fp)
    ctrl.mark_file_loaded(fp)              # 启动恢复/手动选择已登记该版本
    ctrl.mw.current_input_file = fp        # 且已是当前输入文件
    ctrl.mw._heavy_busy = True             # 模拟分析进行中
    ctrl._monitor_pending.add(key)
    started = []
    ctrl.mw._start_analysis = lambda: started.append(True)

    ctrl._auto_load_from_monitor(fp, key)  # 进入 busy 重试链

    assert key not in ctrl._monitor_pending   # 立即放弃，不再排队
    assert started == []                      # 没有再触发一次全量分析
    assert not any("自动加载" in m for _lvl, m in ctrl.mw.logs)


def test_busy_retry_caps_and_gives_up(ctrl, tmp_path):
    """重试有上限：连续 N 次仍在忙 → 放弃本次并提示，不再无限重试。"""
    fp = _write_excel_like(tmp_path / "f.xlsx")
    key = _key(fp)
    ctrl.mw._heavy_busy = True             # 长报告导出一直占着
    ctrl._monitor_pending.add(key)
    started = []
    ctrl.mw._start_analysis = lambda: started.append(True)

    n = _AUTO_LOAD_BUSY_MAX_RETRY
    for attempt in range(n):               # 0..n-1：每次都应继续等
        ctrl._auto_load_from_monitor(fp, key, attempt)
        assert key in ctrl._monitor_pending, f"attempt {attempt} 不应提前放弃"
    ctrl._auto_load_from_monitor(fp, key, n)   # 第 n 次：放弃
    assert key not in ctrl._monitor_pending
    assert started == []
    assert any("等待超时" in m for _lvl, m in ctrl.mw.logs)


def test_auto_load_proceeds_when_idle(ctrl, tmp_path):
    """正常路径不回归：空闲时新文件照常自动加载并触发分析。"""
    fp = _write_excel_like(tmp_path / "g.xlsx")
    key = _key(fp)
    ctrl.mw._heavy_busy = False
    started = []
    ctrl.mw._start_analysis = lambda: started.append(True)

    ctrl._auto_load_from_monitor(fp, key)

    assert ctrl.mw.current_input_file == os.path.normpath(fp)
    assert started == [True]
    assert any("自动加载" in m for _lvl, m in ctrl.mw.logs)


def test_auto_load_skips_reexport_only_if_same_version(ctrl, tmp_path):
    """重新导出（指纹变化）不受去重影响：当前输入文件路径相同但版本不同 → 照常加载。"""
    fp = _write_excel_like(tmp_path / "h.xlsx", size=100)
    old_key = _key(fp)
    ctrl.mark_file_loaded(fp)              # 旧版本已登记
    ctrl.mw.current_input_file = fp        # 当前输入文件就是它
    _write_excel_like(tmp_path / "h.xlsx", size=200)   # 重新导出：指纹变化
    os.utime(fp, (time.time() + 10, time.time() + 10))
    new_key = _key(fp)
    assert new_key != old_key
    started = []
    ctrl.mw._start_analysis = lambda: started.append(True)

    ctrl._auto_load_from_monitor(fp, new_key)

    assert started == [True]               # 新版本仍自动加载
