# -*- coding: utf-8 -*-
"""跨月偏差归档表持久化（SQLite）。

裴哥 2026-11-14 · 跨月趋势对比功能地基

落库位置 ~/.zpp011_audit/monthly_archive.db（独立库，不挤 audit.db）。
表 monthly_deviation_archive：一行 = 工厂×物料×业务月，字段见 core/monthly_archive.py。

连接约定照抄 core/read_status.py：主线程进程级单例 + 子线程 threading.local 独立连接，
WAL + NORMAL synchronous，消除跨线程 sqlite 内部竞争。

回填策略（upsert）：同一 (factory, material_code, biz_month) 重复回填时覆盖，
保证「再点一次刷新」幂等 —— 源文件增量导出只会更全，覆盖即取最新口径。
"""
import os
import sqlite3
import threading
from typing import Dict, List

DB_PATH = os.path.join(os.path.expanduser("~"), ".zpp011_audit", "monthly_archive.db")

_CONN = None
_DDL_DONE = False
_CONN_LOCK = threading.Lock()
_THREAD_CONNS = threading.local()

_DDL = """
CREATE TABLE IF NOT EXISTS monthly_deviation_archive (
    factory        TEXT NOT NULL,
    material_code  TEXT NOT NULL,
    biz_month      TEXT NOT NULL,
    material_name  TEXT,
    period_dev     REAL NOT NULL DEFAULT 0,
    peak_dev       REAL NOT NULL DEFAULT 0,
    corrected      INTEGER NOT NULL DEFAULT 0,
    file_count     INTEGER NOT NULL DEFAULT 0,
    last_file      TEXT,
    PRIMARY KEY (factory, material_code, biz_month)
);
CREATE INDEX IF NOT EXISTS idx_ma_material ON monthly_deviation_archive(material_code);
CREATE INDEX IF NOT EXISTS idx_ma_month    ON monthly_deviation_archive(biz_month);
CREATE TABLE IF NOT EXISTS archive_file_state (
    file      TEXT PRIMARY KEY,
    mtime_ns  INTEGER NOT NULL DEFAULT 0,
    size      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS archive_file_rows (
    file           TEXT NOT NULL,
    factory        TEXT NOT NULL,
    material_code  TEXT NOT NULL,
    biz_month      TEXT NOT NULL,
    material_name  TEXT,
    dev_sum        REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (file, factory, material_code, biz_month)
);
CREATE INDEX IF NOT EXISTS idx_afr_combo ON archive_file_rows(material_code, biz_month);
"""


def _get_conn():
    """主线程单例 / 子线程独立连接（同 read_status._get_conn 的设计）。"""
    if threading.current_thread() is not threading.main_thread():
        conn = getattr(_THREAD_CONNS, "conn", None)
        if conn is not None:
            return conn
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA cache_size=-16384")
        except sqlite3.Error:
            pass
        _init_db(conn)
        _THREAD_CONNS.conn = conn
        return conn

    global _CONN, _DDL_DONE
    if _CONN is not None and _DDL_DONE:
        return _CONN
    with _CONN_LOCK:
        if _CONN is not None and _DDL_DONE:
            return _CONN
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        _CONN = sqlite3.connect(DB_PATH, check_same_thread=False)
        try:
            _CONN.execute("PRAGMA journal_mode=WAL")
            _CONN.execute("PRAGMA synchronous=NORMAL")
            _CONN.execute("PRAGMA cache_size=-16384")
        except sqlite3.Error:
            pass
        _init_db(_CONN)
        _DDL_DONE = True
        return _CONN


def _init_db(conn):
    """建表 + 索引（幂等）。"""
    conn.executescript(_DDL)
    conn.commit()


def clear_archive() -> None:
    """清空归档聚合表（v44.60：回填重建前调用）。

    归档表是 archive_file_rows 的纯派生物，INSERT OR REPLACE 不会删掉
    「已无明细支撑」的旧行（源文件被删/移走时），重建前整体清空更稳。
    """
    conn = _get_conn()
    conn.execute("DELETE FROM monthly_deviation_archive")
    conn.commit()


def save_archive(rows: List[Dict]) -> int:
    """把聚合行 upsert 进归档表，返回写入行数。

    rows 为 aggregate_file_snapshots().values()（见 core/monthly_archive.py）。
    INSERT OR REPLACE：同主键覆盖，回填幂等。
    """
    if not rows:
        return 0
    conn = _get_conn()
    data = [
        (r.get("factory", ""), r.get("material_code", ""), r.get("biz_month", ""),
         r.get("material_name", ""), float(r.get("period_dev", 0.0)),
         float(r.get("peak_dev", 0.0)), int(r.get("corrected", 0)),
         int(r.get("file_count", 0)), r.get("last_file", ""))
        for r in rows
    ]
    conn.executemany(
        "INSERT OR REPLACE INTO monthly_deviation_archive "
        "(factory, material_code, biz_month, material_name, period_dev, peak_dev, "
        " corrected, file_count, last_file) VALUES (?,?,?,?,?,?,?,?,?)",
        data,
    )
    conn.commit()
    return len(data)


def load_archive(factory: str = "", material_keyword: str = "") -> List[Dict]:
    """读归档表，可按工厂/物料名关键字过滤（物料名模糊匹配，方便看板挑物料）。

    返回按 biz_month 升序的行列表。
    """
    conn = _get_conn()
    sql = ("SELECT factory, material_code, material_name, biz_month, period_dev, "
           "peak_dev, corrected, file_count, last_file FROM monthly_deviation_archive")
    conds, params = [], []
    if factory:
        conds.append("factory = ?")
        params.append(factory)
    if material_keyword:
        # 名称或编码模糊匹配（看板搜「黄原胶」「10001119」都能中）
        conds.append("(material_name LIKE ? OR material_code LIKE ?)")
        kw = f"%{material_keyword}%"
        params.extend([kw, kw])
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY material_code, biz_month"
    out = []
    for row in conn.execute(sql, params):
        out.append({
            "factory": row[0], "material_code": row[1], "material_name": row[2],
            "biz_month": row[3], "period_dev": row[4], "peak_dev": row[5],
            "corrected": row[6], "file_count": row[7], "last_file": row[8],
        })
    return out


def list_factories() -> List[str]:
    """归档表里出现过的工厂列表（看板顶部切换用）。"""
    conn = _get_conn()
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT factory FROM monthly_deviation_archive "
        "WHERE factory != '' ORDER BY factory")]


def list_materials(factory: str = "") -> List[Dict]:
    """物料清单（去重），看板物料选择器用。含最近业务月与累计峰值，便于排序找重点。"""
    conn = _get_conn()
    where = "WHERE factory = ?" if factory else ""
    params = [factory] if factory else []
    sql = (
        "SELECT material_code, MAX(material_name) AS name, COUNT(DISTINCT biz_month) AS months, "
        "MAX(peak_dev) AS max_peak, MAX(biz_month) AS last_month "
        f"FROM monthly_deviation_archive {where} "
        "GROUP BY material_code ORDER BY max_peak DESC"
    )
    return [{"material_code": r[0], "material_name": r[1], "months": r[2],
             "max_peak": r[3], "last_month": r[4]} for r in conn.execute(sql, params)]


def archive_stats() -> Dict:
    """归档概况：总行数、覆盖月份数、被修正行数（看板副标题/健康度用）。"""
    conn = _get_conn()
    cur = conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT biz_month), "
        "COALESCE(SUM(corrected),0), MIN(biz_month), MAX(biz_month) "
        "FROM monthly_deviation_archive")
    r = cur.fetchone()
    return {"rows": r[0] or 0, "months": r[1] or 0, "corrected": r[2] or 0,
            "first_month": r[3] or "", "last_month": r[4] or ""}


def load_file_states() -> Dict[str, tuple]:
    """上次回填时每个源文件的 (mtime_ns, size) —— 增量跳过用（v44.59）。"""
    conn = _get_conn()
    try:
        return {r[0]: (int(r[1]), int(r[2])) for r in conn.execute(
            "SELECT file, mtime_ns, size FROM archive_file_state")}
    except sqlite3.Error:
        return {}


def save_file_states(states: Dict[str, tuple]) -> None:
    """记录本次回填时所有候选源文件的 (mtime_ns, size)（整表替换）。"""
    conn = _get_conn()
    conn.execute("DELETE FROM archive_file_state")
    conn.executemany(
        "INSERT OR REPLACE INTO archive_file_state (file, mtime_ns, size) VALUES (?,?,?)",
        [(str(k), int(v[0]), int(v[1])) for k, v in (states or {}).items()])
    conn.commit()


# ---------------------------------------------------------------------------
# v44.60：文件级组合明细（单文件增量回填的地基）
# ---------------------------------------------------------------------------
# 旧版回填把 137 个 Excel 全部 parse 一遍再聚合，每天早上首次启动要花
# 140+ 秒（数据目录每天多一个当天导出，整目录指纹必然不等 → 每天全量）。
# 现在把每个文件按 (工厂, 物料, 业务月) 的偏差合计存进 archive_file_rows：
# 回填只需 parse 新增/变化的文件，聚合改从库里重建（毫秒级），不再重读旧文件。

def replace_file_rows(file: str, rows: List[Dict]) -> int:
    """整文件替换其组合级行（先删后插，单事务，幂等）。返回写入行数。

    rows 每元素：{factory, material_code, biz_month, material_name, deviation}
    （deviation 为该文件内该组合的偏差合计，由调用方算好）。
    """
    if not rows:
        return 0
    conn = _get_conn()
    data = [
        (str(file), str(r.get("factory", "")), str(r.get("material_code", "")),
         str(r.get("biz_month", "")), r.get("material_name") or "",
         float(r.get("deviation", 0.0)))
        for r in rows
    ]
    conn.execute("DELETE FROM archive_file_rows WHERE file = ?", (str(file),))
    conn.executemany(
        "INSERT OR REPLACE INTO archive_file_rows "
        "(file, factory, material_code, biz_month, material_name, dev_sum) "
        "VALUES (?,?,?,?,?,?)",
        data,
    )
    conn.commit()
    return len(data)


def drop_file_rows(files: List[str]) -> int:
    """删除指定文件的所有组合行（源文件被删/移走时清理）。"""
    if not files:
        return 0
    conn = _get_conn()
    cur = conn.executemany(
        "DELETE FROM archive_file_rows WHERE file = ?",
        [(str(f),) for f in files])
    conn.commit()
    return cur.rowcount or 0


def load_file_rows() -> Dict[str, List[Dict]]:
    """全表读回 {file: 组合行列表}（聚合重建用，替代重读 Excel）。

    返回结构与 read_file_snapshot 的 rows 对齐（deviation 即 dev_sum），
    直接喂给 aggregate_file_snapshots 的快照格式即可。
    """
    conn = _get_conn()
    out: Dict[str, List[Dict]] = {}
    for f, factory, code, month, name, dev in conn.execute(
            "SELECT file, factory, material_code, biz_month, material_name, dev_sum "
            "FROM archive_file_rows"):
        out.setdefault(f, []).append({
            "factory": factory, "material_code": code, "biz_month": month,
            "material_name": name, "deviation": dev,
        })
    return out


def count_file_rows() -> int:
    """文件级明细总行数（0 = 老库或首次回填，还没有明细，只能全量 parse）。"""
    conn = _get_conn()
    try:
        return int(conn.execute("SELECT COUNT(*) FROM archive_file_rows").fetchone()[0] or 0)
    except sqlite3.Error:
        return 0