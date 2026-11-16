"""Metadata completion is previewed, audited, scoped, and keeps evidence immutable."""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_validation import mixed_run

from src.api import create_app
from src.domain import BBox, EntityMention, EvidenceRef, GraphRevision, TaskExtractionResult
from src.governance.validation import ValidationService
from src.governance.validation.evidence_dimensions import dimension_actions, preview_dimensions


async def repair_fixture(tmp_path: Path, schema_path: Path):
    service, state = await mixed_run(tmp_path, schema_path)
    image = BytesIO()
    Image.new("RGB", (64, 32), "white").save(image, format="PNG")
    digest = await service.evidence_store.put_blob(image.getvalue(), "image/png")
    ref = EvidenceRef(
        id="ev:dimensions-missing",
        kind="visual_region",
        document_id=state.document.id,
        source_hash=digest,
        modality="image",
        bbox=BBox(x0=0, y0=0, x1=1, y1=1),
        coordinate_space="normalized",
        localization_level="region",
    )
    await service.evidence_store.put_ref(ref)
    state.document.evidence.append(ref)
    mentions = [
        EntityMention(
            id=f"mention:dimensions-{i}",
            name=f"Example {i}",
            entity_type="Software",
            evidence_ids=[ref.id],
            modality="image",
        )
        for i in range(2)
    ]
    state.extracted_entities.extend(mentions)
    issues = [
        ValidationService.issue(
            "INVALID_EVIDENCE",
            "evidence",
            "entity",
            m.id,
            "evidence_ids",
            "区域证据缺少坐标系或画布尺寸",
            [ref.id],
        )
        for m in mentions
    ]
    state.validation = ValidationService.merge(state.validation, issues)
    state.status = "completed"
    state.current_node = "finalize_extraction_result"
    state.extraction_result = TaskExtractionResult(
        task_mode=state.task_mode,
        entities=mentions,
        evidence=state.document.evidence,
        validation_issues=state.validation.issues,
    )
    assert await service.review_workflow(state).record_evidence_repair(state)
    return service, state, ref, issues


def test_dimension_preview_apply_replay_and_stale_version(
    tmp_path: Path, schema_path: Path
) -> None:
    service, state, ref, issues = asyncio.run(repair_fixture(tmp_path, schema_path))
    run_file = service.runs._target(state.run_id)
    original = run_file.read_bytes()
    provider_calls = state.provider_calls
    original_candidates = state.original_candidates
    initial_blocking = state.validation.blocking_count
    payload = {
        "issue_ids": [issues[0].id],
        "action": "repair_evidence_dimensions",
        "replacement": {},
        "expected_version": state.validation_version,
    }
    with TestClient(create_app(service.settings, service, mount_ui=False)) as client:
        base = f"/api/v1/runs/{state.run_id}/validation-corrections"
        preview = client.post(base + "/preview", json=payload)
        assert preview.status_code == 200, preview.text
        view = preview.json()
        assert view["can_apply"] and set(view["resolved_issue_ids"]) == {i.id for i in issues}
        new = view["after"]["evidence"][0]
        assert new["canvas_width"] == 64 and new["canvas_height"] == 32
        assert new["id"] != ref.id and new["source_hash"] == ref.source_hash
        assert run_file.read_bytes() == original
        assert not asyncio.run(service.evidence_store.exists(new["id"]))
        apply_payload = {
            **payload,
            "reviewer": "tester",
            "reason": "complete original-image dimensions",
            "request_id": "dimension-repair-1",
        }
        response = client.post(base + "/apply", json=apply_payload)
        assert response.status_code == 200, response.text
        fixed = service.show_run(state.run_id)
        assert fixed.status == "completed" and fixed.current_node == state.current_node
        assert fixed.validation.blocking_count == initial_blocking - 2
        assert (
            fixed.provider_calls == provider_calls
            and fixed.original_candidates == original_candidates
        )
        assert fixed.validation_version == state.validation_version + 1
        assert all(m.evidence_ids == [new["id"]] for m in fixed.extraction_result.entities)
        assert len(fixed.validation_corrections) == 1
        assert fixed.validation_corrections[0].after["resolved_issue_ids"] == [i.id for i in issues]
        assert asyncio.run(service.evidence_store.get(ref.id)) == ref
        assert asyncio.run(service.evidence_store.verify(new["id"]))
        saved = run_file.read_bytes()
        replay = client.post(base + "/apply", json=apply_payload)
        assert replay.status_code == 200 and run_file.read_bytes() == saved
        stale = client.post(base + "/apply", json={**apply_payload, "request_id": "stale"})
        assert stale.status_code == 409 and run_file.read_bytes() == saved


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["foreign_document", "coordinate_space", "committed", "manual"])
async def test_dimension_repair_rejects_unsafe_inputs(
    tmp_path: Path,
    schema_path: Path,
    invalid: str,
) -> None:
    service, state, ref, issues = await repair_fixture(tmp_path, schema_path)
    ref = ref.model_copy(deep=True)
    before = service.runs._target(state.run_id).read_bytes()
    replacement = {}
    if invalid == "foreign_document":
        state.document.evidence[-1].document_id = "document:other"
    elif invalid == "coordinate_space":
        state.document.evidence[-1].coordinate_space = None
        assert dimension_actions(state, issues) == []
    elif invalid == "committed":
        state.revision = GraphRevision(id="revision:published", run_id=state.run_id)
    else:
        replacement = {"canvas_width": 999}
    with pytest.raises(ValueError):
        await preview_dimensions(
            service, state, [issues[0].id], replacement, state.validation_version
        )
    assert service.runs._target(state.run_id).read_bytes() == before
    assert await service.evidence_store.get(ref.id) == ref
