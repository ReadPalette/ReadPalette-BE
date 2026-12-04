from pydantic import BaseModel


class PreferenceGroup(BaseModel):
    name: str
    count: int
    percentage: float
    rated_count: int
    avg_rating: float | None
    score: float | None


class TagPreferenceGroup(PreferenceGroup):
    id: int


class Preferences(BaseModel):
    completed_count: int
    rated_count: int
    tag_assignment_count: int
    partial: bool
    categories: list[PreferenceGroup]
    tags: list[TagPreferenceGroup]
