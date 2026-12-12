# -*- coding: utf-8 -*-
"""
已读/未读状态管理 + 审核结果持久化 + 偏差变动历史记录
使用 SQLite 持久化存储

性能设计（2026-07-30 修复）：
- _get_conn() 主线程仍用进程级单例（DDL 只跑一次）
- 子线程（QThread）用 threading.local() 独立连接，消除跨线程 sqlite3 内部竞争
- 所有大 IN 子句拆成 _CHUNK_SIZE=500 一批，避免 SQLite 对过多参数选择全表扫描路径
- WAL + NORMAL synchronous + 64MB cache
"""
import sqlite3
import logging
import os
import threading
from datetime import datetime
from typing import Dict, List, Tuple


_CHUNK_SIZE = 500  # IN 子句一次最多查 500 个 data_id，避免 SQLite 查询计划退化


DB_PATH = os.path.join(os.path.expanduser("~"), ".zpp011_audit", "audit.db")

# 主线程单例连接
_CONN = None
_DDL_DONE = False
_CONN_LOCK = threading.Lock()

# 子线程独立连接（threading.local）
_THREAD_CONNS = threading.local()
_CHILD_DDL_DONE = threading.local()


def _get_conn():
    """获取数据库连接。

    设计：
    - 主线程 → 进程级单例 _CONN（DDL 只跑一次，避免每次重走 5 ALTER + 1 UPDATE + 1 INDEX）
    - 子线程（QThread）→ threading.local() 独立连接，不与主线程共享 sqlite3 连接对象，
      消除跨线程内部竞争（原版 fetchall 被拖慢 100+ 秒）。
    """
    if threading.current_thread() is not threading.main_thread():
        try:
            conn = _THREAD_CONNS.conn
            return conn
        except AttributeError:
            os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
            conn = sqlite3.connect(DB_PATH, check_same_thread=False)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute("PRAGMA temp_store=MEMORY")
                conn.execute("PRAGMA cache_size=-65536")  # 64MB
            except sqlite3.Error:
                pass
            _THREAD_CONNS.conn = conn
            try:
                if not _CHILD_DDL_DONE.done:
                    pass  # 子线程不跑 DDL，表已存在
            except AttributeError:
                _CHILD_DDL_DONE.done = True
            return conn

    # 主线程
    global _CONN, _DDL_DONE
    if _CONN is not None and _DDL_DONE:
        return _CONN

    with _CONN_LOCK:
        if _CONN is not None and _DDL_DONE:
            return _CONN
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute("PRAGMA cache_size=-65536")
        except sqlite3.Error:
            pass

        conn.execute("""
            CREATE TABLE IF NOT EXISTS read_status (
                data_id TEXT PRIMARY KEY,
                is_read INTEGER DEFAULT 0,
                fingerprint TEXT,
                read_time TIMESTAMP,
                user TEXT DEFAULT 'default'
            )
        """)

        existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(read_status)").fetchall()}
        for col_name, col_def in [
            ('audit_result', 'TEXT DEFAULT ""'),
            ('ai_suggestion', 'TEXT DEFAULT ""'),
            ('note_source', 'TEXT DEFAULT ""'),
            ('snapshot_qty', 'REAL DEFAULT NULL'),
            ('snapshot_note', 'TEXT DEFAULT NULL'),
            ('snapshot_yield', 'REAL DEFAULT NULL'),  # v42.94: 产量基线（审核后产量变动检测）
            ('snapshot_net_qty', 'REAL DEFAULT NULL'),  # v43.380: 净偏差数量基线（变动提醒展示修改前/后净偏差数量）
            ('read_source', 'TEXT DEFAULT ""'),  # 已读来源：'auto' 自动规则 / 'manual' 手动（默认空）
        ]:
            if col_name not in existing_cols:
                try:
                    conn.execute(f"ALTER TABLE read_status ADD COLUMN {col_name} {col_def}")
                except sqlite3.OperationalError:
                    pass

        conn.execute("UPDATE read_status SET snapshot_note = NULL WHERE snapshot_note = ''")
        conn.commit()

        conn.execute("""
            CREATE TABLE IF NOT EXISTS deviation_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data_id TEXT NOT NULL,
                field TEXT,
                old_qty REAL,
                new_qty REAL,
                old_amount REAL,
                new_amount REAL,
                old_rate REAL,
                new_rate REAL,
                change_time TIMESTAMP,
                change_reason TEXT
            )
        """)
        existing_dh_cols = {row[1] for row in conn.execute("PRAGMA table_info(deviation_history)").fetchall()}
        for col_name, col_def in [
            ('field', 'TEXT DEFAULT NULL'),
            ('old_value', 'TEXT DEFAULT ""'),
            ('new_value', 'TEXT DEFAULT ""'),
        ]:
            if col_name not in existing_dh_cols:
                try:
                    conn.execute(f"ALTER TABLE deviation_history ADD COLUMN {col_name} {col_def}")
                except sqlite3.OperationalError:
                    pass
        conn.execute("CREATE INDEX IF NOT EXISTS idx_deviation_history_data_id ON deviation_history(data_id)")

        # v43.186：编码→名称 持久缓存。
        # 背景：deviation_history / read_status / quarantine_records 三表均无物料名称列，
        # 名称只能从源数据拿。把每次分析见到的「编码→名称」沉淀下来，跨月份复用，
        # 避免「当前这期没该物料 → 看板/画像名称留空」。
        conn.execute("""
            CREATE TABLE IF NOT EXISTS material_names (
                code TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                updated_at TEXT
            )
        """)

        _CONN = conn
        _DDL_DONE = True
        return _CONN


def close_db():
    """显式关闭数据库连接（主线程单例 + 子线程 threading.local）。

    进程退出时 OS 会回收连接；但测试、迁移、备份前需要显式释放文件句柄——
    Windows 上句柄不释放会导致临时库无法删除或替换。
    """
    global _CONN, _DDL_DONE
    with _CONN_LOCK:
        if _CONN is not None:
            try:
                _CONN.close()
            except Exception:
                pass
        _CONN = None
        _DDL_DONE = False

    # 子线程连接（threading.local）：当前线程若持有连接一并关闭
    child = getattr(_THREAD_CONNS, "conn", None)
    if child is not None:
        try:
            child.close()
        except Exception:
            pass
        try:
            del _THREAD_CONNS.conn
        except Exception:
            pass


def upsert_material_names(mapping):
    """把 {编码: 名称} 写入 material_names 持久缓存（INSERT OR REPLACE）。

    v43.186 引入：audit.db 的 deviation_history / read_status / quarantine_records 三表均无
    物料名称列，名称只能从源数据拿。为避免「当前这期没该物料 → 看板/画像名称留空」，
    把每次分析见到的编码→名称沉淀下来，跨月份复用。主线程写，子线程只读。
    """
    if not mapping:
        return 0
    try:
        conn = _get_conn()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rows = [(str(c).strip(), str(n).strip(), now)
                for c, n in mapping.items()
                if str(c).strip() and str(n).strip().lower() not in ('nan', 'none', '')]
        if not rows:
            return 0
        conn.executemany(
            "INSERT OR REPLACE INTO material_names(code, name, updated_at) VALUES (?,?,?)",
            rows)
        conn.commit()
        return len(rows)
    except Exception as e:  # 名称缓存是锦上添花，失败绝不阻断主流程
        logging.warning("upsert_material_names 失败: %s", e)
        return 0


def get_material_names():
    """读取持久缓存，返回 {编码: 名称}。无则空 dict。"""
    try:
        conn = _get_conn()
        return {r[0]: r[1] for r in conn.execute("SELECT code, name FROM material_names")}
    except Exception as e:  # 同上：缓存不可用时静默降级
        logging.warning("get_material_names 失败: %s", e)
        return {}


def _migrate_add_column(conn, table, col_name, col_def):
    """安全添加列：如果列不存在则 ALTER TABLE ADD COLUMN（兼容旧调用）"""
    try:
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if col_name in existing:
            return
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
    except sqlite3.OperationalError:
        pass


def init_db():
    """初始化数据库（供外部调用）"""
    _get_conn()


# ========== 辅助：批量 chunked IN 查询 ==========

_CHUNK = _CHUNK_SIZE  # 简写


def _chunked_load(conn, sql_template, data_ids, id_cols):
    """把大 IN 子句拆成 _CHUNK_SIZE 一批，避免 SQLite 查询计划退化到全表扫描。

    sql_template: "SELECT ... FROM read_status WHERE data_id IN ({placeholders})"
    data_ids: 完整 id 列表
    id_cols: 返回的列数（去掉 data_id 后的列数）
    """
    result = {}
    total = len(data_ids)
    n_chunk = 0
    for start in range(0, total, _CHUNK):
        chunk = data_ids[start:start + _CHUNK]
        placeholders = ','.join(['?' for _ in chunk])
        sql = sql_template.format(placeholders=placeholders)
        for row in conn.execute(sql, chunk).fetchall():
            result[row[0]] = row[1:]
        n_chunk += 1
    return result


# ── 已读状态 ──

def load_read_status(data_ids: List[str]) -> Dict[str, Tuple]:
    """
    批量加载已读状态
    返回: {data_id: (is_read, fingerprint, snapshot_qty, snapshot_note, snapshot_yield, read_source, snapshot_net_qty)}
    read_source: 'auto' 自动规则标已读 / 'manual' 手动标已读 / '' 无（老数据或新行）
    snapshot_net_qty: v43.380 净偏差数量基线（标已读时刻的净偏差数量，供变动提醒对比）
    """
    if not data_ids:
        return {}

    conn = _get_conn()

    # 用 chunked 查询替代单条大 IN 子句
    return _chunked_load(
        conn,
        "SELECT data_id, is_read, fingerprint, snapshot_qty, snapshot_note, snapshot_yield, read_source, snapshot_net_qty "
        "FROM read_status WHERE data_id IN ({placeholders})",
        data_ids, 7
    )


def save_read_status(data_id: str, is_read: int, fingerprint: str, snapshot_qty=None, snapshot_note=None, snapshot_yield=None, read_source='manual', snapshot_net_qty=None):
    """保存已读状态。read_source: 'manual' 手动（默认） / 'auto' 自动规则；snapshot_net_qty: 净偏差数量基线"""
    try:
        conn = _get_conn()
        conn.execute("""
            INSERT OR REPLACE INTO read_status (data_id, is_read, fingerprint, snapshot_qty, snapshot_note, snapshot_yield, read_time, user, read_source, snapshot_net_qty)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (str(data_id), int(is_read), str(fingerprint),
              None if snapshot_qty is None else float(snapshot_qty),
              '' if snapshot_note is None else str(snapshot_note),
              None if snapshot_yield is None else float(snapshot_yield),
              datetime.now().isoformat(), 'default', str(read_source),
              None if snapshot_net_qty is None else float(snapshot_net_qty)))
        conn.commit()
    except Exception as e:
        logging.warning("[read_status] save_read_status 失败 (data_id=%s): %s", data_id, e)


def save_read_status_batch(records):
    """
    批量保存已读状态

    records: [(data_id, is_read, fingerprint[, snapshot_qty[, snapshot_note[, read_source[, snapshot_net_qty]]]])]
    read_source 默认 'manual'（手动）。snapshot_net_qty（第8位）为净偏差数量基线（v43.380）。
    """
    if not records:
        return
    try:
        conn = _get_conn()
        now = datetime.now().isoformat()
        norm = []
        for rec in records:
            did = rec[0]
            is_read = rec[1]
            fp = rec[2] if len(rec) > 2 else ''
            snap = rec[3] if len(rec) > 3 else None
            note = rec[4] if len(rec) > 4 else None
            yld = rec[5] if len(rec) > 5 else None
            src = rec[6] if len(rec) > 6 else 'manual'
            net = rec[7] if len(rec) > 7 else None
            norm.append((str(did), int(is_read), str(fp),
                         None if snap is None else float(snap),
                         '' if note is None else str(note),
                         None if yld is None else float(yld),
                         now, 'default', str(src),
                         None if net is None else float(net)))
        conn.executemany("""
            INSERT OR REPLACE INTO read_status (data_id, is_read, fingerprint, snapshot_qty, snapshot_note, snapshot_yield, read_time, user, read_source, snapshot_net_qty)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, norm)
        conn.commit()
    except Exception as e:
        logging.warning("[read_status] save_read_status_batch 失败 (%d 条): %s", len(records), e)


def mark_read_batch(data_ids, snapshot_map, read_source='auto'):
    """
    批量把已审核记录标记为已读，并同步更新 snapshot 基线。
    read_source: 'auto' 自动规则标已读（默认） / 'manual' 手动标已读。
    snapshot_map: {data_id: (snapshot_qty, snapshot_note, snapshot_yield[, snapshot_net_qty])}
    行已存在时（如翻回未读后再标）也会同步更新 read_source，保证来源真实。
    """
    if not data_ids:
        return
    try:
        conn = _get_conn()
        now = datetime.now().isoformat()
        src = str(read_source)
        # 向量化归一化：避免 Python 逐行 execute 在主线程阻塞（零偏差行可能上千）
        insert_rows = [(str(did), now, src) for did in data_ids]
        norm = []
        for did in data_ids:
            snap = snapshot_map.get(did) or (None, None, None, None)
            snap_qty = snap[0]
            snap_note = snap[1]
            snap_yield = snap[2] if len(snap) > 2 else None
            snap_net = snap[3] if len(snap) > 3 else None
            norm.append((
                None if snap_qty is None else float(snap_qty),
                '' if snap_note is None else str(snap_note),
                None if snap_yield is None else float(snap_yield),
                None if snap_net is None else float(snap_net),
                now, str(did),
            ))
        # 新行插入 source；已存在行（如数据变动翻回未读又标已读）用 ON CONFLICT 更新 source
        conn.executemany("""
            INSERT INTO read_status (data_id, is_read, read_time, user, read_source)
            VALUES (?, 0, ?, 'default', ?)
            ON CONFLICT(data_id) DO UPDATE SET read_source = excluded.read_source
        """, insert_rows)
        conn.executemany("""
            UPDATE read_status SET is_read = 1, snapshot_qty = ?, snapshot_note = ?, snapshot_yield = ?, snapshot_net_qty = ?, read_time = ?
            WHERE data_id = ?
        """, norm)
        conn.commit()
    except Exception as e:
        logging.warning("[read_status] mark_read_batch 失败 (%d 条): %s", len(data_ids), e)


def save_snapshot(data_id: str, snapshot_qty, snapshot_note=None, snapshot_yield=None, snapshot_net_qty=None):
    """延迟初始化/更新基线；snapshot_net_qty: 净偏差数量基线（v43.380）"""
    try:
        conn = _get_conn()
        conn.execute("""
            UPDATE read_status SET snapshot_qty = ?, snapshot_note = ?, snapshot_yield = ?, snapshot_net_qty = ? WHERE data_id = ?
        """, (None if snapshot_qty is None else float(snapshot_qty),
              '' if snapshot_note is None else str(snapshot_note),
              None if snapshot_yield is None else float(snapshot_yield),
              None if snapshot_net_qty is None else float(snapshot_net_qty),
              str(data_id)))
        conn.commit()
    except Exception as e:
        # v42.26: 不再静默吞错。基线写失败会导致「偏差变动」判断失真，
        # 必须留下痕迹；但仍不向上抛，避免打断主流程。
        print(f"[read_status] save_snapshot 失败 (data_id={data_id}): "
              f"{type(e).__name__}: {e}")


def save_snapshot_batch(records):
    """
    批量延迟初始化/更新基线。

    records: [(data_id, snapshot_qty, snapshot_note, snapshot_yield[, snapshot_net_qty]), ...]
    """
    if not records:
        return
    try:
        conn = _get_conn()
        norm = []
        for rec in records:
            did = rec[0]
            snap_qty = rec[1] if len(rec) > 1 else None
            snap_note = rec[2] if len(rec) > 2 else None
            snap_yield = rec[3] if len(rec) > 3 else None
            snap_net = rec[4] if len(rec) > 4 else None
            norm.append((
                None if snap_qty is None else float(snap_qty),
                '' if snap_note is None else str(snap_note),
                None if snap_yield is None else float(snap_yield),
                None if snap_net is None else float(snap_net),
                str(did),
            ))
        conn.executemany("""
            UPDATE read_status SET snapshot_qty = ?, snapshot_note = ?, snapshot_yield = ?, snapshot_net_qty = ? WHERE data_id = ?
        """, norm)
        conn.commit()
    except Exception as e:
        # v42.26: 同 save_snapshot，批量基线写失败必须留痕，不再静默吞掉
        print(f"[read_status] save_snapshot_batch 失败 ({len(records)} 条): "
              f"{type(e).__name__}: {e}")


def backfill_net_baseline(records):
    """只补写净偏差数量基线，不动其他基线列（v43.380）。

    用于老记录：已读行建立基线时还没有 snapshot_net_qty 列，静默补上当前值，
    使后续变动可被检测。records: [(data_id, net_qty), ...]
    """
    if not records:
        return
    try:
        conn = _get_conn()
        norm = [(None if net is None else float(net), str(did)) for did, net in records]
        conn.executemany(
            "UPDATE read_status SET snapshot_net_qty = ? WHERE data_id = ?", norm)
        conn.commit()
    except Exception as e:
        print(f"[read_status] backfill_net_baseline 失败 ({len(records)} 条): "
              f"{type(e).__name__}: {e}")


# ── 审核结果持久化 ──

def load_audit_results(data_ids: List[str]) -> Dict[str, Dict[str, str]]:
    """
    批量加载审核结果
    返回: {data_id: {'audit_result': str, 'ai_suggestion': str, 'note_source': str}}
    """
    if not data_ids:
        return {}

    conn = _get_conn()
    raw = _chunked_load(
        conn,
        "SELECT data_id, audit_result, ai_suggestion, note_source "
        "FROM read_status WHERE data_id IN ({placeholders})",
        data_ids, 3
    )
    result = {}
    for did, vals in raw.items():
        ar, ai, ns = vals
        result[did] = {
            'audit_result': ar or '',
            'ai_suggestion': ai or '',
            'note_source': ns or '',
        }
    return result


def save_audit_results_batch(records: List[Dict[str, str]]):
    """批量保存审核结果"""
    if not records:
        return
    conn = _get_conn()
    now = datetime.now().isoformat()
    for r in records:
        did = str(r.get('data_id', ''))
        if not did:
            continue
        conn.execute("""
            INSERT INTO read_status (data_id, audit_result, ai_suggestion, note_source, fingerprint, read_time, user)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(data_id) DO UPDATE SET
                audit_result=excluded.audit_result,
                ai_suggestion=excluded.ai_suggestion,
                note_source=excluded.note_source,
                fingerprint=COALESCE(excluded.fingerprint, read_status.fingerprint),
                read_time=excluded.read_time
        """, (
            did,
            str(r.get('audit_result', '')),
            str(r.get('ai_suggestion', '')),
            str(r.get('note_source', '')),
            str(r.get('fingerprint', '')),
            now,
            'default',
        ))
    conn.commit()


# ── 偏差变动历史 ──

def _to_float(v):
    """安全转 float，NaN 返回 None"""
    try:
        if v is None:
            return None
        f = float(v)
        if f != f:
            return None
        return f
    except (ValueError, TypeError):
        return None


def _norm_change_val(v):
    """变动历史值的统一比较形态（v44.30）：None/NaN → ''，其余 str(v)。

    deviation_history 的 old_value/new_value 无类型亲和（存成 REAL 或 TEXT
    均有可能），去重比对两侧都过一遍本函数，避免 10.0 与 '10.0'、None 与
    NaN 的形态差异造成漏判。
    """
    if v is None:
        return ''
    try:
        if isinstance(v, float) and v != v:  # NaN
            return ''
    except Exception:
        pass
    return str(v)


def _norm_store(v):
    """变动历史入库形态（v44.30）：缺失（None/NaN）存 NULL，其余 str(v)。

    旧实现 str(None) 会把缺失值存成字符串 'None'，读回再与 '' 比对永远
    不等，缺失值场景去重失效。None 直接绑定 sqlite3 即为 NULL，读回 None
    经 _norm_change_val 归一为 ''，两侧一致。
    """
    if v is None:
        return None
    try:
        if isinstance(v, float) and v != v:  # NaN
            return None
    except Exception:
        pass
    return str(v)


def record_deviation_change(data_id: str, field: str, old_value, new_value, reason: str = "审核后数据被修改"):
    """记录审核后/重新分析的数据变动历史。

    v44.30：与该 (data_id, field) 上一条历史记录的 old/new 完全相同 → 跳过
    （返回 False）。背景：翻未读不落库、库里基线停在旧值，同会话重算
    （detect_and_notify_changes）每次都会算出同一批差异，不拦的话
    deviation_history 会被同一条差异反复填充。
    """
    history = get_deviation_history_batch([str(data_id)])
    prev = history.get((str(data_id), str(field)))
    if prev is not None and prev == (_norm_change_val(old_value), _norm_change_val(new_value)):
        return False
    conn = _get_conn()
    conn.execute("""
        INSERT INTO deviation_history (data_id, field, old_value, new_value, old_qty, new_qty, change_time, change_reason)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (str(data_id), str(field), _norm_store(old_value), _norm_store(new_value),
          _to_float(old_value), _to_float(new_value),
          datetime.now().isoformat(), reason))
    conn.commit()
    return True


def get_deviation_history_batch(data_ids: List[str]) -> Dict[Tuple[str, str], Tuple[str, str]]:
    """批量查询一批 (data_id, field) 的最新一条变动历史（供落库去重）。

    返回: {(data_id, field): (old_value, new_value)}，值经 _norm_change_val 归一。

    v44.30 修复：旧实现借 _chunked_load 按**第一列 data_id** 折叠结果——每行
    最多留一条（且 DESC 遍历被后写覆盖，留下的还是**最旧**一条），去重键又只
    比 new_value 不比 old_value，等于基本没去重：真实库 deviation_history
    50,555 条里 54%（27,416 条）是同一差异被反复写入的重复记录。现改为按
    (data_id, field) 取 MAX(id) 那一条，old/new 一起比对。
    """
    if not data_ids:
        return {}
    conn = _get_conn()
    out: Dict[Tuple[str, str], Tuple[str, str]] = {}
    ids = [str(d) for d in data_ids]
    for start in range(0, len(ids), _CHUNK):
        chunk = ids[start:start + _CHUNK]
        placeholders = ','.join(['?' for _ in chunk])
        sql = (
            "SELECT data_id, field, old_value, new_value FROM deviation_history "
            "WHERE id IN (SELECT MAX(id) FROM deviation_history "
            f"WHERE data_id IN ({placeholders}) GROUP BY data_id, field)"
        )
        for data_id, field, old_value, new_value in conn.execute(sql, chunk).fetchall():
            out[(str(data_id), str(field))] = (_norm_change_val(old_value), _norm_change_val(new_value))
    return out


def record_deviation_change_batch(changes: List[Tuple], reason: str = "审核后数据被修改") -> List[int]:
    """批量记录变动历史，自动去重（v44.30 重写）。

    去重口径：同 (data_id, field) 的上一条历史记录 old/new 与本次**完全相同**
    → 跳过（行未重新标已读、基线未更新时，每次分析都会算出同一批差异，
    不能反复留痕）；old 或 new 任一不同 → 视为新变动，照常记录。

    返回: 实际写入的候选**序号**列表（对应入参 changes 的下标）；
    全部被去重时返回 []。调用方据此区分「新变动 / 已提醒未处理」。
    """
    if not changes:
        return []
    data_ids = sorted(set(str(c[0]) for c in changes))
    history = get_deviation_history_batch(data_ids)

    conn = _get_conn()
    now = datetime.now().isoformat()
    norm = []
    written_idx = []
    for i, (data_id, field, old_value, new_value) in enumerate(changes):
        key = (str(data_id), str(field))
        pair = (_norm_change_val(old_value), _norm_change_val(new_value))
        prev = history.get(key)
        if prev is not None and prev == pair:
            continue
        # 同批内同 (data_id, field) 出现多次时，后者与前者比对（而非都跟库里的旧值比）
        history[key] = pair
        norm.append((str(data_id), str(field), _norm_store(old_value), _norm_store(new_value), now, reason))
        written_idx.append(i)
    if norm:
        conn.executemany("""
            INSERT INTO deviation_history (data_id, field, old_value, new_value, change_time, change_reason)
            VALUES (?, ?, ?, ?, ?, ?)
        """, norm)
        conn.commit()
    return written_idx


def get_deviation_history(data_id: str = None) -> List[Dict]:
    """查询偏差变动历史"""
    conn = _get_conn()
    if data_id:
        cur = conn.execute(
            "SELECT * FROM deviation_history WHERE data_id = ? ORDER BY change_time DESC",
            (data_id,)
        )
    else:
        cur = conn.execute("SELECT * FROM deviation_history ORDER BY change_time DESC LIMIT 100")

    columns = ['id', 'data_id', 'field', 'old_value', 'new_value',
               'old_qty', 'new_qty', 'old_amount', 'new_amount',
               'old_rate', 'new_rate', 'change_time', 'change_reason']
    return [dict(zip(columns, row)) for row in cur.fetchall()]
