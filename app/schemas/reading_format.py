from pydantic import BaseModel, ConfigDict

from app.models.library_item import ReadingFormat


class ReadingFormatUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 기본값을 주지 않아 키는 필수, null은 허용한다.
    reading_format: ReadingFormat | None
