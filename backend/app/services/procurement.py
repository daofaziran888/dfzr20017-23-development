"""采购记录通用模块服务：采购由到账核拨在经费工作台开立。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ProcurementService(BaseModuleService):
    MODULE = "procurement"
    ENTITY = "采购记录"
    LIST_FIELDS = [
        "采购编号",
        "采购名称",
        "采购内容",
        "供应商",
        "采购金额",
        "经办人",
        "采购日期",
        "核拨凭证编号",
        "拨款项目",
        "保护地区",
        "备注说明",
    ]
    REQUIRED_FIELDS = ["采购名称", "采购内容", "采购金额"]
    STATUS_ORDER = ["已开立", "执行中", "已完成", "已撤销"]
    ACTION_RULES = {
        "启动采购": "执行中",
        "完成采购": "已完成",
        "撤销采购": "已撤销",
    }
    NEGATIVE_ACTIONS = ["撤销采购"]

    def _run_action(self, entry_id: int, action: str):
        entry, message = super()._run_action(entry_id, action)
        if entry is not None and action in ("完成采购", "撤销采购"):
            entry["pending"] = False
        return entry, message
