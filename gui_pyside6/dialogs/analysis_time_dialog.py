# -*- coding: utf-8 -*-
"""分析耗时趋势（v44.39）：每次分析的耗时 / 行数走势 + 明细。

裴哥 2026-12-12：分析耗时显示一下，然后添加个（耗时）趋势分析。

数据源：core.analysis_run_history（~/.zpp011_audit/analysis_runs.json），
每次分析完成自动记一笔。只读 + 画图，不碰分析逻辑。

布局：顶部一行摘要（最新耗时、比上次快慢、近期均值、走势）→ 走势图（柱 = 分析耗时，
线 = 行数）→ 明细表（旧 → 新可切「最近 20 / 50 次 / 全部」）。

出图沿用项目惯例（matplotlib），但走 Figure + Agg 的面向对象接口、在后台线程里画：
不 pyplot、不改全局后端——GUI 线程那边可能正挂着 qtagg。
"""
import io
import math

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QMessageBox,
)

from core import analysis_run_history as history
from gui_pyside6.components import dialog_chrome
from gui_pyside6.utils.table_autofit import install_adaptive
from gui_pyside6.widgets.toast import toast

CHART_W, CHART_H = 880, 270
WINDOW_SIZES = (20, 50, 0)          # 0 = 全部

# 亮/暗两套配色：图是离屏出的 PNG，不跟 Qt 主题 QSS，但**色值仍从主题令牌取**
# （设计令牌门禁：gui_pyside6 下字符串里不许出现表外色号，同 analysis/trend_html.py）。
from gui_pyside6.themes.tokens import TOKENS  # noqa: E402


def _chart_theme(theme):
    """图上的 7 个色位 → 本主题令牌（柱=主色、本次=警示色、行数线=成功色）。"""
    t = TOKENS[theme]
    return {"bg": t["surface"], "fg": t["text"], "grid": t["border"],
            "bar": t["primary"], "bar_last": t["warn"], "line": t["ok"],
            "avg": t["textFaint"]}


_THEME = {name: _chart_theme(name) for name in ("light", "dark")}
_CJK_FONTS = ["Microsoft YaHei", "Microsoft YaHei UI", "SimHei", "Noto Sans CJK SC",
              "PingFang SC", "DejaVu Sans"]


# ---------------------------------------------------------------------------
# 纯函数：摘要文案 / 走势图
# ---------------------------------------------------------------------------

def build_summary_text(summary):
    """summarize() 的结果 → 看板顶部那一行字。"""
    if not summary.get("count"):
        return "还没有分析耗时记录。做一次分析就会自动记下来。"
    parts = ["已记录 %d 次分析" % summary["count"],
             "最新 %s" % history.format_seconds(summary["latest"])]
    delta = summary.get("delta")
    if delta:
        parts.append("比上次%s %s" % ("快" if delta < 0 else "慢",
                                     history.format_seconds(abs(delta), digits=2)))
    elif delta == 0:
        parts.append("与上次相同")
    n = summary.get("recent_n") or 0
    if n:
        parts.append("近 %d 次平均 %s（中位 %s，最快 %s，最慢 %s）" % (
            n, history.format_seconds(summary["avg"]), history.format_seconds(summary["median"]),
            history.format_seconds(summary["min"]), history.format_seconds(summary["max"])))
    pct = summary.get("pct_change")
    if pct is not None and n >= 4:
        half = n // 2
        if abs(pct) < 1:
            trend = "基本持平"
        else:
            trend = "变快 %d%%" % round(abs(pct)) if pct < 0 else "变慢 %d%%" % round(pct)
        parts.append("走势：近 %d 次比前 %d 次%s" % (n - half, half, trend))
    return " · ".join(parts)


def _points(runs):
    """记录 → [(序号, 耗时秒, 行数, 时间标签)]，只留耗时是数的（非负）。"""
    pts = []
    for r in runs:
        e = history.to_number(r.get("elapsed"))
        if e is None or e < 0:
            continue
        rows = history.to_number(r.get("rows")) or 0.0
        pts.append((len(pts), e, rows, str(r.get("at", "") or "")))
    return pts


def build_chart_png(runs, dark=False, width_px=CHART_W, height_px=CHART_H):
    """把分析记录画成走势图，返回 PNG 字节；没有可画的数据返回 None。"""
    pts = _points(runs)
    if not pts:
        return None
    import matplotlib
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    pal = _THEME["dark" if dark else "light"]
    dpi = 100
    xs = [p[0] for p in pts]
    secs = [p[1] for p in pts]
    rows = [p[2] for p in pts]
    ats = [p[3] for p in pts]
    n = len(pts)
    avg = sum(secs) / n
    with matplotlib.rc_context({"font.sans-serif": _CJK_FONTS, "axes.unicode_minus": False}):
        fig = Figure(figsize=(width_px / dpi, height_px / dpi), dpi=dpi)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        ax.set_facecolor(pal["bg"])

        # 柱：分析耗时（左轴）；最后一张换色，一眼找到「这一次」
        colors = [pal["bar"]] * (n - 1) + [pal["bar_last"]]
        bars = ax.bar(xs, secs, width=0.62, color=colors, zorder=3)
        ax.axhline(avg, color=pal["avg"], ls="--", lw=1, zorder=2)
        # 平均线标注放左上：原来贴最右端，正好被「行数」折线和柱顶数字压住
        ax.annotate(" 平均 %s" % history.format_seconds(avg),
                    xy=(0.0, avg), xycoords=("axes fraction", "data"),
                    xytext=(2, 2), textcoords="offset points",
                    ha="left", va="bottom", fontsize=8, color=pal["avg"], zorder=6,
                    bbox=dict(boxstyle="square,pad=0.15", fc=pal["bg"], ec="none", alpha=0.85))
        if n <= 24:                        # 次数不多时把数值标在柱顶
            for x, v in zip(xs, secs):
                # 往上让开 2pt：柱顶数字原来会被「行数」折线盖住
                ax.annotate("%.1f" % v, xy=(x, v), xytext=(0, 2),
                            textcoords="offset points", ha="center", va="bottom",
                            fontsize=8, color=pal["fg"], zorder=6)

        # 线：行数（右轴）——看耗时和数据量的关系
        ax2 = ax.twinx()
        ax2.plot(xs, rows, color=pal["line"], marker="o", ms=3.5, lw=1.4, zorder=5)

        ax.set_ylabel("分析耗时（秒）", fontsize=9, color=pal["fg"])
        ax2.set_ylabel("行数", fontsize=9, color=pal["line"])
        ax.set_ylim(0, max(secs) * 1.3 or 1.0)
        ax2.set_ylim(0, max(rows) * 1.25 or 1.0)
        ax.yaxis.grid(True, color=pal["grid"], lw=0.6, zorder=0)
        ax.set_axisbelow(True)
        for a in (ax, ax2):
            a.spines["top"].set_visible(False)
            a.spines["left"].set_color(pal["grid"])
            a.spines["right"].set_color(pal["grid"])
            a.spines["bottom"].set_color(pal["grid"])
            a.tick_params(colors=pal["fg"], labelsize=8)
        for lbl in ax2.get_yticklabels():
            lbl.set_color(pal["line"])

        # 横轴：时间标签最多 9 个，免得挤成一团；末位单独留着，
        # 与倒数第二个太近时把倒数第二个去掉（原来最后两个标签会叠在一起）
        step = max(1, math.ceil(n / 8))
        ticks = list(range(0, n, step))
        if ticks and n - 1 - ticks[-1] < max(1, step // 2):
            ticks.pop()
        ticks.append(n - 1)
        ax.set_xticks(ticks)
        ax.set_xticklabels([ats[i][5:16] for i in ticks], fontsize=8)
        ax.set_xlim(-0.8, max(n - 0.2, 0.8))

        handles = [bars, ax2.lines[0]]
        ax.legend(handles, ["分析耗时（左轴，秒）", "行数（右轴）"],
                  loc="upper left", fontsize=8, frameon=False, labelcolor=pal["fg"])
        fig.tight_layout(pad=1.2)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi, facecolor=pal["bg"])
    return buf.getvalue()


class _ChartWorker(QThread):
    """后台线程：画走势图出 PNG（Agg），不占 GUI 线程。"""

    png_ready = Signal(bytes)
    chart_failed = Signal(str)

    def __init__(self, runs, dark, gen, width_px=CHART_W, height_px=CHART_H, parent=None):
        super().__init__(parent)
        self.runs = runs
        self.dark = dark
        self.gen = gen
        self.width_px = width_px
        self.height_px = height_px

    def run(self):
        try:
            png = build_chart_png(self.runs, self.dark, self.width_px, self.height_px)
            if png:
                self.png_ready.emit(png)
            else:
                self.chart_failed.emit("没有可画的数据")
        except Exception as e:  # noqa: BLE001 - 出图失败只是少一张图，要把原因亮出来
            self.chart_failed.emit(str(e))


def _guess_dark():
    try:
        from utils.theme_manager import Thm
        return bool(Thm.is_dark)
    except Exception:  # noqa: BLE001
        return False


class AnalysisTimeDialog(QDialog):
    """分析耗时趋势。runs 传 None 时读历史文件（正常用法）；测试可直接喂记录。"""

    def __init__(self, owner=None, dark=None, runs=None):
        super().__init__(owner)
        self.owner = owner
        self.dark = bool(dark) if dark is not None else _guess_dark()
        self._runs_source = runs            # None = 每次都从历史文件读
        self._runs = []
        self._worker = None
        self._gen = 0
        self._png = None
        self._build_ui()
        self.reload()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        dialog_chrome.apply(self, dialog_chrome.TIER_LARGE,
                            "分析耗时趋势", "每次分析的耗时与数据量走势")
        root = QVBoxLayout(self)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        _f = self.summary_label.font()
        _f.setBold(True)
        self.summary_label.setFont(_f)
        root.addWidget(self.summary_label)

        self.chart_label = QLabel("")
        self.chart_label.setAlignment(Qt.AlignCenter)
        self.chart_label.setMinimumSize(CHART_W, CHART_H)
        self.chart_label.setObjectName("analysisTimeChart")
        root.addWidget(self.chart_label)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("显示范围"))
        self.window_combo = QComboBox()
        self.window_combo.addItems(["最近 20 次", "最近 50 次", "全部"])
        self.window_combo.currentIndexChanged.connect(self._on_window_changed)
        bar.addWidget(self.window_combo)
        bar.addStretch()
        self.count_label = QLabel("")
        self.count_label.setToolTip("记录文件：%s" % history.history_path())
        bar.addWidget(self.count_label)
        self.clear_btn = QPushButton("清除历史")
        self.clear_btn.clicked.connect(self._on_clear)
        bar.addWidget(self.clear_btn)
        root.addLayout(bar)

        self.table = QTableWidget(self)
        self._columns = ["时间", "触发", "来源文件", "行数", "分析耗时", "每万行耗时",
                         "完整报告", "版本"]
        self.table.setColumnCount(len(self._columns))
        self.table.setHorizontalHeaderLabels(self._columns)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        install_adaptive(self.table, mode='content', respect_fixed=False,
                         key='analysis_time_trend')
        root.addWidget(self.table, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(lambda: self.reload(reread=True))
        btns.addWidget(refresh_btn)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(close_btn)
        root.addLayout(btns)

    # ------------------------------------------------------------- 数据
    def _window_size(self):
        return WINDOW_SIZES[max(0, self.window_combo.currentIndex())]

    def _window(self):
        n = self._window_size()
        return self._runs[-n:] if n else list(self._runs)

    def reload(self, reread=False):
        """刷新摘要 / 明细表 / 走势图。reread=True 时重新读历史文件。"""
        if reread or self._runs_source is None:
            self._runs_source = None
            self._runs = history.load_runs()
        else:
            self._runs = list(self._runs_source)
        self._fill_table()
        self.summary_label.setText(build_summary_text(history.summarize(self._window())))
        shown = len(self._window())
        self.count_label.setText("显示 %d / %d 条" % (shown, len(self._runs)))
        self.clear_btn.setEnabled(bool(self._runs))
        self._start_chart()

    def _on_window_changed(self, *_):
        if hasattr(self, "table"):
            self._fill_table()
            self.summary_label.setText(build_summary_text(history.summarize(self._window())))
            self.count_label.setText("显示 %d / %d 条" % (len(self._window()), len(self._runs)))
            self._start_chart()

    def _fill_table(self):
        rows = list(reversed(self._window()))          # 最新的在最上面
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            secs = history.to_number(r.get("elapsed"))
            cache = history.to_number(r.get("cache_elapsed"))
            vals = [
                str(r.get("at", "") or ""),
                str(r.get("mode", "") or ""),
                str(r.get("source", "") or ""),
                "{:,}".format(int(r.get("rows") or 0)),
                history.format_seconds(secs),
                history.format_seconds(history.per_10k(secs, r.get("rows")), digits=2),
                history.format_seconds(cache),
                str(r.get("version", "") or ""),
            ]
            for c, v in enumerate(vals):
                self.table.setItem(i, c, QTableWidgetItem(v))
        adaptive = getattr(self.table, "_adaptive_table", None)
        if adaptive is not None:
            adaptive.schedule_initial()

    # ------------------------------------------------------------- 走势图
    def _start_chart(self):
        self._gen += 1
        self._queue_chart()

    def _queue_chart(self):
        w = self._worker
        if w is not None and w.isRunning():
            return                       # 手头这张画完会按最新请求重画（见 _on_worker_finished）
        window = self._window()
        if not window:
            self._png = None
            self.chart_label.setPixmap(QPixmap())
            self.chart_label.setText("做一次分析后，这里显示每次分析的耗时走势。")
            self.chart_label.setToolTip("")
            return
        self.chart_label.setPixmap(QPixmap())
        self.chart_label.setText("走势图生成中…")
        w = _ChartWorker(window, self.dark, self._gen, parent=self)
        self._worker = w
        w.png_ready.connect(self._on_png)
        w.chart_failed.connect(self._on_chart_failed)
        w.finished.connect(self._on_worker_finished)
        w.start()

    def _on_png(self, png):
        w = self.sender()
        if w is None or w.gen != self._gen:
            return                       # 画完时范围已经变了，结果作废
        pixmap = QPixmap()
        if pixmap.loadFromData(png):
            self._png = pixmap
            self.chart_label.setPixmap(pixmap)
            self.chart_label.setToolTip("柱：分析耗时（左轴）；线：行数（右轴）；虚线：平均耗时")
        else:
            self.chart_label.setText("走势图未能显示")

    def _on_chart_failed(self, msg):
        w = self.sender()
        if w is None or w.gen != self._gen:
            return
        self._png = None
        self.chart_label.setText("走势图未能生成：%s" % msg)
        self.chart_label.setToolTip("明细表不受影响。matplotlib 不可用时会出现这个提示。")

    def _on_worker_finished(self):
        w = self.sender()
        if w is self._worker:
            self._worker = None
        if w is not None and w.gen != self._gen:
            self._queue_chart()          # 期间范围又变过：按最新的重画
        if w is not None:
            w.deleteLater()

    def _on_clear(self):
        n = len(self._runs)
        if QMessageBox.question(
                self, "清除历史",
                "确定清空全部 %d 条分析耗时记录？此操作不可撤销。" % n) != QMessageBox.Yes:
            return
        if history.clear_runs():
            toast("已清空分析耗时历史", parent=self)
        else:
            QMessageBox.warning(self, "清除历史", "删除记录文件失败，请检查文件是否被占用。")
        self.reload(reread=True)

    def closeEvent(self, event):
        self._gen += 1                    # 迟到的结果不再往界面上画
        w = self._worker
        if w is not None and w.isRunning():
            w.wait(3000)
        super().closeEvent(event)
