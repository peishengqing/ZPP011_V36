# -*- coding: utf-8 -*-
"""分析完成后后台自动回填跨月归档（v44.59）。

源 Excel 新增/变化后，月度归档（monthly_archive.db）不刷新就看不出新月份；
此前只能进「跨月偏差趋势看板」手点「回填归档」。现在分析完成后在后台线程
自动跑 backfill（文件没变时走增量秒回）；结果只写日志，不打扰用户。
"""
from PySide6.QtCore import QThread, Signal


class AutoBackfillWorker(QThread):
    """后台线程：扫数据目录回填月度归档（增量，文件没变直接跳过）。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self._cancel = False
        # v44.60：回填动辄上百个文件、一分多钟，跑最低优先级，不跟主界面抢 CPU
        # （否则用户点表格/滚动能明显感到一卡一卡的「未响应」）。
        self.setPriority(QThread.LowestPriority)

    def request_cancel(self):
        """协作式取消：回填在下一个文件边界检查并中止（关窗收尾用）。"""
        self._cancel = True

    def run(self):
        try:
            from config.paths import get_data_dir
            from core.monthly_archive_builder import backfill

            def _progress(i, t, name):
                if self._cancel:
                    raise RuntimeError("cancelled")

            stat = backfill(get_data_dir(), progress=_progress)
            self.done.emit(stat or {})
        except Exception as e:  # noqa: BLE001 — 后台回填失败只记日志
            if not self._cancel:
                self.failed.emit(f"{type(e).__name__}: {e}")


def kick_auto_backfill(mw, source_file=None):
    """在 mw 上起一个后台回填线程（已有在跑则跳过）。返回 worker 或 None。

    source_file 给了就要求它在数据目录（含「前期」子目录）之下 —— 回填只扫
    get_data_dir()，分析的不是这里面的文件（比如测试临时文件 / 别处打开的文件）
    时自动回填没有意义，还会去读无关目录。
    """
    if mw is None:
        return None
    w = getattr(mw, "_monthly_backfill_worker", None)
    if w is not None:
        try:
            if w.isRunning():
                return w
        except RuntimeError:
            pass
    try:
        import os
        from config.paths import get_data_dir
        d = get_data_dir()
        if not d or not os.path.isdir(d):
            return None
        if source_file:
            root = os.path.normcase(os.path.realpath(d))
            src = os.path.normcase(os.path.realpath(str(source_file)))
            if not (src == root or src.startswith(root + os.sep)):
                return None
    except Exception:  # noqa: BLE001
        return None

    def _log(msg, level="debug"):
        try:
            mw.log(msg, level)
        except Exception:  # noqa: BLE001
            pass

    worker = AutoBackfillWorker()

    def _on_done(stat):
        try:
            if not stat.get("unchanged") and int(stat.get("rows") or 0) > 0:
                _tag = "增量" if stat.get("incremental") else "全量"
                _log("跨月归档已自动更新（%s，新读 %s 个文件）→ %s 行（%ss）"
                     % (_tag, stat.get("parsed", 0), stat.get("rows", 0),
                        stat.get("seconds", 0)), "info")
        except Exception:  # noqa: BLE001
            pass

    worker.done.connect(_on_done)
    worker.failed.connect(
        lambda msg: _log("跨月归档自动回填失败：%s" % msg, "warning"))
    worker.finished.connect(
        lambda: setattr(mw, "_monthly_backfill_worker", None)
        if getattr(mw, "_monthly_backfill_worker", None) is worker else None)
    mw._monthly_backfill_worker = worker
    worker.start()
    return worker
