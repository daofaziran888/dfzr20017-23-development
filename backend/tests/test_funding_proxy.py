"""代办拨款凭证与本轮一笔核拨的端到端规则测试。"""
from __future__ import annotations

import pytest

from app.services.funding_control import funding_control_service as control


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    return TestClient(app)


def seed_scenario():
    result = control.seed_scenario()
    assert result["ok"] is True
    return control, result["scenario"]


def test_canonical_a_voucher_wins_retry_procurement_and_next_round():
    control, refs = seed_scenario()
    a = refs["a"]
    b = refs["b"]

    allocated = control.allocate({
        "request_id": a["request_id"],
        "voucher_id": a["voucher_id"],
        "财务经办人": "财务小王",
    })
    assert allocated["ok"] is True
    receipt = allocated["entry"]
    assert receipt["依据类型"] == "代办拨款凭证"
    assert receipt["代办凭证编号"] == "DBV-SCEN-A"
    assert receipt["评审记录ID"] is None
    assert receipt["到账状态"] == "已到账"
    assert allocated["funding"]["status"] == "已确认"
    assert allocated["funding"]["拨付金额"] == 80000

    state = control.state()
    request_a = next(r for r in state["requests"] if r["id"] == a["request_id"])
    request_b = next(r for r in state["requests"] if r["id"] == b["request_id"])
    round_row = next(r for r in state["rounds"] if r["id"] == refs["round_id"])
    assert request_a["状态"] == "已到账"
    assert request_a["资金记录ID"] == allocated["funding"]["id"]
    assert request_b["状态"] == "等待下一轮"
    assert request_b["授权凭证ID"] is None
    assert request_b["评审记录ID"] == b["audit_id"]
    assert round_row["状态"] == "已完成"
    assert round_row["已出凭证数"] == 1

    # 同笔重试只返回原凭证，不新增收据、不再次消耗轮次权限。
    retry = control.allocate({"request_id": a["request_id"], "voucher_id": a["voucher_id"]})
    assert retry["ok"] is True
    assert retry["idempotent"] is True
    assert retry["entry"]["id"] == receipt["id"]
    current_round_receipts = [
        r for r in control.state()["receipts"] if r["轮次ID"] == refs["round_id"]
    ]
    assert len(current_round_receipts) == 1

    # 另一笔在本轮不能再出凭证，原评审依据仍保留。
    blocked_b = control.allocate({
        "request_id": b["request_id"],
        "audit_id": b["audit_id"],
        "approval_id": b["approval_id"],
    })
    assert blocked_b["ok"] is False
    assert "下一轮" in blocked_b["message"]
    assert all(r["申请ID"] != b["request_id"] for r in control.state()["receipts"])

    # 已到账一方可开采购；重复开立返回原采购单。
    procurement = control.create_procurement({
        "receipt_id": receipt["id"],
        "采购名称": "甲区救急工料采购",
        "采购内容": "救急工料",
        "供应商": "甲区工料站",
        "采购金额": 70000,
    })
    assert procurement["ok"] is True
    procurement_row = procurement["entry"]
    assert procurement_row["核拨凭证ID"] == receipt["id"]
    assert procurement_row["状态"] == "已开立"
    repeat_procurement = control.create_procurement({"receipt_id": receipt["id"]})
    assert repeat_procurement["ok"] is True
    assert repeat_procurement["idempotent"] is True
    assert repeat_procurement["entry"]["id"] == procurement_row["id"]

    reconciliation = control.reconciliation(a["voucher_id"])
    assert reconciliation["ok"] is True
    assert reconciliation["total_arrived"] == 80000
    assert len(reconciliation["receipts"]) == 1
    assert len(reconciliation["funding_records"]) == 1
    assert len(reconciliation["procurements"]) == 1

    # 乙笔原样结转下一轮后，仍可持原单独评审办理。
    rollover = control.rollover_round({"round_id": refs["round_id"]})
    assert rollover["ok"] is True
    carried = rollover["carried_requests"]
    assert len(carried) == 1
    assert carried[0]["id"] == b["request_id"]
    assert carried[0]["评审记录ID"] == b["audit_id"]
    assert carried[0]["单独评审ID"] == b["approval_id"]

    next_allocation = control.allocate({
        "request_id": b["request_id"],
        "audit_id": b["audit_id"],
        "approval_id": b["approval_id"],
    })
    assert next_allocation["ok"] is True
    assert next_allocation["entry"]["依据类型"] == "本单单独专家评审"
    assert next_allocation["entry"]["代办凭证ID"] is None


def test_b_review_wins_and_a_voucher_keeps_basis_for_next_round():
    control, refs = seed_scenario()
    a = refs["a"]
    b = refs["b"]

    b_wins = control.allocate({
        "request_id": b["request_id"],
        "audit_id": b["audit_id"],
        "approval_id": b["approval_id"],
    })
    assert b_wins["ok"] is True
    assert b_wins["entry"]["依据类型"] == "本单单独专家评审"

    state = control.state()
    request_a = next(r for r in state["requests"] if r["id"] == a["request_id"])
    voucher_a = next(v for v in state["vouchers"] if v["id"] == a["voucher_id"])
    assert request_a["状态"] == "等待下一轮"
    assert request_a["授权凭证ID"] == a["voucher_id"]
    assert voucher_a["状态"] == "有效"
    assert voucher_a["已核拨金额"] == 0

    retry_b = control.allocate({
        "request_id": b["request_id"],
        "audit_id": b["audit_id"],
        "approval_id": b["approval_id"],
    })
    assert retry_b["ok"] is True
    assert retry_b["idempotent"] is True

    old_round_a = control.allocate({"request_id": a["request_id"], "voucher_id": a["voucher_id"]})
    assert old_round_a["ok"] is False
    assert "下一轮" in old_round_a["message"]

    rollover = control.rollover_round({"round_id": refs["round_id"]})
    assert rollover["ok"] is True
    assert [item["id"] for item in rollover["carried_requests"]] == [a["request_id"]]

    next_a = control.allocate({"request_id": a["request_id"], "voucher_id": a["voucher_id"]})
    assert next_a["ok"] is True
    assert next_a["entry"]["依据类型"] == "代办拨款凭证"
    assert next_a["entry"]["核拨金额"] == 80000
    assert control.reconciliation(a["voucher_id"])["total_arrived"] == 80000


def test_cross_region_voucher_quota_does_not_override_region_boundary():
    control, refs = seed_scenario()
    a = refs["a"]
    b = refs["b"]

    misuse = control.allocate({
        "request_id": b["request_id"],
        "voucher_id": a["voucher_id"],
    })
    assert misuse["ok"] is False
    assert "保护地区不一致" in misuse["message"]
    assert "不能把甲区凭证用于乙区" in misuse["message"]
    assert control.state()["receipts"] == []

    state = control.state()
    request_b = next(r for r in state["requests"] if r["id"] == b["request_id"])
    voucher_a = next(v for v in state["vouchers"] if v["id"] == a["voucher_id"])
    assert request_b["状态"] == "待财务答复"
    assert voucher_a["状态"] == "有效"
    assert voucher_a["已核拨金额"] == 0


def test_review_attribution_cannot_be_lent_to_another_fund():
    control, refs = seed_scenario()
    a = refs["a"]
    b = refs["b"]

    lend_audit_to_a = control.allocate({
        "request_id": a["request_id"],
        "audit_id": b["audit_id"],
        "approval_id": b["approval_id"],
    })
    assert lend_audit_to_a["ok"] is False
    assert "只适用于指定原申请" in lend_audit_to_a["message"]
    assert control.state()["receipts"] == []

    b_wins = control.allocate({
        "request_id": b["request_id"],
        "audit_id": b["audit_id"],
        "approval_id": b["approval_id"],
    })
    assert b_wins["ok"] is True
    assert b_wins["entry"]["评审记录ID"] == b["audit_id"]

    next_round = control.create_round({"轮次编号": "ROUND-AUDIT-REUSE"})
    assert next_round["ok"] is True
    new_request = control.create_request({
        "round_id": next_round["entry"]["id"],
        "拨款项目": "乙保护片区跨范围修缮项目",
        "保护地区": "乙保护片区",
        "用途": "修缮工料",
        "申请金额": 120000,
        "申请人": "新资金经办人",
        "audit_id": b["audit_id"],
    })
    assert new_request["ok"] is True
    reuse = control.allocate({
        "request_id": new_request["entry"]["id"],
        "audit_id": b["audit_id"],
    })
    assert reuse["ok"] is False
    assert "已关联核拨凭证" in reuse["message"]
    assert len(control.state()["receipts"]) == 1


def test_revoked_voucher_is_not_replayed_but_history_remains_verifiable():
    round_one = control.create_round({"轮次编号": "ROUND-REVOKE-1"})["entry"]
    voucher = control.create_voucher({
        "凭证编号": "DBV-REVOKE-1",
        "拨款项目": "应急抢险项目",
        "保护地区": "甲区",
        "被授权人": "吴代办",
        "可核拨用途": "救急工料",
        "单笔金额上限": 100000,
        "授权额度": 100000,
        "负责人": "周负责人",
    })["entry"]
    request = control.create_request({
        "round_id": round_one["id"],
        "拨款项目": "应急抢险项目",
        "保护地区": "甲区",
        "用途": "救急工料",
        "申请金额": 50000,
        "被授权人": "吴代办",
    })["entry"]

    allocated = control.allocate({"request_id": request["id"], "voucher_id": voucher["id"]})
    assert allocated["ok"] is True
    receipt_id = allocated["entry"]["id"]

    revoked = control.revoke_voucher(voucher["id"], "审查中发现授权范围存疑")
    assert revoked["ok"] is True
    assert revoked["entry"]["状态"] == "已撤销"

    reconciliation = control.reconciliation(voucher["id"])
    assert reconciliation["ok"] is True
    assert reconciliation["total_arrived"] == 50000
    assert reconciliation["receipts"][0]["id"] == receipt_id
    assert len(reconciliation["funding_records"]) == 1

    round_two = control.create_round({"轮次编号": "ROUND-REVOKE-2"})["entry"]
    new_request = control.create_request({
        "round_id": round_two["id"],
        "拨款项目": "应急抢险项目",
        "保护地区": "甲区",
        "用途": "救急工料",
        "申请金额": 10000,
        "被授权人": "吴代办",
    })["entry"]
    replay = control.allocate({"request_id": new_request["id"], "voucher_id": voucher["id"]})
    assert replay["ok"] is False
    assert "已在审查中撤销" in replay["message"]
    assert len(control.state()["receipts"]) == 1


def test_voucher_amount_purpose_and_quota_checks():
    round_row = control.create_round({
        "轮次编号": "ROUND-LIMITS",
        "允许笔数": 2,
    })["entry"]
    voucher = control.create_voucher({
        "凭证编号": "DBV-LIMITS",
        "拨款项目": "限额项目",
        "保护地区": "丙区",
        "被授权人": "郑代办",
        "可核拨用途": "救急工料",
        "单笔金额上限": 10000,
        "授权额度": 10000,
        "负责人": "钱负责人",
    })["entry"]

    over_cap = control.create_request({
        "round_id": round_row["id"],
        "拨款项目": "限额项目",
        "保护地区": "丙区",
        "用途": "救急工料",
        "申请金额": 10001,
        "被授权人": "郑代办",
    })["entry"]
    bad_amount = control.allocate({"request_id": over_cap["id"], "voucher_id": voucher["id"]})
    assert bad_amount["ok"] is False
    assert "单笔金额上限" in bad_amount["message"]

    wrong_purpose = control.create_request({
        "round_id": round_row["id"],
        "拨款项目": "限额项目",
        "保护地区": "丙区",
        "用途": "办公设备",
        "申请金额": 1000,
        "被授权人": "郑代办",
    })["entry"]
    bad_purpose = control.allocate({"request_id": wrong_purpose["id"], "voucher_id": voucher["id"]})
    assert bad_purpose["ok"] is False
    assert "可核拨用途不一致" in bad_purpose["message"]

    first = control.create_request({
        "round_id": round_row["id"],
        "拨款项目": "限额项目",
        "保护地区": "丙区",
        "用途": "救急工料",
        "申请金额": 6000,
        "被授权人": "郑代办",
    })["entry"]
    first_ok = control.allocate({"request_id": first["id"], "voucher_id": voucher["id"]})
    assert first_ok["ok"] is True

    second = control.create_request({
        "round_id": round_row["id"],
        "拨款项目": "限额项目",
        "保护地区": "丙区",
        "用途": "救急工料",
        "申请金额": 5000,
        "被授权人": "郑代办",
    })["entry"]
    quota_failure = control.allocate({"request_id": second["id"], "voucher_id": voucher["id"]})
    assert quota_failure["ok"] is False
    assert "授权额度不足" in quota_failure["message"]
    assert control.state()["summary"]["receipt_count"] == 1


def test_procurement_requires_arrival(client):
    control, refs = seed_scenario()
    pending_b = refs["b"]
    result = control.create_procurement({"request_id": pending_b["request_id"]})
    assert result["ok"] is False
    assert "真实到账" in result["message"]

    response = client.post("/api/funding-control/scenario/seed")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_http_control_and_generic_voucher_routes(client):
    seed_response = client.post("/api/funding-control/scenario/seed")
    assert seed_response.status_code == 200
    seed_data = seed_response.json()
    refs = seed_data["scenario"]

    state_response = client.get("/api/funding-control/state")
    assert state_response.status_code == 200
    assert state_response.json()["summary"]["round_count"] >= 1

    allocate_response = client.post("/api/funding-control/allocate", json={
        "request_id": refs["a"]["request_id"],
        "voucher_id": refs["a"]["voucher_id"],
    })
    assert allocate_response.status_code == 200
    allocate_data = allocate_response.json()
    assert allocate_data["ok"] is True
    assert allocate_data["entry"]["核拨凭证编号"].startswith("PAY-")

    alias_retry = client.post("/api/proxy-funding/allocate", json={
        "request_id": refs["a"]["request_id"],
        "voucher_id": refs["a"]["voucher_id"],
    })
    assert alias_retry.status_code == 200
    alias_data = alias_retry.json()
    assert alias_data["ok"] is True
    assert alias_data["idempotent"] is True

    create_voucher = client.post("/api/proxy_voucher", json={
        "values": {
            "拨款项目": "接口凭证项目",
            "保护地区": "丁区",
            "被授权人": "接口代办",
            "可核拨用途": "救急工料",
            "单笔金额上限": "50000",
            "负责人": "接口负责人",
        }
    })
    assert create_voucher.status_code == 200
    voucher_data = create_voucher.json()
    assert voucher_data["ok"] is True
    voucher_id = voucher_data["entry"]["id"]

    sign_response = client.post(
        f"/api/proxy_voucher/{voucher_id}/actions",
        json={"action": "签发凭证"},
    )
    assert sign_response.status_code == 200
    assert sign_response.json()["ok"] is True
    assert sign_response.json()["entry"]["status"] == "有效"

    list_response = client.get("/api/proxy_voucher")
    assert list_response.status_code == 200
    assert list_response.json()["total"] >= 1

    revoke_response = client.post(
        f"/api/funding-control/vouchers/{voucher_id}/revoke",
        json={"reason": "接口测试撤销"},
    )
    assert revoke_response.status_code == 200
    assert revoke_response.json()["ok"] is True
    assert revoke_response.json()["entry"]["状态"] == "已撤销"
