from pydantic import BaseModel, ConfigDict

from app.models.library_item import ReadingStatus


class ReadingRecordUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )

    status: ReadingStatus