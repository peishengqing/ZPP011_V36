# -*- coding: utf-8 -*-
"""审核操作记录 / 审核进度（只读聚合 audit.db，v44.59）。

只读不改：把三张既有表已有的时间字段合成一条按时间倒序的活动流，并给出
当前进度计数：
  - read_status          read_time / is_read / read_source → 已读 / 未读
  - quarantine_records   quarantined_at / restored_at     → 隔离 / 放回
  - deviation_history    change_time / field / old→new    → 数据变更

不新增表、不写库；DB 路径调用时取 core.read_status.DB_PATH（单测可 patch）。
"""
import os
import sqlite3
from typing import Dict, List

from core import read_status as rs


def _connect():
    return sqlite3.connect(rs.DB_PATH)


def _has_table(conn, name) -> bool:
    try:
        return conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,)).fetchone() is not None
    except sqlite3.Error:
        return False


def recent_activity(limit: int = 500, kind: str = "") -> List[Dict]:
    """最近的人工/审核操作（按时间倒序）。

    kind ∈ {"", "read", "unread", "quarantine", "restore", "change"}
    每条：{time, kind, data_id, detail}
    """
    limit = max(1, int(limit or 500))
    if not os.path.exists(rs.DB_PATH):
        return []
    out: List[Dict] = []
    conn = _connect()
    try:
        if _has_table(conn, "read_status"):
            try:
                for did, is_read, t, src in conn.execute(
                        "SELECT data_id, is_read, read_time, read_source FROM read_status "
                        "WHERE read_time IS NOT NULL AND read_time <> '' "
                        "ORDER BY read_time DESC LIMIT ?", (limit,)):
                    k = "read" if int(is_read or 0) == 1 else "unread"
                    out.append({
                        "time": str(t or ""), "kind": k,
                        "data_id": str(did or ""),
                        "detail": ("标记已读" if k == "read" else "标记未读")
                                  + ("（%s）" % src if src else ""),
                    })
            except sqlite3.Error:
                pass
        if _has_table(conn, "quarantine_records"):
            try:
                for uid, qat, rat, reason in conn.execute(
                        "SELECT uid, quarantined_at, restored_at, reason "
                        "FROM quarantine_records "
                        "ORDER BY COALESCE(restored_at, quarantined_at) DESC LIMIT ?",
                        (limit,)):
                    if rat:
                        out.append({
                            "time": str(rat), "kind": "restore",
                            "data_id": str(uid or ""), "detail": "放回（取消隔离）",
                        })
                    if qat:
                        out.append({
                            "time": str(qat), "kind": "quarantine",
                            "data_id": str(uid or ""),
                            "detail": "移入隔离区" + ("：%s" % reason if reason else ""),
                        })
            except sqlite3.Error:
                pass
        if _has_table(conn, "deviation_history"):
            try:
                for did, field, old, new, t, reason in conn.execute(
                        "SELECT data_id, field, old_value, new_value, change_time, "
                        "change_reason FROM deviation_history "
                        "WHERE change_time IS NOT NULL "
                        "ORDER BY change_time DESC LIMIT ?", (limit,)):
                    out.append({
                        "time": str(t or ""), "kind": "change",
                        "data_id": str(did or ""),
                        "detail": "修改 %s：%s → %s%s" % (
                            field or "字段", old, new,
                            "（%s）" % reason if reason else ""),
                    })
            except sqlite3.Error:
                pass
    finally:
        conn.close()
    if kind:
        out = [x for x in out if x["kind"] == kind]
    out.sort(key=lambda x: x.get("time") or "", reverse=True)
    return out[:limit]


def progress_summary() -> Dict:
    """当前审核进度计数：已读 / 未读 / 隔离中 / 已放回 / 变更笔数。"""
    out = {"read": 0, "unread": 0, "quarantine": 0, "restored": 0, "changes": 0}
    if not os.path.exists(rs.DB_PATH):
        return out
    conn = _connect()
    try:
        if _has_table(conn, "read_status"):
            try:
                for is_read, n in conn.execute(
                        "SELECT is_read, COUNT(*) FROM read_status GROUP BY is_read"):
                    if int(is_read or 0) == 1:
                        out["read"] += int(n)
                    else:
                        out["unread"] += int(n)
            except sqlite3.Error:
                pass
        if _has_table(conn, "quarantine_records"):
            try:
                row = conn.execute(
                    "SELECT SUM(CASE WHEN restored_at IS NULL THEN 1 ELSE 0 END), "
                    "SUM(CASE WHEN restored_at IS NOT NULL THEN 1 ELSE 0 END) "
                    "FROM quarantine_records").fetchone()
                out["quarantine"] = int(row[0] or 0)
                out["restored"] = int(row[1] or 0)
            except sqlite3.Error:
                pass
        if _has_table(conn, "deviation_history"):
            try:
                out["changes"] = int(conn.execute(
                    "SELECT COUNT(*) FROM deviation_history").fetchone()[0] or 0)
            except sqlite3.Error:
                pass
    finally:
        conn.close()
    return out
