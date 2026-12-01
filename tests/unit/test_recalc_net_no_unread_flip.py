# -*- coding: utf-8 -*-
"""v44.21 回归：替代料重算净偏差不得把已读翻成未读。

报障（裴哥 2026-12-01）：完整订单弹窗里加替代料配对 → 重算净偏差
（apply_net_offset，替代料抵扣生效）→ restore_read_status 的 v43.380
净偏差变更检测把「净偏差变了」当成用户改动 → _read=0 翻未读 + 进变动提醒。

修复：restore_read_status(check_net_change=False) 跳过净偏差检测；
export_controller.recalculate_net_offset 两处调用传 False。
导入路径（data_service.py:80）默认 True 行为不变：源数据净偏差真变了
（重导入）仍要翻未读——本文件两条口径都钉死。
"""
import os
import sys

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _mkdf(net=20.0):
    """一行已读记录：实际数量未变、备注未变，仅净偏差从基线 13.37 → 20.0
    （模拟替代料抵扣重算后的净偏差变化）。"""
    return pd.DataFrame({
        "data_id": ["d1"],
        "实际数量": [210.0],
        "备注原因": ["计量误差"],
        "净偏差数量": [net],
    })


def _svc(monkeypatch, *, check_net_default=True):
    """打桩 load_read_status（已读+全基线）与写库函数，返回干净服务。"""
    from gui_pyside6.services import read_status_service as rss

    def fake_load(data_ids):
        # (_hist_read, _hist_fp, _hist_snap, _hist_note, _hist_yield,
        #  _hist_source, _hist_net)
        return {did: (1, "oldfp", 210.0, "计量误差", 0.0, "manual", 13.37)
                for did in data_ids}

    calls = {"snap": 0, "backfill": 0, "changes": 0}
    monkeypatch.setattr(rss, "load_read_status", fake_load)
    monkeypatch.setattr(rss, "save_snapshot_batch",
                        lambda recs: calls.__setitem__("snap", calls["snap"] + 1))
    monkeypatch.setattr(rss, "backfill_net_baseline",
                       lambda recs: calls.__setitem__("backfill", calls["backfill"] + 1))
    monkeypatch.setattr(rss, "record_deviation_change_batch",
                       lambda recs: calls.__setitem__("changes", calls["changes"] + 1))
    return rss.ReadStatusService(), calls


def test_default_still_flips_on_net_change(monkeypatch):
    """默认 check_net_change=True（导入路径）：净偏差变 → 翻未读 + 留痕。"""
    svc, calls = _svc(monkeypatch)
    out = svc.restore_read_status(_mkdf())
    assert out.loc[0, "_read"] == 0, "默认口径下净偏差变化必须翻未读"
    assert any(c["field"] == "净偏差数量" for c in svc.last_audit_changes)
    assert calls["changes"] == 1


def test_recalc_path_keeps_read(monkeypatch):
    """重算路径 check_net_change=False：仅净偏差变 → 已读保持已读、零留痕。"""
    svc, calls = _svc(monkeypatch)
    out = svc.restore_read_status(_mkdf(), check_net_change=False)
    assert out.loc[0, "_read"] == 1, "重算净偏差不得把已读翻成未读"
    assert out.loc[0, "_post_audit_changed"] == 0
    assert svc.last_audit_changes == []
    assert calls["changes"] == 0


def test_recalc_path_still_catches_real_edits(monkeypatch):
    """check_net_change=False 不影响其余检测：实际数量真变了仍翻未读。"""
    svc, calls = _svc(monkeypatch)
    df = _mkdf()
    df.loc[0, "实际数量"] = 250.0  # 实际数量变动（与重算无关的真改动）
    out = svc.restore_read_status(df, check_net_change=False)
    assert out.loc[0, "_read"] == 0
    assert any(c["field"] == "实际数量" for c in svc.last_audit_changes)
