# -*- coding: utf-8 -*-
"""v44.59：Word 报告导出（core.report_docx，零新依赖）回归。"""
import zipfile
import xml.etree.ElementTree as ET

import pandas as pd
import pytest

from core.report_docx import build_docx


def _df():
    return pd.DataFrame([
        {"工厂": "1101", "订单日期": "2026-10-05", "流程订单": "PO1",
         "物料编码": "20000001", "物料名称": "白糖",
         "偏差数量": 2.0, "偏差金额(含税)": -120.0, "备注原因": "定额偏紧",
         "data_id": "1101|2026-10-05|PO1|20000001"},
        {"工厂": "1101", "订单日期": "2026-10-06", "流程订单": "PO2",
         "物料编码": "20000002", "物料名称": "面粉",
         "偏差数量": -1.0, "偏差金额(含税)": 80.0, "备注原因": "",
         "data_id": "1101|2026-10-06|PO2|20000002"},
    ])


def test_build_docx_writes_valid_package(tmp_path):
    out = tmp_path / "报告.docx"
    saved = build_docx(_df(), save_path=str(out), internal=True)
    assert saved == str(out)
    assert out.exists() and out.stat().st_size > 0
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
        assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml",
                "word/styles.xml"} <= names
        doc = zf.read("word/document.xml").decode("utf-8")
    assert "ZPP011 生产偏差分析报告" in doc
    assert "一、摘要" in doc
    assert "二、Top 15 异常" in doc
    assert "20000001" in doc        # internal=True 含物料编码
    ET.fromstring(doc)              # XML 可被标准解析器解析


def test_build_docx_internal_false_hides_material_code(tmp_path):
    out = tmp_path / "外发.docx"
    build_docx(_df(), save_path=str(out), internal=False)
    with zipfile.ZipFile(out) as zf:
        doc = zf.read("word/document.xml").decode("utf-8")
    assert "20000001" not in doc


def test_build_docx_month_filter_and_errors(tmp_path):
    out = tmp_path / "month.docx"
    build_docx(_df(), save_path=str(out), month="2026-10")
    assert out.exists()
    with pytest.raises(ValueError):
        build_docx(_df(), save_path=str(tmp_path / "x.docx"), month="2026-01")
    with pytest.raises(ValueError):
        build_docx(pd.DataFrame(), save_path=str(tmp_path / "y.docx"))
