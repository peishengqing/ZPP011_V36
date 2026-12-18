# -*- coding: utf-8 -*-
"""F1 审核结果可解释报告：证据底座（纯逻辑，无 PyQt，可 offscreen 单测）。

两张新表，挂在 audit.db（与 read_status / quarantine_records / closing_status 同库），
不改动任何既有表：

  audit_report(audit_id PK, data_id, verdict, confidence, needs_human,
               suggestion, report_version, rule_version, model_version, created_at)
  audit_evidence(id PK, audit_id, data_id, evidence_type, evidence_json,
                 rule_version, model_version, created_at)

设计原则（裴哥 F1 铁律）：
  - 只记录、不自动改数据；每个结论带 rule_version / model_version + 置信度。
  - 低置信度显式标 needs_human（建议人工复核）。
  - 证据用 JSON1 存，加 data_id / audit_id / created_at 索引；批量写走事务。
  - evidence_json 限制 TopN 与字段长度，避免膨胀。

注意：当前「AI 审核」按钮实际只跑本地规则（ai_client 未调用），所以 model_version
默认 'local-rule'；待重启用真 Agnes 时由调用方传入真实模型版本即可。
"""
import sqlite3
import json
import uuid
import datetime
from typing import Dict, List, Optional

from core.read_status import DB_PATH


def _app_version() -> str:
    try:
        from utils.version_history import VERSION_HISTORY
        return VERSION_HISTORY[0].get("version", "unknown")
    except Exception:
        return "unknown"


DEFAULT_MODEL_VERSION = "local-rule"   # 当前审核走本地规则引擎；重启用 AI 后改为真实模型版本


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
def ensure_audit_tables() -> None:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_report ("
        " audit_id TEXT PRIMARY KEY,"
        " data_id TEXT NOT NULL,"
        " verdict TEXT NOT NULL,"
        " confidence TEXT NOT NULL DEFAULT '中',"   # 高 | 中 | 低
        " needs_human INTEGER NOT NULL DEFAULT 0,"
        " suggestion TEXT DEFAULT '',"
        " report_version INTEGER NOT NULL DEFAULT 1,"
        " rule_version TEXT DEFAULT '',"
        " model_version TEXT DEFAULT '',"
        " created_at TEXT NOT NULL"
        ")")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_evidence ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " audit_id TEXT NOT NULL,"
        " data_id TEXT NOT NULL,"
        " evidence_type TEXT NOT NULL,"
        " evidence_json TEXT NOT NULL,"
        " rule_version TEXT DEFAULT '',"
        " model_version TEXT DEFAULT '',"
        " created_at TEXT NOT NULL"
        ")")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_report_data ON audit_report(data_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_report_time ON audit_report(created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_evid_audit ON audit_evidence(audit_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_evid_data ON audit_evidence(data_id)")
    # F2 归因建议：每条审核可有多条候选建议（规则/历史检索/替代料长链）
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_suggestion ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " audit_id TEXT NOT NULL,"
        " data_id TEXT NOT NULL,"
        " branch TEXT DEFAULT '',"
        " root_cause TEXT DEFAULT '',"
        " action TEXT DEFAULT '',"
        " precedent_json TEXT DEFAULT '[]',"
        " candidates_json TEXT DEFAULT '[]',"
        " rule_version TEXT DEFAULT '',"
        " model_version TEXT DEFAULT '',"
        " created_at TEXT NOT NULL"
        ")")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sugg_audit ON audit_suggestion(audit_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sugg_data ON audit_suggestion(data_id)")
    # F3 反馈闭环：人工对审核 / 归因建议的采纳 / 驳回（只追加，不改原审核表）
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_feedback ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " audit_id TEXT DEFAULT '',"
        " data_id TEXT NOT NULL,"
        " decision TEXT NOT NULL,"
        " reason TEXT DEFAULT '',"
        " user TEXT DEFAULT '',"
        " created_at TEXT NOT NULL"
        ")")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_fb_data ON audit_feedback(data_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_fb_audit ON audit_feedback(audit_id)")
    conn.commit()
    conn.close()


def _connect() -> sqlite3.Connection:
    ensure_audit_tables()
    return sqlite3.connect(DB_PATH, check_same_thread=False)


# ---------------------------------------------------------------------------
# 证据类型常量
# ---------------------------------------------------------------------------
EV_RULE_HIT = "rule_hit"                 # 命中本地规则/分支
EV_DEV_RATE = "dev_rate"                 # 偏差率（本期值）
EV_REMARK = "remark_coverage"           # 备注覆盖情况
EV_UNFINISHED = "unfinished_status"     # 未完结状态（分批入库场景）
EV_ALT_CHAIN = "alt_chain"              # 替代料长链
EV_HISTORY = "history_similar"          # 历史相似案例 TopN


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------
def write_audit(data_id: str, verdict: str, confidence: str,
                needs_human: bool, suggestion: str, evidence_list: List[Dict],
                rule_version: Optional[str] = None,
                model_version: Optional[str] = None,
                created_at: Optional[str] = None) -> str:
    """写入一次审核的完整证据。返回新生成的 audit_id。

    evidence_list: [{"evidence_type": str, "content": <json-serializable>,
                     "rule_version": str, "model_version": str}, ...]
    同一次审核的 rule_version / model_version 以首条证据或参数优先。
    """
    ensure_audit_tables()
    audit_id = uuid.uuid4().hex
    now = created_at or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rv = rule_version or _app_version()
    mv = model_version or DEFAULT_MODEL_VERSION

    # report_version：同一 data_id 自增
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        cur = conn.execute(
            "SELECT COALESCE(MAX(report_version), 0) FROM audit_report WHERE data_id=?",
            (str(data_id),))
        max_v = cur.fetchone()[0]
        report_version = max_v + 1

        conn.execute(
            "INSERT INTO audit_report "
            "(audit_id, data_id, verdict, confidence, needs_human, suggestion, "
            " report_version, rule_version, model_version, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (audit_id, str(data_id), verdict, confidence,
             1 if needs_human else 0, suggestion or "",
             report_version, rv, mv, now))

        for ev in evidence_list:
            ej = json.dumps(ev.get("content", {}), ensure_ascii=False)
            ev_rv = ev.get("rule_version") or rv
            ev_mv = ev.get("model_version") or mv
            conn.execute(
                "INSERT INTO audit_evidence "
                "(audit_id, data_id, evidence_type, evidence_json, rule_version, model_version, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (audit_id, str(data_id), ev.get("evidence_type", ""), ej,
                 ev_rv, ev_mv, now))
        conn.commit()
    finally:
        conn.close()
    return audit_id


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------
def get_latest_report(data_id: str) -> Optional[Dict]:
    conn = _connect()
    row = conn.execute(
        "SELECT audit_id, data_id, verdict, confidence, needs_human, suggestion, "
        "report_version, rule_version, model_version, created_at "
        "FROM audit_report WHERE data_id=? ORDER BY report_version DESC LIMIT 1",
        (str(data_id),)).fetchone()
    conn.close()
    if row is None:
        return None
    return _row_to_report(row)


def get_report(audit_id: str) -> Optional[Dict]:
    conn = _connect()
    row = conn.execute(
        "SELECT audit_id, data_id, verdict, confidence, needs_human, suggestion, "
        "report_version, rule_version, model_version, created_at "
        "FROM audit_report WHERE audit_id=?", (audit_id,)).fetchone()
    conn.close()
    if row is None:
        return None
    return _row_to_report(row)


def get_evidence(audit_id: str) -> List[Dict]:
    conn = _connect()
    rows = conn.execute(
        "SELECT evidence_type, evidence_json, rule_version, model_version, created_at "
        "FROM audit_evidence WHERE audit_id=? ORDER BY id",
        (audit_id,)).fetchall()
    conn.close()
    out = []
    for r in rows:
        try:
            content = json.loads(r[1])
        except Exception:
            content = {}
        out.append({
            "evidence_type": r[0],
            "content": content,
            "rule_version": r[2],
            "model_version": r[3],
            "created_at": r[4],
        })
    return out


# ---------------------------------------------------------------------------
# F2 归因建议读写
# ---------------------------------------------------------------------------
def write_suggestion(audit_id: str, data_id: str, branch: str, root_cause: str,
                     action: str, precedent: List, candidates: List,
                     rule_version: Optional[str] = None,
                     model_version: Optional[str] = None) -> None:
    """写入一次审核的归因建议（root_cause / action / 历史参考 / 多候选）。"""
    ensure_audit_tables()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rv = rule_version or _app_version()
    mv = model_version or DEFAULT_MODEL_VERSION
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        conn.execute(
            "INSERT INTO audit_suggestion "
            "(audit_id, data_id, branch, root_cause, action, precedent_json, "
            " candidates_json, rule_version, model_version, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (audit_id, str(data_id), branch or "", root_cause or "", action or "",
             json.dumps(precedent or [], ensure_ascii=False),
             json.dumps(candidates or [], ensure_ascii=False),
             rv, mv, now))
        conn.commit()
    finally:
        conn.close()


def get_suggestions(data_id: str) -> List[Dict]:
    """某 data_id 的归因建议（按写入顺序，最新在后）。"""
    conn = _connect()
    rows = conn.execute(
        "SELECT branch, root_cause, action, precedent_json, candidates_json, created_at "
        "FROM audit_suggestion WHERE data_id=? ORDER BY id DESC",
        (str(data_id),)).fetchall()
    conn.close()
    out = []
    for r in rows:
        try:
            precedent = json.loads(r[3])
        except Exception:
            precedent = []
        try:
            candidates = json.loads(r[4])
        except Exception:
            candidates = []
        out.append({
            "branch": r[0], "root_cause": r[1], "action": r[2],
            "precedent": precedent, "candidates": candidates, "created_at": r[5],
        })
    return out


def get_pending_suggestions(limit: int = 500) -> List[Dict]:
    """归因建议清单用：返回最近 N 条报告中 needs_human 或重点 verdict 的待办建议。"""
    reports = get_all_reports(limit)
    focus = {"不确定(数据未完结)", "需改进", "需补备注", "需关注"}
    out = []
    for r in reports:
        if not (r["needs_human"] or r["verdict"] in focus):
            continue
        sugg = get_suggestions(r["data_id"])
        latest = sugg[0] if sugg else None
        out.append({
            "data_id": r["data_id"], "verdict": r["verdict"],
            "confidence": r["confidence"], "needs_human": r["needs_human"],
            "branch": latest["branch"] if latest else "",
            "root_cause": latest["root_cause"] if latest else "",
            "action": latest["action"] if latest else (r.get("suggestion") or ""),
            "precedent": latest["precedent"] if latest else [],
        })
    return out


# ---------------------------------------------------------------------------
# F3 反馈闭环：人工采纳 / 驳回
# ---------------------------------------------------------------------------
DECISION_ACCEPT = "accept"
DECISION_REJECT = "reject"

_DECISION_LABEL = {DECISION_ACCEPT: "采纳", DECISION_REJECT: "驳回"}


def write_feedback(data_id: str, decision: str, reason: str = "",
                   user: str = "", audit_id: str = "",
                   created_at: Optional[str] = None) -> int:
    """记录一次人工反馈（采纳 / 驳回审核或归因建议）。返回 feedback 行 id。

    decision 只接受 DECISION_ACCEPT / DECISION_REJECT；只追加反馈行，
    不改 audit_report / audit_suggestion 原表（F1/F2 铁律：只记录、不自动改数据）。
    """
    if decision not in _DECISION_LABEL:
        raise ValueError("decision 必须是 %r 或 %r" % (DECISION_ACCEPT, DECISION_REJECT))
    ensure_audit_tables()
    now = created_at or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        cur = conn.execute(
            "INSERT INTO audit_feedback (audit_id, data_id, decision, reason, user, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (str(audit_id or ""), str(data_id), decision, reason or "",
             user or "", now))
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _row_to_feedback(r) -> Dict:
    return {
        "id": r[0], "audit_id": r[1], "data_id": r[2], "decision": r[3],
        "reason": r[4], "user": r[5], "created_at": r[6],
    }


def get_feedback(data_id: str) -> List[Dict]:
    """某 data_id 的人工反馈（按写入顺序，旧→新）。"""
    conn = _connect()
    rows = conn.execute(
        "SELECT id, audit_id, data_id, decision, reason, user, created_at "
        "FROM audit_feedback WHERE data_id=? ORDER BY id ASC",
        (str(data_id),)).fetchall()
    conn.close()
    return [_row_to_feedback(r) for r in rows]


def get_latest_feedback(data_id: str) -> Optional[Dict]:
    """某 data_id 的最新一条人工反馈；没有返回 None。"""
    rows = get_feedback(data_id)
    return rows[-1] if rows else None


def feedback_stats() -> Dict:
    """F3 期间汇总用：人工采纳率 + 驳回原因分布。

    返回 {total, accept, reject, accept_rate(百分数, 无反馈为 None), reason_dist}。
    """
    ensure_audit_tables()
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        rows = conn.execute("SELECT decision, reason FROM audit_feedback").fetchall()
    finally:
        conn.close()
    total = len(rows)
    accept = sum(1 for d, _ in rows if d == DECISION_ACCEPT)
    reject = sum(1 for d, _ in rows if d == DECISION_REJECT)
    reason_dist: Dict[str, int] = {}
    for d, reason in rows:
        if d != DECISION_REJECT:
            continue
        key = str(reason or "").strip() or "（未填原因）"
        reason_dist[key] = reason_dist.get(key, 0) + 1
    accept_rate = round(accept * 100.0 / total, 1) if total else None
    return {
        "total": total, "accept": accept, "reject": reject,
        "accept_rate": accept_rate,
        "reason_dist": dict(sorted(reason_dist.items(), key=lambda kv: -kv[1])),
    }


def _row_to_report(r) -> Dict:
    return {
        "audit_id": r[0], "data_id": r[1], "verdict": r[2], "confidence": r[3],
        "needs_human": bool(r[4]), "suggestion": r[5], "report_version": r[6],
        "rule_version": r[7], "model_version": r[8], "created_at": r[9],
    }


def get_all_reports(limit: int = 500) -> List[Dict]:
    """期间汇总用：返回最近 N 条报告（含 data_id）。"""
    conn = _connect()
    rows = conn.execute(
        "SELECT audit_id, data_id, verdict, confidence, needs_human, suggestion, "
        "report_version, rule_version, model_version, created_at "
        "FROM audit_report ORDER BY created_at DESC LIMIT ?",
        (limit,)).fetchall()
    conn.close()
    return [_row_to_report(r) for r in rows]


def summary_stats(reports: Optional[List[Dict]] = None) -> Dict:
    """聚合期间汇总所需的分布。reports 不传则内部拉取最近 500 条。

    返回：verdict_dist / confidence_dist / needs_human_count / rule_version_dist /
         model_version_dist / top_reason_types（needs_human 下 evidence_type 频率）。
    """
    if reports is None:
        reports = get_all_reports(500)

    verdict_dist: Dict[str, int] = {}
    confidence_dist: Dict[str, int] = {}
    rule_version_dist: Dict[str, int] = {}
    model_version_dist: Dict[str, int] = {}
    needs_human_count = 0
    reason_types: Dict[str, int] = {}

    for r in reports:
        verdict_dist[r["verdict"]] = verdict_dist.get(r["verdict"], 0) + 1
        confidence_dist[r["confidence"]] = confidence_dist.get(r["confidence"], 0) + 1
        rule_version_dist[r["rule_version"]] = rule_version_dist.get(r["rule_version"], 0) + 1
        model_version_dist[r["model_version"]] = model_version_dist.get(r["model_version"], 0) + 1
        if r["needs_human"]:
            needs_human_count += 1
            # 该 data_id 最新报告的关联证据类型（Top 误判原因代理）
            rep = get_report(r["audit_id"])
            if rep:
                for ev in get_evidence(r["audit_id"]):
                    reason_types[ev["evidence_type"]] = reason_types.get(ev["evidence_type"], 0) + 1

    top_reason_types = sorted(reason_types.items(), key=lambda kv: kv[1], reverse=True)
    return {
        "total": len(reports),
        "verdict_dist": verdict_dist,
        "confidence_dist": confidence_dist,
        "needs_human_count": needs_human_count,
        "rule_version_dist": rule_version_dist,
        "model_version_dist": model_version_dist,
        "top_reason_types": top_reason_types,
    }


# ---------------------------------------------------------------------------
# 批量取最新建议（用于主表 3 列物化：归因 / 建议动作 / 候选建议）
# ---------------------------------------------------------------------------
_SUGGESTION_CHUNK = 500  # SQLite IN 子句一次最多 500 个参数（保守，防 999 上限）


def load_suggestions_batch(data_ids: List[str]) -> Dict[str, Dict[str, str]]:
    """一次性取所有 data_id 的最新归因建议，返回 {data_id: {'归因','建议动作','候选建议'}}。

    性能：分 chunk 查询（每 500 个一批），避免 SQLite 参数数上限。
    """
    if not data_ids:
        return {}
    out: Dict[str, Dict[str, str]] = {}
    conn = _connect()
    try:
        for start in range(0, len(data_ids), _SUGGESTION_CHUNK):
            chunk = data_ids[start:start + _SUGGESTION_CHUNK]
            placeholders = ",".join("?" * len(chunk))
            sql = (
                "SELECT s.data_id, s.root_cause, s.action, s.candidates_json "
                "FROM audit_suggestion s "
                "INNER JOIN ("
                "  SELECT data_id, MAX(id) AS max_id "
                "  FROM audit_suggestion WHERE data_id IN (" + placeholders + ") "
                "  GROUP BY data_id"
                ") t ON s.data_id = t.data_id AND s.id = t.max_id"
            )
            rows = conn.execute(sql, chunk).fetchall()
            for data_id, root_cause, action, candidates_json in rows:
                try:
                    candidates = json.loads(candidates_json) if candidates_json else []
                except Exception:
                    candidates = []
                cand_texts = [c.get("text", "") for c in (candidates or []) if c.get("text")]
                out[str(data_id)] = {
                    "归因": root_cause or "",
                    "建议动作": action or "",
                    "候选建议": " / ".join(cand_texts),
                }
    finally:
        conn.close()
    return out
