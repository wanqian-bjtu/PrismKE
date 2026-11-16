"""Displayed validation issues remain actionable without persisting read-only reports."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_validation import mixed_run

from src.api import create_app
from src.domain import CanonicalEntity


def test_fresh_validation_issue_can_be_previewed_and_applied(
    tmp_path: Path, schema_path: Path
) -> None:
    service, state = asyncio.run(mixed_run(tmp_path, schema_path))
    # Reference validation becomes possible after entity resolution. A read-only
    # refresh may therefore discover issues absent from the saved report.
    state.entities = [
        CanonicalEntity(id="entity:unrelated", name="Unrelated", entity_type="Software")
    ]
    state.mention_to_entity = {}
    workflow = service.review_workflow(state)
    assert asyncio.run(workflow.record_validation_correction(state)) is True
    candidate = next(item for item in state.candidates if item.relation == "developed_by")
    unrelated_issue = state.validation.issues[0]
    saved = service.runs._target(state.run_id)
    before = saved.read_bytes()

    with TestClient(create_app(service.settings, service, mount_ui=False)) as client:
        base = f"/api/v1/runs/{state.run_id}"
        response = client.get(f"{base}/validation")
        assert response.status_code == 200
        fresh = [
            item
            for item in response.json()["issues"]
            if item["target_id"] == candidate.id and item["status"] == "open"
        ]
        assert any(item["code"] == "MISSING_ENTITY_REFERENCE" for item in fresh)
        assert not {item["id"] for item in fresh}.intersection(
            item.id for item in state.validation.issues
        )
        assert saved.read_bytes() == before

        payload = {
            "issue_ids": [item["id"] for item in fresh],
            "action": "exclude",
            "replacement": {},
            "expected_version": state.validation_version,
        }
        correction = f"{base}/validation-corrections"
        preview = client.post(f"{correction}/preview", json=payload)
        assert preview.status_code == 200, preview.text
        assert preview.json()["can_apply"] is True
        assert preview.json()["target_id"] == candidate.id
        assert set(preview.json()["issue_ids"]) == set(payload["issue_ids"])
        assert saved.read_bytes() == before

        apply_payload = {
            **payload,
            "reviewer": "tester",
            "reason": "exclude a candidate with unresolved entity references",
            "request_id": "fresh-validation-exclude",
        }
        applied = client.post(f"{correction}/apply", json=apply_payload)
        assert applied.status_code == 200, applied.text
        result = applied.json()
        assert result["validation_version"] == state.validation_version + 1
        assert len(result["validation_corrections"]) == 1
        assert set(result["validation_corrections"][0]["issue_ids"]) == set(
            payload["issue_ids"]
        )
        assert all(
            item["status"] == "excluded"
            for item in result["validation"]["issues"]
            if item["target_id"] == candidate.id
        )
        assert next(
            item for item in result["validation"]["issues"] if item["id"] == unrelated_issue.id
        )["status"] == "open"

        after = saved.read_bytes()
        replay = client.post(f"{correction}/apply", json=apply_payload)
        assert replay.status_code == 200
        assert replay.json()["validation_version"] == result["validation_version"]
        assert len(replay.json()["validation_corrections"]) == 1
        assert saved.read_bytes() == after

        # A refresh must not reopen excluded issues or weaken version checks.
        stale = client.post(f"{correction}/preview", json=payload)
        assert stale.status_code == 409
        handled = client.post(
            f"{correction}/preview",
            json={**payload, "expected_version": result["validation_version"]},
        )
        assert handled.status_code == 409
        unknown = client.post(
            f"{correction}/preview",
            json={
                **payload,
                "expected_version": result["validation_version"],
                "issue_ids": ["validation:unavailable"],
            },
        )
        assert unknown.status_code == 409
        assert saved.read_bytes() == after


@pytest.mark.asyncio
async def test_fresh_validation_defer_preserves_blockers(tmp_path: Path, schema_path: Path) -> None:
    service, state = await mixed_run(tmp_path, schema_path)
    try:
        state.entities = [
            CanonicalEntity(id="entity:unrelated", name="Unrelated", entity_type="Software")
        ]
        state.mention_to_entity = {}
        assert await service.review_workflow(state).record_validation_correction(state)
        candidate = next(item for item in state.candidates if item.relation == "developed_by")
        report = await service.validate_run(state.run_id)
        issues = [item for item in report.issues if item.target_id == candidate.id]
        assert issues and all(item.code == "MISSING_ENTITY_REFERENCE" for item in issues)
        if any("defer" not in item.allowed_actions for item in issues):
            pytest.skip("this deployment does not offer deferral for reference issues")
        ids = [item.id for item in issues]
        saved = service.runs._target(state.run_id)
        before = saved.read_bytes()
        if all("approve" in item.allowed_actions for item in issues):
            approval = await service.preview_validation_correction(
                state.run_id, ids, "approve", {}, state.validation_version
            )
            assert approval["can_apply"] is False
            assert any(
                item["code"] == "MISSING_ENTITY_REFERENCE"
                for item in approval["remaining_issues"]
            )
        preview = await service.preview_validation_correction(
            state.run_id, ids, "defer", {}, state.validation_version
        )
        assert preview["can_apply"] is True
        assert saved.read_bytes() == before
        deferred = await service.apply_validation_correction(
            state.run_id, ids, "defer", {}, "tester", "insufficient evidence",
            "fresh-validation-defer", state.validation_version,
        )
        assert deferred.status == "awaiting_review"
        assert deferred.validation_version == state.validation_version + 1
        assert deferred.validation.blocking_count == report.blocking_count
        assert deferred.candidates == state.candidates
        assert all(
            item.status == "deferred"
            for item in deferred.validation.issues if item.target_id == candidate.id
        )
    finally:
        await service.close()
