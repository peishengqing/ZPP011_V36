# -*- coding: utf-8 -*-
"""
看板/弹窗展示控制器（ARC-003 拆分产物，v43.196）

负责：11 个看板/弹窗的取数 → 校验 → 筛选 → 裁列 → 打开窗口流程。当前覆盖：
替代料看板 / 偏差率预警看板 / 负损看板 / 正损看板 / 数据稳定性看板 /
隔离区复盘看板 / 替代料长链看板 / 物料画像 / 半成品看板 / 半成品明细窗口 / 管理看板。

模式：组合式。持有 MainWindow 引用（self.mw），方法体从 MainWindow 原样搬迁、
逻辑零改动；MainWindow 侧保留同名薄壳转发，故既有绑定不变：
  - components/menu_bar.py:76  alert_action.triggered.connect(self.mw._show_alert_dashboard)
  - components/left_panel.py:316  self.mw._show_semi_detail_window(category)

各方法保留的硬编码列白名单（candidates / required_cols）是刻意不动：它们是各看板
双击定位与 data_id 生成的依据，抽成公共函数反而会掩盖各看板口径差异。
"""

import pandas as pd
from PySide6.QtWidgets import QMessageBox, QDialog, QVBoxLayout
from PySide6.QtCore import Qt

from gui_pyside6.utils.table_autofit import install_adaptive
from utils.version_history import VERSION_HISTORY

from gui_pyside6.components.dashboard_shell import DashboardShell
from gui_pyside6.widgets.neg_loss_content import NegLossContent
from gui_pyside6.widgets.pos_loss_content import PosLossContent
from gui_pyside6.widgets.semi_content import SemiContent
from gui_pyside6.dialogs.alert_dialog import AlertDialog
from core import threshold_config as _thr
from gui_pyside6.dialogs.alt_chain_dialog import AltChainDialog
from gui_pyside6.dialogs.dashboard_dialog import DashboardDialog
from gui_pyside6.dialogs.data_stability_dialog import DataStabilityDialog
from gui_pyside6.dialogs.deviation_warning_dialog import DeviationWarningDialog
from gui_pyside6.dialogs.flip_check_dashboard_dialog import FlipCheckDashboardDialog
from gui_pyside6.dialogs.auto_package_deviation_dialog import (
    AutoPackageDeviationDialog,
    compute_auto_package_deviation_rows)
from gui_pyside6.dialogs.material_profile_dialog import MaterialProfileDialog
from gui_pyside6.dialogs.quarantine_review_dialog import QuarantineReviewDialog
from gui_pyside6.dialogs.unfed_dashboard_dialog import UnfedDashboardDialog
from core.alert_monitor import filter_alt_alerts
from core.read_status import get_material_names
from gui_pyside6.dialogs.material_profile_dialog import normalize_text
from analysis.excel_builder.analysis_extra_flip import (
    _check_order,
    check_drink_order,
    split_by_factory,
)


# v43.381：未读概览弹窗第 5 行取数——翻箱守恒异常（疑似漏记）单统计。
# 口径与翻箱守恒看板 / 导出「翻箱守恒预警」sheet 完全同源（analysis_extra_flip
# 单一来源）：主表筛 ZPFX → 按流程订单分组 → split_by_factory 分厂路由 →
# 食品厂 _check_order（净含量KG守恒）/ 饮料厂 check_drink_order（总容器数守恒），
# 结论=='疑似漏记' 计为异常单。绝不在此重写第二套守恒判别。
def flip_anomaly_stats(df):
    """统计翻箱守恒异常单，返回 (未读异常单数, 异常单总数)。

    「未读」与弹窗其它 4 类同约定：该异常单在主表里仍有 _read==0 的组件行。
    全部组件行标已读后未读数归 0，弹窗才能按「全清零自动关闭」收起
    （异常单本身没有独立的已读机制，若不挂 _read，弹窗将永远关不掉）。
    缺列 / 无 ZPFX / 计算异常一律返回 (0, 0)，绝不打断弹窗刷新链路。
    """
    if df is None or df.empty:
        return 0, 0
    for _c in ('订单类型', '流程订单', '产品物料描述', '产量',
               '组件物料类型', '物料名称', '单位', '实际'):
        if _c not in df.columns:
            return 0, 0
    try:
        fx = df[df['订单类型'].astype(str).str.upper().str.contains('ZPFX', na=False)]
        if fx.empty:
            return 0, 0

        if '_read' in df.columns:
            unread_row = (pd.to_numeric(df['_read'], errors='coerce')
                          .fillna(0).astype(int) == 0)
        else:
            unread_row = pd.Series(True, index=df.index)
        # 逐行取未读标记；极端情况（重复索引等）取不到时按未读算，保守不漏报
        unread_flags = []
        for _idx in fx.index:
            try:
                unread_flags.append(bool(unread_row.at[_idx]))
            except (KeyError, ValueError):
                unread_flags.append(True)

        # 行字典结构 = 翻箱看板 _load 的同款最小集（守恒校验只吃这些键）
        def g(row, key, default=''):
            v = row.get(key, default)
            if v is None:
                return default
            s = str(v).strip()
            return default if s.lower() in ('', 'nan', 'none') else s

        def gnum(row, key):
            try:
                f = float(row.get(key))
                return 0.0 if f != f else f    # NaN → 0
            except (TypeError, ValueError):
                return 0.0

        groups = {}
        for (_idx, row), is_unread in zip(fx.iterrows(), unread_flags):
            oid = g(row, '流程订单')
            if not oid:
                continue
            groups.setdefault(oid, []).append({
                'ord': oid,
                'fac': g(row, '工厂名称') or g(row, '工厂'),
                'pdesc': g(row, '产品物料描述'),
                'yield': gnum(row, '产量'),
                'mtype': g(row, '组件物料类型').upper(),
                'mtdesc': g(row, '组件物料类型描述'),
                'mname': g(row, '物料名称'),
                'unit': g(row, '单位').upper(),
                'actual': gnum(row, '实际'),
                'note': g(row, '备注'),
                '_unread': is_unread,
            })
        if not groups:
            return 0, 0

        flat = [r for rs in groups.values() for r in rs]
        food_rows, drink_rows, _unknown = split_by_factory(flat)

        def _stats(rows, check):
            by_order = {}
            for r in rows:
                by_order.setdefault(r['ord'], []).append(r)
            total = unread = 0
            for rs in by_order.values():
                if check(rs).get('verdict') != '疑似漏记':
                    continue
                total += 1
                if any(r['_unread'] for r in rs):
                    unread += 1
            return total, unread

        food_total, food_unread = _stats(food_rows, _check_order)
        drink_total, drink_unread = _stats(drink_rows, check_drink_order)
        return food_unread + drink_unread, food_total + drink_total
    except Exception:
        # 统计挂了不能连累弹窗刷新；但禁止静默吞，必须留痕（v43.152 同一纪律）
        import traceback
        traceback.print_exc()
        return 0, 0


# v43.386：未读概览弹窗第 6 行取数——未投料订单统计（区分食品/饮料厂）。
# 口径与未投料看板 / 导出「完整偏差明细.未投料订单」完全同源（unfed_order_mask
# 单一来源，绝不重写第二套零投料判定）：整单所有组件行 |实际|≤0.001 才算未投料。
def unfed_stats(df):
    """统计未投料订单，返回 (未读未投料订单数, 未投料订单总数, 分厂明细文案)。

    「未读」与弹窗其它行同约定：该单在主表里仍有 _read==0 的组件行；
    缺 _read 列时全按未读（保守不漏报）。全部标读后未读数归 0，
    弹窗才能按「全清零自动关闭」收起。
    分厂明细文案形如「食品厂 26单 · 饮料厂 9单」（未读口径，与主计数一致）。
    缺列 / 空表 / 计算异常一律返回 (0, 0, '')，绝不打断弹窗刷新链路。
    """
    if df is None or df.empty or '流程订单' not in df.columns:
        return 0, 0, ''
    try:
        from gui_pyside6.dialogs.unfed_dashboard_dialog import unfed_order_mask
        sub = df.loc[unfed_order_mask(df)]
        if sub.empty:
            return 0, 0, ''
        if '_read' in sub.columns:
            unread_rows = sub[pd.to_numeric(sub['_read'], errors='coerce').fillna(0) == 0]
        else:
            unread_rows = sub
        total = int(sub['流程订单'].nunique())
        unread = int(unread_rows['流程订单'].nunique()) if not unread_rows.empty else 0
        parts = []
        if '工厂' in sub.columns and not unread_rows.empty:
            grp = unread_rows.groupby(unread_rows['工厂'].astype(str))['流程订单'].nunique()

            def _short(name):
                s = str(name)
                if '食品' in s:
                    return '食品厂'
                if '饮料' in s:
                    return '饮料厂'
                return s

            named = [(_short(k), int(v)) for k, v in grp.items()]
            named.sort(key=lambda t: (t[0] != '食品厂', t[0] != '饮料厂', t[0]))
            parts = ["%s %d单" % (n, c) for n, c in named]
        return unread, total, " · ".join(parts)
    except Exception:
        # 统计挂了不能连累弹窗刷新；但禁止静默吞，必须留痕（v43.152 同一纪律）
        import traceback
        traceback.print_exc()
        return 0, 0, ''


class DashboardController:
    """看板/弹窗展示控制器（纯 UI 取数与弹窗编排，不触碰 analyzer 口径层）。"""

    def __init__(self, mw):
        self.mw = mw
        # v43.340 看板多开：按 key 持有非模态窗口引用防 GC，关闭时由 destroyed 移除
        self._board_windows = {}

    def _present_board(self, key, title, shell, content=None, size=(1400, 800)):
        """v43.340 统一承载三个看板窗口（非模态、可多开）。

        旧实现每个看板各自 `QDialog(...); setModal(True); exec()`，一次只能开一个，
        且模态阻塞主窗口无法对照。本方法：
          · 按 board key 各持一个窗口 → 负损/正损/半成品可同时对照；
          · 重复打开同一 key → 只 raise_/activateWindow 复用，不重复吃内存；
          · WA_DeleteOnClose + destroyed → 关闭后自动从字典移除，防悬空引用；
          · 统一补最大化按钮，标题版本号由 VERSION_HISTORY 动态取。
        业务取数与 Content 口径不在此处，完全零改动。
        """
        existing = self._board_windows.get(key)
        if existing is not None:
            try:
                existing.show()
                existing.raise_()
                existing.activateWindow()
                return existing
            except RuntimeError:
                # C++ 侧已销毁但字典尚未清理（destroyed 信号未到），直接重建
                self._board_windows.pop(key, None)

        dialog = QDialog(self.mw)
        dialog.setModal(False)
        dialog.setAttribute(Qt.WA_DeleteOnClose, True)
        dialog.setWindowTitle(title)
        # 只补最大化按钮（大看板铺满对照用），**故意不加最小化**：
        # Windows 上顶层窗口一旦带最小化按钮，会被任务栏各出一个独立按钮；
        # 看板非模态多开 + 让位隐藏不销毁，最小化按钮会让任务栏被 ZPP011 刷屏
        # （v43.336 曾统一追加 WindowMinMaxButtonsHint 引入，现按反馈收回最小化）。
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowMaximizeButtonHint)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(shell)
        dialog.setMinimumSize(*size)
        dialog.resize(*size)

        # 三块内容组件都有这两个信号，语义不同，别并成一个：
        #   · close_requested —— 看板里点「关闭」，整窗真销毁；
        #   · handoff_to_main —— 已双击定位/下钻到主表，看板只「让位」隐藏，
        #     主表清除联动时弹回原位（筛选、滚动、选中行都还在）。
        if content is not None:
            if hasattr(content, 'close_requested'):
                content.close_requested.connect(dialog.close)
            if hasattr(content, 'handoff_to_main'):
                content.handoff_to_main.connect(lambda d=dialog: self._stash_board(d))

        self._board_windows[key] = dialog
        dialog.destroyed.connect(lambda *_a, k=key: self._board_windows.pop(k, None))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _stash_board(self, dialog):
        """看板让位：隐藏而不是关闭，并把「要弹回的那个窗」交给主窗。"""
        try:
            dialog.hide()
            self.mw._link_return_board = dialog
        except RuntimeError:
            # C++ 侧已销毁，没什么可弹回的
            self.mw._link_return_board = None

    def _recall_stashed_board(self):
        """把为这次联动「让位」隐藏的看板弹回原处（v43.363）。

        看板当初只是 hide()，没走 close()（WA_DeleteOnClose 不触发），所以里面的
        筛选条件、滚动位置、选中行都还是离开时的样子。
        """
        board = self.mw._link_return_board
        self.mw._link_return_board = None
        if board is None:
            return
        try:
            board.show()
            board.raise_()
            board.activateWindow()
        except RuntimeError:      # 期间用户在任务栏/别处把它真关了
            pass

    def _unread_audit_masks(self, df):
        """审核队列的唯一判据：4 类「未读且值得核对」的行掩码（各与 df 等长）。

        - 隔离区未读     = _quarantined==1 且 _read==0
        - 变动提醒未读   = _post_audit_changed==1 且 _read==0，且排除隔离区/替代料行
                          （v44.06 起与变动提醒弹窗 get_audit_changes 同口径）
        - 替代料未读     = filter_alt_alerts 命中 且 _read==0（与替代料看板一致）
        - 偏差率预警未读 = 命中 core.threshold_config 的预警判据 且 _read==0
                          （阈值、SAP 除零钳位与未投料两个排除开关都归它管）
        """
        if '_read' in df.columns:
            read_mask = (pd.to_numeric(df['_read'], errors='coerce')
                         .fillna(0).astype(int) == 0)
        else:
            read_mask = pd.Series(True, index=df.index)

        def _flag(col):
            if col not in df.columns:
                return pd.Series(False, index=df.index)
            hit = pd.to_numeric(df[col], errors='coerce').fillna(0).astype(int) == 1
            return hit & read_mask

        alt = pd.Series(False, index=df.index)
        if '是否替代料' in df.columns:
            threshold = getattr(self.mw.alert_monitor, 'threshold', 10)
            hits = filter_alt_alerts(df, threshold)
            if not hits.empty:
                alt.loc[hits.index] = True
        alt &= read_mask

        dev = _thr.dev_alert_mask(df)
        dev = (dev & read_mask) if dev is not None else pd.Series(False, index=df.index)

        # v44.06：变动提醒排除「已在隔离区」与「替代料」行——这两类走各自流程，
        # 混在变动提醒里容易被误审核（与 get_audit_changes 弹窗同一口径）。
        changed = _flag('_post_audit_changed')
        if '_quarantined' in df.columns:
            _quar = pd.to_numeric(df['_quarantined'], errors='coerce').fillna(0).astype(int) == 1
            changed = changed & ~_quar
        _alt_any = _thr.substitute_mask(df)
        if _alt_any is not None:
            changed = changed & ~_alt_any.astype(bool)

        return {"隔离区": _flag('_quarantined'), "变动提醒": changed,
                "替代料": alt, "偏差率预警": dev}

    def _unread_audit_count(self):
        """「审核队列」徽标数字：4 类去重之后的行数。

        不是四个数相加——同一行可以既是隔离区又是偏差预警，那样会被数两遍。
        """
        df = self.mw._get_master_df()
        if df is None or df.empty:
            return 0
        acc = None
        for m in self._unread_audit_masks(df).values():
            acc = m if acc is None else (acc | m)
        return int(acc.sum()) if acc is not None else 0

    def flip_anomaly_stats(self, df):
        """未读概览弹窗第 5 行取数：翻箱守恒异常（疑似漏记）单统计。

        返回 (未读异常单数, 异常单总数)，口径见模块级 flip_anomaly_stats。
        只挂未读概览弹窗，不进审核队列徽标/未读看板（徽标仍是主表 4 类
        去重口径，避免裴哥没点名的范围跟着变）。
        """
        return flip_anomaly_stats(df)

    def unfed_stats(self, df):
        """未读概览弹窗第 6 行取数：未投料订单统计（区分食品/饮料厂）。

        返回 (未读未投料订单数, 未投料订单总数, 分厂明细文案)，
        口径见模块级 unfed_stats。只挂未读概览弹窗，不进审核队列徽标。
        """
        return unfed_stats(df)

    def _show_alert_dashboard(self):
        """手动打开替代料看板"""
        try:
            df = self.mw._get_master_df()  # 与未读弹窗同源，避免两边数对不上
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return
            if "偏差率(%)" not in df.columns:
                QMessageBox.information(self.mw, "提示", "当前数据无偏差率列")
                return
            # 筛选替代料：组净偏差率 ≥ 阈值才进看板（v44.34 口径，判据在 filter_alt_alerts）
            threshold = getattr(self.mw.alert_monitor, 'threshold', 10)
            if "是否替代料" in df.columns:
                alerts_df = filter_alt_alerts(df, threshold)
            else:
                alerts_df = df[df["偏差率(%)"].abs() > threshold]
            if alerts_df.empty:
                QMessageBox.information(self.mw, "提示", "没有替代料预警记录")
                return
            # 只保留关键列（含"工厂"以便 dialog 生成正确的 data_id 与主表匹配）
            required_cols = [c for c in [
                "工厂", "订单日期", "订单类型", "流程订单", "物料编码", "物料名称", "物料描述",
                "备注", "备注来源", "审核结果",
                "车间", "定额", "实际", "偏差数量", "偏差率(%)",
                "净偏差数量", "净偏差金额", "净偏差率(%)",
                "是否替代料", "_post_audit_changed", "_quarantined",
                "半成品重分类", "_read"
            ] if c in alerts_df.columns]
            # 裁剪前先把替代料组抓出来（主表已有此列，就是用来区分是否替代料的）；
            # 裁剪只留关键列会把组信息丢光，所以必须先存住、裁剪后挂回成「替代料组」列，
            # 这样看板既能归组、也能一眼看出「谁和谁互为替代料」。
            _grp_series = None
            for _src in ("_替代料组", "替代料组"):
                if _src in alerts_df.columns:
                    _grp_series = alerts_df[_src].copy()
                    break
            alerts_df = alerts_df[required_cols]
            if _grp_series is not None:
                alerts_df["替代料组"] = _grp_series
                _cols = list(alerts_df.columns)
                _cols.remove("替代料组")
                _anchor = "物料名称" if "物料名称" in _cols else _cols[0]
                _cols.insert(_cols.index(_anchor) + 1, "替代料组")
                alerts_df = alerts_df[_cols]
            if "_read" in alerts_df.columns:
                alerts_df["状态"] = alerts_df["_read"].map({0: "未读", 1: "已读"})
                alerts_df = alerts_df[["状态"] + [c for c in alerts_df.columns if c != "状态"]]
            dialog = AlertDialog(alerts_df, self.mw)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开替代料看板失败: {e}")


    def _show_deviation_warning_dialog(self):
        """手动打开偏差率预警看板（阈值见 core.threshold_config，与主表橙色同源）"""
        try:
            df = self.mw._get_master_df()  # 与未读弹窗同源，避免两边数对不上
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return
            if "偏差率(%)" not in df.columns:
                QMessageBox.information(self.mw, "提示", "当前数据无偏差率列")
                return
            # 判据不再在这里抄一份：阈值 + SAP 除零钳位排除 + 未投料排除，全部来自
            # core.threshold_config（第四期E 同口径）。改造前这里是第五处 >= 10 字面量。
            mask = _thr.dev_alert_mask(df)
            warnings_df = df[mask].copy()
            # 注入原表行号，供看板双击定位主表使用
            warnings_df["原表行号"] = warnings_df.index
            if warnings_df.empty:
                QMessageBox.information(
                    self.mw, "提示",
                    "没有偏差率预警记录（|偏差率| ≥ %.2f%%）"
                    % _thr.get_thresholds()["alert_dev_rate_pct"])
                return
            # 只保留关键列（含"工厂"保证 data_id 匹配）
            # 注意：不要同时列「组件物料号」和「物料编码」——sheet5_full 已把组件物料号统一映射为物料编码，
            # 两个来源列并存会让列顺序被打乱（表现为流程订单列显示日期、物料编码列显示流程订单号）。
            candidates = [
                "工厂", "订单日期", "订单类型", "流程订单", "原表行号", "产品物料号码", "产品物料描述",
                "物料编码", "物料名称", "物料描述",
                "备注", "备注来源",
                "车间", "组件物料类型", "组件物料类型描述", "单位",
                "数量-定额", "定额", "数量-实际", "实际", "偏差数量", "偏差率(%)",
                "偏差金额", "净偏差数量", "净偏差金额", "净偏差率(%)", "是否替代料",
                "备注原因", "预警", "半成品重分类", "_read", "_quarantined",
            ]
            required_cols = [c for c in candidates if c in warnings_df.columns]
            warnings_df = warnings_df[required_cols]
            if "_read" in warnings_df.columns:
                warnings_df["状态"] = warnings_df["_read"].map({0: "未读", 1: "已读"})
                warnings_df = warnings_df[["状态"] + [c for c in warnings_df.columns if c != "状态"]]
            dialog = DeviationWarningDialog(warnings_df, self.mw)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开偏差率预警看板失败: {e}")


    def _show_neg_loss_dashboard(self):
        """手动打开负损(含未投料)看板：名称含关键词 且 负损(含未投料)，独立于隔离区。"""
        try:
            df = self.mw._get_master_df()
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return

            # 保留关键列（含数量-实际/数量-定额 供负损计算，备注列供优先展示）
            candidates = [
                "订单日期", "订单类型", "流程订单", "物料编码", "物料名称", "物料描述",
                "工厂", "工厂名称",
                "车间", "组件物料类型", "组件物料类型描述", "单位",
                "数量-定额", "定额", "数量-实际", "实际", "偏差数量", "偏差率(%)",
                "偏差金额", "净偏差数量", "净偏差金额", "是否替代料",
                "备注", "备注原因", "备注来源", "半成品重分类", "data_id", "_read",
            ]
            keep = [c for c in candidates if c in df.columns]
            sub = df[keep].copy() if keep else df.copy()
            if "半成品重分类" not in sub.columns:
                sub["半成品重分类"] = ""

            # --- 新版：使用 DashboardShell + NegLossContent ---
            content = NegLossContent(self.mw)
            content.set_data(sub)

            shell = DashboardShell(self.mw)
            shell.set_title("负损(含未投料)看板")
            # 第二期：筛选控件由内容组件交给外壳摆放（常驻条 + 抽屉三组 + 操作条），
            # 必须在 set_content 之前挂上，否则外壳拿不到控件位置
            content.attach_shell(shell)
            shell.set_content(content)
            shell.set_status("已加载负损数据 · 共 {} 条记录".format(len(sub)))

            # v43.340：非模态多开，三个看板可同时对照（取数/口径零改动）
            self._present_board(
                "neg_loss",
                "负损(含未投料).看板 - ZPP011 %s" % VERSION_HISTORY[0]['version'],
                shell, content=content)
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开负损看板失败: {e}")


    def _show_unread_dashboard(self):
        """未读看板（v43.373）：聚合 4 类未读（隔离区/变动提醒/替代料/偏差率预警）+ 丰富筛选。

        与未读概览弹窗、审核队列徽标同一取数口径（_unread_audit_masks），
        数据源走 mw._get_master_df()，避免看板数 ≠ 弹窗数。
        """
        try:
            df = self.mw._get_master_df()
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return

            # 列白名单与负损看板一致（未读看板只是换了一套筛选维度，底层数据同源）
            candidates = [
                "订单日期", "订单类型", "流程订单", "物料编码", "物料名称", "物料描述",
                "工厂", "工厂名称",
                "车间", "组件物料类型", "组件物料类型描述", "单位",
                "数量-定额", "定额", "数量-实际", "实际", "偏差数量", "偏差率(%)",
                "偏差金额", "净偏差数量", "净偏差金额", "是否替代料",
                "备注", "备注原因", "备注来源", "半成品重分类", "data_id", "_read",
                "_post_audit_changed", "_quarantined",
            ]
            keep = [c for c in candidates if c in df.columns]
            sub = df[keep].copy() if keep else df.copy()
            if "半成品重分类" not in sub.columns:
                sub["半成品重分类"] = ""

            # 非模态多开（与负损/正损/半成品一致，可同时对照）
            from gui_pyside6.shells.unread_dashboard import UnreadDashboard
            shell = UnreadDashboard(sub, self.mw)
            self._present_board(
                "unread",
                "未读看板 - ZPP011 %s" % VERSION_HISTORY[0]['version'],
                shell, size=(1400, 820))
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开未读看板失败: {e}")

    def _show_pos_loss_dashboard(self):
        """手动打开正损(超投)看板：名称含关键词 且 实际>定额 且 定额>0（v43.178）。

        与负损看板「0<=实际<定额（含未投料）」互补：本看板看的是**超投**那一侧，
        实测 2026-10-10 数据正损子集 614 行（负损 785 / 未投料 131 / 疑似投错 238
        / 持平 397）。判定在 `PosLossContent._pos_loss_mask` 内，本方法只负责取数。
        v43.334：迁至 DashboardShell + PosLossContent 组合，与负损看板统一外壳。
        """
        try:
            df = self.mw._get_master_df()  # 与主表同源，避免两边数对不上
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return
            # 列白名单与负损看板保持一致（正损看板是它的完整复制件），
            # 差别只在对话框内部的口径，故同步维护 v43.176 补的工厂列。
            candidates = [
                "订单日期", "订单类型", "流程订单", "物料编码", "物料名称", "物料描述",
                "工厂", "工厂名称",
                "车间", "组件物料类型", "组件物料类型描述", "单位",
                "数量-定额", "定额", "数量-实际", "实际", "偏差数量", "偏差率(%)",
                "偏差金额", "净偏差数量", "净偏差金额", "是否替代料",
                "备注", "备注原因", "备注来源", "半成品重分类", "data_id", "_read",
            ]
            keep = [c for c in candidates if c in df.columns]
            sub = df[keep].copy() if keep else df.copy()
            # 与负损看板同：缺「半成品重分类」时补空列，保证看板识别到列存在
            #（其 `_semi_class_mask` 有 v43.148 三层兜底，不靠该列也筛得出来）
            if "半成品重分类" not in sub.columns:
                sub["半成品重分类"] = ""

            # --- v43.334：DashboardShell + PosLossContent 组合（与负损看板统一外壳）---
            content = PosLossContent(self.mw)
            content.set_data(sub)

            shell = DashboardShell(self.mw)
            shell.set_title("正损(超投)看板")
            # 第二期：筛选控件由内容组件交给外壳摆放（常驻条 + 抽屉两组 + 操作条），
            # 必须在 set_content 之前挂上，否则外壳拿不到控件位置
            content.attach_shell(shell)
            shell.set_content(content)
            shell.set_status("已加载正损数据 · 共 {} 条记录".format(len(sub)))

            # v43.340：非模态多开，三个看板可同时对照（取数/口径零改动）
            self._present_board(
                "pos_loss",
                "正损(超投).看板 - ZPP011 %s" % VERSION_HISTORY[0]['version'],
                shell, content=content)
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开正损看板失败: {e}")


    def _show_data_stability_dashboard(self):
        """v43.181 数据稳定性看板：读 audit.db deviation_history，展示数据反复修改情况。

        v43.185：audit.db 里没有物料名称，故从主表当前数据（_get_master_df，
        与未读计数同源）抽一份「物料编码→物料名称」映射传给看板；主表未加载
        或查不到该物料时，看板名称列留空（不猜测）。
        """
        try:
            # v43.186：先取持久缓存（含历史月份名称），再用当前主表覆盖（当前优先）
            name_map = {}
            try:
                name_map.update(get_material_names())
            except Exception:
                pass
            try:
                df = self.mw._get_master_df()
                if (df is not None and '物料编码' in df.columns
                        and '物料名称' in df.columns):
                    for code, nm in zip(df['物料编码'], df['物料名称']):
                        c = normalize_text(code)
                        n = normalize_text(nm)
                        if c and n:
                            name_map[c] = n
            except Exception:
                pass
            dialog = DataStabilityDialog(self.mw, code_name_map=name_map)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开数据稳定性看板失败: {e}")


    def _show_quarantine_review_dashboard(self):
        """v43.181 隔离区闭环复盘：读 audit.db quarantine_records，展示隔离进出闭环。"""
        try:
            dialog = QuarantineReviewDialog(self.mw)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开隔离区闭环看板失败: {e}")


    def _show_alt_chain_dashboard(self):
        """v43.181 替代料长链预警：读 alt_pairs.json，展示出现在多组的物料。"""
        try:
            dialog = AltChainDialog(self.mw)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开替代料长链看板失败: {e}")


    def _show_material_profile(self, code=None, name=None):
        """v43.182 物料画像：按物料编码聚合 audit.db 三表，弹卡片式浮层。

        入口 1：主表右键「🪪 查看物料画像」→ 传入该行物料编码（名称也从该行取）。
        入口 2：「📊 看板 ▾」菜单「🪪 物料画像」→ code/name 均空，取主表当前选中行。
        """
        code = normalize_text(code)   # v43.184 修：单元格值可能是 numpy.int64，勿直接 .strip()
        name = normalize_text(name)
        if not code or not name:
            try:
                sel = self.mw.table_view.selectionModel().selectedIndexes()
                rows = {self.mw.proxy_model.mapToSource(ix).row() for ix in sel}
                if rows:
                    r = sorted(rows)[0]
                    row_data = self.mw.source_model.getDataFrame().iloc[r]
                    if not code:
                        code = normalize_text(row_data.get('物料编码', ''))
                    if not name:
                        name = normalize_text(row_data.get('物料名称', ''))
            except Exception:
                pass
        if not code:
            QMessageBox.information(
                self.mw, "提示",
                "请先在主表选中一个物料，再点「🪪 查看物料画像」（或右键该行选择）。")
            return
        try:
            dialog = MaterialProfileDialog(code, self.mw, name=name or '')
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开物料画像失败: {e}")


    def _show_semi_dashboard(self):
        """手动打开半成品看板：400/410 开头物料，按半成品重分类 + 投料状态筛选。

        与隔离区/负损看板完全解耦：半成品量大（400/410 约占全表 19%），
        走自动隔离会淹没隔离区，故只做只读查询 + 手动逐条加入隔离区。
        v43.335：迁至 DashboardShell + SemiContent 组合，与负损·正损看板统一外壳。
        """
        try:
            df = self.mw._get_master_df()
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return
            # 先筛 400/410 开头：与半成品重分类的排除法口径一致（analyzer ③ 号规则），
            # 只认物料编码前缀，不依赖描述文字/工厂名
            code_col = next((c for c in ("物料编码", "组件物料号") if c in df.columns), None)
            if code_col:
                sub = df[df[code_col].astype(str).str.strip().str.startswith(("400", "410"), na=False)]
            else:
                sub = df
            if sub.empty:
                QMessageBox.information(self.mw, "提示", "当前数据无 400/410 开头的物料")
                return
            # 列白名单与负损看板一致（含数量-实际/数量-定额 供投料状态计算）
            # 注意：不要同时列「组件物料号」和「物料编码」——两来源列并存会打乱列顺序
            candidates = [
                "订单日期", "订单类型", "流程订单", "物料编码", "物料名称", "物料描述",
                "车间", "组件物料类型", "组件物料类型描述", "单位",
                "数量-定额", "定额", "数量-实际", "实际", "偏差数量", "偏差率(%)",
                "偏差金额", "净偏差数量", "净偏差金额", "是否替代料",
                "备注", "备注原因", "备注来源", "半成品重分类", "data_id", "_read",
            ]
            keep = [c for c in candidates if c in sub.columns]
            sub = sub[keep].copy() if keep else sub.copy()

            # --- v43.335：DashboardShell + SemiContent 组合（与负损·正损统一外壳）---
            content = SemiContent(self.mw)
            content.set_data(sub)

            shell = DashboardShell(self.mw)
            shell.set_title("半成品看板")
            # 第二期：筛选控件由内容组件交给外壳摆放（常驻条 + 抽屉两组 + 操作条），
            # 必须在 set_content 之前挂上，否则外壳拿不到控件位置
            content.attach_shell(shell)
            shell.set_content(content)
            shell.set_status("已加载半成品数据 · 共 {} 条记录".format(len(sub)))

            # v43.340：非模态多开；close_requested 关闭链接由 _present_board 统一接管
            self._present_board(
                "semi",
                "半成品.看板 - ZPP011 %s" % VERSION_HISTORY[0]['version'],
                shell, content=content)
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开半成品看板失败: {e}")

    def _show_flip_check_dashboard(self):
        """手动打开翻箱守恒预警看板：订单类型 ZPFX 的净含量守恒校验（产出KG vs 投入食物KG）。

        翻箱=拆A规格成品重装成B规格，应净含量守恒；产出>投入=拆包投入漏记。
        复用 analysis_extra_flip 的 _check_order，与导出「翻箱守恒预警」sheet 同口径。
        看板内部自己筛 ZPFX 行并按订单分组算守恒，这里只裁列 + 传入主表同源 df。
        """
        try:
            df = self.mw._get_master_df()
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return
            # 翻箱守恒所需列（看板内 _load 会再校验，这里尽量保留全，缺列由看板兜底提示）
            candidates = [
                "订单日期", "订单类型", "流程订单", "工厂", "工厂名称", "车间",
                "产品物料号码", "产品物料描述", "产量", "产量单位",
                "物料编码", "物料名称", "单位", "实际",
                "组件物料类型", "组件物料类型描述", "备注", "备注来源",
            ]
            keep = [c for c in candidates if c in df.columns]
            sub = df[keep].copy() if keep else df.copy()
            dialog = FlipCheckDashboardDialog(sub, self.mw)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开翻箱守恒看板失败: {e}")

    def _show_auto_package_deviation_dialog(self):
        """手动打开自动包偏差看板：自动包类物料（物料名称含「自动包」）的偏差数量 > 阈值。

        口径是物料自身偏差数量（kg），与翻箱守恒看板（投入产出净含量KG）无关。
        筛选逻辑与看板内部同源（auto_package_deviation_dialog），这里只裁列 + 传入主表同源 df。
        """
        try:
            df = self.mw._get_master_df()
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return
            candidates = [
                "订单日期", "流程订单", "工厂", "工厂名称", "车间",
                "产品物料描述", "物料编码", "物料名称", "单位",
                "定额", "实际", "偏差数量", "偏差率(%)", "偏差金额(含税)", "备注",
                # 联动定位 + 标记快照所需（与偏差率预警看板同款保列口径）：
                # 原表行号用于双击定位主表，data_id 为次级定位键，_read/fingerprint/
                # 净偏差数量供已读标记与变更检测快照使用。
                "原表行号", "data_id", "_read", "fingerprint", "净偏差数量",
                # v44.50：看板加净偏差两列（净偏差数量已有，补净偏差率），
                # 数据都来自主表 analyzer 净偏差抵消结果，看板只展示。
                "净偏差率(%)",
            ]
            keep = [c for c in candidates if c in df.columns]
            sub = df[keep].copy() if keep else df.copy()
            # 原表行号未在主表预置时，用主表 index 注入（双击定位第一优先级）
            if "原表行号" not in sub.columns:
                sub["原表行号"] = sub.index
            dialog = AutoPackageDeviationDialog(sub, self.mw)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开自动包偏差看板失败: {e}")

    def _auto_package_deviation_stats(self, df):
        """自动包偏差看板的未读数（v44.49 未读口径）/偏差数量合计（与看板内部同一口径）。
        返回 (未读数量, 偏差数量合计)。无数据返回 (0, 0.0)。

        未读口径（v44.49，裴哥 2026-12-14）：只数 _read==0 的自动包偏差行——
        未读概览其它 6 行全是未读口径，唯独这行原来数全部偏差行，标完已读数字
        纹丝不动（用户实测「未读概览的数据没有变」）。缺 _read 列（未做已读
        体系的旧数据路径）时退回总数，行为不变。合计仍按全部入选行算（口径
        说明用的量，不随已读变动）。
        """
        rows = compute_auto_package_deviation_rows(df)
        if rows.empty:
            return 0, 0.0
        dev = rows["偏差数量"].astype(float)
        total_sum = round(float(dev.sum()), 4)
        if "_read" not in rows.columns:
            return int(len(rows)), total_sum
        import pandas as _pd
        unread_mask = _pd.to_numeric(rows["_read"], errors="coerce").fillna(0) != 1
        return int(unread_mask.sum()), total_sum

    def _show_unfed_dashboard(self):
        """手动打开未投料看板：整单零投料（该单所有组件行实际用量均为 0）的订单。

        口径与导出「完整偏差明细.未投料订单」列完全同源（post_process._add_unfed_flag，
        v43.254）：按流程订单分组、全部 |实际|≤0.001 才算未投料。这里只裁列 +
        传入主表同源 df，判定与筛选都在看板内部做。
        """
        try:
            df = self.mw._get_master_df()
            if df is None or df.empty:
                QMessageBox.information(self.mw, "提示", "暂无数据，请先分析")
                return
            # 未投料看板所需列（展示列 + 双击定位用的内部列），缺列由看板优雅降级
            candidates = [
                "订单日期", "流程订单", "工厂", "车间",
                "产品物料描述", "物料编码", "物料名称", "单位",
                "产量", "产量单位",
                "定额", "实际", "净偏差数量", "偏差金额", "备注",
                "原表行号", "data_id",
            ]
            keep = [c for c in candidates if c in df.columns]
            sub = df[keep].copy() if keep else df.copy()
            dialog = UnfedDashboardDialog(sub, self.mw)
            dialog.exec()
        except Exception as e:
            QMessageBox.critical(self.mw, "错误", f"打开未投料看板失败: {e}")


    def _show_semi_detail_window(self, category: str):
        """弹出明细窗口显示该分类的物料列表"""
        from PySide6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
            QTableWidget, QTableWidgetItem, QHeaderView
        )

        df = self.mw._get_master_df()
        if df is None or df.empty:
            QMessageBox.warning(self.mw, "提示", "主表暂无数据")
            return
        if '半成品重分类' not in df.columns:
            QMessageBox.warning(self.mw, "提示", "当前数据无半成品重分类列")
            return

        # 筛选该分类的所有物料
        mask = df['半成品重分类'].astype(str) == category
        detail_df = df[mask].copy()
        if detail_df.empty:
            QMessageBox.information(self.mw, "提示", f"{category}：无匹配记录")
            return

        count = len(detail_df)

        # 创建窗口
        dialog = QDialog(self.mw)
        dialog.setWindowTitle(f"{category} — {count} 条物料明细")
        dialog.resize(1000, 500)
        layout = QVBoxLayout(dialog)
        layout.setSpacing(8)

        # 说明标签
        tip_label = QLabel(f"共 {count} 条物料。双击任意行可定位到主表对应记录。")
        tip_label.setObjectName("dialogTipLabel")
        layout.addWidget(tip_label)

        # 表格
        table = QTableWidget()
        table.setColumnCount(6)
        table.setHorizontalHeaderLabels(["工厂", "订单日期", "订单类型", "流程订单", "组件物料号", "物料描述"])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(True)

        # 填充数据
        for i, (_, row) in enumerate(detail_df.iterrows()):
            table.setItem(i, 0, QTableWidgetItem(str(row.get('工厂', ''))))
            table.setItem(i, 1, QTableWidgetItem(str(row.get('订单日期', ''))))
            table.setItem(i, 2, QTableWidgetItem(str(row.get('订单类型', ''))))
            table.setItem(i, 3, QTableWidgetItem(str(row.get('流程订单', ''))))
            table.setItem(i, 4, QTableWidgetItem(str(row.get('组件物料号', ''))))
            table.setItem(i, 5, QTableWidgetItem(str(row.get('组件物料描述', ''))))

        hdr = table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.resizeSection(0, 80)
        hdr.setSectionResizeMode(1, QHeaderView.Fixed)
        hdr.resizeSection(1, 100)
        hdr.setSectionResizeMode(2, QHeaderView.Fixed)
        hdr.resizeSection(2, 120)
        hdr.setSectionResizeMode(3, QHeaderView.Fixed)
        hdr.resizeSection(3, 120)
        hdr.setSectionResizeMode(4, QHeaderView.Stretch)

        # 双击定位到主表
        def _on_double_click(row, col):
            data_id = detail_df.iloc[row].get('data_id')
            if data_id:
                self.mw._locate_row_in_main_table(str(data_id))
            dialog.close()

        table.cellDoubleClicked.connect(_on_double_click)
        layout.addWidget(table)

        # v43.300：明细表列0-3 Fixed、列4 Stretch 的精算布局，mode='off' 保留原布局。
        install_adaptive(table, mode='off', key='detail_table')

        # 按钮区
        btn_row = QHBoxLayout()
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.close)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        dialog.exec()


    def _show_dashboard(self):
        audit_df = self.mw.view_model.df
        if audit_df is None or audit_df.empty:
            QMessageBox.warning(self.mw, "提示", "无数据，请先进行分析")
            return
        # material_df 暂无独立来源，传 None（DashboardDialog 内部仅预留）
        dialog = DashboardDialog(audit_df, None, parent=self.mw, main_window=self.mw)
        # 「到主表」芯片桥：看板内点芯片 → 主表联动钻取（降级模式信号不触发）
        dialog.focus_requested.connect(self.mw._apply_board_focus)
        dialog.exec()

    def _zoom_semi_table(self):
        """弹出半成品分类放大窗口，支持双击筛选。

        历史坑：v43.222 重构把方法体从 MainWindow 迁出时漏了这条（薄壳指向
        不存在的 alt_controller.zoom_semi_table，left_panel 放大按钮一按就
        AttributeError）。v43.243 起把实现直接恢复在 MainWindow，不再转发。
        v43.315 再迁入 DashboardController（与 _show_semi_detail_window 同族），
        MainWindow 保留薄委托。
        数据源用 mw._get_semi_category_list()（与左侧 semi_tree 同源，含
        name/factory/codes/code_count），避免重复实现分类提取逻辑。
        """
        from PySide6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLabel,
            QPushButton, QTableWidget, QTableWidgetItem, QHeaderView
        )
        from PySide6.QtCore import Qt

        dialog = QDialog(self.mw)
        dialog.setWindowTitle("半成品分类详情")
        dialog.resize(720, 480)
        layout = QVBoxLayout(dialog)
        layout.setSpacing(8)

        tip_label = QLabel("双击任意行可筛选该分类。点击「关闭」退出。")
        tip_label.setObjectName("dialogTipLabel")
        layout.addWidget(tip_label)

        # 表格：列 = [工厂 · 分类 / 物料数 / 示例物料]
        table = QTableWidget()
        table.setColumnCount(3)
        table.setHorizontalHeaderLabels(["工厂 · 分类", "物料数", "示例物料（前 3 个编码）"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)

        # 数据源：与左侧 semi_tree 同源（_get_semi_category_list），零重复逻辑
        categories = self.mw._get_semi_category_list()
        table.setRowCount(len(categories))
        for r, cat in enumerate(categories):
            label = f"{cat.get('factory', '')} · {cat.get('name', '')}".strip(' ·')
            codes = cat.get('codes') or []
            name_item = QTableWidgetItem(label)
            name_item.setData(Qt.UserRole, cat.get('name', ''))
            table.setItem(r, 0, name_item)
            table.setItem(r, 1, QTableWidgetItem(str(cat.get('code_count', len(codes)))))
            example = '、'.join(codes[:3]) + (' …' if len(codes) > 3 else '')
            ex_item = QTableWidgetItem(example)
            ex_item.setToolTip('、'.join(codes))
            table.setItem(r, 2, ex_item)

        layout.addWidget(table)
        # v43.300：保守收编（mode='off' 不自动重算）。列 0/1 ResizeToContents、
        # 列 2 Stretch 为历史精算布局，禁用自动重算以「别破坏 Stretch」。
        install_adaptive(table, mode='off', respect_fixed=True,
                         key='semi_category_detail')

        # 双击筛选（_filter_semi_materials 按"分类名"匹配，不是"工厂·分类"全标签）
        def _on_double_click(row_idx, _col):
            item = table.item(row_idx, 0)
            if item:
                cat_name = item.data(Qt.UserRole)
                self.mw._filter_semi_materials(cat_name)
        table.doubleClicked.connect(
            lambda idx: _on_double_click(idx.row(), idx.column()))

        # 关闭按钮
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

        dialog.exec()
