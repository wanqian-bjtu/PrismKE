"""Sequential review orchestration; each item keeps its existing transaction boundary."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal, cast

from filelock import FileLock

from src.core.ids import stable_id
from src.domain import ReviewDecision
from src.domain.review_batches import ReviewBatchItem, ReviewBatchRequest

if TYPE_CHECKING:
    from src.workflow.service import PrismKEService

logger = logging.getLogger(__name__)


def item_request_id(run_id: str, request: ReviewBatchRequest, task_id: str) -> str:
    return stable_id("batch-item", run_id, request.kind, request.request_id, task_id)


def known_item_error(error: Exception) -> str | None:
    text = str(error)
    patterns = {
        "stale review version": "STALE_REVIEW_VERSION",
        "already been resolved": "REVIEW_ALREADY_RESOLVED",
        "not one of the review candidates": "REVIEW_LINK_UNAVAILABLE",
        "selected canonical entity is unavailable": "REVIEW_LINK_UNAVAILABLE",
        "proposed entity unavailable": "REVIEW_LINK_UNAVAILABLE",
        "VISUAL_REVIEW_VERSION_CONFLICT": "STALE_REVIEW_VERSION",
        "VISUAL_REVIEW_ALREADY_RESOLVED": "REVIEW_ALREADY_RESOLVED",
        "VISUAL_REVIEW_TARGET_ENTITY_UNRESOLVED": "VISUAL_REVIEW_TARGET_ENTITY_UNRESOLVED",
        "VISUAL_REVIEW_SUBJECT_UNRESOLVED": "VISUAL_REVIEW_SUBJECT_UNRESOLVED",
    }
    return next((code for match, code in patterns.items() if match in text), None)


async def submit_review_batch(
    service: PrismKEService, run_id: str, request: ReviewBatchRequest
) -> dict[str, Any]:
    repository = service.reviews.repository
    service.reviews.compatible(service.show_run(run_id))
    locks = service.settings.runtime_dir / "review-batch-locks"
    locks.mkdir(parents=True, exist_ok=True)
    # No outer run lock: the existing single-item services acquire it themselves.
    with FileLock(str(locks / f"{stable_id('batch', run_id, request.request_id)}.lock"), timeout=0):
        repository.start_batch(run_id, request.request_id, request.model_dump(mode="json"))
        results: list[dict[str, Any]] = []
        interrupted = False
        for item in request.items:
            result: dict[str, Any] = {
                "task_id": item.task_id,
                "status": "not_attempted",
                "version": None,
                "error_code": "BATCH_INTERRUPTED" if interrupted else "",
            }
            if not interrupted:
                try:
                    previous = repository.batch_item(run_id, request.request_id, item.task_id)
                    if previous is not None:
                        results.append(previous)
                        continue
                    result = await apply_item(service, run_id, request, item)
                    repository.save_batch_item(run_id, request.request_id, item.task_id, result)
                except Exception as error:
                    code = known_item_error(error)
                    if code:
                        try:
                            latest = service.show_run(run_id)
                            tasks = (
                                latest.visual_review_tasks
                                if request.kind == "visual"
                                else latest.entity_review_tasks
                                if request.kind == "entity"
                                else latest.review_tasks
                            )
                            current = next((t for t in tasks if t.id == item.task_id), None)
                            result.update(
                                status="failed",
                                error_code=code,
                                version=current.version if current else None,
                            )
                            repository.save_batch_item(
                                run_id, request.request_id, item.task_id, result
                            )
                        except Exception:
                            code = None
                    if code is None:
                        # Do not persist an uncertain outcome: a deterministic item request
                        # recovers its original event when the exact batch is retried.
                        interrupted = True
                        result.update(status="not_attempted", error_code="BATCH_ITEM_UNCERTAIN")
                        logger.exception("Review batch interrupted: %s", request.request_id)
            results.append(result)
        counts = {
            key: sum(r["status"] == key for r in results)
            for key in ("succeeded", "failed", "skipped", "not_attempted")
        }
        return {
            "run_id": run_id,
            "request_id": request.request_id,
            "kind": request.kind,
            "interrupted": interrupted,
            "counts": counts,
            "results": results,
        }


async def apply_item(
    service: PrismKEService, run_id: str, request: ReviewBatchRequest, item: ReviewBatchItem
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "task_id": item.task_id,
        "status": "failed",
        "version": None,
        "error_code": "",
    }
    await service.reviews.recover(run_id)
    state = service.show_run(run_id)
    tasks = (
        state.visual_review_tasks
        if request.kind == "visual"
        else state.entity_review_tasks
        if request.kind == "entity"
        else state.review_tasks
    )
    task: Any = next((t for t in tasks if t.id == item.task_id), None)
    rid = item_request_id(run_id, request, item.task_id)
    prior: Any = (
        next((e for e in state.visual_review_events if e.request_id == rid), None)
        if request.kind == "visual"
        else service.reviews.repository.request(run_id, rid)
    )
    if prior is not None:
        result.update(
            status="succeeded",
            version=(prior.resulting_version if request.kind == "visual" else prior.version),
        )
        return result
    if task is None:
        result["error_code"] = "REVIEW_TASK_NOT_FOUND"
        return result
    result["version"] = task.version
    if task.status != "pending":
        result.update(status="skipped", error_code="REVIEW_ALREADY_RESOLVED")
        return result
    if service.executions.view(run_id)["active"]:
        result["error_code"] = "EXECUTION_BUSY"
        return result
    if task.version != item.expected_version:
        result["error_code"] = "STALE_REVIEW_VERSION"
        return result
    if request.kind == "entity":
        if task.mention_id is None:
            result["error_code"] = "REVIEW_OPERATION_UNSUPPORTED"
            return result
        if request.action == "link" and request.selected_entity_id not in {
            c.entity_id for c in task.candidates
        }:
            result["error_code"] = "REVIEW_LINK_UNAVAILABLE"
            return result
        updated = await service.review_entity(
            run_id,
            task.id,
            cast(Literal["link", "create", "reject", "defer"], request.action),
            request.selected_entity_id,
            request.reviewer,
            request.reason,
            item.expected_version,
            rid,
        )
        current: Any = next(t for t in updated.entity_review_tasks if t.id == task.id)
    elif request.kind == "claim":
        detail = service.claim_review_detail(run_id, task.id)
        if request.action not in detail.get("allowed_actions", ["approve", "reject", "defer"]):
            result["error_code"] = "REVIEW_ACTION_NOT_ALLOWED"
            return result
        updated = await service.review(
            run_id,
            task.claim_id,
            ReviewDecision(request.action),
            request.reviewer,
            request.reason,
            item.expected_version,
            rid,
        )
        current = next(t for t in updated.review_tasks if t.id == task.id)
    else:
        updated = await service.review_visual(
            run_id,
            task.id,
            cast(Literal["approve", "reject", "defer"], request.action),
            request.reviewer,
            request.reason,
            rid,
            item.expected_version,
        )
        current = next(t for t in updated.visual_review_tasks if t.id == task.id)
    result.update(status="succeeded", version=current.version)
    return result
