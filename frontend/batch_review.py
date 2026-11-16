"""Shared multi-select controls for visual, entity and claim review queues."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from filelock import Timeout

from frontend.presentation import guard_ui, status_label
from src.domain.review_batches import ReviewBatchRequest
from src.workflow.review_batches import submit_review_batch

ERRORS = {
    "REVIEW_TASK_NOT_FOUND": (
        "任务不属于当前运行或审核类型",
        "Task not found in this run and kind",
    ),
    "REVIEW_ALREADY_RESOLVED": ("任务已处理，已跳过", "Already reviewed; skipped"),
    "STALE_REVIEW_VERSION": (
        "任务版本已变化，请核对后重试",
        "Version changed; review before retrying",
    ),
    "REVIEW_LINK_UNAVAILABLE": ("所选实体不是此任务的可用候选", "Selected entity is unavailable"),
    "REVIEW_ACTION_NOT_ALLOWED": ("该任务不允许此审核决定", "Action is not allowed for this task"),
    "REVIEW_OPERATION_UNSUPPORTED": (
        "实体治理操作需单独审核",
        "Review governance operations separately",
    ),
    "VISUAL_REVIEW_TARGET_ENTITY_UNRESOLVED": (
        "视觉关系目标尚未解析",
        "Visual target is unresolved",
    ),
    "VISUAL_REVIEW_SUBJECT_UNRESOLVED": ("视觉断言主体尚未解析", "Visual subject is unresolved"),
    "EXECUTION_BUSY": ("运行正在执行，请稍后重试", "Execution is active; retry later"),
    "BATCH_ITEM_UNCERTAIN": (
        "保存状态待恢复；请重试原批次",
        "Uncertain save; retry the same batch",
    ),
    "BATCH_INTERRUPTED": ("前项保存异常，此项尚未执行", "Not attempted after an interrupted save"),
}


def review_summary(state: Any, task: Any) -> str:
    entities = {e.id: e.name for e in state.entities}
    if task.target_type == "media_relation":
        candidate = next(
            (c for c in state.candidate_media_relations if c.id == task.target_id), None
        )
        if candidate:
            return f"{candidate.relation_type} → {entities.get(candidate.target_entity_id, 'NIL')}"
    else:
        candidate = next(
            (c for c in state.candidate_visual_assertions if c.id == task.target_id), None
        )
        if candidate:
            return (
                f"{entities.get(candidate.subject_entity_id, 'NIL')} · "
                f"{candidate.predicate} = {candidate.normalized_value}"
            )
    return str(task.target_id)


def pack_rows(queue: list[dict[str, Any]], tasks: list[Any]) -> list[list[Any]]:
    versions = {t.id: t.version for t in tasks}
    return [
        [
            False,
            row["id"],
            row["label"],
            versions[row["id"]],
            status_label(row["status"], "zh-CN"),
            "; ".join(row["flags"]),
            "; ".join(row["reasons"]),
        ]
        for row in queue
    ]


def build_batch_controls(
    gr: Any,
    service: Any,
    kind: str,
    run: Any,
    table: Any,
    language: Any,
    loader: Callable[[str, str, str], Awaitable[list[list[Any]]]],
    status_filter: Any = None,
    risk_filter: Any = None,
) -> Any:
    """Return a signal used by the parent to refresh single-item details afterwards."""
    status_filter = status_filter if status_filter is not None else gr.State("all")
    risk_filter = risk_filter if risk_filter is not None else gr.State("all")
    language = language if language is not None else gr.State(True)
    with gr.Accordion("批量审核", open=True, elem_id=f"{kind}-batch-review"):
        with gr.Row():
            select_all = gr.Button("全选当前待处理项")
            clear = gr.Button("取消全选")
        selected_summary = gr.Markdown()
        actions = (
            [
                ("链接同一候选", "link"),
                ("分别创建实体", "create"),
                ("排除提及", "reject"),
                ("暂缓", "defer"),
            ]
            if kind == "entity"
            else [("批准", "approve"), ("拒绝", "reject"), ("暂缓", "defer")]
        )
        action = gr.Dropdown(label="批量审核决定", choices=actions, value=None)
        target = gr.Dropdown(label="共同候选实体", choices=[], value=None, visible=kind == "entity")
        with gr.Row():
            reviewer = gr.Textbox(label="批量审核人（必填）")
            reason = gr.Textbox(label="批量审核原因（必填）", lines=2)
        confirm = gr.Checkbox(label="我已核对所选任务并确认批量决定", value=False)
        submit = gr.Button("提交批量审核", variant="primary", interactive=False)
        outcome = gr.Markdown()
        result_table = gr.Dataframe(
            headers=["Task ID", "结果", "版本", "说明"],
            interactive=False,
            wrap=True,
            label="批量处理结果",
        )
        retry = gr.Button("重试原批次未完成项", visible=False)
    changed = gr.State(None)
    request_id = gr.State(uuid4().hex)
    retry_payload = gr.State(None)

    def selected(rows: Any) -> list[dict[str, Any]]:
        return [
            {"task_id": str(row[1]), "expected_version": int(row[3])}
            for row in (rows or [])
            if row[0] is True
        ]

    async def common_candidates(
        rid: str | None, items: list[dict[str, Any]]
    ) -> list[tuple[str, str]]:
        if kind != "entity" or not rid or not items:
            return []
        state = service.show_run(rid)
        ids: set[str] | None = None
        for item in items:
            task = next((t for t in state.entity_review_tasks if t.id == item["task_id"]), None)
            available = (
                {c.entity_id for c in task.candidates} if task and task.mention_id else set()
            )
            ids = available if ids is None else ids & available
        known = {e.id: e for e in state.entities}
        for eid in ids or []:
            if eid not in known:
                entity = await service.graph_store.get_entity(eid)
                if entity is not None:
                    known[eid] = entity
        return [
            (f"{known[eid].name} · {known[eid].entity_type}", eid)
            for eid in sorted(ids or [])
            if eid in known and known[eid].active
        ]

    async def selection_changed(rows: Any, rid: str | None, chinese: bool) -> tuple[Any, ...]:
        items = selected(rows)
        message = (
            f"已选择 {len(items)} 项；批量决定只作用于勾选项。"
            if chinese
            else f"Selected {len(items)} tasks. Only checked tasks will be reviewed."
        )
        return message, gr.update(choices=await common_candidates(rid, items), value=None), False

    def summary(
        rows: Any, decision: str | None, entity: str | None,
        person: str | None, note: str | None, chinese: bool
    ) -> tuple[Any, ...]:
        person, note = (person or "").strip(), (note or "").strip()
        count = len(selected(rows))
        action_labels = {value: label for label, value in actions}
        english_labels = {
            "link": "Link to the same candidate",
            "create": "Create each proposed entity",
            "approve": "Approve",
            "reject": "Reject",
            "defer": "Defer",
        }
        label = (action_labels if chinese else english_labels).get(decision or "", "—")
        text = (
            f"已选择 {count} 项；决定：{label}。保存各任务的独立审核记录，不直接写入图谱。"
            if chinese
            else f"Selected {count} tasks; decision: {label}. "
            "Each task retains its own audit record. No graph commit."
        )
        impacts = {
            "link": (
                "所选提及将链接到同一共同候选。",
                "Selected mentions link to one common candidate.",
            ),
            "create": (
                "按各任务的拟建 ID 分别创建；相同 ID 复用。",
                "Create each proposed ID separately; reuse identical IDs.",
            ),
            "approve": ("逐项校验并记录批准决定。", "Validate and approve each eligible task."),
            "reject": (
                "记录拒绝决定，相关对象不进入后续处理。",
                "Reject the selected tasks and exclude their objects from further processing.",
            ),
            "defer": (
                "保留待审核状态，仍阻断后续处理。",
                "Keep tasks pending and block further processing.",
            ),
        }
        text += " " + impacts.get(decision or "", ("", ""))[0 if chinese else 1]
        if not person.strip() or not note.strip():
            text += " 请填写审核人和审核原因。" if chinese else " Reviewer and reason are required."
        if count > 100:
            text += " 每批最多 100 项。" if chinese else " Maximum 100 tasks per batch."
        if decision == "link" and not entity:
            text += (
                " 请先选择共同候选；没有共同候选时请分组或逐项链接。"
                if chinese
                else " Select a common candidate; otherwise link separately."
            )
        return text, False, uuid4().hex

    def enabled(
        rows: Any, decision: str | None, entity: str | None,
        person: str | None, note: str | None, checked: bool
    ) -> Any:
        person, note = (person or "").strip(), (note or "").strip()
        return gr.update(
            interactive=bool(
                selected(rows)
                and len(selected(rows)) <= 100
                and decision
                and person.strip()
                and note.strip()
                and checked
                and (decision != "link" or entity)
            )
        )

    def select_rows(rows: Any, rid: str | None, value: bool) -> list[list[Any]]:
        state = service.show_run(rid) if rid else None
        tasks = (
            (
                state.visual_review_tasks
                if kind == "visual"
                else state.entity_review_tasks
                if kind == "entity"
                else state.review_tasks
            )
            if state
            else []
        )
        eligible = {
            t.id
            for t in tasks
            if t.status == "pending" and (kind != "entity" or t.mention_id is not None)
        }
        return [[value and row[1] in eligible, *row[1:]] for row in (rows or [])]

    async def apply(payload: dict[str, Any], sf: str, rf: str, chinese: bool) -> tuple[Any, ...]:
        try:
            result = await submit_review_batch(
                service, payload["run_id"], ReviewBatchRequest.model_validate(payload["request"])
            )
        except Timeout as exc:
            raise ValueError("批次正在处理，请稍后重试") from exc
        rows = await loader(payload["run_id"], sf, rf)
        retry_ids = {r["task_id"] for r in result["results"] if r["status"] == "failed"}
        state = service.show_run(payload["run_id"])
        tasks = (
            state.visual_review_tasks
            if kind == "visual"
            else state.entity_review_tasks
            if kind == "entity"
            else state.review_tasks
        )
        pending = {t.id for t in tasks if t.status == "pending"}
        rows = [[row[1] in retry_ids & pending, *row[1:]] for row in rows]
        counts = result["counts"]
        text = (
            f"成功 {counts['succeeded']}，失败 {counts['failed']}，"
            f"跳过 {counts['skipped']}，未执行 {counts['not_attempted']}。"
            if chinese
            else f"Succeeded {counts['succeeded']}; failed {counts['failed']}; "
            f"skipped {counts['skipped']}; not attempted {counts['not_attempted']}."
        )
        labels = (
            {"succeeded": "成功", "failed": "失败", "skipped": "跳过", "not_attempted": "未执行"}
            if chinese
            else {}
        )
        details = [
            [
                r["task_id"],
                labels.get(r["status"], r["status"]),
                r["version"],
                ERRORS.get(r["error_code"], (r["error_code"], r["error_code"]))[
                    0 if chinese else 1
                ],
            ]
            for r in result["results"]
        ]
        return (
            text,
            details,
            rows,
            False,
            result["request_id"],
            payload,
            gr.update(visible=result["interrupted"]),
        )

    async def submit_batch(
        rows: Any,
        rid: str | None,
        decision: str,
        entity: str | None,
        person: str | None,
        note: str | None,
        checked: bool,
        bid: str,
        sf: str,
        rf: str,
        chinese: bool,
    ) -> tuple[Any, ...]:
        person, note = (person or "").strip(), (note or "").strip()
        if not checked:
            raise ValueError("请先核对并确认批量审核决定")
        if not person.strip() or not note.strip():
            raise ValueError("请填写批量审核人和批量审核原因")
        if not rid or not selected(rows):
            raise ValueError("请选择至少一个待处理任务")
        payload = {
            "run_id": rid,
            "request": {
                "kind": kind,
                "action": decision,
                "reviewer": person,
                "reason": note,
                "request_id": bid,
                "items": selected(rows),
                "selected_entity_id": entity if decision == "link" else None,
            },
        }
        return await apply(payload, sf, rf, chinese)

    async def retry_batch(
        payload: dict[str, Any] | None, sf: str, rf: str, chinese: bool
    ) -> tuple[Any, ...]:
        if not payload:
            raise ValueError("没有可重试的原批次")
        return await apply(payload, sf, rf, chinese)

    table.change(
        guard_ui(gr, selection_changed, 3),
        [table, run, language],
        [selected_summary, target, confirm],
    )

    def normalize_checks(rows: Any, rid: str | None) -> Any:
        eligible = select_rows(rows, rid, True)
        normalized = [
            [bool(row[0]) and bool(valid[0]), *row[1:]]
            for row, valid in zip(rows or [], eligible, strict=True)
        ]
        return normalized if normalized != rows else gr.update()

    table.input(guard_ui(gr, normalize_checks), [table, run], table)
    select_all.click(lambda rows, rid: select_rows(rows, rid, True), [table, run], table)
    clear.click(lambda rows, rid: select_rows(rows, rid, False), [table, run], table)
    inputs = [table, action, target, reviewer, reason, language]
    for control in (table, action, target, reviewer, reason, language):
        control.change(guard_ui(gr, summary, 3), inputs, [selected_summary, confirm, request_id])
    for control in (table, action, target, reviewer, reason, confirm):
        control.change(enabled, [table, action, target, reviewer, reason, confirm], submit)
    outputs = [outcome, result_table, table, confirm, changed, retry_payload, retry]
    submit.click(
        guard_ui(gr, submit_batch, 7),
        [
            table,
            run,
            action,
            target,
            reviewer,
            reason,
            confirm,
            request_id,
            status_filter,
            risk_filter,
            language,
        ],
        outputs,
    )
    retry.click(
        guard_ui(gr, retry_batch, 7), [retry_payload, status_filter, risk_filter, language], outputs
    )
    run.change(
        lambda: (None, gr.update(visible=False), False), None, [retry_payload, retry, confirm]
    )
    return changed
