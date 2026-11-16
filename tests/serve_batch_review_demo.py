"""Serve isolated, persisted review queues; never connects to a live task."""

import argparse
import asyncio
from pathlib import Path

import uvicorn
from test_media_knowledge_v013 import _image_fixture, _media_commit
from test_review_batches import visual_fixture

from src.api import create_app
from src.domain import EntityCandidate, EntityReviewTask


async def entity_queue(service, schema, name):
    document = service.settings.runtime_dir / f"{name}.md"
    document.write_text(
        f"{name} | developed_by | OpenAI | Software | Organization | 0.70\n", encoding="utf-8"
    )
    state = await service.run(document, schema, "mock")
    mention = state.candidates[0].subject
    state.current_node = "resolve_entities"
    state.claims, state.review_tasks = [], []
    eid = state.mention_to_entity[mention.id]
    state.entity_review_tasks = [
        EntityReviewTask(
            id="task:entity",
            run_id=state.run_id,
            mention_id=mention.id,
            task_type="link",
            proposed_entity_id=eid,
            candidates=[
                EntityCandidate(
                    entity_id=eid,
                    retrieval_score=0.8,
                    name_score=0.8,
                    context_score=0.8,
                    final_score=0.8,
                )
            ],
            reasons=["cross_language_duplicate_protection"],
        )
    ]
    await service.review_workflow(state).record_entity_review(state)
    return state


async def seed(runtime: Path):
    runtime.mkdir(parents=True, exist_ok=True)
    service, visual = visual_fixture(runtime, unresolved=True)
    _, document = await _image_fixture(runtime)
    commit = _media_commit(document)
    visual.document = document
    visual.entities = commit.entities
    visual.media_contents = commit.media_contents
    visual.media_occurrences = commit.media_occurrences
    for candidate in visual.candidate_media_relations:
        candidate.occurrence_id = commit.media_occurrences[0].id
        candidate.evidence_ids = [commit.media_occurrences[0].evidence_id]
    visual.input_path = "Visual batch sample.png"
    service.runs.save(visual)
    schema = runtime / "schema.yaml"
    schema.write_text(
        "schema_id: batch\nversion: '1'\nstrict: true\n"
        "entity_types:\n  - id: Software\n  - id: Organization\n"
        "relations:\n  - id: developed_by\n    domain: [Software]\n    range: [Organization]\n",
        encoding="utf-8",
    )
    entity = await entity_queue(service, schema, "EntitySample")
    original = entity.entity_review_tasks[0]
    entity.entity_review_tasks += [
        original.model_copy(update={"id": "entity:second"}),
        original.model_copy(update={"id": "entity:third", "candidates": []}),
    ]
    await service.review_workflow(entity).record_entity_review(entity)
    claim = await entity_queue(service, schema, "ClaimSample")
    await service.review_entity(claim.run_id, "task:entity", "create", reviewer="fixture")
    claim = await service.resume(claim.run_id)
    original_claim, task = claim.claims[0], claim.review_tasks[0]
    claim.claims.append(original_claim.model_copy(update={"id": "claim:second"}))
    claim.review_tasks.append(
        task.model_copy(update={"id": "claim:second-task", "claim_id": "claim:second"})
    )
    await service.review_workflow(claim).record_review(claim)
    return service


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    args = parser.parse_args()
    service = asyncio.run(seed(args.runtime))
    uvicorn.run(
        create_app(service.settings, service), host="127.0.0.1", port=args.port, log_level="warning"
    )
