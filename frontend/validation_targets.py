"""Resolve validation targets within one run for presentation only."""

from __future__ import annotations

from collections.abc import Iterable
from html import escape
from pathlib import Path
from typing import Any

from frontend.i18n import normalize_locale, tr
from frontend.presentation import status_label
from src.domain.validation import ValidationIssue

TARGET_LABELS = {
    "candidate": "关系候选",
    "entity": "实体提及",
    "attribute": "属性",
    "event": "事件",
    "observation": "视觉观察",
    "claim": "事实",
    "document": "文档",
    "conflict": "冲突",
}


def display_value(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("name", "literal", "value", "id"):
            text = display_value(value.get(key))
            if text != "—":
                return text
        return "—"
    return "—" if value is None or value == "" else str(value)


def validation_display_issues(
    state: Any, issues: Iterable[ValidationIssue]
) -> list[ValidationIssue]:
    """Enrich UI copies from this run's live targets, without changing the report."""

    targets: dict[tuple[str, str], dict[str, Any]] = {}
    collections = {
        "candidate": "candidates",
        "attribute": "candidate_attributes",
        "event": "candidate_events",
        "claim": "claims",
        "conflict": "conflicts",
    }

    def collect_mentions(value: Any) -> None:
        if isinstance(value, dict):
            if value.get("id") and "entity_type" in value and "name" in value:
                targets.setdefault(("entity", value["id"]), value)
            for child in value.values():
                if isinstance(child, (dict, list)):
                    collect_mentions(child)
        elif isinstance(value, list):
            for child in value:
                collect_mentions(child)

    for name in ("extracted_entities", "entities"):
        collect_mentions([item.model_dump(mode="json") for item in getattr(state, name, [])])
    for kind, name in collections.items():
        for item in getattr(state, name, []):
            payload = item.model_dump(mode="json")
            targets[(kind, item.id)] = payload
            collect_mentions(payload)
    document = getattr(state, "document", None)
    if document is not None:
        targets[("document", document.id)] = document.model_dump(mode="json")
        for item in getattr(document, "visual_observations", []):
            targets[("observation", item.id)] = item.model_dump(mode="json")
    filename = (
        getattr(document, "source_filename", None)
        or Path(getattr(state, "input_path", "")).name
    )
    displayed = []
    for issue in issues:
        target = targets.get((issue.target_type, issue.target_id), {})
        summary = dict(issue.candidate_summary)
        summary.update({
            key: value for key, value in target.items()
            if key in {"id", "name", "title", "entity_type", "event_type",
                       "subject", "relation", "object", "value", "literal"}
        })
        summary.update({
            "_target_type": issue.target_type,
            "_source_filename": filename,
            "_target_found": bool(target),
        })
        displayed.append(issue.model_copy(update={"candidate_summary": summary}))
    return displayed


def validation_target_label(issue: ValidationIssue, count: int, locale: object) -> str:
    summary = issue.candidate_summary
    kind = tr(TARGET_LABELS.get(issue.target_type, issue.target_type), locale)
    name = display_value(summary.get("name") or summary.get("title") or issue.target_id)
    entity_type = summary.get("entity_type") or summary.get("event_type")
    if entity_type:
        name += f" · {entity_type}"
    problem = f"{count} issues" if normalize_locale(locale) == "en" else f"{count}个问题"
    return f"{kind} · {name} · {problem} · #{issue.target_id.rsplit(':', 1)[-1][:6]}"


def validation_target_row(issue: ValidationIssue, count: int, locale: object) -> list[Any]:
    summary = issue.candidate_summary
    relation = issue.target_type == "candidate"
    return [
        f"#{issue.target_id.rsplit(':', 1)[-1][:6]}",
        tr(TARGET_LABELS.get(issue.target_type, issue.target_type), locale),
        display_value(summary.get("subject")) if relation else display_value(
            summary.get("name") or summary.get("title") or issue.target_id
        ),
        display_value(summary.get("relation")) if relation else issue.field_path,
        display_value(summary.get("object")) if relation else "—",
        count,
        status_label(issue.status, locale),
    ]


def validation_object_detail(
    issues: list[ValidationIssue], version: int, locale: object
) -> str:
    first = issues[0]
    summary = first.candidate_summary

    def safe(value: Any) -> str:
        return display_value(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        f"### {tr('校验对象', locale)} · {safe(summary.get('name') or first.target_id)}",
        "",
        f"| {tr('字段', locale)} | {tr('当前值', locale)} |",
        "|---|---|",
        f"| {tr('来源文件', locale)} | {safe(summary.get('_source_filename'))} |",
        f"| {tr('对象类型', locale)} | "
        f"{tr(TARGET_LABELS.get(first.target_type, first.target_type), locale)} |",
        f"| {tr('实体类型', locale)} | {safe(summary.get('entity_type'))} |",
        f"| ID | {safe(first.target_id)} |",
        "",
        f"**{tr('校验版本', locale)}** {version}",
        "",
    ]
    lines.extend(f"- `{item.code} · {item.field_path}`：{safe(item.message)}" for item in issues)
    lines.extend(["", tr("该对象不是关系候选，请核对下方证据及对象信息。", locale)])
    if not summary.get("_target_found"):
        lines.extend(["", tr("未在当前运行中找到该对象，请核对历史校验记录。", locale)])
    return "\n".join(lines)


def dimension_preview_html(payload: dict[str, Any], locale: object) -> str:
    before = payload.get("before", {}).get("evidence", [])
    after = payload.get("after", {}).get("evidence", [])
    rows = []
    for old, new in zip(before, after, strict=True):
        cells = [
            old["id"], str(old.get("page_number") or "—"),
            f"{old.get('canvas_width') or '—'} × {old.get('canvas_height') or '—'}",
            f"{new['canvas_width']} × {new['canvas_height']}", new["id"],
        ]
        rows.append("<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in cells) + "</tr>")
    headers = ["原证据 ID", "页码", "修正前", "修正后", "新证据 ID"]
    title = escape(tr("证据尺寸修复预览", locale))
    note = escape(tr("尺寸来自原始证据；原引用保留，新引用仅用于当前任务。", locale))
    resolved = len(payload.get("resolved_issue_ids", []))
    return (
        f"<h3>{title}</h3><p>{note}</p><table><thead><tr>"
        + "".join(f"<th>{escape(tr(label, locale))}</th>" for label in headers)
        + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
        + f"<p>{escape(tr('本次可解决', locale))} {resolved} · "
        + f"{escape(tr('剩余问题', locale))} {payload.get('remaining_issue_count', 0)}</p>"
    )
