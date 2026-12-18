# -*- coding: utf-8 -*-
"""单元格十字准星（v44.56）——点中某格时高亮其列头 + 行号，一眼看清「哪一列 / 哪一行」。

裴哥 2026-12-18（替代料看板截图）：点了一个单元格却不知道它是哪一列、还可能看错行。
做法沿用表格软件的老习惯——**十字准星**：当前格所在列的表头、所在行的行号道，
各画一条随当前格移动的准星带。不新增任何列、不改单元格级选中逻辑（仍 SelectItems），
只在表头 / 行号道两层叠加，零回归风险。

收口点（为什么改这三处就够、不用再逐看板接）：
- 列头准星画在 ``SortBadgeHeader``（主表与所有看板共用的水平表头）；
- 行号准星画在 ``CrosshairVHeader``（由 ``enable_row_numbers`` 装到看板垂直表头）；
- 驱动接 ``view.cellCurrentChanged`` → 更新 (row, col) 目标并刷两表头。
``enable_row_numbers`` 是所有看板行号栏的唯一真源，装上即全看板生效。
"""
from PySide6.QtCore import Qt, QObject, QEvent, QTimer, QModelIndex, QPersistentModelIndex
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtWidgets import QHeaderView, QWidget

from utils.theme_manager import Thm


class CrosshairVHeader(QHeaderView):
    """垂直表头（行号道）：随当前格在其行号上叠一条准星带。

    外观完全沿用原生 QHeaderView（``enable_row_numbers`` 已配好道宽/对齐/可拖拽），
    只是在 ``paintEvent`` 末尾对「当前行」那节叠一层半透明主色带 + 顶/左强调边，
    再把该行号重描一遍（准星带会盖住原生行号），行号本身语义（section+1）不变。
    """

    def __init__(self, parent=None):
        # Qt6 的 QHeaderView 是 QAbstractScrollArea，vertical 方向恒用 QHeaderView(orientation)
        super().__init__(Qt.Vertical, parent)
        self._xh_row = -1

    # PySide6 6.6.3 坑（v44.57）：本构建里 QHeaderView 子类的 QWidget.update() 无参重载被
    # QAbstractItemView.update(QModelIndex) 遮蔽，self.update() 直接抛
    # "CrosshairVHeader.update() takes exactly one argument (0 given)"。与 SortBadgeHeader
    # （v43.328）/ RowCheckHeader 同一处理：无参 → QWidget.update(self)。
    def update(self, *args):
        if not args:
            QWidget.update(self)
            return
        if isinstance(args[0], (QModelIndex, QPersistentModelIndex)):
            super().update(*args)
            return
        QWidget.update(self, *args)

    def set_crosshair_row(self, row):
        if row != self._xh_row:
            self._xh_row = row
            self.update()

    def setModel(self, model):
        super().setModel(model)
        # 模型刚挂上 → selectionModel 此刻才存在，正好自疗接上准星驱动。
        # 看板是 enable_row_numbers（装本表头）先于 set_data（setModel），
        # 若不在此接，attach_crosshair 当时 selectionModel 为 None 会漏接。
        _wire_view(self.parent())

    def paintEvent(self, event):
        # 离屏 / 未渲染（顶层不可见、窗口未就绪）时整段跳过，同 SortBadgeHeader 的守卫。
        if not self.isVisible() or self.width() <= 0:
            return
        super().paintEvent(event)
        r = self._xh_row
        if r < 0 or r >= self.count():
            return
        vp = self.viewport()
        painter = QPainter(vp)
        if not painter.isActive():
            return
        oy = vp.pos().y()
        try:
            y = self.sectionViewportPosition(r) - oy
            h = self.sectionSize(r)
            w = self.width()
            if h <= 0 or w <= 0:
                return
            accent = QColor(Thm.color("primary"))
            # 准星带：半透明主色铺满该节，让被盖住的行号仍能读到
            band = QColor(accent)
            band.setAlpha(45)
            painter.fillRect(0, y, w, h, band)
            edge = QColor(accent)
            edge.setAlpha(170)
            painter.setPen(QPen(edge, 2))
            painter.drawLine(0, y, w, y)              # 顶边
            painter.drawLine(0, y + h, w, y + h)       # 底边
            # 重描行号（原生那笔被准星带叠色盖了），沿用 enable_row_numbers 的右对齐
            num = self._row_label(r)
            if num:
                fnt = self.font()
                painter.setFont(fnt)
                painter.setPen(QColor(Thm.color("onPrimary")))
                painter.drawText(
                    0, y, w - 4, h,
                    Qt.AlignRight | Qt.AlignVCenter, num)
        finally:
            painter.end()

    def _row_label(self, section):
        """行号文字 = 模型垂直 headerData（行号道约定 section+1）；无模型时回退 section+1。"""
        m = self.model()
        if m is not None:
            try:
                v = m.headerData(section, Qt.Vertical)
                if v not in (None, ""):
                    return str(v)
            except Exception:
                pass
        return str(section + 1)


# 已接线的 view（id）登记表：attach_crosshair 幂等，避免看板每次 set_data 重连信号。
_attached = set()


class _XhEventFilter(QObject):
    """鼠标点击 / 键盘导航 / 焦点进入后，重读当前格并刷新准星（兜底保险）。

    用 ``QTimer.singleShot(0, ...)`` 延迟到事件被 QTableView 处理**之后**再读
    ``currentIndex()``：事件过滤器跑在控件自己的 mousePressEvent 之前，若不延迟，
    会读到「点击前」的旧当前格（差一格）。延迟一拍后，鼠标/键盘已经把 currentIndex
    更新完，准星才跟着落到位。
    """

    def __init__(self, view):
        super().__init__(view)
        self._view = view

    def eventFilter(self, obj, event):
        t = event.type()
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick,
                 QEvent.KeyPress, QEvent.FocusIn):
            QTimer.singleShot(0, lambda: _refresh_crosshair(self._view))
        return False


def _refresh_crosshair(view):
    """把「当前格 → 列头 / 行号准星」刷一遍（读 view.currentIndex()，无效则清零）。"""
    hh = view.horizontalHeader()
    vh = view.verticalHeader()
    idx = view.currentIndex()
    if idx.isValid():
        if hasattr(hh, "set_crosshair_section"):
            hh.set_crosshair_section(idx.column())
        if hasattr(vh, "set_crosshair_row"):
            vh.set_crosshair_row(idx.row())
    else:
        if hasattr(hh, "set_crosshair_section"):
            hh.set_crosshair_section(-1)
        if hasattr(vh, "set_crosshair_row"):
            vh.set_crosshair_row(-1)


# 已接 currentChanged 的 selectionModel（id）登记表：同一 selectionModel 只接一次。
_wired_sm = set()


def _wire_view(view):
    """接 selectionModel().currentChanged（当前格变化 → 刷新准星）。幂等。

    本 PySide6 构建里 view 层的 currentChanged/cellEntered 等是 builtin 方法、接不上；
    selectionModel().currentChanged 才是稳的（鼠标点 / 键盘 / setCurrentIndex 都发，
    带两个 QItemSelection 参数，用 *_a 吞掉）。selectionModel 在 setModel 时才有，
    而看板是「enable_row_numbers（装准星）先于 set_data（setModel）」，故本函数由
    表头 setModel 钩子（见 SortBadgeHeader / CrosshairVHeader）在模型挂上时自疗调用，
    无需逐看板改。
    """
    sm = view.selectionModel()
    if sm is None:
        return
    key = id(sm)
    if key in _wired_sm:
        return
    _wired_sm.add(key)
    try:
        sm.currentChanged.connect(lambda *_a: _refresh_crosshair(view))
    except Exception:
        pass


def attach_crosshair(view):
    """把「当前格 → 列头/行号准星」接上。幂等：同一 view 只接一次。

    列头准星要求水平表头是 SortBadgeHeader（主表/看板皆是）；行号准星要求垂直表头
    是 CrosshairVHeader（enable_row_numbers 装的）。两者都用 hasattr 探测，缺谁都不报错。

    双保险驱动：
    - selectionModel().currentChanged（_wire_view；有模型时就接，覆盖键盘/程序）；
    - viewport 事件过滤器（鼠标/键盘/焦点兜底，延迟一拍现读 currentIndex）。
    """
    key = id(view)
    if key in _attached:
        return
    _attached.add(key)

    _wire_view(view)

    # 事件过滤器挂在 viewport（鼠标点的是表格内容区）与 view 本身（键盘/焦点）上。
    filt = _XhEventFilter(view)
    view.viewport().installEventFilter(filt)
    view.installEventFilter(filt)

    _refresh_crosshair(view)

