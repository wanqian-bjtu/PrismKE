"""Batch reviews preserve each item's guards, audit event and retry identity."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_review_workspace import paused_source

from src.api import create_app
from src.core.settings import Settings
from src.domain import (
    CandidateMediaRelation,
    MediaRelationType,
    TaskMode,
    VisualReviewTask,
    WorkflowState,
)
from src.domain.review_batches import ReviewBatchRequest
from src.workflow import PrismKEService
from src.workflow.review_batches import submit_review_batch
from src.workflow.service import PIPELINE_VERSION


def command(kind="visual", action="approve", ids=None, **changes):
    payload = {
        "kind": kind,
        "action": action,
        "reviewer": "tester",
        "reason": "evidence checked",
        "request_id": "batch-1",
        "items": [{"task_id": tid, "expected_version": 0} for tid in (ids or ["v1", "v2"])],
    }
    payload.update(changes)
    return ReviewBatchRequest.model_validate(payload)


def visual_fixture(tmp_path: Path, unresolved=False):
    service = PrismKEService(Settings(_env_file=None, runtime_dir=tmp_path))
    candidates = [
        CandidateMediaRelation(
            id=f"candidate:{i}",
            occurrence_id=f"occurrence:{i}",
            relation_type=MediaRelationType.DEPICTS,
            target_entity_id=None if unresolved and i == 2 else "entity:product",
            target_mention_id="mention:unresolved" if unresolved and i == 2 else None,
            evidence_ids=["evidence:product"],
            confidence=0.9,
        )
        for i in range(1, 4)
    ]
    tasks = [
        VisualReviewTask(
            id=f"v{i}",
            run_id="run:batch",
            target_type="media_relation",
            target_id=f"candidate:{i}",
            reasons=["human_review_required"],
        )
        for i in range(1, 4)
    ]
    state = WorkflowState(
        run_id="run:batch",
        input_path="sample.png",
        schema_path="schema.yaml",
        task_mode=TaskMode.ENTITY_EXTRACTION,
        status="awaiting_review",
        pipeline_version=PIPELINE_VERSION,
        candidate_media_relations=candidates,
        visual_review_tasks=tasks,
    )
    service.runs.save(state)
    return service, state


@pytest.mark.asyncio
async def test_visual_partial_failure_replay_and_new_batch_retry(tmp_path):
    service, state = visual_fixture(tmp_path, unresolved=True)
    req = command(ids=["v1", "v2", "foreign-task"])
    result = await submit_review_batch(service, state.run_id, req)
    assert result["counts"] == {"succeeded": 1, "failed": 2, "skipped": 0, "not_attempted": 0}
    assert result["results"][1]["error_code"] == "VISUAL_REVIEW_TARGET_ENTITY_UNRESOLVED"
    assert result["results"][2]["error_code"] == "REVIEW_TASK_NOT_FOUND"
    first = service.show_run(state.run_id)
    assert len(first.visual_review_events) == 1
    assert await service.graph_store.list_claims() == []
    assert await submit_review_batch(service, state.run_id, req) == result
    assert len(service.show_run(state.run_id).visual_review_events) == 1
    with pytest.raises(ValueError, match="REQUEST_CONFLICT"):
        await submit_review_batch(
            service, state.run_id, req.model_copy(update={"reason": "different reason"})
        )
    # Failed items can be deliberately rejected in a new batch without replaying successes.
    retried = await submit_review_batch(
        service, state.run_id, command(action="reject", ids=["v2"], request_id="batch-2")
    )
    assert retried["counts"]["succeeded"] == 1
    assert service.show_run(state.run_id).visual_review_tasks[1].decision == "reject"
    await service.close()


@pytest.mark.asyncio
async def test_versions_skip_and_defer(tmp_path):
    service, state = visual_fixture(tmp_path)
    result = await submit_review_batch(service, state.run_id, command(action="defer", ids=["v1"]))
    assert result["counts"]["succeeded"] == 1
    assert service.show_run(state.run_id).visual_review_tasks[0].status == "pending"
    stale = await submit_review_batch(
        service, state.run_id, command(ids=["v1", "v2"], request_id="stale")
    )
    assert stale["results"][0]["error_code"] == "STALE_REVIEW_VERSION"
    assert stale["results"][1]["status"] == "succeeded"
    skip = await submit_review_batch(service, state.run_id, command(ids=["v2"], request_id="skip"))
    assert skip["counts"]["skipped"] == 1
    await service.close()


@pytest.mark.asyncio
async def test_interrupted_save_restart_recovers_each_event_once(tmp_path, monkeypatch):
    service, state = visual_fixture(tmp_path)
    audit = service.audit.record
    count = 0

    def fail_second(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise OSError("simulated storage fault after persistence")
        return audit(*args, **kwargs)

    monkeypatch.setattr(service.audit, "record", fail_second)
    req = command(ids=["v1", "v2", "v3"])
    first = await submit_review_batch(service, state.run_id, req)
    assert first["interrupted"]
    assert first["counts"]["succeeded"] == 1
    assert first["counts"]["not_attempted"] == 2
    assert len(service.show_run(state.run_id).visual_review_events) == 2
    await service.close()
    restarted = PrismKEService(Settings(_env_file=None, runtime_dir=tmp_path))
    final = await submit_review_batch(restarted, state.run_id, req)
    assert final["counts"]["succeeded"] == 3 and not final["interrupted"]
    assert len(restarted.show_run(state.run_id).visual_review_events) == 3
    await restarted.close()


@pytest.mark.asyncio
async def test_entity_batch_create_reuses_proposed_identity(tmp_path, schema_path):
    service, state = await paused_source(tmp_path / "entity", schema_path)
    original = state.entity_review_tasks[0]
    state.entity_review_tasks.append(original.model_copy(update={"id": "task:entity-2"}))
    other = state.candidates[0].object
    other_id = state.mention_to_entity[other.id]
    state.entity_review_tasks.append(
        original.model_copy(
            update={
                "id": "task:other-mention",
                "mention_id": other.id,
                "proposed_entity_id": other_id,
            }
        )
    )
    await service.review_workflow(state).record_entity_review(state)
    ids = [t.id for t in state.entity_review_tasks]
    result = await submit_review_batch(service, state.run_id, command("entity", "create", ids))
    assert result["counts"]["succeeded"] == 3
    updated = service.show_run(state.run_id)
    assert {t.selected_entity_id for t in updated.entity_review_tasks} == {
        original.proposed_entity_id,
        other_id,
    }
    assert len(service.reviews.repository.events(state.run_id)) == 3
    assert len({e.id for e in updated.entities}) == len(updated.entities)
    assert (
        await submit_review_batch(service, state.run_id, command("entity", "create", ids))
    ) == result
    await service.close()


@pytest.mark.asyncio
async def test_entity_link_checks_membership_per_item(tmp_path, schema_path):
    service, state = await paused_source(tmp_path / "entity", schema_path)
    original = state.entity_review_tasks[0]
    state.entity_review_tasks.append(original.model_copy(update={"id": "other", "candidates": []}))
    await service.review_workflow(state).record_entity_review(state)
    result = await submit_review_batch(
        service,
        state.run_id,
        command(
            "entity",
            "link",
            [original.id, "other"],
            selected_entity_id=original.candidates[0].entity_id,
        ),
    )
    assert result["counts"]["succeeded"] == 1
    assert result["results"][1]["error_code"] == "REVIEW_LINK_UNAVAILABLE"
    await service.close()


@pytest.mark.asyncio
async def test_entity_checkpoint_failure_recovers_outbox_on_batch_retry(
    tmp_path, schema_path, monkeypatch
):
    service, state = await paused_source(tmp_path / "checkpoint", schema_path)
    original = state.entity_review_tasks[0]
    state.entity_review_tasks += [original.model_copy(update={"id": f"entity:{i}"}) for i in (2, 3)]
    await service.review_workflow(state).record_entity_review(state)
    project = service.reviews.project
    count = 0

    async def fail_second(*args):
        nonlocal count
        count += 1
        if count == 2:
            raise OSError("checkpoint temporarily unavailable")
        return await project(*args)

    monkeypatch.setattr(service.reviews, "project", fail_second)
    request = command("entity", "create", [t.id for t in state.entity_review_tasks])
    first = await submit_review_batch(service, state.run_id, request)
    assert first["counts"] == {"succeeded": 1, "failed": 0, "skipped": 0, "not_attempted": 2}
    assert service.reviews.repository.pending(state.run_id)
    await service.close()
    restarted = PrismKEService(service.settings)
    final = await submit_review_batch(restarted, state.run_id, request)
    assert final["counts"]["succeeded"] == 3
    assert not restarted.reviews.repository.pending(state.run_id)
    assert len(restarted.reviews.repository.events(state.run_id)) == 3
    await restarted.close()


@pytest.mark.asyncio
async def test_claim_batch_and_reject_only_guard(tmp_path, schema_path):
    service, state = await paused_source(tmp_path / "claims", schema_path)
    await service.review_entity(state.run_id, "task:entity", "create", reviewer="tester")
    state = await service.resume(state.run_id)
    assert state.review_tasks
    task = state.review_tasks[0]
    clone = task.model_copy(update={"id": "claim-task:two", "claim_id": "claim:two"})
    state.claims.append(state.claims[0].model_copy(update={"id": "claim:two"}))
    state.review_tasks.append(clone)
    blocked = state.candidates[0].model_copy(update={"id": "candidate:blocked"})
    state.candidates.append(blocked)
    state.normalization_issues[blocked.id] = "schema constraint"
    state.review_tasks.append(
        task.model_copy(update={"id": "claim-task:blocked", "claim_id": blocked.id})
    )
    await service.review_workflow(state).record_review(state)
    result = await submit_review_batch(
        service,
        state.run_id,
        command("claim", "approve", [task.id, clone.id, "claim-task:blocked"]),
    )
    assert result["counts"]["succeeded"] == 2
    assert result["results"][2]["error_code"] == "REVIEW_ACTION_NOT_ALLOWED"
    assert await service.graph_store.list_claims() == []
    await service.close()


@pytest.mark.parametrize(
    "change",
    [
        {"reviewer": " "},
        {"reason": "\n"},
        {"request_id": " "},
        {"items": []},
        {"items": [{"task_id": "x", "expected_version": 0}] * 2},
        {"action": "link"},
        {"selected_entity_id": "entity:unexpected"},
        {"items": [{"task_id": " ", "expected_version": 0}]},
        {"items": [{"task_id": f"v{i}", "expected_version": 0} for i in range(101)]},
    ],
)
def test_invalid_commands_rejected(change):
    with pytest.raises(ValidationError):
        command(**change)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["entity", "claim"])
async def test_defer_then_reject_keeps_independent_versions(tmp_path, schema_path, kind):
    service, state = await paused_source(tmp_path / kind, schema_path)
    if kind == "claim":
        await service.review_entity(state.run_id, "task:entity", "create", reviewer="fixture")
        state = await service.resume(state.run_id)
    task = (state.entity_review_tasks if kind == "entity" else state.review_tasks)[0]
    first = await submit_review_batch(service, state.run_id, command(kind, "defer", [task.id]))
    assert first["results"][0]["version"] == 1
    assert service.review_progress(state.run_id)[f"{kind}_pending"] == 1
    second = command(
        kind,
        "reject",
        [task.id],
        request_id="second",
        items=[{"task_id": task.id, "expected_version": 1}],
    )
    final = await submit_review_batch(service, state.run_id, second)
    assert final["results"][0]["version"] == 2
    assert service.review_progress(state.run_id)[f"{kind}_pending"] == 0
    await service.close()


def test_api_auth_validation_and_retry(tmp_path):
    service, state = visual_fixture(tmp_path)
    service.settings.api_token = "test-token"
    with TestClient(create_app(service.settings, service, mount_ui=False)) as client:
        url = f"/api/v1/runs/{state.run_id}/review-batches"
        payload = command().model_dump(mode="json")
        assert client.post(url, json=payload).status_code == 401
        headers = {"Authorization": "Bearer test-token"}
        assert client.post(url, json={**payload, "reason": " "}, headers=headers).status_code == 422
        first = client.post(url, json=payload, headers=headers)
        assert first.status_code == 200 and first.json()["counts"]["succeeded"] == 2
        assert client.post(url, json=payload, headers=headers).json() == first.json()
        assert (
            client.post(url, json={**payload, "action": "reject"}, headers=headers).status_code
            == 409
        )
        assert len(service.show_run(state.run_id).visual_review_events) == 2
