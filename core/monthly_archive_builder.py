# -*- coding: utf-8 -*-
"""跨月偏差归档回填服务：扫源文件目录 → 聚合 → 落归档表。

裴哥 2026-11-14 · 跨月趋势对比功能地基

职责（纯逻辑 + 存取，无 PyQt，可 offscreen 调用/单测）：
  1. 扫 get_data_dir()（含「前期」子目录）下所有 ZPP011_*.xlsx；
  2. 按文件名起始日归「文件月」，跳过 Excel 锁文件（~$开头）与非标准命名；
  3. 每个文件读一次快照（read_file_snapshot），行内业务月优先于文件月；
  4. aggregate_file_snapshots 聚合成 工厂×物料×业务月 行；
  5. save_archive 落库（upsert 幂等）。

性能：实测 20 文件 / 2.4 万行 ≈ 16s（openpyxl read_only 顺读）。
全量 200+ 文件首次回填约 1~2 分钟，落库后看板查询走 SQLite 索引，秒开。
故回填放后台线程跑（GUI 层负责），不阻塞主线程。

增量（v44.60）：每个文件 parse 出的组合行存 archive_file_rows，此后只有
新增/改动/消失的文件需要重读 Excel，聚合改从明细库重建（毫秒级）。
老库（v44.59 只有整表指纹）首次升级会全量重扫一次写入明细，之后按文件走增量。
"""
import glob
import os
import time
from typing import Callable, Dict, List, Optional, Tuple

from core.monthly_archive import (
    _to_float,
    aggregate_file_snapshots,
    biz_month_of_file,
    read_file_snapshot,
)
from core.monthly_archive_store import (
    archive_stats,
    clear_archive,
    count_file_rows,
    drop_file_rows,
    load_file_rows,
    load_file_states,
    replace_file_rows,
    save_archive,
    save_file_states,
)

# 数据目录里要递归扫的子目录名（裴哥把 6~10 月旧文件都收在「前期」里）
_SUBDIRS = ["前期"]


def _candidate_files(data_dir: str) -> List[str]:
    """列出数据目录（含「前期」子目录）下所有有效 ZPP011 源文件。

    跳过：Excel 锁文件（~$ 开头）、目录、非 ZPP011_ 命名（如 EXPORT_*/偏差分析_*）。
    返回绝对路径列表（不排序，聚合不依赖顺序）。
    """
    files: List[str] = []
    roots = [data_dir] + [os.path.join(data_dir, s) for s in _SUBDIRS]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for path in glob.glob(os.path.join(root, "ZPP011_*.xlsx")):
            base = os.path.basename(path)
            if base.startswith("~$"):
                continue
            if not os.path.isfile(path):
                continue
            files.append(path)
    return files


def _file_sig(path: str):
    """源文件指纹 = (mtime_ns, size)；读不到返回 None。"""
    try:
        st = os.stat(path)
        return (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def backfill(
    data_dir: str,
    progress: Optional[Callable[[int, int, str], None]] = None,
    force: bool = False,
) -> Dict:
    """回填归档表。返回统计 {scanned, parsed, skipped_files, rows, seconds, unchanged, incremental}。

    v44.59 增量：候选文件集合 + 每个文件的 (mtime_ns, size) 与上次回填记录完全一致、
    且归档表已有数据时，直接跳过（unchanged=True，毫秒级返回）。
    v44.60 真·单文件增量：旧版只要目录里多/变一个文件就全量重扫 137 个 Excel
    （每天早上首次启动实锤 140 秒，全程与主界面抢 CPU）。现在只 parse
    新增/变化的文件并把组合行存入 archive_file_rows，聚合改从库里重建；
    明细为空（老库 / 首次）或 force=True 时才全量 parse。progress 同前。
    单文件解析失败只跳过该文件（计入 skipped_files），不中断整体回填，
    且不更新它的指纹，下轮自动重试。
    """
    t0 = time.time()
    files = _candidate_files(data_dir)
    total = len(files)
    sigs = {}
    for path in files:
        sig = _file_sig(path)
        if sig is not None:
            sigs[path] = sig

    prev = {} if force else load_file_states()
    # 新增 / 改动过的文件；以及上次回填过、这次已不在候选列表（被删/移走）的文件
    dirty = [p for p in files if sigs.get(p) != prev.get(p)]
    gone = [p for p in prev if p not in sigs]

    # 全量不变 → 毫秒级返回（同 v44.59 口径）
    if not force and not dirty and not gone and sigs:
        try:
            if archive_stats().get("rows", 0) > 0:
                return {
                    "scanned": total, "parsed": 0, "skipped_files": 0,
                    "rows": 0, "seconds": round(time.time() - t0, 1),
                    "unchanged": True, "incremental": False,
                }
        except Exception:  # noqa: BLE001 — 增量判断失败 → 回落重算，不影响回填
            pass

    # 没有文件级明细（v44.59 老库 / 首次回填）或 force → 只能全量 parse 重建
    if force or count_file_rows() == 0:
        targets, incremental = files, False
    else:
        targets, incremental = dirty, True
    snapshots: List[Dict] = []
    skipped_files = 0
    failed: List[str] = []  # parse 失败的文件，指纹不更新，下轮重试
    for i, path in enumerate(targets, 1):
        if progress:
            progress(i, len(targets), os.path.basename(path))
        month = biz_month_of_file(path)  # 文件月（行内日期缺失时兜底）
        try:
            snap = read_file_snapshot(path, month=month)
        except Exception:  # noqa: BLE001  坏文件跳过，不拖垮整轮回填
            skipped_files += 1
            failed.append(path)
            continue
        snapshots.append(snap)
        # 组合行落明细表（同一文件重导出 → 指纹变 → 先删后插，幂等）
        try:
            replace_file_rows(path, _combo_rows_of(snap))
        except Exception:  # noqa: BLE001 — 明细写失败只是下次回填不省时
            skipped_files += 1
            failed.append(path)
    if gone:
        drop_file_rows(gone)

    # 聚合改从明细库重建（替代重读全部 Excel）；parse 失败的文件沿用其旧明细
    rows_by_file = load_file_rows()
    snaps = [{"file": f, "month": biz_month_of_file(f), "rows": rs}
             for f, rs in rows_by_file.items()]
    agg = aggregate_file_snapshots(snaps)
    rows = list(agg.values())
    clear_archive()  # 归档表是明细的纯派生物：先清再写，删掉的源文件不留残行
    written = save_archive(rows)
    # 指纹：成功处理掉的更新，失败的保留旧记录（新文件则干脆不记），下轮重试
    new_states = {p: sigs[p] for p in files if p not in failed and sigs.get(p) is not None}
    for p in failed:
        if p in prev:
            new_states[p] = prev[p]
    try:
        save_file_states(new_states)
    except Exception:  # noqa: BLE001 — 指纹写失败只是下次回填不省时
        pass
    return {
        "scanned": total,
        "parsed": len(snapshots),
        "skipped_files": skipped_files,
        "rows": written,
        "seconds": round(time.time() - t0, 1),
        "unchanged": False,
        "incremental": incremental,
    }


def _combo_rows_of(snap: Dict) -> List[Dict]:
    """把一个文件快照压成按 (工厂, 物料, 业务月) 的偏差合计行（存明细表用）。

    aggregate_file_snapshots 内部对每个文件算的本来就是「该文件内该组合的
    偏差合计」（per_file 累加），这里提前算好存库，聚合时直接从库里还原，
    行为与全量 parse 完全一致。
    """
    acc: Dict[Tuple[str, str, str], Dict] = {}
    fallback_month = snap.get("month")
    for row in snap.get("rows", []):
        factory = str(row.get("factory") or "").strip()
        mat = str(row.get("material_code") or "").strip()
        month = str(row.get("biz_month") or fallback_month or "").strip()
        if not mat or not month:
            continue
        key = (factory, mat, month)
        slot = acc.get(key)
        if slot is None:
            acc[key] = slot = {
                "factory": factory, "material_code": mat, "biz_month": month,
                "material_name": row.get("material_name") or "",
                "deviation": 0.0,
            }
        if row.get("material_name") and not slot["material_name"]:
            slot["material_name"] = row["material_name"]
        slot["deviation"] += _to_float(row.get("deviation"))
    return list(acc.values())