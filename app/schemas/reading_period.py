import re
from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema


class ReadingPeriodUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"minProperties": 1})

    started_date: date | SkipJsonSchema[None] = None
    finished_date: date | SkipJsonSchema[None] = None

    @field_validator("started_date", "finished_date", mode="before")
    @classmethod
    def parse_date(cls, value: object) -> date:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("날짜는 YYYY-MM-DD 형식으로 입력해 주세요.")
        return date.fromisoformat(value)

    @model_validator(mode="after")
    def require_date(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("수정할 날짜가 필요합니다.")
        return self
