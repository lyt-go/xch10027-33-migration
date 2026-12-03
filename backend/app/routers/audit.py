"""审定材料流程接口：存量迁移、版本化材料、旧工作台送审、回执与回切。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import audit_materials as audit
from app.store import store
from app.services.audit_materials import REPORT_MODULE

router = APIRouter(prefix="/api/audit", tags=["审定材料"])


class SourceRef(BaseModel):
    module: str
    source_id: int
    label: str | None = None
    area: str | None = None


class MaterialPayload(BaseModel):
    report_no: str | None = None
    report_id: int | None = None
    sources: list[SourceRef] = Field(default_factory=list)
    conclusion: str = ""
    rating: str = ""
    origin: str = "新版编辑器"
    created_by: str = ""
    version: int | None = None
    client_key: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)


class SubmitPayload(BaseModel):
    report_no: str
    client: str = "旧工作台"
    submission_ref: str | None = None
    material_id: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)
    created_by: str = ""


class ContinuePayload(BaseModel):
    material_id: str | None = None
    issue_receipt: bool = True


class MigrationPayload(BaseModel):
    action: str
    report_nos: list[str] = Field(default_factory=list)


class MigratePayload(BaseModel):
    report_nos: list[str] = Field(default_factory=list)


@router.get("/status")
def status() -> dict:
    with store.transaction(docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        return audit.status_snapshot(doc)


@router.post("/migrate")
def migrate(payload: MigratePayload) -> dict:
    with store.transaction(modules=(REPORT_MODULE,), docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        result = audit.migrate_stock(doc, payload.report_nos or None)
    return {"ok": True, **result}


@router.post("/migration")
def migration(payload: MigrationPayload) -> dict:
    with store.transaction(docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        result, error = audit.set_migration(doc, payload.action)
    if result is None:
        return {"ok": False, "message": error}
    return {"ok": True, "message": f"迁移状态已切换为{result['status']}",
            "migration": result}


@router.get("/reports/{report_no}")
def report_detail(report_no: str) -> dict:
    with store.transaction(modules=(REPORT_MODULE,), docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        row, error = audit.resolve_report(doc, report_no=report_no, allow_create=False)
        if row is None:
            raise HTTPException(status_code=404, detail=error)
        return audit.report_overview(doc, row)


@router.post("/reports/{report_no}/materials")
def add_material(report_no: str, payload: MaterialPayload) -> dict:
    with store.transaction(modules=(REPORT_MODULE,), docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        material, error = audit.add_material(
            doc, report_no=payload.report_no or report_no,
            report_id=payload.report_id, sources=[s.model_dump() for s in payload.sources],
            conclusion=payload.conclusion, rating=payload.rating, origin=payload.origin,
            created_by=payload.created_by, version=payload.version,
            client_key=payload.client_key, values=payload.values,
        )
    if material is None:
        return {"ok": False, "message": error}
    return {"ok": True, "message": "材料已受理", "material": material}


@router.post("/submissions")
def submit(payload: SubmitPayload) -> dict:
    with store.transaction(modules=(REPORT_MODULE,), docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        view, error = audit.submit(
            doc, report_no=payload.report_no, client=payload.client,
            submission_ref=payload.submission_ref, material_id=payload.material_id,
            values=payload.values, created_by=payload.created_by,
        )
    if view is None:
        return {"ok": False, "message": error}
    return {"ok": True, "message": "送审已受理，等待回执", "submission": view}


@router.get("/submissions/{ref}")
def submission_detail(ref: str) -> dict:
    with store.transaction(docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        submission = audit._existing_submission(doc, ref)
        if submission is None:
            raise HTTPException(status_code=404, detail=f"送审 {ref} 不存在")
        return audit.submission_view(doc, submission)


@router.post("/submissions/{ref}/continue")
def continue_submission(ref: str, payload: ContinuePayload) -> dict:
    with store.transaction(modules=(REPORT_MODULE,), docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        view, error = audit.continue_submission(
            doc, ref, material_id=payload.material_id, issue_receipt=payload.issue_receipt,
        )
    if view is None:
        return {"ok": False, "message": error}
    return {"ok": True, "message": "资格判定完成" if view["qualification"].get("ok")
            else "材料不满足审定资格", "submission": view}


@router.post("/submissions/{ref}/receipt")
def issue_receipt(ref: str) -> dict:
    with store.transaction(modules=(REPORT_MODULE,), docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        receipt, error = audit.issue_receipt(doc, ref)
    if receipt is None:
        return {"ok": False, "message": error}
    return {"ok": True, "message": "回执已出具", "receipt": receipt}


@router.get("/receipts/{receipt_no}")
def receipt_detail(receipt_no: str) -> dict:
    with store.transaction(docs=("audit",)) as data:
        doc = audit._init_audit(data[("doc", "audit")])
        receipt = audit.receipt_for(doc, receipt_no)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"回执 {receipt_no} 不存在")
    return receipt
