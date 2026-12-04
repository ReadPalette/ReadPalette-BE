from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.book import BookSummary
from app.schemas.category import CategoryResponse


class CategorySource(CategoryResponse):
    source: Literal["YES24"] = "YES24"


class CategoryTreeNode(BaseModel):
    id: str
    name: str
    selectable: bool = False
    sources: list[CategorySource] = Field(default_factory=list)
    children: list["CategoryTreeNode"] = Field(default_factory=list)


class CategoryTreeResponse(BaseModel):
    items: list[CategoryTreeNode]


class GenreBestsellerResponse(BaseModel):
    items: list[BookSummary]
    next_cursor: str | None
    partial: bool
    truncated: bool
