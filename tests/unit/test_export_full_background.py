# -*- coding: utf-8 -*-
"""导出完整报告的后台线程接线回归（v44.54）。

背景：`export_full_analysis_background` 曾把 `do_analysis_v2` 直接在 UI 线程同步跑，
只靠 processEvents 维持重绘（大文件时界面卡顿、取消不灵）；`_FullReportWorker`
（gui_pyside6/workers/report_workers.py）早就写好却零使用。v44.54 接上后：
分析跑在独立 QThread，进度/完成/失败走信号回主线程，期间置 `_heavy_busy`，
线程结束（成功/失败/取消）后复位。

本测试用假 worker 替换真线程（不跑真分析），只验证接线：
① 走 worker、完成后复位 _heavy_busy 并回调 on_full_report_done；
② 取消 → 只记 warning，不弹错误框；
③ 失败 → 错误框带 detail，日志记 error。
"""
import os
import sys

import pytest
from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import QApplication

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from gui_pyside6.controllers import export_controller as ec  # noqa: E402
from gui_pyside6.workers import report_workers  # noqa: E402


class _FakeWorker(QThread):
    """替身 _FullReportWorker：按 mode 发信号，不跑真分析。"""

    progress = Signal(int, str)
    finished_ok = Signal(str)
    failed = Signal(str)

    instances = []
    mode = "ok"          # ok / cancel / fail
    fail_msg = "boom"

    def __init__(self, **kwargs):
        super().__init__(kwargs.get("parent"))
        self.kwargs = kwargs
        self.output_path = kwargs.get("output_path")
        self.cancel_requested = False
        _FakeWorker.instances.append(self)

    def request_cancel(self):
        self.cancel_requested = True

    def run(self):
        self.progress.emit(30, "读取源文件")
        if self.cancel_requested or _FakeWorker.mode == "cancel":
            self.failed.emit("已取消")
        elif _FakeWorker.mode == "fail":
            self.failed.emit(_FakeWorker.fail_msg)
        else:
            self.finished_ok.emit(self.output_path)


class _FakeMW(QObject):
    """替身 MainWindow：只需 _heavy_busy / _analysis_params 两个属性。"""

    def __init__(self):
        super().__init__()
        self._heavy_busy = False
        self._analysis_params = {}


@pytest.fixture
def wired(qapp, monkeypatch):
    """装好假 worker / 假弹窗，返回 (ctrl, mw, 记录表)。"""
    _FakeWorker.instances = []
    _FakeWorker.mode = "ok"
    monkeypatch.setattr(report_workers, "_FullReportWorker", _FakeWorker)

    mw = _FakeMW()
    ctrl = ec.ExportController(mw)
    rec = {"done": [], "errors": [], "logs": []}
    ctrl.on_full_report_done = lambda p, c, w: rec["done"].append((p, c))
    monkeypatch.setattr(ec.message_box, "error",
                        lambda *a, **kw: rec["errors"].append((a, kw)))
    ctrl.log_message.connect(lambda msg, level: rec["logs"].append((msg, level)))
    return ctrl, mw, rec


def _run_and_wait(ctrl, rec, tmp_path):
    save = str(tmp_path / "报告.xlsx")
    cache = str(tmp_path / "缓存.xlsx")
    ctrl.export_full_analysis_background(
        save, {"input_file": "x.xlsx", "alt_pairs": []}, cache, None)
    assert _FakeWorker.instances, "没有创建 worker"
    worker = _FakeWorker.instances[-1]
    assert worker.wait(3000), "假 worker 应在 3 秒内结束"
    for _ in range(10):  # 排队信号回主线程后再断言
        QApplication.processEvents()
    return worker, save, cache


def test_export_runs_in_worker_and_resets_busy(wired, tmp_path):
    ctrl, mw, rec = wired
    worker, save, cache = _run_and_wait(ctrl, rec, tmp_path)

    assert mw._heavy_busy is False, "线程结束后 _heavy_busy 必须复位"
    assert rec["done"] == [(save, cache)], "完成后必须回调 on_full_report_done"
    assert rec["errors"] == [], "成功路径不该弹错误框"
    assert ctrl._full_report_worker is None, "线程对象完成后要释放引用"
    # closeEvent 收尾循环按 mw._full_report_worker 查找（v42.26 契约）
    assert mw._full_report_worker is None, "MainWindow 上的 worker 引用也要释放"
    assert worker.kwargs["output_path"] == save
    assert worker.kwargs["input_file"] == "x.xlsx"


def test_export_cancel_logs_warning_without_error_dialog(wired, tmp_path):
    ctrl, mw, rec = wired
    _FakeWorker.mode = "cancel"
    _run_and_wait(ctrl, rec, tmp_path)

    assert rec["errors"] == [], "取消不是错误，不该弹错误框"
    assert any(level == "warning" and "取消" in msg for msg, level in rec["logs"])
    assert rec["done"] == []
    assert mw._heavy_busy is False


def test_export_failure_shows_error_with_detail(wired, tmp_path):
    ctrl, mw, rec = wired
    _FakeWorker.mode = "fail"
    _FakeWorker.fail_msg = "磁盘已满"
    _run_and_wait(ctrl, rec, tmp_path)

    assert len(rec["errors"]) == 1, "失败必须弹一次错误框"
    _args, kwargs = rec["errors"][0]
    assert kwargs.get("detail") == "磁盘已满", "worker 的错误信息要进 detail"
    assert any(level == "error" and "磁盘已满" in msg for msg, level in rec["logs"])
    assert rec["done"] == []
    assert mw._heavy_busy is False
