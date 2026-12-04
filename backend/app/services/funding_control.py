"""代办拨款凭证与本轮财务核拨的跨模块领域服务。

业务不变量：

* 代办凭证只能在其“保护地区 + 可核拨用途 + 单笔金额上限 + 授权额度 + 被授权人”
  范围内使用；额度充足也不能跨地区借用。
* 同一轮次只允许产生一笔有效核拨凭证；重试必须返回原凭证，不能重复消耗轮次权限。
* 已撤销的代办凭证不能重放为新核拨；撤销前已经真实到账的资金仍可凭凭证核对。
* 本单单独专家评审只归属被送审的那一笔申请，不能借给另一笔资金。
* 只有已经到账的核拨才能开立采购；未中选申请保留原授权/评审去向，可结转下一轮。
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.store import store

CONTROL_MODULES = [
    "funding_round",
    "funding_request",
    "proxy_voucher",
    "review_approval",
    "allocation_receipt",
    "funding",
    "procurement",
    "audit",
    "heritage_item",
]

ROUND_CODE_SCENARIO = "ROUND-A-B-20261204"


def text_value(value: Any) -> str:
    """统一文本比较：去除首尾空白和全角空格。"""
    if value is None:
        return ""
    return str(value).replace("　", " ").strip()


def parse_amount(value: Any, field: str = "金额") -> Decimal:
    """解析金额，支持 80000、"80,000"、"8万元"、"￥80000元"。"""
    if isinstance(value, bool):
        raise ValueError(f"{field}必须是正数金额")
    if isinstance(value, (int, float, Decimal)):
        amount = Decimal(str(value))
    else:
        raw = text_value(value)
        if not raw:
            raise ValueError(f"缺少{field}")
        raw = raw.replace(",", "").replace("￥", "").replace("¥", "")
        raw = raw.replace("人民币", "").replace("元", "")
        multiplier = Decimal(1)
        if raw.endswith("万"):
            raw = raw[:-1]
            multiplier = Decimal(10000)
        try:
            amount = Decimal(raw) * multiplier
        except InvalidOperation as exc:
            raise ValueError(f"{field}格式不正确：{value}") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field}必须是不小于 0 的金额")
    return amount


def amount_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(parse_amount(value))
    except (ValueError, TypeError):
        return default


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return date.today().strftime("%Y-%m-%d")


def next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0) or 0) for row in rows), default=0) + 1


def find_ref(
    rows: list[dict[str, Any]],
    ref: Any,
    code_fields: tuple[str, ...] = ("编号",),
) -> dict[str, Any] | None:
    """按整数 ID 或业务编号查找记录。"""
    if ref is None or ref == "":
        return None
    if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
        wanted_id = int(ref)
        by_id = next((row for row in rows if int(row.get("id", -1)) == wanted_id), None)
        if by_id is not None:
            return by_id
    wanted = text_value(ref)
    for row in rows:
        for field in code_fields:
            if text_value(row.get(field)) == wanted:
                return row
    for row in rows:
        for key, value in row.items():
            if "编号" in key and text_value(value) == wanted:
                return row
    return None


def first_value(payload: dict[str, Any], keys: tuple[str, ...], default: Any = None) -> Any:
    for key in keys:
        if key in payload and payload[key] not in (None, ""):
            return payload[key]
    return default


def scope_error(label: str, allowed: Any, actual: Any) -> str | None:
    if text_value(allowed) != text_value(actual):
        return (
            f"{label}不一致：授权/评审范围为「{text_value(allowed) or '空'}」，"
            f"本单为「{text_value(actual) or '空'}」"
        )
    return None


class FundingControlService:
    """代办凭证、轮次、核拨、评审关联和采购的统一领域服务。"""

    # ---- 查询与核对 ----

    def state(self) -> dict[str, Any]:
        rounds = store.rows("funding_round")
        vouchers = store.rows("proxy_voucher")
        requests = store.rows("funding_request")
        receipts = store.rows("allocation_receipt")
        procurements = store.rows("procurement")
        approvals = store.rows("review_approval")
        active_round = next((r for r in rounds if r.get("状态") == "进行中"), None)
        remaining_slots = 0
        if active_round:
            capacity = int(active_round.get("允许笔数", active_round.get("本轮只允笔数", 1)) or 1)
            used = sum(
                1
                for receipt in receipts
                if receipt.get("轮次ID") == active_round.get("id")
                and receipt.get("状态") == "有效"
            )
            remaining_slots = max(0, capacity - used)
        return {
            "rounds": rounds,
            "vouchers": vouchers,
            "requests": requests,
            "receipts": receipts,
            "procurements": procurements,
            "review_approvals": approvals,
            "summary": {
                "round_count": len(rounds),
                "active_round_id": active_round.get("id") if active_round else None,
                "remaining_round_slots": remaining_slots,
                "valid_voucher_count": sum(1 for v in vouchers if v.get("状态") == "有效"),
                "pending_request_count": sum(1 for r in requests if r.get("状态") == "待财务答复"),
                "arrived_count": sum(1 for r in requests if r.get("状态") == "已到账"),
                "waiting_next_count": sum(1 for r in requests if r.get("状态") == "等待下一轮"),
                "receipt_count": sum(1 for r in receipts if r.get("状态") == "有效"),
                "procurement_count": len(procurements),
            },
        }

    def reconciliation(self, voucher_ref: Any) -> dict[str, Any]:
        voucher = find_ref(store.rows("proxy_voucher"), voucher_ref, ("凭证编号",))
        if voucher is None:
            return {"ok": False, "message": f"代办拨款凭证 {voucher_ref} 不存在", "entry": None}
        receipts = [
            receipt
            for receipt in store.rows("allocation_receipt")
            if receipt.get("代办凭证ID") == voucher.get("id") and receipt.get("状态") == "有效"
        ]
        funding_ids = {receipt.get("资金记录ID") for receipt in receipts if receipt.get("资金记录ID")}
        funding_records = [row for row in store.rows("funding") if row.get("id") in funding_ids]
        procurement_ids = {
            receipt.get("采购记录ID") for receipt in receipts if receipt.get("采购记录ID")
        }
        procurement_records = [
            row for row in store.rows("procurement") if row.get("id") in procurement_ids
        ]
        total = sum((parse_amount(receipt.get("核拨金额", 0)) for receipt in receipts), Decimal(0))
        return {
            "ok": True,
            "message": "凭证核对完成：撤销凭证不影响历史真实到账记录",
            "entry": voucher,
            "voucher": voucher,
            "receipts": receipts,
            "funding_records": funding_records,
            "procurements": procurement_records,
            "total_arrived": float(total),
        }

    # ---- 轮次 ----

    def create_round(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.multi_edit(["funding_round"]) as data:
            rounds = data["funding_round"]
            code = text_value(first_value(
                payload,
                ("轮次编号", "round_id", "round_code", "round"),
                f"ROUND-{datetime.now():%Y%m%d%H%M%S}",
            ))
            existing = find_ref(rounds, code, ("轮次编号",))
            if existing:
                return {
                    "ok": True,
                    "message": f"轮次 {code} 已存在，直接返回原轮次",
                    "entry": existing,
                }
            try:
                capacity = int(
                    first_value(payload, ("本轮笔数", "允许笔数", "capacity", "max_count"), 1) or 1
                )
            except (TypeError, ValueError):
                return {"ok": False, "message": "本轮允许笔数必须是正整数", "entry": None}
            if capacity < 1:
                return {"ok": False, "message": "本轮允许笔数至少为 1", "entry": None}
            row = {
                "id": next_id(rounds),
                "轮次编号": code,
                "轮次名称": text_value(first_value(payload, ("轮次名称", "name"), "专项经费本轮拨付")),
                "保护单位": text_value(first_value(payload, ("保护单位", "protection_unit"), "")),
                "可用经费": text_value(
                    first_value(payload, ("可用经费", "经费池", "fund_pool"), "同一笔专项可用经费")
                ),
                "本轮只允笔数": capacity,
                "允许笔数": capacity,
                "已出凭证数": 0,
                "已核拨金额": 0.0,
                "胜出申请ID": None,
                "胜出申请编号": None,
                "状态": "进行中",
                "创建时间": now_text(),
                "备注说明": text_value(payload.get("备注说明", "")),
                "pending": True,
                "abnormal": False,
            }
            rounds.append(row)
            return {
                "ok": True,
                "message": f"拨付轮次 {code} 已建立，本轮允许出 {capacity} 笔",
                "entry": row,
            }

    def rollover_round(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.multi_edit(["funding_round", "funding_request"]) as data:
            rounds = data["funding_round"]
            requests = data["funding_request"]
            old_ref = first_value(payload, ("round_id", "from_round_id", "原轮次编号", "round"))
            old_round = (
                find_ref(rounds, old_ref, ("轮次编号",))
                if old_ref
                else next((row for row in rounds if row.get("状态") == "已完成"), None)
            )
            if old_round is None:
                return {"ok": False, "message": "源拨付轮次不存在", "entry": None}
            new_code = text_value(first_value(
                payload,
                ("new_round_id", "new_round_code", "轮次编号"),
                f"{old_round.get('轮次编号')}-NEXT-{datetime.now():%H%M%S}",
            ))
            if find_ref(rounds, new_code, ("轮次编号",)):
                return {"ok": False, "message": f"下一轮编号 {new_code} 已存在", "entry": None}
            capacity = int(old_round.get("允许笔数", old_round.get("本轮只允笔数", 1)) or 1)
            new_round = {
                "id": next_id(rounds),
                "轮次编号": new_code,
                "轮次名称": f"{old_round.get('轮次名称', '专项经费拨付')}（下一轮）",
                "保护单位": old_round.get("保护单位", ""),
                "可用经费": old_round.get("可用经费", ""),
                "本轮只允笔数": capacity,
                "允许笔数": capacity,
                "已出凭证数": 0,
                "已核拨金额": 0.0,
                "胜出申请ID": None,
                "胜出申请编号": None,
                "来源轮次ID": old_round.get("id"),
                "来源轮次编号": old_round.get("轮次编号"),
                "状态": "进行中",
                "创建时间": now_text(),
                "备注说明": "由上一轮未中选原单结转",
                "pending": True,
                "abnormal": False,
            }
            rounds.append(new_round)

            carried: list[dict[str, Any]] = []
            for request in requests:
                if request.get("轮次ID") != old_round.get("id"):
                    continue
                if request.get("状态") != "等待下一轮":
                    continue
                request["历史轮次ID"] = old_round.get("id")
                request["原轮次编号"] = old_round.get("轮次编号")
                request["轮次ID"] = new_round["id"]
                request["轮次编号"] = new_code
                request["状态"] = "待财务答复"
                request["pending"] = True
                request["本轮结果"] = "已结转下一轮"
                request["结转时间"] = now_text()
                carried.append(request)

            old_round["状态"] = "已结转"
            old_round["结转至轮次ID"] = new_round["id"]
            if not carried:
                return {
                    "ok": False,
                    "message": f"轮次 {old_round.get('轮次编号')} 下没有“等待下一轮”的原单可结转",
                    "entry": new_round,
                }
            return {
                "ok": True,
                "message": f"已创建下一轮 {new_code}，并原样结转 {len(carried)} 笔申请；授权、评审和额度去向不变",
                "entry": new_round,
                "carried_requests": carried,
            }

    # ---- 代办拨款凭证 ----

    def create_voucher(self, payload: dict[str, Any]) -> dict[str, Any]:
        required = {
            "拨款项目": first_value(payload, ("拨款项目", "project")),
            "保护地区": first_value(payload, ("保护地区", "region", "protection_region", "片区")),
            "被授权人": first_value(payload, ("被授权人", "authorized_person", "agent", "代办人")),
            "可核拨用途": first_value(payload, ("可核拨用途", "用途", "purpose", "usage")),
            "单笔金额上限": first_value(
                payload,
                ("单笔金额上限", "单笔限额", "single_limit", "max_amount", "cap"),
            ),
            "负责人": first_value(payload, ("负责人", "签发负责人", "leader", "issuer")),
        }
        missing = [label for label, value in required.items() if not text_value(value)]
        if missing:
            return {"ok": False, "message": f"代办凭证缺少必填字段：{'、'.join(missing)}", "entry": None}
        try:
            cap = parse_amount(required["单笔金额上限"], "单笔金额上限")
            quota = parse_amount(
                first_value(
                    payload,
                    ("授权额度", "额度", "quota", "authorization_quota"),
                    required["单笔金额上限"],
                ),
                "授权额度",
            )
        except ValueError as exc:
            return {"ok": False, "message": str(exc), "entry": None}
        if cap <= 0 or quota <= 0:
            return {"ok": False, "message": "单笔金额上限和授权额度必须大于 0", "entry": None}
        if quota < cap:
            return {"ok": False, "message": "授权额度不能小于单笔金额上限", "entry": None}

        with store.multi_edit(["proxy_voucher"]) as data:
            vouchers = data["proxy_voucher"]
            code = text_value(first_value(payload, ("凭证编号", "voucher_code", "code"), ""))
            if code and find_ref(vouchers, code, ("凭证编号",)):
                return {"ok": False, "message": f"代办凭证编号 {code} 已存在", "entry": None}
            voucher_id = next_id(vouchers)
            row = {
                "id": voucher_id,
                "凭证编号": code or f"DBV-{voucher_id:04d}",
                "拨款项目": text_value(required["拨款项目"]),
                "保护地区": text_value(required["保护地区"]),
                "地区编码": text_value(first_value(payload, ("地区编码", "region_code"), "")),
                "被授权人": text_value(required["被授权人"]),
                "可核拨用途": text_value(required["可核拨用途"]),
                "用途类别": text_value(first_value(payload, ("用途类别", "purpose_category"), "")),
                "单笔金额上限": float(cap),
                "授权额度": float(quota),
                "已核拨金额": 0.0,
                "使用次数": 0,
                "负责人": text_value(required["负责人"]),
                "授权日期": text_value(first_value(payload, ("授权日期", "issue_date"), today_text())),
                "有效期至": text_value(first_value(payload, ("有效期至", "expires_at"), "")),
                "状态": "有效",
                "撤销原因": "",
                "撤销时间": None,
                "备注说明": text_value(payload.get("备注说明", "")),
                "创建时间": now_text(),
                "pending": False,
                "abnormal": False,
            }
            vouchers.append(row)
            return {
                "ok": True,
                "message": (
                    f"代办拨款凭证 {row['凭证编号']} 已签发：仅限{row['保护地区']}、"
                    f"{row['可核拨用途']}、单笔不超过{cap}元"
                ),
                "entry": row,
            }

    def revoke_voucher(self, voucher_ref: Any, reason: str | None = None) -> dict[str, Any]:
        with store.multi_edit(["proxy_voucher"]) as data:
            vouchers = data["proxy_voucher"]
            voucher = find_ref(vouchers, voucher_ref, ("凭证编号",))
            if voucher is None:
                return {"ok": False, "message": f"代办拨款凭证 {voucher_ref} 不存在", "entry": None}
            if voucher.get("状态") == "已撤销":
                return {
                    "ok": True,
                    "message": f"凭证 {voucher.get('凭证编号')} 已是撤销状态；历史真实到账仍可核对",
                    "entry": voucher,
                }
            voucher["状态"] = "已撤销"
            voucher["abnormal"] = True
            voucher["pending"] = False
            voucher["撤销原因"] = text_value(reason or "审查中撤销")
            voucher["撤销时间"] = now_text()
            return {
                "ok": True,
                "message": f"代办凭证 {voucher.get('凭证编号')} 已撤销；不得重放为新核拨，已有到账记录保留",
                "entry": voucher,
            }

    # ---- 核拨待办 ----

    def create_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        required = {
            "拨款项目": first_value(payload, ("拨款项目", "project")),
            "保护地区": first_value(payload, ("保护地区", "region", "片区")),
            "用途": first_value(payload, ("用途", "申请用途", "purpose")),
            "申请金额": first_value(payload, ("申请金额", "金额", "amount")),
        }
        missing = [label for label, value in required.items() if not text_value(value)]
        if missing:
            return {"ok": False, "message": f"核拨申请缺少必填字段：{'、'.join(missing)}", "entry": None}
        try:
            amount = parse_amount(required["申请金额"], "申请金额")
        except ValueError as exc:
            return {"ok": False, "message": str(exc), "entry": None}
        if amount <= 0:
            return {"ok": False, "message": "申请金额必须大于 0", "entry": None}

        with store.multi_edit(CONTROL_MODULES) as data:
            rounds = data["funding_round"]
            requests = data["funding_request"]
            vouchers = data["proxy_voucher"]
            audits = data["audit"]
            approvals = data["review_approval"]
            heritage = data["heritage_item"]

            idempotency_key = text_value(
                first_value(payload, ("幂等键", "idempotency_key", "request_key"), "")
            )
            if idempotency_key:
                duplicated = next((r for r in requests if r.get("幂等键") == idempotency_key), None)
                if duplicated:
                    return {"ok": True, "message": "相同幂等键的申请已存在，返回原申请", "entry": duplicated}

            round_ref = first_value(payload, ("round_id", "轮次编号", "round"))
            round_row = (
                find_ref(rounds, round_ref, ("轮次编号",))
                if round_ref
                else next((r for r in rounds if r.get("状态") == "进行中"), None)
            )
            if round_row is None:
                return {"ok": False, "message": "请先创建或指定本轮拨付轮次", "entry": None}

            region = text_value(required["保护地区"])
            owner = text_value(first_value(payload, ("办理负责人", "地区负责人", "responsible_person"), ""))
            unit = text_value(
                first_value(payload, ("保护单位", "protection_unit"), round_row.get("保护单位", ""))
            )
            if not owner:
                item = next(
                    (
                        row for row in heritage
                        if text_value(row.get("申报地区")) == region and row.get("status") == "已确认"
                    ),
                    None,
                )
                if item:
                    owner = text_value(item.get("负责人"))
                    unit = unit or text_value(item.get("保护单位"))

            voucher_ref = first_value(payload, ("voucher_id", "代办凭证ID", "授权凭证ID", "凭证ID"))
            voucher = find_ref(vouchers, voucher_ref, ("凭证编号",)) if voucher_ref is not None else None
            audit_ref = first_value(payload, ("audit_id", "评审记录ID", "评审ID"))
            audit = find_ref(audits, audit_ref, ("登记编号",)) if audit_ref is not None else None
            approval_ref = first_value(payload, ("approval_id", "单独评审ID", "review_approval_id"))
            approval = (
                find_ref(approvals, approval_ref, ("审批编号",)) if approval_ref is not None else None
            )

            basis_type = text_value(first_value(payload, ("合规依据类型", "basis_type", "依据类型"), ""))
            if not basis_type:
                if voucher:
                    basis_type = "代办拨款凭证"
                elif approval or audit:
                    basis_type = "单独评审"
                else:
                    basis_type = "待核验"

            request_id = next_id(requests)
            code = (
                text_value(first_value(payload, ("申请编号", "request_code", "request_no"), ""))
                or f"REQ-{request_id:04d}"
            )
            row = {
                "id": request_id,
                "申请编号": code,
                "轮次ID": round_row["id"],
                "轮次编号": round_row.get("轮次编号"),
                "可用经费": text_value(
                    first_value(payload, ("可用经费", "经费池"), round_row.get("可用经费", ""))
                ),
                "拨款项目": text_value(required["拨款项目"]),
                "保护地区": region,
                "地区编码": text_value(first_value(payload, ("地区编码", "region_code"), "")),
                "用途": text_value(required["用途"]),
                "用途类别": text_value(first_value(payload, ("用途类别", "purpose_category"), "")),
                "申请金额": float(amount),
                "申请人": text_value(first_value(payload, ("申请人", "applicant"), owner)),
                "被授权人": text_value(first_value(payload, ("被授权人", "代办人", "agent"), "")),
                "办理负责人": owner,
                "保护单位": unit,
                "合规依据类型": basis_type,
                "授权凭证ID": voucher["id"] if voucher else None,
                "授权凭证编号": voucher.get("凭证编号") if voucher else None,
                "评审记录ID": audit["id"] if audit else None,
                "评审记录编号": audit.get("登记编号") if audit else None,
                "单独评审ID": approval["id"] if approval else None,
                "单独评审编号": approval.get("审批编号") if approval else None,
                "状态": "待财务答复",
                "本轮结果": None,
                "核拨凭证ID": None,
                "核拨凭证编号": None,
                "资金记录ID": None,
                "采购记录ID": None,
                "幂等键": text_value(first_value(payload, ("幂等键", "idempotency_key"), f"REQ-{request_id:04d}")),
                "提交时间": now_text(),
                "备注说明": text_value(payload.get("备注说明", "")),
                "pending": True,
                "abnormal": False,
            }
            requests.append(row)
            return {"ok": True, "message": f"核拨待办 {code} 已提交，正在等待财务答复", "entry": row}

    # ---- 财务核拨 ----

    def allocate(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.multi_edit(CONTROL_MODULES) as data:
            rounds = data["funding_round"]
            requests = data["funding_request"]
            vouchers = data["proxy_voucher"]
            approvals = data["review_approval"]
            receipts = data["allocation_receipt"]
            fundings = data["funding"]
            audits = data["audit"]

            request_ref = first_value(payload, ("request_id", "申请ID", "request_code", "申请编号"))
            request = find_ref(requests, request_ref, ("申请编号",))
            if request is None:
                return {"ok": False, "message": f"核拨申请 {request_ref} 不存在", "entry": None}

            idempotency_key = text_value(
                first_value(payload, ("idempotency_key", "幂等键"), f"REQ-{request['id']}-ALLOC")
            )
            replay_receipt = next(
                (r for r in receipts if r.get("幂等键") == idempotency_key and r.get("状态") == "有效"),
                None,
            )
            if replay_receipt is not None:
                return {
                    "ok": True,
                    "message": "重试请求已命中原核拨凭证，未重复消耗本轮拨付权限",
                    "entry": replay_receipt,
                    "request": request,
                    "idempotent": True,
                }
            if request.get("核拨凭证ID"):
                original = find_ref(receipts, request.get("核拨凭证ID"), ("核拨凭证编号",))
                if original is not None and original.get("状态") == "有效":
                    return {
                        "ok": True,
                        "message": (
                            f"该申请已核拨到账，原凭证 {original.get('核拨凭证编号')} 继续有效；"
                            "重试未消耗新权限"
                        ),
                        "entry": original,
                        "request": request,
                        "idempotent": True,
                    }
            if request.get("状态") == "等待下一轮":
                return {
                    "ok": False,
                    "message": "该笔已在本轮落选并保留原单，不能在本轮重试；请结转至下一轮后办理",
                    "entry": request,
                }

            round_row = find_ref(rounds, request.get("轮次ID"), ("轮次编号",)) or find_ref(
                rounds, request.get("轮次编号"), ("轮次编号",)
            )
            if round_row is None:
                return {"ok": False, "message": "申请关联的拨付轮次不存在", "entry": request}

            capacity = int(round_row.get("允许笔数", round_row.get("本轮只允笔数", 1)) or 1)
            round_receipts = [
                r for r in receipts
                if r.get("轮次ID") == round_row.get("id") and r.get("状态") == "有效"
            ]
            used_slots = len(round_receipts)
            # 轮次权限以有效收据数为准；容量为 1 时，首笔成功后下面的容量检查会拒绝其他申请。
            if used_slots >= capacity:
                return {
                    "ok": False,
                    "message": f"轮次 {round_row.get('轮次编号')} 的 {capacity} 笔拨付权限已用尽，重试不能再次消耗",
                    "entry": request,
                    "round": round_row,
                }

            amount = parse_amount(request.get("申请金额"), "申请金额")
            if amount <= 0:
                return {"ok": False, "message": "申请金额必须大于 0", "entry": request}
            basis_kind = self._resolve_basis_kind(payload, request)
            voucher = None
            approval = None
            audit = None

            if basis_kind == "voucher":
                voucher_ref = first_value(
                    payload,
                    ("voucher_id", "代办凭证ID", "凭证ID"),
                    request.get("授权凭证ID") or request.get("授权凭证编号"),
                )
                voucher = find_ref(vouchers, voucher_ref, ("凭证编号",))
                if voucher is None:
                    return {"ok": False, "message": "关联的代办拨款凭证不存在", "entry": request}
                validation_error = self._validate_voucher(voucher, request, amount)
                if validation_error:
                    return {
                        "ok": False,
                        "message": validation_error,
                        "entry": request,
                        "voucher": voucher,
                    }
            else:
                approval_ref = first_value(
                    payload,
                    ("approval_id", "单独评审ID", "review_approval_id"),
                    request.get("单独评审ID") or request.get("单独评审编号"),
                )
                approval = (
                    find_ref(approvals, approval_ref, ("审批编号",)) if approval_ref is not None else None
                )
                audit_ref = first_value(
                    payload,
                    ("audit_id", "评审记录ID", "评审ID"),
                    request.get("评审记录ID") or request.get("评审记录编号"),
                )
                audit = find_ref(audits, audit_ref, ("登记编号",)) if audit_ref is not None else None
                if approval is not None and audit is None and approval.get("评审记录ID") is not None:
                    audit = find_ref(audits, approval.get("评审记录ID"), ("登记编号",))
                if approval is not None:
                    validation_error = self._validate_review_approval(
                        approval, audit, request, amount, receipts
                    )
                else:
                    validation_error = self._validate_raw_audit(audit, request, receipts)
                if validation_error:
                    return {
                        "ok": False,
                        "message": validation_error,
                        "entry": request,
                        "review_approval": approval,
                        "audit": audit,
                    }

            # 依据全部通过后才占用轮次笔数，并生成真实资金与核拨凭证。
            receipt_id = next_id(receipts)
            funding_id = next_id(fundings)
            receipt_code = f"PAY-{datetime.now():%Y%m%d}-{receipt_id:04d}"
            funding_code = f"FUND-AP-{funding_id:04d}"
            event_time = now_text()
            payment_date = text_value(first_value(payload, ("拨付日期", "payment_date"), today_text()))
            operator = text_value(first_value(payload, ("财务经办人", "财务", "operator"), "财务经办"))
            basis_label = "代办拨款凭证" if basis_kind == "voucher" else "本单单独专家评审"

            funding_row: dict[str, Any] = {
                "id": funding_id,
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "拨款项目": request.get("拨款项目", ""),
                "拨付金额": float(amount),
                "用途说明": (
                    f"{request.get('用途', '')}（{request.get('保护地区', '')}；"
                    f"核拨凭证 {receipt_code}）"
                ),
                "拨付日期": payment_date,
                "登记编号": funding_code,
                "负责人": request.get("申请人") or request.get("办理负责人") or operator,
                "生效版本": "v1",
                "备注说明": f"财务核拨真实到账；轮次 {round_row.get('轮次编号')}；依据：{basis_label}",
                "保护地区": request.get("保护地区", ""),
                "申请ID": request["id"],
                "核拨凭证ID": receipt_id,
                "依据类型": basis_label,
            }
            fundings.append(funding_row)

            receipt: dict[str, Any] = {
                "id": receipt_id,
                "核拨凭证编号": receipt_code,
                "轮次ID": round_row["id"],
                "轮次编号": round_row.get("轮次编号"),
                "申请ID": request["id"],
                "申请编号": request.get("申请编号"),
                "拨款项目": request.get("拨款项目", ""),
                "保护地区": request.get("保护地区", ""),
                "用途": request.get("用途", ""),
                "核拨金额": float(amount),
                "依据类型": basis_label,
                "代办凭证ID": voucher["id"] if voucher else None,
                "代办凭证编号": voucher.get("凭证编号") if voucher else None,
                "评审记录ID": audit["id"] if audit else None,
                "评审记录编号": audit.get("登记编号") if audit else None,
                "单独评审ID": approval["id"] if approval else None,
                "单独评审编号": approval.get("审批编号") if approval else None,
                "财务经办人": operator,
                "核拨时间": event_time,
                "拨付日期": payment_date,
                "状态": "有效",
                "到账状态": "已到账",
                "资金记录ID": funding_id,
                "采购记录ID": None,
                "幂等键": idempotency_key,
                "备注说明": f"财务核拨时关联{basis_label}；仅本申请有效",
                "pending": False,
                "abnormal": False,
            }
            receipts.append(receipt)

            request.update({
                "状态": "已到账",
                "pending": False,
                "abnormal": False,
                "本轮结果": "已核拨到账",
                "核拨凭证ID": receipt_id,
                "核拨凭证编号": receipt_code,
                "资金记录ID": funding_id,
                "到账时间": event_time,
                "幂等键": idempotency_key,
            })

            new_used = used_slots + 1
            round_row["已出凭证数"] = new_used
            round_row["已核拨金额"] = amount_float(round_row.get("已核拨金额", 0)) + float(amount)
            round_row["胜出申请ID"] = request["id"]
            round_row["胜出申请编号"] = request.get("申请编号")
            round_row["状态"] = "已完成" if new_used >= capacity else "进行中"

            if voucher is not None:
                voucher["已核拨金额"] = amount_float(voucher.get("已核拨金额", 0)) + float(amount)
                voucher["使用次数"] = int(voucher.get("使用次数", 0) or 0) + 1
                voucher["最近核拨凭证ID"] = receipt_id
                quota_left = parse_amount(voucher.get("授权额度", 0)) - parse_amount(voucher["已核拨金额"])
                voucher["状态"] = "已核拨" if quota_left <= 0 else "有效"

            if approval is not None:
                approval["状态"] = "已使用"
                approval["使用核拨凭证ID"] = receipt_id
                approval["使用时间"] = event_time
            if audit is not None:
                audit["关联核拨凭证ID"] = receipt_id
                audit["已用于申请ID"] = request["id"]

            deferred: list[dict[str, Any]] = []
            if round_row["状态"] == "已完成":
                for other in requests:
                    if other.get("id") == request["id"]:
                        continue
                    if other.get("轮次ID") != round_row["id"]:
                        continue
                    if other.get("状态") not in ("待财务答复", "待核拨", "待提交"):
                        continue
                    other["状态"] = "等待下一轮"
                    other["pending"] = True
                    other["本轮结果"] = "未获本轮拨付"
                    other["结果说明"] = (
                        "本轮拨付笔数已满；原代办凭证/单独评审、各自额度与审批去向保留，可持原单等下一轮"
                    )
                    deferred.append(other)

            relation = (
                f"代办凭证 {voucher.get('凭证编号')}"
                if voucher
                else f"评审结论 {audit.get('登记编号') if audit else approval.get('审批编号')}"
            )
            message = (
                f"财务已关联{relation}核拨 {float(amount):.2f} 元；核拨凭证 {receipt_code} 已生效且资金真实到账，"
                "到账一方可在经费工作台开立采购。"
            )
            if deferred:
                message += f" 同轮另有 {len(deferred)} 笔原单保留依据，转入等待下一轮。"
            return {
                "ok": True,
                "message": message,
                "entry": receipt,
                "receipt": receipt,
                "request": request,
                "funding": funding_row,
                "deferred_requests": deferred,
                "idempotent": False,
            }

    @staticmethod
    def _resolve_basis_kind(payload: dict[str, Any], request: dict[str, Any]) -> str | None:
        explicit = text_value(first_value(payload, ("basis_type", "依据类型"), ""))
        if explicit in ("voucher", "proxy", "agency", "代办", "代办拨款凭证", "授权凭证", "授权"):
            return "voucher"
        if explicit in ("review", "audit", "expert", "专家评审", "评审", "单独评审", "单独评审同意"):
            return "review"
        if first_value(payload, ("voucher_id", "代办凭证ID", "凭证ID")) is not None:
            return "voucher"
        if first_value(payload, ("audit_id", "approval_id", "评审记录ID", "单独评审ID")) is not None:
            return "review"
        if request.get("授权凭证ID") or request.get("授权凭证编号"):
            return "voucher"
        if request.get("评审记录ID") or request.get("单独评审ID") or request.get("评审记录编号"):
            return "review"
        return None

    def _validate_voucher(
        self, voucher: dict[str, Any], request: dict[str, Any], amount: Decimal
    ) -> str | None:
        if voucher.get("状态") == "已撤销":
            return (
                f"代办凭证 {voucher.get('凭证编号')} 已在审查中撤销，不得被重放为新核拨；"
                "若该凭证此前已有真实到账，仍可通过凭证核对历史拨款"
            )
        if voucher.get("状态") != "有效":
            return f"代办凭证 {voucher.get('凭证编号')} 当前状态为「{voucher.get('状态')}」，不能用于新核拨"
        expires_at = text_value(voucher.get("有效期至"))
        if expires_at and expires_at[:10] < today_text():
            return f"代办凭证 {voucher.get('凭证编号')} 已过有效期（{expires_at}）"

        scope_errors: list[str] = []
        project_error = scope_error("拨款项目", voucher.get("拨款项目"), request.get("拨款项目"))
        if project_error:
            scope_errors.append(project_error)
        region_error = scope_error("保护地区", voucher.get("保护地区"), request.get("保护地区"))
        if region_error:
            scope_errors.append(
                region_error
                + "；即使授权额度充足，也不能把甲区凭证用于乙区，跨区归属不得由代办人自行改动"
            )
        purpose_error = scope_error("可核拨用途", voucher.get("可核拨用途"), request.get("用途"))
        if purpose_error:
            scope_errors.append(purpose_error + "；只能核拨凭证明确允许的用途")
        if scope_errors:
            return "；".join(scope_errors)

        cap = parse_amount(voucher.get("单笔金额上限", 0), "单笔金额上限")
        if amount > cap:
            return f"核拨金额 {amount} 元超过凭证单笔金额上限 {cap} 元"
        quota = parse_amount(voucher.get("授权额度", cap), "授权额度")
        used = parse_amount(voucher.get("已核拨金额", 0), "已核拨金额")
        if amount > quota - used:
            return f"凭证授权额度不足：总额度 {quota} 元，已核拨 {used} 元，剩余 {quota - used} 元"
        authorized_agent = text_value(voucher.get("被授权人"))
        request_agent = text_value(request.get("被授权人") or request.get("代办人"))
        if authorized_agent and request_agent and authorized_agent != request_agent:
            return (
                f"代办人不一致：凭证被授权人为「{authorized_agent}」，"
                f"本单提交人为「{request_agent}」"
            )
        return None

    @staticmethod
    def _validate_raw_audit(
        audit: dict[str, Any] | None,
        request: dict[str, Any],
        receipts: list[dict[str, Any]],
    ) -> str | None:
        if audit is None:
            return "关联的专家评审结论不存在"
        if audit.get("status") != "已确认":
            return "专家评审结论尚未确认，不能作为本单单独同意依据"
        project_error = scope_error("评审项目归属", audit.get("评审项目"), request.get("拨款项目"))
        if project_error:
            return project_error + "；专家评审认定的项目归属只适用于送来的那笔资金，不能借给另一笔"
        conclusion = text_value(audit.get("评审结论"))
        if conclusion and not any(
            mark in conclusion for mark in ("同意", "通过", "批准", "准予", "认可")
        ):
            return "评审结论未明确表达同意/批准，不能证明本单已取得单独评审同意"
        reused = next(
            (
                receipt for receipt in receipts
                if receipt.get("评审记录ID") == audit.get("id")
                and receipt.get("状态") == "有效"
                and receipt.get("申请ID") != request.get("id")
            ),
            None,
        )
        if reused is not None:
            return f"该评审结论已关联核拨凭证 {reused.get('核拨凭证编号')}，项目归属不能转借本笔"
        return None

    def _validate_review_approval(
        self,
        approval: dict[str, Any],
        audit: dict[str, Any] | None,
        request: dict[str, Any],
        amount: Decimal,
        receipts: list[dict[str, Any]],
    ) -> str | None:
        if approval.get("状态") == "已撤销":
            return f"单独评审同意 {approval.get('审批编号')} 已撤销，不能用于核拨"
        applicant_id = approval.get("适用申请ID")
        if applicant_id not in (None, "") and str(applicant_id) != str(request.get("id")):
            return (
                f"单独评审同意 {approval.get('审批编号')} 只适用于指定原申请 "
                f"{approval.get('适用申请编号') or applicant_id}，不能借给本笔"
            )
        if approval.get("状态") == "已使用" and str(approval.get("使用核拨凭证ID") or "") != "":
            reused = next(
                (
                    receipt for receipt in receipts
                    if receipt.get("单独评审ID") == approval.get("id")
                    and receipt.get("状态") == "有效"
                    and receipt.get("申请ID") != request.get("id")
                ),
                None,
            )
            if reused is not None:
                return f"该本单评审同意已用于 {reused.get('核拨凭证编号')}，不能重复转借"

        checks = [
            ("评审项目", approval.get("评审项目"), request.get("拨款项目")),
            ("同意保护地区", approval.get("同意保护地区"), request.get("保护地区")),
            ("同意用途", approval.get("同意用途"), request.get("用途")),
        ]
        for label, allowed, actual in checks:
            if text_value(allowed):
                error = scope_error(label, allowed, actual)
                if error:
                    return error + "；本单单独评审的归属不得跨项目、跨地区或跨用途借用"
        approved_amount = parse_amount(approval.get("同意金额") or request.get("申请金额"), "同意金额")
        if amount > approved_amount:
            return f"核拨金额 {amount} 元超过本单评审同意金额 {approved_amount} 元"

        if audit is not None:
            audit_error = self._validate_raw_audit(audit, request, receipts)
            if audit_error:
                return audit_error
        return None

    # ---- 采购 ----

    def create_procurement(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.multi_edit(["allocation_receipt", "procurement", "funding_request"]) as data:
            receipts = data["allocation_receipt"]
            procurements = data["procurement"]
            requests = data["funding_request"]

            receipt = None
            linked_request = None
            receipt_ref = first_value(
                payload,
                ("receipt_id", "核拨凭证ID", "allocation_id", "核拨凭证编号"),
            )
            if receipt_ref is not None:
                receipt = find_ref(receipts, receipt_ref, ("核拨凭证编号",))
            elif first_value(payload, ("funding_id", "资金记录ID")) is not None:
                funding_ref = first_value(payload, ("funding_id", "资金记录ID"))
                receipt = next(
                    (
                        row for row in receipts
                        if str(row.get("资金记录ID")) == text_value(funding_ref)
                        or str(row.get("资金记录ID")) == str(funding_ref)
                    ),
                    None,
                )
            elif first_value(payload, ("request_id", "申请ID")) is not None:
                linked_request = find_ref(
                    requests,
                    first_value(payload, ("request_id", "申请ID")),
                    ("申请编号",),
                )
                if linked_request is not None and linked_request.get("核拨凭证ID") is not None:
                    receipt = find_ref(receipts, linked_request.get("核拨凭证ID"), ("核拨凭证编号",))

            if receipt is None:
                if linked_request is not None:
                    return {
                        "ok": False,
                        "message": (
                            "只有已经真实到账的核拨才能在经费工作台开立采购；"
                            f"申请 {linked_request.get('申请编号')} 当前状态为「{linked_request.get('状态')}」"
                        ),
                        "entry": linked_request,
                    }
                return {"ok": False, "message": "未找到对应的有效到账核拨凭证", "entry": None}
            if receipt.get("状态") != "有效" or receipt.get("到账状态") != "已到账":
                return {"ok": False, "message": "只有已经真实到账的核拨才能在经费工作台开立采购", "entry": receipt}

            existing = next(
                (
                    row for row in procurements
                    if row.get("核拨凭证ID") == receipt.get("id") and row.get("状态") != "已撤销"
                ),
                None,
            )
            if existing is not None:
                return {
                    "ok": True,
                    "message": f"采购单 {existing.get('采购编号')} 已开立，返回原采购单",
                    "entry": existing,
                    "idempotent": True,
                }

            try:
                procurement_amount = parse_amount(
                    first_value(payload, ("采购金额", "amount"), receipt.get("核拨金额")),
                    "采购金额",
                )
            except ValueError as exc:
                return {"ok": False, "message": str(exc), "entry": None}
            if procurement_amount <= 0:
                return {"ok": False, "message": "采购金额必须大于 0", "entry": receipt}
            arrived_amount = parse_amount(receipt.get("核拨金额", 0), "核拨金额")
            if procurement_amount > arrived_amount:
                return {"ok": False, "message": "采购金额不能超过该笔已到账核拨金额", "entry": receipt}

            procurement_id = next_id(procurements)
            procurement_name = text_value(first_value(
                payload, ("采购名称", "名称"), f"{receipt.get('用途', '专项')}采购"
            ))
            row = {
                "id": procurement_id,
                "采购编号": text_value(first_value(payload, ("采购编号", "code"), f"PROC-{procurement_id:04d}")),
                "采购名称": procurement_name,
                "采购内容": text_value(first_value(
                    payload, ("采购内容", "用途"), receipt.get("用途", "")
                )),
                "供应商": text_value(first_value(payload, ("供应商", "supplier"), "待选定供应商")),
                "采购金额": float(procurement_amount),
                "经办人": text_value(first_value(payload, ("经办人", "buyer"), receipt.get("财务经办人", ""))),
                "采购日期": text_value(first_value(payload, ("采购日期", "date"), today_text())),
                "核拨凭证ID": receipt.get("id"),
                "核拨凭证编号": receipt.get("核拨凭证编号"),
                "申请ID": receipt.get("申请ID"),
                "资金记录ID": receipt.get("资金记录ID"),
                "拨款项目": receipt.get("拨款项目", ""),
                "保护地区": receipt.get("保护地区", ""),
                "状态": "已开立",
                "备注说明": text_value(payload.get("备注说明", "")),
                "创建时间": now_text(),
                "pending": False,
                "abnormal": False,
            }
            procurements.append(row)
            receipt["采购记录ID"] = procurement_id
            request = next((r for r in requests if r.get("id") == receipt.get("申请ID")), None)
            if request is not None:
                request["采购记录ID"] = procurement_id
                request["采购状态"] = "已开立"
            return {"ok": True, "message": f"采购单 {row['采购编号']} 已在经费工作台开立", "entry": row}

    # ---- 一键载入题目所述 A/B 情景 ----

    def seed_scenario(self) -> dict[str, Any]:
        with store.multi_edit(CONTROL_MODULES) as data:
            rounds = data["funding_round"]
            requests = data["funding_request"]
            vouchers = data["proxy_voucher"]
            approvals = data["review_approval"]
            audits = data["audit"]
            heritage = data["heritage_item"]

            existing_round = next(
                (row for row in rounds if row.get("轮次编号") == ROUND_CODE_SCENARIO), None
            )
            if existing_round is not None:
                return {
                    "ok": True,
                    "message": "A/B 同轮一笔情景已存在，未重复创建",
                    "entry": existing_round,
                    "scenario": self._scenario_refs(data),
                }

            project_a = "甲保护片区救急工料项目"
            project_b = "乙保护片区跨范围修缮项目"
            region_a = "甲保护片区"
            region_b = "乙保护片区"

            heritage_a_id = next_id(heritage)
            heritage_a = {
                "id": heritage_a_id,
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "项目名称": project_a,
                "所属类别": "传统抢救性保护",
                "申报地区": region_a,
                "保护单位": "甲区非遗保护单位",
                "登记编号": "HERI-SCEN-A",
                "负责人": "周甲",
                "生效版本": "v1",
                "备注说明": "本轮甲笔：权限内救急工料",
            }
            heritage_b = {
                "id": heritage_a_id + 1,
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "项目名称": project_b,
                "所属类别": "传统修缮",
                "申报地区": region_b,
                "保护单位": "乙区非遗保护单位",
                "登记编号": "HERI-SCEN-B",
                "负责人": "林乙",
                "生效版本": "v1",
                "备注说明": "本轮乙笔：原超代办范围，已单独评审同意",
            }
            heritage.extend([heritage_a, heritage_b])

            round_row = {
                "id": next_id(rounds),
                "轮次编号": ROUND_CODE_SCENARIO,
                "轮次名称": "2026年12月专项经费本轮拨付",
                "保护单位": "市非遗保护中心",
                "可用经费": "同一笔2026年度专项保护经费",
                "本轮只允笔数": 1,
                "允许笔数": 1,
                "已出凭证数": 0,
                "已核拨金额": 0.0,
                "胜出申请ID": None,
                "胜出申请编号": None,
                "状态": "进行中",
                "创建时间": "2026-12-04 09:00:00",
                "备注说明": "两笔同刻待办，本轮保护单位只允出一笔",
                "pending": True,
                "abnormal": False,
            }
            rounds.append(round_row)

            voucher_a = {
                "id": next_id(vouchers),
                "凭证编号": "DBV-SCEN-A",
                "拨款项目": project_a,
                "保护地区": region_a,
                "地区编码": "REG-A",
                "被授权人": "吴代办",
                "可核拨用途": "救急工料",
                "用途类别": "救急工料",
                "单笔金额上限": 100000.0,
                "授权额度": 200000.0,
                "已核拨金额": 0.0,
                "使用次数": 0,
                "负责人": "周甲",
                "授权日期": "2026-12-01",
                "有效期至": "2026-12-31",
                "状态": "有效",
                "撤销原因": "",
                "撤销时间": None,
                "备注说明": "负责人选定项目、被授权人和可核拨用途；仅限甲区",
                "创建时间": "2026-12-01 10:00:00",
                "pending": False,
                "abnormal": False,
            }
            vouchers.append(voucher_a)

            audit_b = {
                "id": next_id(audits),
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "评审项目": project_b,
                "评审专家": "郑专家",
                "评审结论": (
                    "本单单独评审同意：同意乙保护片区该笔原超代办凭证范围的修缮工料支出，"
                    "金额120000元；项目归属仅适用于送来的本笔资金。"
                ),
                "评审日期": "2026-12-04",
                "登记编号": "AUDI-SCEN-B",
                "负责人": "林乙",
                "生效版本": "v1",
                "备注说明": "乙笔取得本单单独评审同意",
            }
            audits.append(audit_b)

            request_a_id = next_id(requests)
            request_a = {
                "id": request_a_id,
                "申请编号": "REQ-SCEN-A",
                "轮次ID": round_row["id"],
                "轮次编号": ROUND_CODE_SCENARIO,
                "可用经费": round_row["可用经费"],
                "拨款项目": project_a,
                "保护地区": region_a,
                "地区编码": "REG-A",
                "用途": "救急工料",
                "用途类别": "救急工料",
                "申请金额": 80000.0,
                "申请人": "周甲",
                "被授权人": "吴代办",
                "办理负责人": "周甲",
                "保护单位": heritage_a["保护单位"],
                "合规依据类型": "代办拨款凭证",
                "授权凭证ID": voucher_a["id"],
                "授权凭证编号": voucher_a["凭证编号"],
                "评审记录ID": None,
                "评审记录编号": None,
                "单独评审ID": None,
                "单独评审编号": None,
                "状态": "待财务答复",
                "本轮结果": None,
                "核拨凭证ID": None,
                "核拨凭证编号": None,
                "资金记录ID": None,
                "采购记录ID": None,
                "幂等键": "REQ-SCEN-A",
                "提交时间": "2026-12-04 10:00:00",
                "备注说明": "甲：权限内救急工料，两笔同刻提交",
                "pending": True,
                "abnormal": False,
            }
            requests.append(request_a)
            request_b = {
                "id": request_a_id + 1,
                "申请编号": "REQ-SCEN-B",
                "轮次ID": round_row["id"],
                "轮次编号": ROUND_CODE_SCENARIO,
                "可用经费": round_row["可用经费"],
                "拨款项目": project_b,
                "保护地区": region_b,
                "地区编码": "REG-B",
                "用途": "修缮工料",
                "用途类别": "修缮",
                "申请金额": 120000.0,
                "申请人": "林乙",
                "被授权人": "冯代办",
                "办理负责人": "林乙",
                "保护单位": heritage_b["保护单位"],
                "合规依据类型": "单独评审",
                "授权凭证ID": None,
                "授权凭证编号": None,
                "评审记录ID": audit_b["id"],
                "评审记录编号": audit_b["登记编号"],
                "单独评审ID": None,
                "单独评审编号": None,
                "状态": "待财务答复",
                "本轮结果": None,
                "核拨凭证ID": None,
                "核拨凭证编号": None,
                "资金记录ID": None,
                "采购记录ID": None,
                "幂等键": "REQ-SCEN-B",
                "提交时间": "2026-12-04 10:00:00",
                "备注说明": "乙：原超范围，已取得本单单独评审同意",
                "pending": True,
                "abnormal": False,
            }
            requests.append(request_b)

            approval_b = {
                "id": next_id(approvals),
                "审批编号": "RA-SCEN-B",
                "评审记录ID": audit_b["id"],
                "评审记录编号": audit_b["登记编号"],
                "评审项目": project_b,
                "评审专家": "郑专家",
                "评审结论": audit_b["评审结论"],
                "适用申请ID": request_b["id"],
                "适用申请编号": request_b["申请编号"],
                "适用资金标识": "同一笔2026年度专项保护经费-B",
                "同意保护地区": region_b,
                "同意用途": "修缮工料",
                "同意金额": 120000.0,
                "状态": "有效",
                "使用核拨凭证ID": None,
                "使用时间": None,
                "备注说明": "本单单独评审，项目归属不得转借",
                "创建时间": "2026-12-04 09:30:00",
                "pending": False,
                "abnormal": False,
            }
            approvals.append(approval_b)
            request_b["单独评审ID"] = approval_b["id"]
            request_b["单独评审编号"] = approval_b["审批编号"]

            return {
                "ok": True,
                "message": "已载入 A/B 同轮一笔情景：甲持甲区代办凭证，乙持本单单独评审；可任选一笔办理核拨",
                "entry": round_row,
                "scenario": self._scenario_refs(data),
            }

    @staticmethod
    def _scenario_refs(data: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        round_row = next((r for r in data["funding_round"] if r.get("轮次编号") == ROUND_CODE_SCENARIO), None)
        request_a = next((r for r in data["funding_request"] if r.get("申请编号") == "REQ-SCEN-A"), None)
        request_b = next((r for r in data["funding_request"] if r.get("申请编号") == "REQ-SCEN-B"), None)
        voucher_a = next((v for v in data["proxy_voucher"] if v.get("凭证编号") == "DBV-SCEN-A"), None)
        audit_b = next((a for a in data["audit"] if a.get("登记编号") == "AUDI-SCEN-B"), None)
        approval_b = next((a for a in data["review_approval"] if a.get("审批编号") == "RA-SCEN-B"), None)
        return {
            "round_id": round_row.get("id") if round_row else None,
            "round_code": ROUND_CODE_SCENARIO,
            "a": {
                "request_id": request_a.get("id") if request_a else None,
                "request_code": "REQ-SCEN-A",
                "voucher_id": voucher_a.get("id") if voucher_a else None,
                "voucher_code": "DBV-SCEN-A",
            },
            "b": {
                "request_id": request_b.get("id") if request_b else None,
                "request_code": "REQ-SCEN-B",
                "audit_id": audit_b.get("id") if audit_b else None,
                "audit_code": "AUDI-SCEN-B",
                "approval_id": approval_b.get("id") if approval_b else None,
                "approval_code": "RA-SCEN-B",
            },
        }


funding_control_service = FundingControlService()
