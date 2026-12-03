from pydantic import BaseModel


class CategoryResponse(BaseModel):
    category_id: str

    category_name: str

    category_full_path: str

    category_url: str


class CategoryListResponse(BaseModel):
    items: list[CategoryResponse]