from pydantic import BaseModel, Field, field_validator, model_validator
from typing import List, Optional, Literal
from datetime import datetime

FrequencyType = Literal["ONCE", "DAILY", "WEEKLY", "MONTHLY"]

class TaskCreate(BaseModel):
    prompt: str
    frequency: FrequencyType = "ONCE"  # ONCE, DAILY, WEEKLY, MONTHLY
    hour_of_day: Optional[int] = Field(default=None, ge=0, le=23)
    day_of_week: Optional[int] = Field(default=None, ge=0, le=6)  # 0-6 (0=Mon, 6=Sun)
    day_of_month: Optional[int] = Field(default=None, ge=1, le=31)  # 1-31
    weekday_only: Optional[bool] = False
    silent_if_no_result: Optional[bool] = False
    max_history_runs: Optional[int] = Field(default=None, ge=1)
    context_ids: Optional[List[int]] = []

    @field_validator("prompt")
    @classmethod
    def prompt_must_not_be_empty(cls, v: str) -> str:
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("Task prompt cannot be empty")
        return trimmed

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.frequency != "ONCE" and self.hour_of_day is None:
            raise ValueError("hour_of_day is required when frequency is not ONCE")
        return self

class TaskUpdate(BaseModel):
    frequency: Optional[FrequencyType] = None
    hour_of_day: Optional[int] = Field(default=None, ge=0, le=23)
    day_of_week: Optional[int] = Field(default=None, ge=0, le=6)
    day_of_month: Optional[int] = Field(default=None, ge=1, le=31)
    weekday_only: Optional[bool] = None
    silent_if_no_result: Optional[bool] = None
    max_history_runs: Optional[int] = Field(default=None, ge=1)
    prompt: Optional[str] = None

class TaskContextsUpdate(BaseModel):
    context_ids: List[int]

class ContextCreate(BaseModel):
    name: str
    content: str

class ContextSchema(BaseModel):
    id: int
    name: str
    content: str
    created_at: datetime

    model_config = {
        "from_attributes": True
    }

class OutputSchema(BaseModel):
    id: int
    content: str
    created_at: datetime

    model_config = {
        "from_attributes": True
    }

class TaskSchema(BaseModel):
    id: int
    prompt: str
    status: str
    frequency: str
    hour_of_day: Optional[int]
    day_of_week: Optional[int] = None
    day_of_month: Optional[int] = None
    weekday_only: Optional[bool] = False
    silent_if_no_result: Optional[bool] = False
    max_history_runs: Optional[int] = None
    next_run_at: Optional[datetime]
    started_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    parent_id: Optional[int] = None
    outputs: List[OutputSchema] = []
    contexts: List[ContextSchema] = []

    model_config = {
        "from_attributes": True
    }
