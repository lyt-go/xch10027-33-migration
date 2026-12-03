"""审定材料领域服务：版本化材料、送审资格、回执与迁移状态。

评价报告仍保存在 `assessment_report` 模块里，通用字段和 CSV 导出保持不变；
这里额外维护有版本的材料、送审、回执和迁移状态，供新旧两套入口共用。

关键约束：
* 同一份报告重复送审沿用同一条报告记录，不重建、不覆盖原字段。
* 一次送审只采用一套完整材料，其余版本保持"受理中"（待处理）。
* 材料被采用前，出处、主要结论和环境等级必须能交叉验证。
* 回执是审定与发布的唯一凭据，编制人可从回执反查实际采用的监测出处。
* 迁移暂停或回切后，复投原送审仍返回同一次资格结果和新出处去向。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

from app.store import store

AUDIT_DOC = "audit"
REPORT_MODULE = "assessment_report"

# 材料/送审/回执状态
MATERIAL_ACCEPTED = "受理中"
MATERIAL_ADOPTED = "已采用"
MATERIAL_ARCHIVED = "已归档"

SUBMISSION_PENDING = "待回执"
SUBMISSION_RECEIPTED = "已回执"
SUBMISSION_NOT_AUDITABLE = "不可审"
SUBMISSION_SUPERSEDED = "已回退"

MIGRATION_RUNNING = "运行中"
MIGRATION_PAUSED = "已暂停"
MIGRATION_ROLLED_BACK = "已回切"

# 评级由高到低；用于把多样性指数换算出的等级与报告等级对齐。
GRADE_ORDER = ["优秀", "良好", "一般", "较差"]
REPORT_GRADE_WORDS = set(GRADE_ORDER)

# 允许作为审定出处的业务模块；新增模块时在此登记即可。
SOURCE_MODULES = {
    "biodiversity_index": ("评估区域", "Shannon指数", "Simpson指数"),
    "pollution_source": ("排查区域", "污染类型", "疑似来源"),
    "water_quality": ("监测站点", "溶解氧", "pH值"),
    "nutrient_monitor": ("监测站点", "硝酸盐浓度", "磷酸盐浓度"),
    "plankton_survey": ("调查站点", "优势物种", "个体密度"),
    "benthos_survey": ("调查站点", "物种组成", "生物量"),
    "sediment_analysis": ("采样站点", "粒度组成", "有机碳含量"),
    "habitat_map": ("覆盖海域", "图层名称", "底质类型"),
    "red_tide_alert": ("发生海域", "优势藻种", "藻密度"),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _init_audit(audit: dict | None) -> dict:
    """补齐流程文档字段，兼容旧版本数据库里已经存在的 audit 快照。"""
    if audit is None:
        audit = {}
    audit.setdefault("migration", {"status": MIGRATION_RUNNING, "epoch": 1, "updated_at": ""})
    audit.setdefault("materials", [])
    audit.setdefault("submissions", [])
    audit.setdefault("receipts", [])
    audit.setdefault("aliases", {})
    audit.setdefault("counters", {})
    audit.setdefault("preserved_fields", {})
    return audit


def _next_value(audit: dict, name: str) -> int:
    counters = audit.setdefault("counters", {})
    value = int(counters.get(name, 0)) + 1
    counters[name] = value
    return value


def report_number(row: dict[str, Any]) -> str:
    """报告编号是内部稳定标识：优先用已登记的编号，否则由记录 id 派生。

    该值只用于流程关联，不写回既有报告，也不进入原 CSV 字段。
    """
    return str(row.get("报告编号") or f"report_rd{row.get('id')}")


def ensure_report_number(row: dict[str, Any]) -> str:
    """返回报告编号但绝不修改既有记录，保证历史报告字段原样保留。"""
    return report_number(row)


def _normalise_grade(value: str) -> str:
    value = str(value or "").strip()
    if value in REPORT_GRADE_WORDS:
        return value
    if "优" in value:
        return "优秀"
    if "良" in value:
        return "良好"
    if "差" in value or "劣" in value:
        return "较差"
    if "一般" in value or "中" in value:
        return "一般"
    return value


def _grade_from_shannon(avg: float) -> str:
    if avg > 2.5:
        return "良好"
    if avg > 1.5:
        return "一般"
    return "较差"


def _float(value: Any) -> float | None:
    try:
        return float(str(value).replace("μmol/L", "").replace("mg/L", "").replace("℃", "").strip())
    except (TypeError, ValueError):
        return None


def _source_area(module: str, row: dict[str, Any]) -> str:
    fields = SOURCE_MODULES.get(module, ("",))
    for field in fields[:1]:
        if row.get(field):
            return str(row[field])
    return ""


def _source_evidence(module: str, row: dict[str, Any]) -> dict[str, Any]:
    """抽取用于交叉验证的出处快照，避免材料只存一个没有上下文的 id。"""
    evidence: dict[str, Any] = {"module": module, "source_id": row.get("id")}
    if module == "biodiversity_index":
        evidence["shannon"] = _float(row.get("Shannon指数"))
        evidence["simpson"] = _float(row.get("Simpson指数"))
        evidence["area"] = row.get("评估区域", "")
        evidence["grade"] = _grade_from_shannon(evidence["shannon"]) if evidence["shannon"] else ""
        evidence["评估人"] = row.get("评估人", "")
    elif module == "pollution_source":
        evidence["area"] = row.get("排查区域", "")
        evidence["pollution_type"] = row.get("污染类型", "")
        evidence["confirmed"] = row.get("status") == "已确认"
    elif module in ("water_quality", "nutrient_monitor", "plankton_survey",
                    "benthos_survey", "sediment_analysis", "habitat_map", "red_tide_alert"):
        evidence["area"] = _source_area(module, row)
        evidence["status"] = row.get("status", "")
        for field in SOURCE_MODULES[module][1:]:
            evidence[field] = row.get(field, "")
    evidence["status"] = row.get("status", evidence.get("status", ""))
    return evidence


def _resolve_source(module: str, source: dict[str, Any]) -> tuple[dict | None, str]:
    if module not in SOURCE_MODULES:
        return None, f"不支持的出处模块：{module}"
    source_id = source.get("source_id", source.get("id"))
    try:
        source_id = int(source_id)
    except (TypeError, ValueError):
        return None, f"出处 {module} 缺少有效的 source_id"
    row = store.find(module, source_id)
    if row is None:
        return None, f"出处 {module}#{source_id} 不存在或已归档"
    return row, ""


def _material_sources(material: dict[str, Any]) -> list[dict[str, Any]]:
    return list(material.get("sources") or [])


def _material_signature(material: dict[str, Any]) -> tuple:
    return tuple(sorted(
        (str(s.get("module")), int(s.get("source_id", 0)))
        for s in _material_sources(material)
    ))


def _find_material_by_id(audit: dict, material_id: str) -> dict | None:
    return next((m for m in audit["materials"] if m.get("material_id") == material_id), None)


def _materials_for_report(audit: dict, report_id: int) -> list[dict]:
    return [m for m in audit["materials"] if int(m.get("report_id", 0)) == report_id]


def _report_for_number(audit: dict, report_no: str) -> dict | None:
    report_no = str(report_no or "").strip()
    if not report_no:
        return None
    alias_id = audit.get("aliases", {}).get(report_no)
    if alias_id is not None:
        row = store.find(REPORT_MODULE, int(alias_id))
        if row is not None:
            return row
    for row in store.rows(REPORT_MODULE):
        if report_number(row) == report_no:
            return row
    return None


def _identity(row: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(row.get("报告标题") or "").strip(),
        str(row.get("评价海域") or "").strip(),
        str(row.get("监测周期") or "").strip(),
    )


def _find_historical(report_no: str, values: dict[str, Any]) -> dict | None:
    """旧工作台常常只带标题/海域/周期；按业务身份匹配，避免重复登记。"""
    title = str(values.get("报告标题") or "").strip()
    area = str(values.get("评价海域") or "").strip()
    period = str(values.get("监测周期") or "").strip()
    if not (title and area and period):
        return None
    for row in store.rows(REPORT_MODULE):
        if _identity(row) == (title, area, period):
            return row
    return None


def resolve_report(
    audit: dict,
    *,
    report_no: str | None = None,
    report_id: int | None = None,
    values: dict[str, Any] | None = None,
    allow_create: bool = False,
) -> tuple[dict | None, str]:
    """按编号、模块 id 或旧工作台业务身份定位既有报告；只有首次登记才建新行。"""
    values = values or {}
    report_no = str(report_no or values.get("报告编号") or "").strip()
    if report_id is not None:
        row = store.find(REPORT_MODULE, int(report_id))
        if row is None:
            return None, f"报告 {report_id} 不存在或已归档"
        ensure_report_number(row)
        if report_no and report_no != report_number(row):
            audit.setdefault("aliases", {}).setdefault(report_no, int(row["id"]))
        return row, ""
    row = _report_for_number(audit, report_no)
    if row is not None:
        ensure_report_number(row)
        return row, ""
    historical = _find_historical(report_no, values)
    if historical is not None:
        # 保留历史报告原编号，只登记旧系统编号到今天报告记录的别名。
        ensure_report_number(historical)
        if report_no:
            audit.setdefault("aliases", {}).setdefault(report_no, int(historical["id"]))
        return historical, ""
    if not allow_create:
        return None, f"报告 {report_no or report_id} 尚未登记"
    if not report_no:
        return None, "缺少报告编号"
    missing = [f for f in ("报告标题", "监测周期", "评价海域") if not str(values.get(f) or "").strip()]
    if missing:
        return None, f"缺少必填字段：{'、'.join(missing)}"
    rows = store.rows(REPORT_MODULE)
    # report_rd8 这类旧编号沿用其序号，保证原编号与记录位置稳定。
    candidate_id = None
    if report_no.startswith("report_rd"):
        suffix = report_no[len("report_rd"):]
        if suffix.isdigit():
            candidate_id = int(suffix)
    if candidate_id is None or any(int(r.get("id", 0)) == candidate_id for r in rows):
        candidate_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
    row = {"id": candidate_id}
    for field in ("报告标题", "监测周期", "评价海域", "环境等级", "主要结论",
                  "编制人", "报告状态", "备注说明"):
        row[field] = values.get(field, "")
    row["报告编号"] = report_no
    row["status"] = "编写中"
    row["pending"] = True
    row["abnormal"] = False
    rows.append(row)
    return row, ""


def validate_material(audit: dict, material: dict, report: dict) -> dict[str, Any]:
    """检查一套材料是否完整，并让出处、结论、评级互相印证。"""
    checks: list[dict[str, Any]] = []
    sources = _material_sources(material)
    evidence: list[dict[str, Any]] = []

    for src in sources:
        module = str(src.get("module") or "")
        row, error = _resolve_source(module, src)
        if row is None:
            checks.append({"name": "出处存在", "ok": False,
                           "detail": error or f"出处 {module}#{src.get('source_id')} 无法解析"})
            continue
        item = _source_evidence(module, row)
        item["label"] = src.get("label") or f"{module}#{row.get('id')}"
        expected_area = src.get("area")
        actual_area = item.get("area", "")
        if expected_area and actual_area and str(expected_area) != str(actual_area):
            checks.append({"name": "出处海域", "ok": False,
                           "detail": f"{item['label']} 记录海域 {actual_area} 与材料标注 {expected_area} 不一致"})
        evidence.append(item)
        checks.append({"name": "出处存在", "ok": True,
                       "detail": f"{item['label']} 解析到 {module}#{row.get('id')}"})

    if sources:
        checks.append({"name": "材料完整", "ok": True,
                       "detail": f"共 {len(sources)} 条出处"})
    else:
        checks.append({"name": "材料完整", "ok": False,
                       "detail": "材料未附任何监测出处"})

    # 出处必须能落到本报告的评价海域，不能拿别的海域的数据来凑材料。
    report_area = str(report.get("评价海域") or "").strip()
    mismatch = [e for e in evidence
                if report_area and e.get("area") and str(e["area"]) != report_area]
    if report_area and evidence:
        checks.append({
            "name": "出处归属",
            "ok": not mismatch,
            "detail": "全部出处均属于报告评价海域" if not mismatch else
                      "以下出处海域与报告不一致：" + "、".join(
                          f"{e.get('label')}({e.get('area')})" for e in mismatch),
        })

    # 生物多样性依据：由多个出处取平均，不能只看单条口径。
    biodiversity = [e for e in evidence if e.get("module") == "biodiversity_index"]
    shannon_values = [e["shannon"] for e in biodiversity if e.get("shannon") is not None]
    diversity_basis: dict[str, Any] = {"sources": [e for e in biodiversity],
                                        "average_shannon": None, "derived_grade": ""}
    if shannon_values:
        avg = round(sum(shannon_values) / len(shannon_values), 2)
        diversity_basis["average_shannon"] = avg
        diversity_basis["derived_grade"] = _grade_from_shannon(avg)
        checks.append({"name": "多样性依据", "ok": True,
                       "detail": f"{len(shannon_values)} 条评估出处，平均 Shannon {avg} → {diversity_basis['derived_grade']}"})
    else:
        checks.append({"name": "多样性依据", "ok": bool(material.get("legacy")),
                       "detail": "无生物多样性评估出处，旧材料按历史字段复核"})

    stated_grade = _normalise_grade(material.get("环境等级") or report.get("环境等级") or "")
    report_grade = _normalise_grade(report.get("环境等级") or "")
    if stated_grade and report_grade and stated_grade != report_grade:
        checks.append({"name": "评级一致", "ok": False,
                       "detail": f"材料评级 {stated_grade} 与报告评级 {report_grade} 不一致"})
    else:
        checks.append({"name": "评级一致", "ok": bool(stated_grade),
                       "detail": f"材料与报告评级均为 {stated_grade}"})

    derived = diversity_basis["derived_grade"]
    if derived and stated_grade:
        ok = derived == stated_grade
        checks.append({"name": "评级可回算", "ok": ok,
                       "detail": f"出处回算 {derived}，材料评级 {stated_grade}"})
    else:
        checks.append({"name": "评级可回算", "ok": bool(derived and stated_grade),
                       "detail": "缺少可用于回算的多样性出处"})

    # 主要结论必须和材料评级同口径；带等级词的结论不得互相矛盾。
    conclusion = str(material.get("主要结论") or report.get("主要结论") or "")
    report_conclusion = str(report.get("主要结论") or "")
    if report_conclusion and conclusion and conclusion != report_conclusion:
        checks.append({"name": "结论一致", "ok": False,
                       "detail": "材料主要结论与报告原结论不一致"})
    else:
        checks.append({"name": "结论一致", "ok": bool(conclusion),
                       "detail": "材料沿用报告主要结论"})
    mentioned = {g for g in GRADE_ORDER if g in conclusion}
    if mentioned and stated_grade and stated_grade not in mentioned and not (
            stated_grade == "良好" and "良好" in conclusion):
        checks.append({"name": "结论印证评级", "ok": False,
                       "detail": f"结论“{conclusion}”与评级 {stated_grade} 相互矛盾"})
    else:
        checks.append({"name": "结论印证评级", "ok": bool(conclusion and stated_grade),
                       "detail": "结论与评级未发现矛盾"})

    valid = all(c["ok"] for c in checks)
    return {
        "valid": valid,
        "complete": bool(sources),
        "checks": checks,
        "evidence": evidence,
        "diversity_basis": diversity_basis,
        "derived_grade": derived,
        "stated_grade": stated_grade,
    }


def _existing_submission(audit: dict, ref: str) -> dict | None:
    return next((s for s in audit["submissions"] if s.get("submission_ref") == ref), None)


def _report_submission(audit: dict, report_id: int) -> dict | None:
    return next((s for s in audit["submissions"]
                 if int(s.get("report_id", 0)) == report_id), None)


def _material_view(material: dict, audit: dict, report: dict) -> dict:
    validation = validate_material(audit, material, report)
    return {
        "material_id": material["material_id"],
        "report_id": material["report_id"],
        "report_no": material.get("report_no"),
        "version": material.get("version"),
        "status": material.get("status"),
        "origin": material.get("origin"),
        "created_at": material.get("created_at"),
        "created_by": material.get("created_by"),
        "sources": _material_sources(material),
        "主要结论": material.get("主要结论", ""),
        "环境等级": material.get("环境等级", ""),
        "validation": validation,
        "adopted_by": material.get("adopted_by"),
    }


def _qualification(submission: dict) -> dict:
    return dict(submission.get("qualification") or {})


def _issue_receipt(audit: dict, submission: dict, material: dict, report: dict,
                   pending: list[dict]) -> dict:
    validation = validate_material(audit, material, report)
    receipt_no = submission.get("receipt_no")
    if not receipt_no:
        receipt_no = f"RCPT-{_next_value(audit, 'receipt'):04d}"
        submission["receipt_no"] = receipt_no
    receipt = {
        "receipt_no": receipt_no,
        "submission_ref": submission["submission_ref"],
        "report_id": report["id"],
        "report_no": report_number(report),
        "material_id": material["material_id"],
        "version": material.get("version"),
        "adopted_sources": validation["evidence"],
        "diversity_basis": validation["diversity_basis"],
        "主要结论": material.get("主要结论") or report.get("主要结论", ""),
        "环境等级": material.get("环境等级") or report.get("环境等级", ""),
        "cross_checks": validation["checks"],
        "pending_materials": [
            {"material_id": m["material_id"], "version": m.get("version"),
             "status": m.get("status"), "sources": _material_sources(m)}
            for m in pending if m["material_id"] != material["material_id"]
        ],
        "issued_at": _now(),
    }
    audit["receipts"].append(receipt)
    return receipt


def _select_material(audit: dict, submission: dict, report: dict, requested: str | None) -> tuple[dict | None, str]:
    materials = _materials_for_report(audit, int(report["id"]))
    if requested:
        material = _find_material_by_id(audit, requested)
        if material is None or material["material_id"] not in {m["material_id"] for m in materials}:
            return None, f"材料 {requested} 不属于报告 {report_number(report)}"
        validation = validate_material(audit, material, report)
        if not validation["valid"]:
            return None, f"材料 {requested} 未通过交叉验证：{_first_failure(validation)}"
        return material, ""
    candidates: list[tuple[int, dict]] = []
    for material in materials:
        if material.get("status") != MATERIAL_ACCEPTED or material.get("legacy"):
            continue
        validation = validate_material(audit, material, report)
        if validation["valid"]:
            candidates.append((int(material.get("version", 0)), material))
    if not candidates:
        # 已经采用过的材料在复投时仍可复用，保证同一次资格结果稳定。
        adopted = [m for m in materials
                   if m.get("status") == MATERIAL_ADOPTED and not m.get("legacy")]
        if adopted:
            return adopted[0], ""
        legacy = [m for m in materials if m.get("legacy")]
        if legacy:
            return None, ("仅有存量迁移材料，缺少新版编辑器的 B10 材料，"
                          "无法按新口径交叉验证")
        return None, "没有可采用的完整材料"
    # 版本号相同时按材料编号排序，避免复投时选中不同的一套。
    candidates.sort(key=lambda pair: (pair[0], pair[1].get("material_id", "")), reverse=True)
    return candidates[0][1], ""


def _first_failure(validation: dict) -> str:
    for check in validation.get("checks", []):
        if not check["ok"]:
            return check["detail"]
    return "未知原因"


def _apply_qualification(audit: dict, submission: dict, report: dict,
                         requested_material: str | None, issue_receipt: bool) -> dict:
    if submission.get("qualification"):
        return submission
    selected, reason = _select_material(audit, submission, report, requested_material)
    if selected is None:
        submission["status"] = SUBMISSION_NOT_AUDITABLE
        submission["qualification"] = {
            "qualification_id": f"Q-{submission['submission_ref']}",
            "ok": False,
            "reason": reason,
            "checks": [],
            "material_id": None,
            "evaluated_at": _now(),
        }
        return submission
    validation = validate_material(audit, selected, report)
    pending = [m for m in _materials_for_report(audit, int(report["id"]))
               if m["material_id"] != selected["material_id"]
               and m.get("status") == MATERIAL_ACCEPTED]
    submission["material_id"] = selected["material_id"]
    submission["status"] = SUBMISSION_RECEIPTED
    submission["adopted_material_id"] = selected["material_id"]
    submission["qualification"] = {
        "qualification_id": f"Q-{submission['submission_ref']}",
        "ok": True,
        "reason": "",
        "material_id": selected["material_id"],
        "version": selected.get("version"),
        "derived_grade": validation["derived_grade"],
        "stated_grade": validation["stated_grade"],
        "checks": validation["checks"],
        "diversity_basis": validation["diversity_basis"],
        "pending_material_ids": [m["material_id"] for m in pending],
        "evaluated_at": _now(),
    }
    selected["status"] = MATERIAL_ADOPTED
    selected["adopted_by"] = submission["submission_ref"]
    selected["adopted_at"] = _now()
    if issue_receipt and not submission.get("receipt_no"):
        _issue_receipt(audit, submission, selected, report, pending)
    return submission


def _source_whereabouts(audit: dict, report: dict) -> list[dict]:
    """每条新出处最终落在哪套材料、是否被采用，回切后仍能反查。"""
    result: list[dict] = []
    for material in _materials_for_report(audit, int(report["id"])):
        for source in _material_sources(material):
            result.append({
                "module": source.get("module"),
                "source_id": source.get("source_id"),
                "label": source.get("label"),
                "material_id": material["material_id"],
                "version": material.get("version"),
                "material_status": material.get("status"),
                "adopted": material.get("status") == MATERIAL_ADOPTED,
                "adopted_by": material.get("adopted_by"),
            })
    return result


def submission_view(audit: dict, submission: dict) -> dict:
    report = store.find(REPORT_MODULE, int(submission["report_id"]))
    audit = _init_audit(audit)
    if report is not None:
        ensure_report_number(report)
    receipts = [r for r in audit["receipts"]
                if r.get("submission_ref") == submission["submission_ref"]]
    return {
        "submission_ref": submission["submission_ref"],
        "report_id": submission["report_id"],
        "report_no": report_number(report) if report else submission.get("report_no"),
        "client": submission.get("client"),
        "status": submission.get("status"),
        "epoch": submission.get("epoch"),
        "material_id": submission.get("material_id"),
        "adopted_material_id": submission.get("adopted_material_id"),
        "receipt_no": submission.get("receipt_no"),
        "qualification": _qualification(submission),
        "receipts": receipts,
        "source_whereabouts": _source_whereabouts(audit, report) if report else [],
        "report_fields": {
            key: report.get(key) for key in (
                "id", "报告编号", "报告标题", "监测周期", "评价海域", "环境等级",
                "主要结论", "编制人", "报告状态", "备注说明", "status",
            )
        } if report else {},
        "migration_status": audit["migration"].get("status"),
    }


def add_material(audit: dict, *, report_no: str | None = None, report_id: int | None = None,
                 sources: Iterable[dict], conclusion: str = "", rating: str = "",
                 origin: str = "新版编辑器", created_by: str = "", version: int | None = None,
                 client_key: str | None = None, values: dict | None = None) -> tuple[dict | None, str]:
    audit = _init_audit(audit)
    if audit["migration"].get("status") != MIGRATION_RUNNING:
        return None, f"迁移当前为{audit['migration'].get('status')}，暂不受理新材料"
    report, error = resolve_report(audit, report_no=report_no, report_id=report_id,
                                   values=values, allow_create=False)
    if report is None:
        return None, error
    ensure_report_number(report)
    payload_sources = list(sources or [])
    if not payload_sources:
        return None, "材料至少需要一条监测出处"
    normalized: list[dict[str, Any]] = []
    for source in payload_sources:
        if not isinstance(source, dict):
            return None, "出处格式不正确"
        module = str(source.get("module") or "")
        row, error = _resolve_source(module, source)
        if row is None:
            return None, error
        normalized.append({
            "module": module,
            "source_id": int(source.get("source_id", source.get("id"))),
            "label": source.get("label") or f"{module}#{row.get('id')}",
            "area": source.get("area") or _source_evidence(module, row).get("area", ""),
        })
    signature = tuple(sorted((s["module"], s["source_id"]) for s in normalized))
    materials = _materials_for_report(audit, int(report["id"]))
    if client_key:
        for material in materials:
            if material.get("client_key") == client_key:
                return _material_view(material, audit, report), ""
    if version is None:
        for material in materials:
            if _material_signature(material) == signature and material.get("status") == MATERIAL_ACCEPTED:
                return _material_view(material, audit, report), ""
        version = max((int(m.get("version", 0)) for m in materials), default=0) + 1
    else:
        version = int(version)
        if any(int(m.get("version", 0)) == version for m in materials):
            return None, f"报告 {report_number(report)} 已存在版本 {version}"
    material = {
        "material_id": f"MAT-{_next_value(audit, 'material'):04d}",
        "report_id": report["id"],
        "report_no": report_number(report),
        "version": version,
        "status": MATERIAL_ACCEPTED,
        "origin": origin,
        "created_by": created_by or "复核员",
        "created_at": _now(),
        "client_key": client_key,
        "sources": normalized,
        "主要结论": conclusion or report.get("主要结论", ""),
        "环境等级": rating or report.get("环境等级", ""),
        "legacy": False,
    }
    validation = validate_material(audit, material, report)
    material["validation"] = {k: validation[k] for k in ("valid", "complete", "checks")}
    audit["materials"].append(material)
    return _material_view(material, audit, report), ""


def migrate_stock(audit: dict, report_nos: Iterable[str] | None = None) -> dict:
    """把存量报告一次性迁成 v1 材料；原字段原样保留，重复调用不会重登记。"""
    audit = _init_audit(audit)
    targets: list[dict] = []
    if report_nos:
        for no in report_nos:
            row, _ = resolve_report(audit, report_no=no, allow_create=False)
            if row is not None:
                targets.append(row)
    else:
        targets = list(store.rows(REPORT_MODULE))
    migrated, skipped = [], []
    for report in targets:
        ensure_report_number(report)
        row_id = int(report["id"])
        if any(m.get("legacy") for m in _materials_for_report(audit, row_id)):
            skipped.append(report_number(report))
            continue
        if any(int(m.get("report_id", 0)) == row_id for m in audit["materials"]):
            skipped.append(report_number(report))
            continue
        # 从既有跨模块记录里提取真实出处，而不是凭空造一条来源。
        sources: list[dict] = []
        area = str(report.get("评价海域") or "")
        for module in SOURCE_MODULES:
            fields = SOURCE_MODULES[module]
            for row in store.rows(module):
                if area and str(row.get(fields[0], "")) == area:
                    sources.append({"module": module, "source_id": int(row["id"]),
                                    "label": f"{module}#{row['id']}", "area": area})
                    break
        material = {
            "material_id": f"MAT-{_next_value(audit, 'material'):04d}",
            "report_id": row_id,
            "report_no": report_number(report),
            "version": 1,
            "status": MATERIAL_ARCHIVED,
            "origin": "存量迁移",
            "created_by": "系统迁移",
            "created_at": _now(),
            "client_key": f"legacy:{report_number(report)}",
            "sources": sources,
            "主要结论": report.get("主要结论", ""),
            "环境等级": report.get("环境等级", ""),
            "legacy": True,
        }
        validation = validate_material(audit, material, report)
        material["validation"] = {k: validation[k] for k in ("valid", "complete", "checks")}
        audit["materials"].append(material)
        # 只记录迁移前的原字段快照，不修改报告本身。
        audit["preserved_fields"][report_number(report)] = {
            key: report.get(key) for key in (
                "报告标题", "监测周期", "评价海域", "环境等级",
                "主要结论", "编制人", "报告状态", "备注说明",
            )
        }
        # 迁移时已经审定/发布的存量报告，补一张历史归档回执：
        # 保留原结论、原评级，后续回查和发布不再被"缺回执"挡住。
        if report.get("status") in ("已审定", "已发布"):
            receipt_no = f"RCPT-{_next_value(audit, 'receipt'):04d}"
            audit["receipts"].append({
                "receipt_no": receipt_no,
                "submission_ref": f"legacy:{report_number(report)}",
                "report_id": row_id,
                "report_no": report_number(report),
                "material_id": material["material_id"],
                "version": 1,
                "adopted_sources": validation["evidence"],
                "diversity_basis": validation["diversity_basis"],
                "主要结论": report.get("主要结论", ""),
                "环境等级": report.get("环境等级", ""),
                "cross_checks": validation["checks"],
                "pending_materials": [],
                "archived": True,
                "issued_at": _now(),
            })
        migrated.append({"report_no": report_number(report), "material_id": material["material_id"],
                         "sources": len(sources)})
    audit["migration"]["stock_migrated_at"] = _now()
    return {"migrated": migrated, "skipped": skipped,
            "migration_status": audit["migration"].get("status")}


def submit(audit: dict, *, report_no: str, values: dict | None = None, report_id: int | None = None,
           client: str = "旧工作台", submission_ref: str | None = None,
           material_id: str | None = None, defer_receipt: bool = True,
           created_by: str = "") -> tuple[dict | None, str]:
    audit = _init_audit(audit)
    values = values or {}
    ref = str(submission_ref or report_no or "").strip()
    if not ref:
        return None, "缺少送审编号"
    existing = _existing_submission(audit, ref)
    if existing is not None:
        # 复投：原样返回同一次资格结果，绝不重建报告或新增材料。
        return submission_view(audit, existing), ""
    report, error = resolve_report(audit, report_no=report_no, report_id=report_id,
                                   values=values, allow_create=True)
    if report is None:
        return None, error
    ensure_report_number(report)
    report_id_int = int(report["id"])
    prior = _report_submission(audit, report_id_int)
    if prior is not None and prior.get("submission_ref") != ref:
        return None, (f"报告 {report_number(report)} 已由送审 {prior['submission_ref']} 受理，"
                      "不能另起一条送审")
    if report.get("status") in ("已审定", "已发布") and prior is None:
        return None, (f"报告 {report_number(report)} 已{report['status']}，"
                      "没有可复投的送审记录，不重新受理")
    epoch = int(audit["migration"].get("epoch", 1))
    submission = {
        "submission_ref": ref,
        "report_id": report_id_int,
        "report_no": report_number(report),
        "client": client,
        "status": SUBMISSION_PENDING,
        "epoch": epoch,
        "requested_material_id": material_id,
        "material_id": None,
        "adopted_material_id": None,
        "receipt_no": None,
        "qualification": {},
        "created_at": _now(),
        "created_by": created_by or ("编制人" if client.startswith("旧") else "复核员"),
        "defer_receipt": defer_receipt,
    }
    audit["submissions"].append(submission)
    report["status"] = "已提交"
    report["pending"] = True
    return submission_view(audit, submission), ""


def continue_submission(audit: dict, ref: str, *, material_id: str | None = None,
                        issue_receipt: bool = True) -> tuple[dict | None, str]:
    audit = _init_audit(audit)
    submission = _existing_submission(audit, ref)
    if submission is None:
        return None, f"送审 {ref} 不存在"
    if submission.get("qualification"):
        # 已经完成资格判定；重复继续只回放同一次结果。
        return submission_view(audit, submission), ""
    report = store.find(REPORT_MODULE, int(submission["report_id"]))
    if report is None:
        return None, f"报告 {submission['report_id']} 不存在或已归档"
    requested = material_id or submission.get("requested_material_id")
    _apply_qualification(audit, submission, report, requested, issue_receipt)
    if submission["qualification"]["ok"]:
        return submission_view(audit, submission), ""
    return submission_view(audit, submission), submission["qualification"].get("reason", "")


def issue_receipt(audit: dict, ref: str) -> tuple[dict | None, str]:
    audit = _init_audit(audit)
    submission = _existing_submission(audit, ref)
    if submission is None:
        return None, f"送审 {ref} 不存在"
    if submission.get("receipt_no"):
        receipt = next((r for r in audit["receipts"]
                        if r.get("receipt_no") == submission["receipt_no"]), None)
        return receipt, ""
    if not submission.get("qualification"):
        return None, "尚未完成资格判定，不能出回执"
    qualification = submission["qualification"]
    if not qualification.get("ok"):
        return None, f"送审未通过资格判定：{qualification.get('reason')}"
    report = store.find(REPORT_MODULE, int(submission["report_id"]))
    material = _find_material_by_id(audit, qualification["material_id"])
    if report is None or material is None:
        return None, "资格结果缺少报告或材料"
    pending = [m for m in _materials_for_report(audit, int(report["id"]))
               if m["material_id"] != material["material_id"]
               and m.get("status") == MATERIAL_ACCEPTED]
    receipt = _issue_receipt(audit, submission, material, report, pending)
    return receipt, ""


def receipt_for(audit: dict, receipt_no: str) -> dict | None:
    audit = _init_audit(audit)
    return next((r for r in audit["receipts"] if r.get("receipt_no") == receipt_no), None)


def effective_receipt(audit: dict, report_id: int) -> dict | None:
    """审定/发布时按报告回查有效回执。"""
    audit = _init_audit(audit)
    for submission in audit["submissions"]:
        if int(submission.get("report_id", 0)) != report_id:
            continue
        if submission.get("receipt_no"):
            receipt = receipt_for(audit, submission["receipt_no"])
            if receipt:
                return receipt
    # 存量迁移时已审定/已发布的报告没有送审记录，直接按报告查归档回执。
    archived = [r for r in audit["receipts"]
                if int(r.get("report_id", 0)) == report_id and r.get("archived")]
    return archived[-1] if archived else None


def report_overview(audit: dict, report: dict) -> dict:
    audit = _init_audit(audit)
    ensure_report_number(report)
    materials = [_material_view(m, audit, report)
                 for m in _materials_for_report(audit, int(report["id"]))]
    submissions = [submission_view(audit, s) for s in audit["submissions"]
                   if int(s.get("report_id", 0)) == int(report["id"])]
    receipts = [r for r in audit["receipts"] if int(r.get("report_id", 0)) == int(report["id"])]
    adopted = [m for m in materials if m["status"] == MATERIAL_ADOPTED]
    return {
        "report_id": report["id"],
        "report_no": report_number(report),
        "fields": {key: report.get(key) for key in (
            "报告标题", "监测周期", "评价海域", "环境等级",
            "主要结论", "编制人", "报告状态", "备注说明", "status",
        )},
        "materials": materials,
        "submissions": submissions,
        "receipts": receipts,
        "source_whereabouts": _source_whereabouts(audit, report),
        "auditable": bool(adopted) and any(s.get("status") == SUBMISSION_RECEIPTED for s in submissions),
        "adopted_material_id": adopted[0]["material_id"] if adopted else None,
        "pending_materials": [m["material_id"] for m in materials
                              if m["status"] == MATERIAL_ACCEPTED],
        "migration_status": audit["migration"].get("status"),
    }


def set_migration(audit: dict, action: str) -> tuple[dict | None, str]:
    audit = _init_audit(audit)
    mapping = {"pause": MIGRATION_PAUSED, "resume": MIGRATION_RUNNING,
               "rollback": MIGRATION_ROLLED_BACK}
    if action not in mapping:
        return None, f"未知迁移动作：{action}"
    target = mapping[action]
    if audit["migration"].get("status") == target:
        return dict(audit["migration"]), ""
    audit["migration"]["status"] = target
    audit["migration"]["epoch"] = int(audit["migration"].get("epoch", 1)) + (1 if action == "rollback" else 0)
    audit["migration"]["updated_at"] = _now()
    audit["migration"]["last_action"] = action
    return dict(audit["migration"]), ""


def status_snapshot(audit: dict) -> dict:
    audit = _init_audit(audit)
    return {
        "migration": dict(audit["migration"]),
        "materials": len(audit["materials"]),
        "by_material_status": {
            status: sum(1 for m in audit["materials"] if m.get("status") == status)
            for status in (MATERIAL_ACCEPTED, MATERIAL_ADOPTED, MATERIAL_ARCHIVED)
        },
        "submissions": len(audit["submissions"]),
        "receipts": len(audit["receipts"]),
    }
