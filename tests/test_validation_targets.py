"""Validation rows keep their target identity and run scope."""

from types import SimpleNamespace

from frontend.validation_targets import (
    display_value,
    validation_display_issues,
    validation_object_detail,
    validation_target_label,
    validation_target_row,
)
from src.domain import EntityMention, ValidationIssue


def test_entity_issue_resolves_endpoint_in_current_run_without_changing_report() -> None:
    mention = EntityMention(
        id="mention:langgraph", name="LangGraph", entity_type="Framework", evidence_ids=["ev:test"],
    )
    candidate = SimpleNamespace(
        id="candidate:1",
        model_dump=lambda **_: {"id": "candidate:1", "subject": mention.model_dump()},
    )
    state = SimpleNamespace(document=None, input_path="paper.pdf", candidates=[candidate])
    issue = ValidationIssue(
        id="validation:1", code="INVALID_EVIDENCE", stage="evidence", target_type="entity",
        target_id=mention.id, field_path="evidence_ids", message="区域证据缺少画布尺寸",
    )
    before = issue.model_dump_json()
    displayed = validation_display_issues(state, [issue])[0]
    row = validation_target_row(displayed, 1, "zh-CN")
    assert row[1:5] == ["实体提及", "LangGraph", "evidence_ids", "—"]
    assert all(isinstance(cell, (str, int)) for cell in row)
    assert "LangGraph" in validation_target_label(displayed, 1, "zh-CN")
    detail = validation_object_detail([displayed], 7, "zh-CN")
    assert "paper.pdf" in detail and "Framework" in detail and "LangGraph" in detail
    assert "主语" not in detail and "宾语" not in detail
    assert issue.model_dump_json() == before


def test_missing_live_target_does_not_pick_an_entity_from_original_candidates() -> None:
    mention = EntityMention(
        id="mention:old", name="Unrelated", entity_type="Software", evidence_ids=["ev:test"],
    )
    state = SimpleNamespace(
        document=None, input_path="current.pdf", candidates=[],
        original_candidates=[SimpleNamespace(subject=mention)],
    )
    issue = ValidationIssue(
        id="validation:old", code="INVALID_EVIDENCE", stage="evidence", target_type="entity",
        target_id=mention.id, field_path="evidence_ids", message="missing metadata",
    )
    displayed = validation_display_issues(state, [issue])[0]
    assert displayed.candidate_summary["_target_found"] is False
    assert "Unrelated" not in str(validation_target_row(displayed, 1, "en"))
    assert "not found in the current run" in validation_object_detail([displayed], 1, "en")


def test_relation_rows_keep_direction_and_never_return_dict_cells() -> None:
    issue = ValidationIssue(
        id="validation:relation", code="SCHEMA_DOMAIN_RANGE", stage="schema",
        target_type="candidate", target_id="candidate:relation", field_path="object.entity_type",
        message="wrong type", candidate_summary={
            "subject": {"name": "PrismKE"}, "relation": "uses", "object": {"name": "BGE-M3"},
        },
    )
    row = validation_target_row(issue, 1, "en")
    assert row[2:5] == ["PrismKE", "uses", "BGE-M3"]
    issue.candidate_summary = {"subject": {}, "object": {}}
    assert validation_target_row(issue, 1, "en")[2:5] == ["—", "—", "—"]
    assert display_value({}) == "—"
