"""代办拨款凭证与本轮核拨的专用接口。

路由本身不带前缀，由 ``app.main`` 同时挂载到：

* ``/api/funding-control``（主契约）
* ``/api/proxy-funding``
* ``/api/funding-proxy``

后两个别名用于兼容“代办拨款 / 代理核拨”的不同命名习惯。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from app.services.funding_control import funding_control_service

router = APIRouter(tags=["代办拨款核拨"])


@router.get("/state")
def funding_control_state() -> dict[str, Any]:
    """返回凭证、待办、轮次、核拨收据和采购的完整工作台状态。"""
    return funding_control_service.state()


@router.get("/vouchers/{voucher_ref}/reconciliation")
def reconcile_voucher(voucher_ref: str) -> dict[str, Any]:
    """按代办凭证核对历史核拨、真实到账资金和采购记录（撤销凭证也可核对历史）。"""
    return funding_control_service.reconciliation(voucher_ref)


@router.post("/vouchers")
def create_voucher(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """负责人签发代办拨款凭证，锁定项目、地区、被授权人、用途和单笔/总额度。"""
    return funding_control_service.create_voucher(payload)


@router.post("/vouchers/{voucher_ref}/revoke")
def revoke_voucher(
    voucher_ref: str,
    payload: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """审查中撤销代办凭证；撤销后不能用于新核拨，但历史到账仍可核对。"""
    reason = payload.get("reason") or payload.get("撤销原因") or payload.get("remark")
    return funding_control_service.revoke_voucher(voucher_ref, reason)


@router.get("/requests")
def list_requests() -> dict[str, Any]:
    """核拨待办列表；完整状态也可从 /state 获取。"""
    state = funding_control_service.state()
    return {"items": state["requests"], "total": len(state["requests"])}


@router.post("/requests")
def create_request(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """提交一笔核拨待办，并可关联代办凭证或本单单独评审。"""
    return funding_control_service.create_request(payload)


@router.get("/rounds")
def list_rounds() -> dict[str, Any]:
    """拨付轮次列表。"""
    state = funding_control_service.state()
    return {"items": state["rounds"], "total": len(state["rounds"])}


@router.post("/rounds")
def create_round(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """建立本轮拨付权限；题目情景的本轮笔数为 1。"""
    return funding_control_service.create_round(payload)


@router.post("/rounds/rollover")
def rollover_round(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """把本轮未中选且保留原依据的申请原样结转至下一轮。"""
    return funding_control_service.rollover_round(payload)


@router.post("/allocate")
def allocate(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """财务核拨：原子校验授权/评审、占用本轮笔数、生成收据和真实到账资金。"""
    return funding_control_service.allocate(payload)


@router.get("/procurements")
def list_procurements() -> dict[str, Any]:
    """采购单列表。"""
    state = funding_control_service.state()
    return {"items": state["procurements"], "total": len(state["procurements"])}


@router.post("/procurements")
def create_procurement(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """已到账一方在经费工作台开立采购；同一核拨凭证幂等返回原采购单。"""
    return funding_control_service.create_procurement(payload)


@router.post("/scenario/seed")
def seed_scenario() -> dict[str, Any]:
    """载入题述甲（权限内代办）/乙（本单单独评审）同轮一笔情景。"""
    return funding_control_service.seed_scenario()
