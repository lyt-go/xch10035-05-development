"""苗批分批移栽核销接口（繁殖培育扩展视图）。

主前缀：/api/propagation/writeoff
兼容别名：/api/writeoff
所有业务校验与状态流转都在 app.services.writeoff 中完成，路由只做参数承接。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.services.writeoff import writeoff_service

router = APIRouter(tags=["苗批移栽核销"])


# ---------------------------------------------------------------------------
# 请求体契约
# ---------------------------------------------------------------------------
class BatchCreatePayload(BaseModel):
    batch_no: str
    mother_tree_code: str
    mother_tree_name: str | None = None
    propagation_no: str | None = None
    nursery_location: str | None = None
    reported_survival: int = 0
    remark: str | None = None
    operator: str | None = None
    occurred_at: str | None = None


class RecountPayload(BaseModel):
    survival: int
    reason: str = ""
    operator: str = ""
    occurred_at: str | None = None


class ClaimPayload(BaseModel):
    batch_no: str
    site_name: str
    planting_location: str | None = None
    site_code: str | None = None
    claim_no: str | None = None
    archive_no: str | None = None
    tree_code: str | None = None
    contact: str | None = None
    requested_qty: int | None = None
    qualified: bool = True
    arrival_seq: int | None = None
    qualification: str | None = None


class QtyPayload(BaseModel):
    qty: int | None = None
    requested_qty: int | None = None
    actual_qty: int | None = None
    confirmed_by: str | None = None
    operator: str | None = None
    note: str | None = None
    reason: str | None = None
    receipt_no: str | None = None
    at: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ArchiveActionPayload(BaseModel):
    reviewer: str | None = None
    qty: int | None = None
    archive_no: str | None = None
    receipt_ids: list[int] = Field(default_factory=list)
    operator: str | None = None


class ReceiptPayload(BaseModel):
    batch_no: str
    site_name: str
    actual_qty: int
    planting_location: str | None = None
    site_code: str | None = None
    claim_no: str | None = None
    archive_no: str | None = None
    tree_code: str | None = None
    confirmed_by: str | None = None
    note: str | None = None
    receipt_no: str | None = None
    occurred_at: str | None = None


# ---------------------------------------------------------------------------
# 视图与苗批
# ---------------------------------------------------------------------------
@router.get("/api/propagation/writeoff/view")
@router.get("/api/writeoff/view")
def writeoff_view() -> dict[str, Any]:
    """分批办理的移栽核销视图：苗批台账、两份待办、回单与档案状态。"""
    return writeoff_service.view()


@router.get("/api/propagation/writeoff/batches")
@router.get("/api/writeoff/batches")
def list_batches(
    mother_tree: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
) -> dict[str, Any]:
    return {"items": writeoff_service.list_batches(mother_tree=mother_tree, keyword=keyword)}


@router.post("/api/propagation/writeoff/batches")
@router.post("/api/writeoff/batches")
def create_batch(payload: BatchCreatePayload) -> dict[str, Any]:
    result, missing = writeoff_service.create_batch(payload.model_dump())
    if result is None:
        return {"ok": False, "message": missing}
    return result


@router.get("/api/propagation/writeoff/batches/{batch_no}")
@router.get("/api/writeoff/batches/{batch_no}")
def get_batch(batch_no: str) -> dict[str, Any]:
    batch = writeoff_service.get_batch(batch_no)
    if batch is None:
        return {"ok": False, "message": f"苗批 {batch_no} 不存在"}
    return {"ok": True, **batch}


@router.post("/api/propagation/writeoff/batches/{batch_no}/recount")
@router.post("/api/writeoff/batches/{batch_no}/recount")
def recount_batch(batch_no: str, payload: RecountPayload) -> dict[str, Any]:
    return writeoff_service.recount(batch_no, payload.model_dump())


@router.get("/api/propagation/writeoff/batches/{batch_no}/sheet")
@router.get("/api/writeoff/batches/{batch_no}/sheet")
def get_sheet(batch_no: str) -> dict[str, Any]:
    sheet = writeoff_service.build_sheet(writeoff_service.read_doc(), batch_no)
    if not sheet:
        return {"ok": False, "message": f"苗批 {batch_no} 不存在"}
    return {"ok": True, "sheet": sheet}


@router.post("/api/propagation/writeoff/batches/{batch_no}/sheet/generate")
@router.post("/api/writeoff/batches/{batch_no}/sheet/generate")
def generate_sheet(batch_no: str) -> dict[str, Any]:
    return writeoff_service.generate_sheet(batch_no)


@router.post("/api/propagation/writeoff/batches/{batch_no}/confirm-replant")
@router.post("/api/writeoff/batches/{batch_no}/confirm-replant")
def confirm_replant(batch_no: str, payload: ArchiveActionPayload | None = None) -> dict[str, Any]:
    return writeoff_service.confirm_replant(batch_no, (payload or ArchiveActionPayload()).model_dump())


# ---------------------------------------------------------------------------
# 工地申领 / 资格 / 待办
# ---------------------------------------------------------------------------
@router.get("/api/propagation/writeoff/claims")
@router.get("/api/writeoff/claims")
def list_claims(batch_no: str | None = Query(default=None)) -> dict[str, Any]:
    doc = writeoff_service.read_doc()
    claims = [
        writeoff_service.claim_view(c, doc)
        for c in doc["claims"]
        if batch_no is None or c["batch_no"] == batch_no
    ]
    return {"items": claims}


@router.post("/api/propagation/writeoff/claims")
@router.post("/api/writeoff/claims")
def create_claim(payload: ClaimPayload) -> dict[str, Any]:
    result, error = writeoff_service.create_claim(payload.model_dump())
    if result is None:
        return {"ok": False, "message": error}
    return result


@router.post("/api/propagation/writeoff/claims/{claim_id}/qualify")
@router.post("/api/writeoff/claims/{claim_id}/qualify")
def qualify_claim(claim_id: int, payload: QtyPayload | None = None) -> dict[str, Any]:
    return writeoff_service.qualify_claim(claim_id, (payload or QtyPayload()).model_dump())


@router.post("/api/propagation/writeoff/claims/{claim_id}/select")
@router.post("/api/writeoff/claims/{claim_id}/select")
def select_claim_qty(claim_id: int, payload: QtyPayload) -> dict[str, Any]:
    return writeoff_service.select_qty(claim_id, payload.model_dump())


@router.post("/api/propagation/writeoff/claims/{claim_id}/notify-loaders")
@router.post("/api/writeoff/claims/{claim_id}/notify-loaders")
def notify_loaders(claim_id: int, payload: QtyPayload | None = None) -> dict[str, Any]:
    return writeoff_service.notify_loaders(claim_id, (payload or QtyPayload()).model_dump())


@router.post("/api/propagation/writeoff/claims/{claim_id}/prepare-loading")
@router.post("/api/writeoff/claims/{claim_id}/prepare-loading")
def prepare_loading(claim_id: int, payload: QtyPayload | None = None) -> dict[str, Any]:
    """进入装车准备（语义同通知装卸工/装车准备待办）。"""
    return writeoff_service.notify_loaders(claim_id, (payload or QtyPayload()).model_dump())


@router.post("/api/propagation/writeoff/claims/{claim_id}/remainder")
@router.post("/api/writeoff/claims/{claim_id}/remainder")
def submit_remainder(claim_id: int, payload: QtyPayload | None = None) -> dict[str, Any]:
    return writeoff_service.submit_remainder(claim_id, (payload or QtyPayload()).model_dump())


@router.post("/api/propagation/writeoff/claims/{claim_id}/confirm-pickup")
@router.post("/api/writeoff/claims/{claim_id}/confirm-pickup")
def confirm_pickup(claim_id: int, payload: QtyPayload) -> dict[str, Any]:
    return writeoff_service.confirm_pickup(claim_id, payload.model_dump())


# ---------------------------------------------------------------------------
# 移栽回单
# ---------------------------------------------------------------------------
@router.get("/api/propagation/writeoff/receipts")
@router.get("/api/writeoff/receipts")
def list_receipts(batch_no: str | None = Query(default=None)) -> dict[str, Any]:
    doc = writeoff_service.read_doc()
    receipts = [r for r in doc["receipts"] if batch_no is None or r["batch_no"] == batch_no]
    return {"items": receipts}


@router.post("/api/propagation/writeoff/receipts")
@router.post("/api/writeoff/receipts")
def register_receipt(payload: ReceiptPayload) -> dict[str, Any]:
    return writeoff_service.register_receipt(payload.model_dump())


@router.post("/api/propagation/writeoff/receipts/{receipt_id}/void")
@router.post("/api/writeoff/receipts/{receipt_id}/void")
def void_receipt(receipt_id: int, payload: QtyPayload | None = None) -> dict[str, Any]:
    return writeoff_service.void_receipt(receipt_id, (payload or QtyPayload()).model_dump())


# ---------------------------------------------------------------------------
# 保护档案核销核对与审核联动
# ---------------------------------------------------------------------------
@router.get("/api/propagation/writeoff/archives")
@router.get("/api/writeoff/archives")
def list_writeoff_archives() -> dict[str, Any]:
    return {"items": writeoff_service.list_archives()}


@router.get("/api/propagation/writeoff/archives/{archive_no}")
@router.get("/api/writeoff/archives/{archive_no}")
def get_writeoff_archive(archive_no: str) -> dict[str, Any]:
    archive = writeoff_service.get_archive(archive_no)
    if archive is None:
        return {"ok": False, "message": f"保护档案 {archive_no} 不存在"}
    return {"ok": True, "archive": archive}


@router.post("/api/propagation/writeoff/archives/{archive_no}/verify")
@router.post("/api/writeoff/archives/{archive_no}/verify")
def verify_archive(archive_no: str) -> dict[str, Any]:
    return writeoff_service.verify_archive(archive_no)


@router.post("/api/propagation/writeoff/archives/{archive_no}/adjust-declared")
@router.post("/api/writeoff/archives/{archive_no}/adjust-declared")
def adjust_archive_declared(archive_no: str, payload: ArchiveActionPayload) -> dict[str, Any]:
    if payload.qty is None:
        return {"ok": False, "message": "缺少更正后的申报栽植数量 qty"}
    return writeoff_service.adjust_archive_declared(archive_no, payload.qty)


@router.post("/api/propagation/writeoff/archives/{archive_no}/submit")
@router.post("/api/writeoff/archives/{archive_no}/submit")
def submit_archive(archive_no: str) -> dict[str, Any]:
    return writeoff_service.submit_archive(archive_no)


@router.post("/api/propagation/writeoff/archives/{archive_no}/approve")
@router.post("/api/writeoff/archives/{archive_no}/approve")
def approve_archive(archive_no: str, payload: ArchiveActionPayload | None = None) -> dict[str, Any]:
    return writeoff_service.approve_archive(archive_no, (payload or ArchiveActionPayload()).model_dump())


# ---------------------------------------------------------------------------
# 演示场景重置
# ---------------------------------------------------------------------------
@router.post("/api/propagation/writeoff/reset")
@router.post("/api/writeoff/reset")
def reset_scenario() -> dict[str, Any]:
    return writeoff_service.reset()


# 应用启动即确保 P6 台账与通用模块镜像行就绪（幂等）
writeoff_service.ensure_seed()
