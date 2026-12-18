# -*- coding: utf-8 -*-
"""
ZPP011 微信草稿格式配置
"""
import os
import json
import copy
from PySide6.QtWidgets import QMessageBox

CONFIG_FILE = os.path.join(os.path.expanduser("~"), "Documents", "ZPP011分析报告", "wechat_draft_config.json")

# 默认配置
DEFAULT_FIELDS = [
    {"key": "date", "label": "日期", "aliases": ["创建日期", "date", "order_date"], "show_empty": True, "format_func": lambda v, df, row: v},
    {"key": "order", "label": "流程订单", "aliases": ["流程订单", "order", "SAP订单", "订单号"], "show_empty": True, "format_func": lambda v, df, row: v},
    {"key": "code", "label": "物料编码", "aliases": ["物料编码", "物料号", "code", "组件物料号"], "show_empty": True, "format_func": lambda v, df, row: v},
    {"key": "name", "label": "物料名称", "aliases": ["物料名称", "物料描述", "name", "组件物料描述"], "show_empty": True, "format_func": lambda v, df, row: str(v)},
    {"key": "quota", "label": "定额", "aliases": ["定额", "标准用量", "quota"], "show_empty": True, "format_func": lambda v, df, row: v},
    {"key": "actual", "label": "实际", "aliases": ["实际", "实际用量", "actual"], "show_empty": True, "format_func": lambda v, df, row: v},
    {"key": "dev_qty", "label": "偏差数量", "aliases": ["偏差数量", "dev_qty", "quantity"], "show_empty": True, "format_func": lambda v, df, row: v},
    {"key": "dev_rate", "label": "偏差率", "aliases": ["偏差率(%)", "偏差率", "deviation_rate", "rate"], "show_empty": True, "format_func": lambda v, df, row: f"{v}%" if v else ""},
    {"key": "dev_amt", "label": "偏差金额", "aliases": ["偏差金额(含税)", "偏差金额", "deviation_amount", "amount"], "show_empty": True, "format_func": lambda v, df, row: f"¥{v}" if v else ""},
    {"key": "remark", "label": "备注", "aliases": ["备注", "备注原因", "remark"], "show_empty": True, "format_func": lambda v, df, row: v},
]

DEFAULT_CONFIG = {
    "version": "1.0",
    "date": "2026-10-21",
    "fields": DEFAULT_FIELDS,
    "append_date": False,  # 是否在末尾再附加日期
    "header": "偏差沟通",
}

def _json_safe_config(config):
    """去掉不可 JSON 序列化的字段（DEFAULT_FIELDS 里的 format_func 是可调用对象）。

    v44.58：此前 json.dump(DEFAULT_CONFIG) 因 format_func 直接 TypeError，
    「保存配置」必失败（对话框一直没入口所以没暴露）。
    """
    out = dict(config or {})
    fields = []
    for f in (config or {}).get("fields", []):
        if not isinstance(f, dict):
            continue
        fields.append({k: v for k, v in f.items() if not callable(v)})
    out["fields"] = fields
    return out


def field_signature(config):
    """字段配置签名（key/顺序/label/别名/show_empty）—— 判断用户是否改过默认字段。"""
    sig = []
    for f in (config or {}).get("fields", []):
        if not isinstance(f, dict):
            continue
        sig.append((str(f.get("key", "")), str(f.get("label", "")),
                    tuple(str(a) for a in (f.get("aliases") or [])),
                    bool(f.get("show_empty", True))))
    return sig


def is_default_fields(config):
    """字段配置是否与默认一致（一致时草稿沿用原排版，行为零变化）。"""
    return field_signature(config) == field_signature(DEFAULT_CONFIG)


def load_wechat_draft_config():
    """加载配置，如果不存在则返回默认配置"""
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
            return config
        except Exception:
            return copy.deepcopy(DEFAULT_CONFIG)
    else:
        # 尝试创建目录和默认文件
        _save_wechat_draft_config(DEFAULT_CONFIG)
        return copy.deepcopy(DEFAULT_CONFIG)


def _save_wechat_draft_config(config):
    """保存配置到文件"""
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(_json_safe_config(config), f, indent=2, ensure_ascii=False)
        return True
    except Exception:
        QMessageBox.critical(None, "错误", f"配置保存失败：{CONFIG_FILE}")
        return False

# 从 main_window 导入一个打开配置窗口的方法，避免循环导入
