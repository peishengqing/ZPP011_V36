# -*- coding: utf-8 -*-
"""Word 报告导出（.docx）—— 标准库 zipfile + WordprocessingML，零新依赖（v44.59）。

内容与 D3 一键 PDF 同源：摘要（report_pdf._summary_lines：未完结订单、变更记录、
评分卡）+ Top 异常（按偏差金额绝对值取前 15，internal 控制是否显示物料编码）。
只读：不改任何表/状态，生成后由调用方自选保存路径。
"""
import datetime
import os
import zipfile
from xml.sax.saxutils import escape

import pandas as pd

from core.report_pdf import _summary_lines, _top_anomalies
from core.change_summary import compute_change_summary

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '</Types>')
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    '</Relationships>')
_DOC_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    '</Relationships>')
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:ascii="Microsoft YaHei" w:hAnsi="Microsoft YaHei" w:eastAsia="Microsoft YaHei"/>'
    '<w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
    '<w:name w:val="Normal"/></w:style>'
    '</w:styles>')

_BORDER = ('<w:tblBorders>' + ''.join(
    '<w:%s w:val="single" w:sz="4" w:space="0" w:color="808080"/>' % side
    for side in ("top", "left", "bottom", "right", "insideH", "insideV")
) + '</w:tblBorders>')


def _t(text):
    return escape(str(text if text is not None else ""))


def _para(text="", bold=False, size=22):
    """一个 WordprocessingML 段落。size 为半磅（22=11pt，36=18pt）。"""
    rpr = '<w:rPr>%s<w:sz w:val="%d"/></w:rPr>' % ("<w:b/>" if bold else "", int(size))
    return ('<w:p><w:r>%s<w:t xml:space="preserve">%s</w:t></w:r></w:p>'
            % (rpr, _t(text)))


def _cell(text, bold=False):
    rpr = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return ('<w:tc><w:p><w:r>%s<w:t xml:space="preserve">%s</w:t></w:r></w:p></w:tc>'
            % (rpr, _t(text)))


def _table(headers, cells):
    parts = ['<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/>%s</w:tblPr>' % _BORDER]
    parts.append('<w:tr>' + ''.join(_cell(h, True) for h in headers) + '</w:tr>')
    for row in cells:
        parts.append('<w:tr>' + ''.join(_cell(c) for c in row) + '</w:tr>')
    parts.append('</w:tbl>')
    return ''.join(parts)


def build_docx(main_df, save_path=None, internal=True, month=None,
               caliber="期间累计"):
    """生成 Word 报告（.docx），返回保存路径。

    main_df 为当前主表（或已筛选子集）；month（'YYYY-MM'）给了就按订单日期过滤。
    internal=False 时 Top 表隐藏物料编码（外发版口径，同 PDF）。
    """
    if main_df is None or len(main_df) == 0:
        raise ValueError("主表无数据，无法生成 Word 报告")
    df = main_df
    if month and "订单日期" in df.columns:
        m = pd.to_datetime(df["订单日期"], errors="coerce").dt.strftime("%Y-%m")
        df = df[m == month]
        if df is None or len(df) == 0:
            raise ValueError(f"{month} 没有数据")

    now = datetime.datetime.now()
    gen = now.strftime("%Y-%m-%d %H:%M")
    body = [_para("ZPP011 生产偏差分析报告", bold=True, size=36)]
    meta = f"口径：{caliber}　|　生成时间：{gen}"
    if month:
        meta += f"　|　报告月份：{month}"
    body.append(_para(meta, size=20))
    body.append(_para("只读快照；本系统未推送、未外发。", size=18))
    body.append(_para(""))
    body.append(_para("一、摘要", bold=True, size=28))
    try:
        summary = compute_change_summary(df)
        lines = _summary_lines(summary)
    except Exception as e:  # noqa: BLE001 — 摘要失败仍出报告
        lines = [f"（摘要计算失败：{e}）"]
    for ln in lines:
        body.append(_para(ln, size=22))
    body.append(_para(""))
    body.append(_para("二、Top 15 异常（按偏差金额绝对值）", bold=True, size=28))
    top = _top_anomalies(df, 15, internal=internal)
    if top:
        body.append(_table(top["headers"], top["cells"]))
    else:
        body.append(_para("（无可排序的偏差金额列，未生成 Top 表）", size=22))
    body.append(_para(""))
    body.append(_para("说明：本 Word 报告与 D3 一键 PDF 口径同源（变更摘要 + Top15 异常）。",
                      size=18))

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="%s"><w:body>%s'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
        '</w:sectPr></w:body></w:document>'
        % (_W_NS, "".join(body))
    )

    if not save_path:
        reports_dir = os.path.join(
            os.environ.get("APPDATA") or os.path.expanduser("~"), "ZPP011", "reports")
        save_path = os.path.join(
            reports_dir, "ZPP011_偏差分析报告_%s.docx" % now.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
    with zipfile.ZipFile(save_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES)
        zf.writestr("_rels/.rels", _RELS)
        zf.writestr("word/document.xml", document)
        zf.writestr("word/styles.xml", _STYLES)
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS)
    return save_path
