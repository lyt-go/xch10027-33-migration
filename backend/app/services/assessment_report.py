"""评价报告领域服务：整合多样性评估和污染数据，生成环境质量评价报告。

报告仍以通用字段保存，旧工作台送审与 CSV 导出不变；审定与发布改为凭
审定材料回执办理，回执里记录了实际采用的出处和待处理的另一套材料。
"""
from __future__ import annotations

from typing import Any

from app.services import audit_materials as audit
from app.services.base import BaseModuleService
from app.services.cross_module import CrossModule
from app.store import store

AUDIT_DOC = "audit"
LEGACY_UNAUDITED = "免审历史报告"


class AssessmentReportService(BaseModuleService):
    MODULE = "assessment_report"
    ENTITY = "报告档案"
    OPERATION_TERM = "提交报告"
    ACTION_HOLD = None
    LIST_FIELDS = ["报告标题", "监测周期", "评价海域", "环境等级", "主要结论", "编制人", "报告状态", "备注说明"]
    REQUIRED_FIELDS = ["报告标题", "监测周期", "评价海域"]
    STATUS_ORDER = ["编写中", "已提交", "已审定", "已发布"]
    ACTION_RULES = {"提交报告": "已提交", "审定通过": "已审定", "发布报告": "已发布"}
    NEGATIVE_ACTIONS = []

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(filters=filters, keyword=keyword, status=status, page=page, size=size)
        audit_doc = audit._init_audit(store.doc(AUDIT_DOC))
        for item in items:
            area = item.get("评价海域", "")
            biodiversity = CrossModule.biodiversity_for_area(store, area)
            pollution = CrossModule.pollution_for_area(store, area)
            chain = CrossModule.chain_bio_to_assessment(store, area)
            item["_link_biodiversity"] = len(biodiversity)
            item["_link_pollution"] = len(pollution)
            item["_bio_health"] = chain.get("health", "未知")
            item["_avg_shannon"] = chain.get("avg_shannon", 0)
            audit.ensure_report_number(item)
            submissions = [s for s in audit_doc["submissions"]
                           if int(s.get("report_id", 0)) == int(item["id"])]
            adopted = [m for m in audit_doc["materials"]
                       if int(m.get("report_id", 0)) == int(item["id"])
                       and m.get("status") == audit.MATERIAL_ADOPTED]
            receipts = [r for r in audit_doc["receipts"]
                        if int(r.get("report_id", 0)) == int(item["id"])]
            item["_report_no"] = audit.report_number(item)
            item["_audit_materials"] = len(
                [m for m in audit_doc["materials"] if int(m.get("report_id", 0)) == int(item["id"])])
            item["_adopted_material"] = adopted[0]["material_id"] if adopted else ""
            item["_receipt_no"] = receipts[-1]["receipt_no"] if receipts else ""
            item["_submission_ref"] = submissions[-1]["submission_ref"] if submissions else ""
            item["_audit_ready"] = bool(adopted) and bool(receipts)
            item["_pending_material_sets"] = len(
                [m for m in audit_doc["materials"]
                 if int(m.get("report_id", 0)) == int(item["id"])
                 and m.get("status") == audit.MATERIAL_ACCEPTED])
        return items, total

    def create_entry(self, values: dict[str, Any]):
        """旧接口登记时，同一报告身份已存在则复用原行，绝不重登记为新一条。"""
        with store.transaction(modules=(self.MODULE,), docs=(AUDIT_DOC,)) as data:
            audit_doc = audit._init_audit(data[("doc", AUDIT_DOC)])
            existing = audit._find_historical("", values)
            if existing is not None:
                # 返回副本，既有报告的原字段保持不变。
                return {**existing, "_reused": True}, []
            entry, missing = self._create_entry(values)
            if entry is not None:
                audit.ensure_report_number(entry)
            return entry, missing

    def run_action(self, entry_id: int, action: str):
        with store.transaction(
            modules=(self.MODULE, "station_register"), docs=(AUDIT_DOC,)
        ) as data:
            audit_doc = audit._init_audit(data[("doc", AUDIT_DOC)])
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            audit.ensure_report_number(entry)
            if action == "提交报告":
                return self._submit(entry, audit_doc)
            if action in ("审定通过", "发布报告"):
                return self._review(entry, action, audit_doc)
            return self._run_action(entry_id, action)

    def _submit(self, entry: dict, audit_doc: dict):
        ref = audit.report_number(entry)
        existing = audit._existing_submission(audit_doc, ref)
        if existing is None:
            view, error = audit.submit(
                audit_doc, report_no=ref, report_id=int(entry["id"]),
                client="旧工作台", submission_ref=ref, defer_receipt=True,
            )
            if view is None:
                return None, error
            entry["status"] = "已提交"
            entry["pending"] = True
            entry["报告状态"] = "已提交"
            message = f"报告已提交，送审 {ref} 等待回执"
        else:
            # 复投不重建报告，也不把已审定/已发布的报告打回已提交。
            if entry.get("status") in ("已审定", "已发布"):
                message = (f"报告已{entry['status']}，复投沿用送审 {ref} 的"
                           f"原资格结果（{existing.get('receipt_no') or '暂无回执'}）")
            else:
                entry["status"] = "已提交"
                entry["pending"] = True
                entry["报告状态"] = "已提交"
                message = f"报告已提交，送审 {ref} 沿用原受理记录"
        entry["_submission_ref"] = ref
        return entry, message

    def _review(self, entry: dict, action: str, audit_doc: dict):
        ref = audit.report_number(entry)
        receipt = audit.effective_receipt(audit_doc, int(entry["id"]))
        if receipt is None:
            return None, f"报告 {ref} 缺少审定材料回执，不能{action}"
        qualification_ok = all(
            check.get("ok") for check in receipt.get("cross_checks", [])
        )
        if not qualification_ok:
            return None, f"报告 {ref} 的回执交叉验证未通过，不能{action}"
        if action == "发布报告" and entry.get("status") not in ("已审定",):
            return None, "报告尚未审定，不能发布"
        if receipt.get("环境等级") and audit._normalise_grade(
                entry.get("环境等级", "")) != audit._normalise_grade(receipt["环境等级"]):
            return None, "报告评级与回执采用的评级不一致，不能办理"
        target = self.ACTION_RULES[action]
        entry["status"] = target
        entry["报告状态"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = False
        entry["_receipt_no"] = receipt["receipt_no"]
        entry["_adopted_material"] = receipt["material_id"]
        if target == "已审定":
            self._apply_station_link(entry)
        return entry, f"{self.ENTITY}已{action}（回执 {receipt['receipt_no']}）"

    def _on_status_change(self, entry_id: int, action: str, target: str) -> None:
        if target == "已审定":
            entry = store.find(self.MODULE, entry_id)
            if entry:
                self._apply_station_link(entry)

    def _apply_station_link(self, entry: dict) -> None:
        area = entry.get("评价海域", "")
        for r in store.rows("station_register"):
            if area in r.get("所属海域", "") and r.get("status") == "运行中":
                r["备注说明"] = f"已关联报告{entry['id']}"
