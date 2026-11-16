"""Validated commands for resumable, item-wise review batches."""

from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

ReviewKind = Literal["entity", "claim", "visual"]
BatchAction = Literal["link", "create", "approve", "reject", "defer"]


class ReviewBatchItem(BaseModel):
    task_id: str = Field(min_length=1)
    expected_version: int = Field(ge=0)

    @field_validator("task_id")
    @classmethod
    def required_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("task ID must not be blank")
        return value.strip()


class ReviewBatchRequest(BaseModel):
    kind: ReviewKind
    action: BatchAction
    reviewer: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    items: list[ReviewBatchItem] = Field(min_length=1, max_length=100)
    selected_entity_id: str | None = None

    @field_validator("reviewer", "reason", "request_id")
    @classmethod
    def required_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reviewer, reason and request ID must not be blank")
        return value.strip()

    @model_validator(mode="after")
    def valid_operation(self) -> Self:
        if len({item.task_id for item in self.items}) != len(self.items):
            raise ValueError("duplicate review task IDs")
        actions = (
            {"link", "create", "reject", "defer"}
            if self.kind == "entity"
            else {"approve", "reject", "defer"}
        )
        if self.action not in actions:
            raise ValueError("action is incompatible with review kind")
        if self.action == "link":
            if not self.selected_entity_id or not self.selected_entity_id.strip():
                raise ValueError("selected entity is required for linking")
            self.selected_entity_id = self.selected_entity_id.strip()
        elif self.selected_entity_id is not None:
            raise ValueError("entity selection is only allowed for linking")
        return self
