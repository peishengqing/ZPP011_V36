# -*- coding: utf-8 -*-
"""v44.59：月度总览（monthly_overview）+ 归档增量回填回归。"""
import os

import pandas as pd
import pytest

from core import monthly_archive as ma
from core import monthly_archive_store as store
from core import monthly_archive_builder as builder


def _row(fac, code, month, peak, period=None, name="物料", corrected=0):
    return {"factory": fac, "material_code": code, "material_name": name,
            "biz_month": month, "peak_dev": peak,
            "period_dev": peak if period is None else period,
            "corrected": corrected, "file_count": 1, "last_file": "x.xlsx"}


def test_overview_months_sorted_unique():
    rows = [_row("A", "1", "2026-10", 1), _row("A", "1", "2026-09", 2),
            _row("A", "2", "2026-10", 3)]
    assert ma.overview_months(rows) == ["2026-09", "2026-10"]


def test_monthly_overview_trends_and_summary():
    rows = [
        _row("A", "100", "2026-09", 100), _row("A", "100", "2026-10", 150),  # 扩大
        _row("A", "200", "2026-09", 200), _row("A", "200", "2026-10", 120),  # 收敛
        _row("A", "300", "2026-10", 80),                                    # 新增
        _row("A", "400", "2026-09", 50),                                    # 消失
        _row("A", "500", "2026-09", 60), _row("A", "500", "2026-10", 60),   # 持平
    ]
    out = ma.monthly_overview(rows, "2026-10")
    assert out["prev_month"] == "2026-09"
    by = {it["material_code"]: it for it in out["items"]}
    assert by["100"]["trend"] == "扩大" and by["100"]["delta_peak"] == 50
    assert by["200"]["trend"] == "收敛"
    assert by["300"]["trend"] == "新增" and by["300"]["delta_peak"] is None
    assert by["400"]["trend"] == "消失" and by["400"]["peak_dev"] == 0
    assert by["500"]["trend"] == "持平"
    s = out["summary"]
    assert (s["count"], s["expanded"], s["converged"], s["new"], s["flat"], s["gone"]) \
        == (5, 1, 1, 1, 1, 1)
    assert out["items"][0]["material_code"] == "100"   # abs(peak) 降序


def test_monthly_overview_factory_split_and_filter():
    rows = [_row("A", "1", "2026-10", 10), _row("B", "1", "2026-10", 100)]
    out_all = ma.monthly_overview(rows, "2026-10")
    assert len(out_all["items"]) == 2
    out_a = ma.monthly_overview(rows, "2026-10", factory="A")
    assert len(out_a["items"]) == 1 and out_a["items"][0]["factory"] == "A"


def test_monthly_overview_unknown_month_empty():
    out = ma.monthly_overview([_row("A", "1", "2026-10", 10)], "2026-01")
    assert out["items"] == [] and out["summary"]["count"] == 0


# ---- 增量回填 ----
@pytest.fixture
def arch_env(tmp_path, monkeypatch):
    dbpath = str(tmp_path / "monthly_archive.db")
    monkeypatch.setattr(store, "DB_PATH", dbpath)
    monkeypatch.setattr(store, "_CONN", None, raising=False)
    monkeypatch.setattr(store, "_DDL_DONE", False, raising=False)
    return tmp_path


def _write_src(path, code="20000001", dev=12.5, date="2026-10-05"):
    df = pd.DataFrame([{
        "工厂": "1101", "订单开始日期": date, "流程订单": "PO1",
        "组件物料号": code, "组件物料描述": "测试物料", "材料偏差": dev,
    }])
    df.to_excel(path, index=False)


def test_backfill_incremental_skips_when_unchanged(arch_env):
    src = arch_env / "ZPP011_20261001-20261031.xlsx"
    _write_src(src)
    stat1 = builder.backfill(str(arch_env))
    assert stat1["unchanged"] is False and stat1["rows"] >= 1
    stat2 = builder.backfill(str(arch_env))
    assert stat2["unchanged"] is True and stat2["rows"] == 0 and stat2["parsed"] == 0
    # 文件变化（mtime/size 变）后不再跳过
    _write_src(src, code="20000002", dev=3.0)
    st = os.stat(src)
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    stat3 = builder.backfill(str(arch_env))
    assert stat3["unchanged"] is False and stat3["rows"] >= 1
    # force=True 强制全量
    stat4 = builder.backfill(str(arch_env), force=True)
    assert stat4["unchanged"] is False


def _archive_row_set():
    from core.monthly_archive_store import load_archive
    return {(r["factory"], r["material_code"], r["biz_month"],
             r["period_dev"], r["peak_dev"]) for r in load_archive()}


def test_backfill_per_file_incremental_only_reparses_new(arch_env, monkeypatch):
    """v44.60：目录新增一个文件时只 parse 新文件（旧文件不重读）。

    日志实锤（2026-12-21/22）：旧实现只要目录多一个当天导出就全量重扫
    137 个 Excel 花费 140+ 秒，全程与主界面抢 CPU。
    """
    a = arch_env / "ZPP011_20261001-20261031.xlsx"
    _write_src(a, code="20000001", dev=5.0)
    s1 = builder.backfill(str(arch_env))
    assert s1["incremental"] is False and s1["rows"] >= 1   # 首次：全量 parse 建明细

    b = arch_env / "ZPP011_20261101-20261130.xlsx"
    _write_src(b, code="20000002", dev=7.0, date="2026-11-05")

    read_calls = []
    orig_read = builder.read_file_snapshot
    def _spy(path, month=None):
        read_calls.append(os.path.basename(path))
        return orig_read(path, month=month)
    monkeypatch.setattr(builder, "read_file_snapshot", _spy)

    s2 = builder.backfill(str(arch_env))

    assert s2["incremental"] is True and s2["parsed"] == 1
    assert read_calls == ["ZPP011_20261101-20261130.xlsx"]  # 旧文件没被重读
    months = {r["biz_month"] for r in store.load_archive()}
    assert "2026-10" in months and "2026-11" in months
    # 增量结果与 force 全量重建完全一致（口径回归）
    before = _archive_row_set()
    builder.backfill(str(arch_env), force=True)
    assert _archive_row_set() == before


def test_backfill_incremental_drops_removed_file(arch_env):
    """源文件被删/移走 → 它的明细与归档行一并清掉，不再残留。"""
    a = arch_env / "ZPP011_20261001-20261031.xlsx"
    _write_src(a, code="20000001", dev=5.0)
    b = arch_env / "ZPP011_20261101-20261130.xlsx"
    _write_src(b, code="20000002", dev=7.0, date="2026-11-05")
    builder.backfill(str(arch_env))
    months = {r["biz_month"] for r in store.load_archive()}
    assert "2026-11" in months

    os.remove(b)
    s = builder.backfill(str(arch_env))

    assert s["incremental"] is True and s["parsed"] == 0    # 没文件要读，只清行
    months = {r["biz_month"] for r in store.load_archive()}
    assert "2026-11" not in months                          # 删掉文件的月份不残留
    assert not any("20261101" in f for f in store.load_file_states())


def test_backfill_changed_file_incremental_matches_full(arch_env):
    """单个旧文件内容变化 → 只重读它，结果与全量重建一致。"""
    a = arch_env / "ZPP011_20261001-20261031.xlsx"
    _write_src(a, code="20000001", dev=5.0)
    builder.backfill(str(arch_env))
    _write_src(a, code="20000001", dev=-9.0)                # 同文件内容变
    st = os.stat(a)
    os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))

    import core.monthly_archive_builder as bm
    read_calls = []
    orig_read = bm.read_file_snapshot
    bm.read_file_snapshot = lambda p, month=None: (
        read_calls.append(os.path.basename(p)) or orig_read(p, month=month))
    try:
        s = bm.backfill(str(arch_env))
    finally:
        bm.read_file_snapshot = orig_read

    assert s["incremental"] is True and s["parsed"] == 1
    assert read_calls == ["ZPP011_20261001-20261031.xlsx"]
    before = _archive_row_set()
    builder.backfill(str(arch_env), force=True)
    assert _archive_row_set() == before


def test_backfill_failed_file_not_memorized(arch_env, monkeypatch):
    """解析失败的文件不更新指纹（不写明细），下一轮自动重试，不算「已处理」。"""
    a = arch_env / "ZPP011_20261001-20261031.xlsx"
    _write_src(a)
    builder.backfill(str(arch_env))
    _write_src(a, code="20000003", dev=2.0)                 # 指纹变化
    st = os.stat(a)
    os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    new_sig = builder._file_sig(str(a))

    def _boom(path, month=None):
        raise RuntimeError("模拟坏文件")
    monkeypatch.setattr(builder, "read_file_snapshot", _boom)
    s = builder.backfill(str(arch_env))
    assert s["skipped_files"] >= 1

    # 指纹没被更新成新值 → 下次还会重试这个文件
    assert store.load_file_states().get(str(a)) != new_sig
