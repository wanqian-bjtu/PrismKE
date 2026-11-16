"""Audited dimension completion using immutable original evidence blobs."""

from __future__ import annotations

from io import BytesIO
from typing import TYPE_CHECKING, Any

import pymupdf
from PIL import Image

from src.core.ids import stable_id
from src.domain import (
    EvidenceRef,
    ValidationAction,
    ValidationCorrectionEvent,
    ValidationReviewDecision,
    WorkflowState,
)
from src.governance.validation.service import ValidationService

if TYPE_CHECKING:
    from src.workflow.service import PrismKEService

ACTION: ValidationAction = "repair_evidence_dimensions"
EVIDENCE_CODES = {"INVALID_EVIDENCE", "INVALID_EVIDENCE_LOCATION"}


def dimension_actions(state: WorkflowState, issues: list[Any]) -> list[ValidationAction]:
    if state.document is None or not issues or state.graph_commit or state.revision:
        return []
    refs = {ref.id: ref for ref in state.document.evidence}
    eligible = any(
        issue.stage == "evidence"
        and issue.code in EVIDENCE_CODES
        and issue.status in {"open", "deferred"}
        and any(
            eid in refs
            and refs[eid].bbox is not None
            and refs[eid].coordinate_space is not None
            and (refs[eid].canvas_width is None or refs[eid].canvas_height is None)
            for eid in issue.evidence_ids
        )
        for issue in issues
    )
    return [ACTION] if eligible else []


def _remap(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, str):
        return ids.get(value, value)
    if isinstance(value, list):
        return [_remap(item, ids) for item in value]
    if isinstance(value, dict):
        return {key: _remap(item, ids) for key, item in value.items()}
    return value


def project_dimensions(state: WorkflowState, replacements: dict[str, EvidenceRef]) -> WorkflowState:
    """Update live references while leaving original candidates and audit events intact."""

    ids = {old: new.id for old, new in replacements.items()}
    payload = state.model_dump(mode="json")
    for key in (
        "document",
        "candidates",
        "text_candidates",
        "visual_candidates",
        "extracted_entities",
        "candidate_attributes",
        "candidate_events",
        "alignment_records",
        "entities",
        "claims",
        "conflicts",
        "media_contents",
        "media_occurrences",
        "candidate_media_relations",
        "candidate_visual_assertions",
        "media_relations",
        "visual_assertions",
    ):
        if key in payload:
            payload[key] = _remap(payload[key], ids)
    assert state.document is not None
    payload["document"]["evidence"] = [
        replacements.get(ref.id, ref).model_dump(mode="json") for ref in state.document.evidence
    ]
    result = payload.get("extraction_result")
    if result:
        assert state.extraction_result is not None
        for key in result:
            if key not in {"validation_issues", "review_events"}:
                result[key] = _remap(result[key], ids)
        if "evidence" in result:
            result["evidence"] = [
                replacements.get(ref.id, ref).model_dump(mode="json")
                for ref in state.extraction_result.evidence
            ]
    return WorkflowState.model_validate(payload)


async def preview_dimensions(
    service: PrismKEService,
    state: WorkflowState,
    issue_ids: list[str],
    replacement: dict[str, Any] | None,
    expected_version: int | None,
) -> dict[str, Any]:
    if state.status not in {"awaiting_review", "completed"} or state.document is None:
        raise ValueError("evidence repair requires a parsed, inactive run")
    if state.graph_commit or state.revision:
        raise ValueError("evidence repair cannot change a prepared or committed graph")
    if service.executions.view(state.run_id)["active"]:
        raise ValueError("evidence repair requires an inactive execution")
    if expected_version is not None and expected_version != state.validation_version:
        raise ValueError("stale validation candidate version")
    if replacement:
        raise ValueError(
            "evidence dimensions are read from the original blob, not supplied manually"
        )
    issues = [item for item in state.validation.issues if item.id in set(issue_ids)]
    if (
        not issue_ids
        or len(issues) != len(set(issue_ids))
        or any(item.status not in {"open", "deferred"} for item in issues)
    ):
        raise ValueError("validation issue already handled or unavailable")
    if len({(item.target_type, item.target_id) for item in issues}) != 1:
        raise ValueError("validation issues must belong to one object")
    if not dimension_actions(state, issues):
        raise ValueError("evidence dimensions are unavailable for automatic completion")
    refs = {ref.id: ref for ref in state.document.evidence}
    updates: dict[str, EvidenceRef] = {}
    selected = {eid for item in issues for eid in item.evidence_ids}
    for eid in sorted(selected):
        ref = refs.get(eid)
        if ref is None or ref.document_id != state.document.id:
            raise ValueError("evidence does not belong to the current document")
        if ref.bbox is None or (ref.canvas_width is not None and ref.canvas_height is not None):
            continue
        if ref.coordinate_space is None:
            raise ValueError("evidence coordinate space is missing and cannot be inferred")
        stored = await service.evidence_store.get(eid)
        if stored != ref or not await service.evidence_store.verify(eid):
            raise ValueError("evidence metadata or blob integrity verification failed")
        content = await service.evidence_store.get_blob(ref.source_hash)
        if ref.coordinate_space == "pdf_points":
            with pymupdf.open(stream=content, filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
                if ref.page_number is None or not 1 <= ref.page_number <= len(pdf):
                    raise ValueError("evidence page number is invalid")
                page = pdf[ref.page_number - 1]
                width, height = float(page.rect.width), float(page.rect.height)
        else:
            with Image.open(BytesIO(content)) as image:
                width, height = image.size
        if (ref.canvas_width is not None and ref.canvas_width != width) or (
            ref.canvas_height is not None and ref.canvas_height != height
        ):
            raise ValueError("existing evidence dimensions disagree with the original blob")
        updated = ref.model_copy(
            update={
                "id": stable_id("ev", ref.id, "canvas-dimensions", width, height),
                "canvas_width": width,
                "canvas_height": height,
            }
        )
        error = ValidationService.location_error(updated, state.document)
        if error or await ValidationService.physical_location_error(
            updated, service.evidence_store
        ):
            raise ValueError("evidence location remains invalid after dimension completion")
        updates[eid] = updated
    if not updates:
        raise ValueError("no missing evidence dimensions to complete")
    projected = project_dimensions(state, updates)
    assert projected.document is not None
    projected_refs = {ref.id: ref for ref in projected.document.evidence}
    ids = {old: new.id for old, new in updates.items()}
    resolved = []
    for item in state.validation.issues:
        if item.status not in {"open", "deferred"} or item.code not in EVIDENCE_CODES:
            continue
        if item.stage != "evidence" or not set(item.evidence_ids).intersection(updates):
            continue
        valid = True
        for eid in item.evidence_ids:
            ref = projected_refs.get(ids.get(eid, eid))
            if (
                ref is None
                or not await service.evidence_store.verify(eid)
                or ValidationService.location_error(ref, projected.document)
            ):
                valid = False
                break
            if await ValidationService.physical_location_error(ref, service.evidence_store):
                valid = False
                break
        if valid:
            resolved.append(item.id)
    selected_remaining = [
        item.model_dump(mode="json") for item in issues if item.id not in resolved
    ]
    return {
        "run_id": state.run_id,
        "target_id": issues[0].target_id,
        "target_type": issues[0].target_type,
        "issue_ids": list(issue_ids),
        "action": ACTION,
        "replacement": {},
        "before": {"evidence": [refs[eid].model_dump(mode="json") for eid in updates]},
        "after": {
            "evidence": [ref.model_dump(mode="json") for ref in updates.values()],
            "resolved_issue_ids": resolved,
        },
        "resolved_issue_ids": resolved,
        "remaining_issues": selected_remaining,
        "remaining_issue_count": len(selected_remaining),
        "can_apply": bool(resolved),
        "validation_version": state.validation_version,
    }


async def apply_dimensions(
    service: PrismKEService,
    state: WorkflowState,
    preview: dict[str, Any],
    reviewer: str,
    reason: str,
    request_id: str,
    expected_version: int,
) -> WorkflowState:
    replacements = {
        old["id"]: EvidenceRef.model_validate(new)
        for old, new in zip(
            preview["before"]["evidence"], preview["after"]["evidence"], strict=True
        )
    }
    projected = project_dimensions(state, replacements)
    ids = {old: new.id for old, new in replacements.items()}
    for issue in projected.validation.issues:
        if issue.id in preview["resolved_issue_ids"]:
            issue.status = "repaired"
            issue.evidence_ids = [ids.get(eid, eid) for eid in issue.evidence_ids]
            issue.allowed_actions = []
    projected.validation = ValidationService.merge(
        projected.validation, [], passed_count=projected.validation.passed_count
    )
    projected.validation_version += 1
    event = ValidationCorrectionEvent(
        id=stable_id("validation-correction", state.run_id, request_id),
        run_id=state.run_id,
        target_id=preview["target_id"],
        issue_ids=preview["issue_ids"],
        action=ACTION,
        replacement={},
        before=preview["before"],
        after=preview["after"],
        reviewer=reviewer,
        reason=reason,
        request_id=request_id,
        expected_version=expected_version,
        applied_version=projected.validation_version,
    )
    projected.validation_corrections.append(event)
    projected.validation_decisions.extend(
        ValidationReviewDecision(
            issue_id=iid,
            target_id=preview["target_id"],
            action=ACTION,
            reviewer=reviewer,
            comment=reason,
            request_id=request_id,
            expected_version=expected_version,
        )
        for iid in preview["issue_ids"]
    )
    if projected.extraction_result:
        projected.extraction_result.validation_issues = projected.validation.issues
    for ref in replacements.values():
        await service.evidence_store.put_ref(ref)
    workflow = service.review_workflow(projected)
    if not await workflow.record_evidence_repair(projected):
        raise ValueError("checkpoint unavailable for evidence repair")
    service.audit.record("validation_correction", event.id, event.model_dump(mode="json"))
    return projected
