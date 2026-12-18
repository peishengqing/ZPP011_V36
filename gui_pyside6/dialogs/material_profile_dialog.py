# -*- coding: utf-8 -*-
"""物料画像（v43.182）。

按「物料编码」聚合 `audit.db` 的三张表，为主表选中的物料生成一张「身份证」卡片：
累计偏差修改史、归因漂移、最近一次改了什么、进隔离次数 / 是否悬挂、最近标已读。
只读 `audit.db`，与偏差分析主表完全解耦，不触碰 analyzer 红线区。

⚠ 数据口径（已实跑核验，非推测）：
- `deviation_history.data_id` = 4 段：云南达利-食品厂|日期|订单|物料编码（含厂）
- `read_status.data_id` / `quarantine_records.uid` = 3 段：日期|订单|物料编码（**无厂段**）
故画像主键统一取「物料编码」（三表最后一列 `split('|')[-1]`），厂仅从 deviation_history 派生显示。
- `read_status` 记操作人字段名是 `user`（非 auditor），且实测值多为 'default'（用户维度未启用），
  故「最近标已读」只展示厂 + 时间，不承诺具体是谁。
"""
import os
import sqlite3
from collections import Counter

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QGroupBox, QFrame, QScrollArea,
    QWidget, QPushButton,
)

_DB_PATH = os.path.join(os.path.expanduser("~"), ".zpp011_audit", "audit.db")


def _mat_of(key):
    """从 data_id / uid 取物料编码（最后一列）。脏数据 'X' / 空 → None。"""
    if not key or key == 'X':
        return None
    p = key.split('|')
    return p[-1].strip() if p else None


def _plant_of(did):
    """deviation_history 的 data_id 第 0 段含厂（云南达利-食品厂）；其余表无厂段。"""
    if not did or did == 'X':
        return ''
    p = did.split('|')
    if len(p) >= 4:
        return p[0].replace('云南达利-', '')
    return ''


def normalize_text(v):
    """把单元格值安全转成字符串（v43.184）。

    主表取出的物料编码/名称是 pandas 单元格值，可能是 numpy.int64 / float / NaN，
    直接调 `.strip()` 会抛 `'numpy.int64' object has no attribute 'strip'`。
    - numpy.int64 → '20005693'
    - float '20005693.0' → 去尾 .0 → '20005693'
    - NaN / None / 'nan' → ''（空串，交由上层走「未提供」分支）
    """
    if v is None:
        return ''
    s = str(v).strip()
    if not s or s.lower() in ('nan', 'none'):
        return ''
    if s.endswith('.0') and s[:-2].lstrip('-').isdigit():
        s = s[:-2]
    return s


from gui_pyside6.components import dialog_chrome, dialog_shell_bridge, message_box

class MaterialProfileDialog(QDialog):
    def __init__(self, code, parent=None, name=''):
        super().__init__(parent)
        self._code = normalize_text(code)   # v43.184 修：兼容 numpy.int64/float，勿直接 .strip()
        self._name = normalize_text(name)
        # v44.59：有主窗口引用就能从这里跳「跨月趋势 / 偏差时间线」
        self._mw = parent if parent is not None and hasattr(parent, "view_model") else None
        self._latest_data_id = ""
        dialog_chrome.apply(self, dialog_chrome.TIER_LARGE, "物料画像", ("%s %s" % (self._name, self._code)).strip())
        self._status_text = ""
        self._build_ui()
        self._load()
        self._add_link_buttons()
        # v43.348：专题看板统一外壳（标题栏 + 状态条 + 亮暗主题跟随），滚动卡片本身不动。
        self._shell = dialog_shell_bridge.install_dialog_shell(
            self, self._host, self.windowTitle(), self._status_text)

    def _set_status(self, text):
        """状态文案交给统一状态条；shell 尚未装上时只暂存，装壳时读一次。"""
        self._status_text = text
        dialog_shell_bridge.update_shell_status(self, text)

    # ---------- UI ----------
    def _build_ui(self):
        self._host = QWidget()
        scroll = QScrollArea(self._host)
        scroll.setWidgetResizable(True)
        body = QFrame()
        self._lay = QVBoxLayout(body)
        self._lay.setSpacing(10)
        scroll.setWidget(body)
        root = QVBoxLayout(self._host)
        root.addWidget(scroll)

    def _section(self, title):
        box = QGroupBox(title)
        inner = QVBoxLayout(box)
        inner.setSpacing(4)
        self._lay.addWidget(box)
        return inner

    def _kv(self, layout, k, v, warn=False):
        row = QHBoxLayout()
        row.addWidget(QLabel("<b>%s</b>" % k))
        val = QLabel(str(v))
        val.setWordWrap(True)
        if warn:
            val.setObjectName("profileWarnValue")
        row.addWidget(val, 1)
        layout.addLayout(row)

    def _empty(self, msg):
        self._lay.addWidget(QLabel("<i>%s</i>" % msg))

    # ---------- 数据 ----------
    def _load(self):
        if not self._code:
            self._set_status("未提供物料编码")
            self._empty("未提供物料编码")
            return
        if not os.path.exists(_DB_PATH):
            self._set_status("未找到审计库，无画像数据")
            message_box.info(
                self, "还没有审计记录库",
                "物料画像是从修改流水、隔离流水、已读记录里拼出来的；三条表都还没有记录。",
                detail=_DB_PATH)
            return
        try:
            c = sqlite3.connect(_DB_PATH)
            dh = c.execute(
                "select data_id, field, old_value, new_value, change_reason, change_time "
                "from deviation_history where data_id is not null and data_id<>'X'").fetchall()
            q = c.execute(
                "select uid, reason, quarantined_at, restored_at from quarantine_records "
                "where uid is not null and uid<>'X'").fetchall()
            rs = c.execute(
                "select data_id, user, read_time from read_status "
                "where data_id is not null and data_id<>'X'").fetchall()
            c.close()
        except Exception as e:
            message_box.error(
                self, "读取审计记录失败",
                "审计库文件在，但读不出内容，可能正被其它程序占用。",
                exc=e, detail=_DB_PATH)
            return

        dh_rows = [r for r in dh if _mat_of(r[0]) == self._code]
        q_rows = [r for r in q if _mat_of(r[0]) == self._code]
        rs_rows = [r for r in rs if _mat_of(r[0]) == self._code]

        # v44.59：最近一笔 data_id（时间线入口用）
        _cand = [(str(r[5] or ''), str(r[0] or '')) for r in dh_rows]
        _cand += [(str(r[2] or ''), str(r[0] or '')) for r in rs_rows]
        _cand = [c for c in _cand if c[1]]
        self._latest_data_id = max(_cand)[1] if _cand else ""

        # 基本信息（厂仅从 deviation_history 派生）
        plants = sorted({_plant_of(r[0]) for r in dh_rows if _plant_of(r[0])})
        plant_txt = "、".join(plants) if plants else "（仅出现在已读/隔离表，无厂信息）"
        head = self._section("基本信息")
        self._kv(head, "物料编码", self._code)
        if self._name:
            self._kv(head, "物料名称", self._name)
        self._kv(head, "厂", plant_txt)

        self._set_status(
            "修改史 %d 条 · 隔离 %d 条 · 已读 %d 条"
            % (len(dh_rows), len(q_rows), len(rs_rows)))
        if not (dh_rows or q_rows or rs_rows):
            self._empty("审计库中暂无该物料的任何记录（deviation_history / quarantine_records / "
                        "read_status 均无匹配）。")
            return

        # 偏差修改史
        if dh_rows:
            box = self._section("偏差修改史（deviation_history）")
            self._kv(box, "累计修改次数", len(dh_rows))
            note_cnt = sum(1 for r in dh_rows if r[1] == '备注原因')
            self._kv(box, "归因漂移（备注原因被改）", note_cnt)
            times = [r[5] for r in dh_rows if r[5]]
            if times:
                self._kv(box, "最近修改时间", max(times))
            latest = max(dh_rows, key=lambda r: r[5] or '')
            self._kv(box, "最近一次改了什么",
                     "字段[%s] %s → %s（原因：%s）"
                     % (latest[1], latest[2], latest[3], latest[4]))
            cr = Counter(r[4] for r in dh_rows if r[4])
            if cr:
                self._kv(box, "常见原因 Top3",
                         "；".join("%s(%d)" % (k, n) for k, n in cr.most_common(3)))
        else:
            self._empty("deviation_history：无该物料的偏差修改记录。")

        # 隔离区
        if q_rows:
            box = self._section("隔离区（quarantine_records）")
            self._kv(box, "进隔离次数", len(q_rows))
            hanging = [r for r in q_rows if not r[3]]
            if hanging:
                self._kv(box, "⚠ 悬挂未放回", "%d 次（restored_at 为空）" % len(hanging), warn=True)
            else:
                self._kv(box, "是否悬挂", "否（均已放回）")
            qtimes = [r[2] for r in q_rows if r[2]]
            if qtimes:
                self._kv(box, "最近进隔离时间", max(qtimes))
        else:
            self._empty("quarantine_records：该物料从未进隔离区。")

        # 审核已读
        if rs_rows:
            box = self._section("审核已读（read_status）")
            rtimes = [r[2] for r in rs_rows if r[2]]
            if rtimes:
                last = max(rtimes)
                users = {r[1] for r in rs_rows if r[1] and r[2] == last}
                self._kv(box, "最近标已读",
                         "%s（时间：%s）" % ("、".join(users) or "—", last))
            self._kv(box, "标已读总次数", len(rs_rows))
        else:
            self._empty("read_status：该物料无标已读记录。")

    # ---------- 联动入口（v44.59） ----------
    def _add_link_buttons(self):
        """底部联动按钮：跨月趋势 / 最近一笔偏差时间线（需要主窗口引用）。"""
        if self._mw is None:
            return
        row = QHBoxLayout()
        btn_trend = QPushButton("查看跨月趋势")
        btn_trend.clicked.connect(self._open_trend)
        row.addWidget(btn_trend)
        self._btn_timeline = QPushButton("查看最近一笔时间线")
        self._btn_timeline.clicked.connect(self._open_timeline)
        self._btn_timeline.setEnabled(bool(self._latest_data_id))
        row.addWidget(self._btn_timeline)
        row.addStretch(1)
        self._lay.addLayout(row)

    def _open_trend(self):
        try:
            from gui_pyside6.dialogs.trend_dialog import TrendDialog
            TrendDialog(owner=self._mw, initial_material=self._code).exec()
        except Exception as e:  # noqa: BLE001
            message_box.error(self, "打开跨月趋势失败", "趋势看板没能打开。", exc=e)

    def _open_timeline(self):
        did = self._latest_data_id
        if not did:
            return
        try:
            from gui_pyside6.dialogs.deviation_timeline_dialog import DeviationTimelineDialog
            DeviationTimelineDialog(did, parent=self).exec()
        except Exception as e:  # noqa: BLE001
            message_box.error(self, "打开偏差时间线失败", "时间线弹窗没能打开。", exc=e)
