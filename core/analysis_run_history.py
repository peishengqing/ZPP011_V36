# -*- coding: utf-8 -*-
"""分析耗时历史：每次分析记一笔，供「分析耗时趋势」看板读取（v44.39）。

裴哥 2026-12-12：分析耗时显示一下，然后添加个（耗时）趋势分析。

纯逻辑，无 Qt。落盘在 ``~/.zpp011_audit/analysis_runs.json``（与 last_import.json
同目录）：一个 JSON 数组，旧 → 新，最多保留 MAX_RECORDS 条。

一条记录::

    id            唯一键（记录时刻的微秒级时间戳字符串），供事后补字段用
    ts / at       记录时刻（epoch 秒 / 本地时间字符串）
    mode          触发方式：手动（点「开始分析」）/ 自动（文件夹监控）
    elapsed       分析耗时（秒）：从点「开始分析」到分析结果出来
    rows          结果行数
    source        来源文件名
    version       当时运行的版本号
    cache_elapsed 完整报告缓存（Sheet6~10 + Excel）的耗时（秒）；没跑完 / 没跑到为 None

读、写一律不抛异常：耗时记录只是附属信息，任何情况下都不能影响分析本身。
"""
import json
import math
import os
import tempfile
import time

MAX_RECORDS = 500
FILE_NAME = "analysis_runs.json"


def history_path():
    return os.path.join(os.path.expanduser("~"), ".zpp011_audit", FILE_NAME)


def to_number(value):
    """转 float；None / 非数 / NaN / inf → None。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def format_seconds(seconds, digits=1):
    """秒数 → 人读的耗时：2.58 → '2.6 秒'；65.2 → '1 分 05 秒'；无效 → '—'。

    不足一分钟保留一位小数——分析通常只要两三秒，取整秒会全挤成「2 秒 / 3 秒」，
    看不出快慢。
    """
    v = to_number(seconds)
    if v is None or v < 0:
        return "—"
    if v < 60:
        text = "%.*f" % (digits, v)
        # 59.96 四舍五入成 "60.0"，再带上单位就成了「60.0 秒」——按分钟显示才对
        if to_number(text) < 60:
            return text + " 秒"
    total = int(round(v))
    return "%d 分 %02d 秒" % divmod(total, 60)


def per_10k(elapsed, rows):
    """每万行耗时（秒）：数据量不一样时，拿它比快慢才有可比性。算不了返回 None。"""
    e = to_number(elapsed)
    r = to_number(rows)
    if e is None or r is None or r <= 0 or e < 0:
        return None
    return e / r * 10000.0


def load_runs(path=None):
    """读全部记录（旧 → 新）。文件不存在 / 损坏 / 结构不对 → []。"""
    p = path or history_path()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    runs = [item for item in data if isinstance(item, dict)]
    runs.sort(key=lambda r: (to_number(r.get("ts")) or 0.0, str(r.get("id", ""))))
    return runs


def _save(runs, path=None):
    """整份覆盖写；先写临时文件再原子替换，断电 / 被杀也不会留下半个文件。"""
    p = path or history_path()
    tmp = None
    try:
        d = os.path.dirname(p)
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix="analysis_runs.", suffix=".tmp", dir=d)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(runs, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
        return True
    except (OSError, ValueError, TypeError):
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False


def record_run(elapsed, rows=0, mode="", source="", version="",
               cache_elapsed=None, now=None, path=None):
    """追加一条分析记录并落盘，返回这条记录（含 id）。

    落盘失败时照样返回记录（内存里还能显示这一次），只是不持久化。
    """
    ts = time.time() if now is None else float(now)
    rec = {
        "id": "%.6f" % ts,
        "ts": ts,
        "at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)),
        "mode": str(mode or "手动"),
        "elapsed": round(to_number(elapsed) or 0.0, 3),
        "rows": int(to_number(rows) or 0),
        "source": str(source or ""),
        "version": str(version or ""),
        "cache_elapsed": (None if to_number(cache_elapsed) is None
                          else round(to_number(cache_elapsed), 3)),
    }
    runs = load_runs(path)
    runs.append(rec)
    rec["saved"] = _save(runs[-MAX_RECORDS:], path)
    return rec


def set_cache_elapsed(run_id, seconds, path=None):
    """完整报告缓存跑完后，把这一段的耗时补到对应那条记录上。返回是否补上并落盘。"""
    val = to_number(seconds)
    if run_id is None or val is None or val < 0:
        return False
    runs = load_runs(path)
    for rec in runs:
        if rec.get("id") == run_id:
            rec["cache_elapsed"] = round(val, 3)
            return _save(runs, path)
    return False


def clear_runs(path=None):
    """清空历史（删文件）。文件本来就不存在也算成功。"""
    p = path or history_path()
    try:
        os.remove(p)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def summarize(runs, recent=10):
    """看板顶部那行摘要用的数字。

    count          有效记录条数（elapsed 是数的）
    latest / prev  最新一次 / 上一次的耗时
    delta          最新 − 上一次（负数 = 比上次快）
    recent_n       参与统计的近期条数
    avg / median / min / max   近期耗时（秒）
    pct_change     走势：近期后半段的平均相对前半段变了百分之几（负数 = 变快）；
                   不足 4 条时为 None
    """
    valid = [r for r in runs if to_number(r.get("elapsed")) is not None]
    out = {"count": len(valid), "latest": None, "prev": None, "delta": None,
           "recent_n": 0, "avg": None, "median": None, "min": None, "max": None,
           "pct_change": None}
    if not valid:
        return out
    out["latest"] = float(valid[-1]["elapsed"])
    if len(valid) >= 2:
        out["prev"] = float(valid[-2]["elapsed"])
        out["delta"] = out["latest"] - out["prev"]
    vals = [float(r["elapsed"]) for r in valid[-recent:]]
    out["recent_n"] = len(vals)
    out["avg"] = sum(vals) / len(vals)
    srt = sorted(vals)
    n = len(srt)
    out["median"] = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2.0
    out["min"], out["max"] = srt[0], srt[-1]
    if n >= 4:
        half = n // 2
        first = sum(vals[:half]) / half
        second = sum(vals[half:]) / (n - half)
        if first > 0:
            out["pct_change"] = (second - first) / first * 100.0
    return out
