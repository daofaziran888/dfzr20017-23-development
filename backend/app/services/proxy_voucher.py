"""代办拨款凭证的通用模块服务。

复杂的跨模块核拨规则在 ``app.services.funding_control`` 中；这里让凭证也能通过
统一资源接口 /api/proxy_voucher 完成登记、签发和撤销，保持工作台一致性。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class ProxyVoucherService(BaseModuleService):
    MODULE = "proxy_voucher"
    ENTITY = "代办拨款凭证"
    LIST_FIELDS = [
        "拨款项目",
        "保护地区",
        "被授权人",
        "可核拨用途",
        "单笔金额上限",
        "授权额度",
        "负责人",
        "凭证编号",
        "授权日期",
        "有效期至",
        "撤销原因",
        "备注说明",
    ]
    REQUIRED_FIELDS = [
        "拨款项目",
        "保护地区",
        "被授权人",
        "可核拨用途",
        "单笔金额上限",
        "负责人",
    ]
    STATUS_ORDER = ["草稿", "有效", "已撤销", "已核拨", "已失效"]
    ACTION_RULES = {
        "签发凭证": "有效",
        "撤销凭证": "已撤销",
    }
    NEGATIVE_ACTIONS = ["撤销凭证"]

    @staticmethod
    def _parse_amount(value: Any) -> float | None:
        try:
            return float(str(value).replace(",", "").replace("元", "").strip())
        except (TypeError, ValueError):
            return None

    def _create_entry(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        cap = self._parse_amount(values.get("单笔金额上限"))
        if cap is None or cap <= 0:
            return None, ["单笔金额上限"]
        quota = self._parse_amount(values.get("授权额度"))
        if quota is None or quota <= 0:
            values["授权额度"] = cap
        elif quota < cap:
            return None, ["授权额度"]

        entry, missing = super()._create_entry(values)
        if entry is not None:
            entry["凭证编号"] = str(values.get("凭证编号") or f"DBV-{entry['id']:04d}")
            entry["已核拨金额"] = 0.0
            entry["使用次数"] = 0
            entry["状态"] = "草稿"
            entry["pending"] = True
            entry["abnormal"] = False
        return entry, missing

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super()._run_action(entry_id, action)
        if entry is not None:
            if action == "签发凭证":
                entry["pending"] = False
                entry["abnormal"] = False
            elif action == "撤销凭证":
                entry["pending"] = False
                entry["abnormal"] = True
                entry.setdefault("撤销原因", "工作台撤销")
        return entry, message
